"""
Face detection + memory using OpenCV.

- Detection:   YuNet  (cv2.FaceDetectorYN)
- Recognition: SFace  (cv2.FaceRecognizerSF) -> 128-d embedding per face

Every face that is seen clearly for a few consecutive frames is memorized as a
new person and saved to disk, so it is recognized again in later sessions.

Storage (in FACE_DB_DIR):
    faces.json         identities, embeddings and stats (edit "name" to rename)
    face_<id>.jpg      thumbnail captured when the face was first memorized
"""

import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

BASE_DIR = Path(__file__).parent
MODEL_DIR = BASE_DIR / "models"

YUNET_MODEL = MODEL_DIR / "face_detection_yunet_2023mar.onnx"
SFACE_MODEL = MODEL_DIR / "face_recognition_sface_2021dec.onnx"
FACE_DB_DIR = BASE_DIR / "face_memory"

# Detection
DETECTION_SCORE_THRESHOLD = 0.9
NMS_THRESHOLD = 0.3

# Quality gate: faces smaller than this are shown but neither recognized
# nor memorized (their embeddings are unreliable).
MIN_FACE_SIZE = 50          # pixels, shorter side of the face box

# Recognition (cosine similarity on SFace embeddings).
# 0.363 is the threshold recommended by the SFace authors / OpenCV.
MATCH_THRESHOLD = 0.363

# A matched face is only added as an extra sample for that person when the
# match is confident (avoids contaminating someone with another's face)...
SAMPLE_ADD_THRESHOLD = 0.50
# ...and when it is different enough from what is already stored
# (new angle / lighting), so samples stay diverse.
SAMPLE_DIVERSITY_THRESHOLD = 0.80
MAX_SAMPLES_PER_PERSON = 20

# A new face must be seen in this many frames before it is memorized,
# which filters out blurry one-off frames that would create duplicates.
ENROLL_FRAMES = 5
# Forget a not-yet-memorized candidate after this many frames without it.
PENDING_TIMEOUT_FRAMES = 15

SAVE_INTERVAL_SECONDS = 5.0


def _normalize(vector):
    vector = np.asarray(vector, dtype=np.float32).reshape(-1)
    norm = np.linalg.norm(vector)
    return vector / norm if norm > 0 else vector


@dataclass
class Person:
    id: int
    name: str
    samples: list                       # list of normalized np.ndarray (128,)
    first_seen: float
    last_seen: float
    times_seen: int = 0                 # number of separate sightings
    thumbnail: str = ""

    def best_similarity(self, embedding):
        return max(float(np.dot(s, embedding)) for s in self.samples)


@dataclass
class PendingFace:
    embeddings: list = field(default_factory=list)
    frames_seen: int = 0
    last_frame: int = 0
    best_crop: np.ndarray = None
    best_score: float = -1.0

    def similarity(self, embedding):
        return max(float(np.dot(e, embedding)) for e in self.embeddings)


@dataclass
class FaceResult:
    box: tuple                  # (x, y, w, h) in pixels
    score: float                # detection confidence
    person_id: int = None       # None while not (yet) memorized
    label: str = ""
    similarity: float = None
    newly_memorized: bool = False


class FaceMemory:
    def __init__(self, db_dir=FACE_DB_DIR):
        for model in (YUNET_MODEL, SFACE_MODEL):
            if not model.exists():
                raise FileNotFoundError(f"Missing face model: {model}")

        self.detector = cv2.FaceDetectorYN.create(
            str(YUNET_MODEL), "", (320, 320),
            DETECTION_SCORE_THRESHOLD, NMS_THRESHOLD, 5000
        )
        self.recognizer = cv2.FaceRecognizerSF.create(str(SFACE_MODEL), "")
        self._input_size = None

        self.db_dir = Path(db_dir)
        self.db_path = self.db_dir / "faces.json"
        self.people = {}            # id -> Person
        self.next_id = 1
        self.pending = []           # list of PendingFace
        self.frame_index = 0
        self._present = set()       # ids visible in the previous frame
        self._dirty = False
        self._last_save = time.monotonic()

        self.load()

    # -----------------------------------
    # Persistence
    # -----------------------------------

    def load(self):
        if not self.db_path.exists():
            return

        with open(self.db_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        for entry in data.get("people", []):
            samples = [_normalize(s) for s in entry["samples"]]
            if not samples:
                continue
            person = Person(
                id=int(entry["id"]),
                name=entry.get("name") or f"Face {entry['id']}",
                samples=samples,
                first_seen=float(entry.get("first_seen", 0)),
                last_seen=float(entry.get("last_seen", 0)),
                times_seen=int(entry.get("times_seen", 0)),
                thumbnail=entry.get("thumbnail", ""),
            )
            self.people[person.id] = person

        self.next_id = max(
            int(data.get("next_id", 1)),
            max(self.people, default=0) + 1
        )
        print(f"Loaded {len(self.people)} memorized face(s).")

    def save(self, force=False):
        if not self._dirty and not force:
            return

        self.db_dir.mkdir(parents=True, exist_ok=True)

        data = {
            "next_id": self.next_id,
            "people": [
                {
                    "id": p.id,
                    "name": p.name,
                    "first_seen": p.first_seen,
                    "last_seen": p.last_seen,
                    "times_seen": p.times_seen,
                    "thumbnail": p.thumbnail,
                    "samples": [s.tolist() for s in p.samples],
                }
                for p in sorted(self.people.values(), key=lambda p: p.id)
            ],
        }

        # Write to a temp file and swap it in, so a crash mid-write can
        # never corrupt the existing memory.
        tmp_path = self.db_path.with_suffix(".json.tmp")
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(data, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, self.db_path)

        self._dirty = False
        self._last_save = time.monotonic()

    def _maybe_save(self):
        if self._dirty and (
            time.monotonic() - self._last_save >= SAVE_INTERVAL_SECONDS
        ):
            self.save()

    # -----------------------------------
    # Detection + recognition
    # -----------------------------------

    def _detect(self, frame):
        height, width = frame.shape[:2]
        if self._input_size != (width, height):
            self.detector.setInputSize((width, height))
            self._input_size = (width, height)

        _, faces = self.detector.detect(frame)
        return [] if faces is None else faces

    def _embed(self, frame, face_row):
        aligned = self.recognizer.alignCrop(frame, face_row)
        feature = self.recognizer.feature(aligned)
        return _normalize(feature), aligned

    @staticmethod
    def _greedy_assign(similarities, threshold):
        """
        similarities: (num_faces, num_candidates) matrix.
        Returns {face_index: (candidate_index, similarity)} where each face and
        each candidate is used at most once, best pairs first.
        """
        assignments = {}
        if similarities.size == 0:
            return assignments

        used_faces, used_candidates = set(), set()
        order = np.argsort(similarities, axis=None)[::-1]
        for flat in order:
            i, j = np.unravel_index(flat, similarities.shape)
            sim = float(similarities[i, j])
            if sim < threshold:
                break
            if i in used_faces or j in used_candidates:
                continue
            assignments[int(i)] = (int(j), sim)
            used_faces.add(i)
            used_candidates.add(j)
        return assignments

    def process(self, frame):
        """
        Detect, recognize and memorize faces in a BGR frame.
        Pass an unannotated frame. Returns a list of FaceResult.
        """
        self.frame_index += 1
        now = time.time()

        results = []
        embeddings = []     # parallel to results; None if below quality gate
        crops = []

        for row in self._detect(frame):
            x, y, w, h = (int(round(v)) for v in row[:4])
            score = float(row[14])
            result = FaceResult(box=(x, y, w, h), score=score)
            results.append(result)

            if min(w, h) < MIN_FACE_SIZE:
                result.label = "Face (too far)"
                embeddings.append(None)
                crops.append(None)
                continue

            embedding, crop = self._embed(frame, row)
            embeddings.append(embedding)
            crops.append(crop)

        usable = [i for i, e in enumerate(embeddings) if e is not None]

        # 1) Match against memorized people
        person_ids = list(self.people)
        unmatched = []
        if usable and person_ids:
            sims = np.array([
                [self.people[pid].best_similarity(embeddings[i])
                 for pid in person_ids]
                for i in usable
            ])
            assigned = self._greedy_assign(sims, MATCH_THRESHOLD)
            for row_index, face_index in enumerate(usable):
                if row_index in assigned:
                    col, sim = assigned[row_index]
                    self._on_match(
                        results[face_index], embeddings[face_index],
                        self.people[person_ids[col]], sim, now
                    )
                else:
                    unmatched.append(face_index)
        else:
            unmatched = usable

        # 2) Unknown faces: track as pending, memorize once stable
        matched_now = {
            r.person_id for r in results if r.person_id is not None
        }
        self._update_pending(
            unmatched, results, embeddings, crops, now, matched_now
        )

        self._present = {
            r.person_id for r in results if r.person_id is not None
        }
        self._maybe_save()
        return results

    def _on_match(self, result, embedding, person, sim, now):
        result.person_id = person.id
        result.label = person.name
        result.similarity = sim

        if person.id not in self._present:
            person.times_seen += 1      # new sighting, not every frame
        person.last_seen = now

        if (
            sim >= SAMPLE_ADD_THRESHOLD
            and len(person.samples) < MAX_SAMPLES_PER_PERSON
            and sim < SAMPLE_DIVERSITY_THRESHOLD
        ):
            person.samples.append(embedding)

        self._dirty = True

    def _update_pending(
        self, unmatched, results, embeddings, crops, now, matched_now
    ):
        # Drop stale candidates
        self.pending = [
            p for p in self.pending
            if self.frame_index - p.last_frame <= PENDING_TIMEOUT_FRAMES
        ]

        if not unmatched:
            return

        sims = np.array([
            [p.similarity(embeddings[i]) for p in self.pending]
            for i in unmatched
        ]).reshape(len(unmatched), len(self.pending))
        assigned = self._greedy_assign(sims, MATCH_THRESHOLD)

        for row_index, face_index in enumerate(unmatched):
            if row_index in assigned:
                pending = self.pending[assigned[row_index][0]]
            else:
                pending = PendingFace()
                self.pending.append(pending)

            pending.embeddings.append(embeddings[face_index])
            pending.frames_seen += 1
            pending.last_frame = self.frame_index
            if results[face_index].score > pending.best_score:
                pending.best_score = results[face_index].score
                pending.best_crop = crops[face_index]

            result = results[face_index]
            if pending.frames_seen >= ENROLL_FRAMES:
                self.pending.remove(pending)
                person = self._enroll(pending, now, matched_now)
                result.person_id = person.id
                result.label = person.name
                result.newly_memorized = True
                matched_now.add(person.id)
            else:
                result.label = (
                    f"New face ({pending.frames_seen}/{ENROLL_FRAMES})"
                )

    def _enroll(self, pending, now, matched_now):
        # With several frames of evidence the face may now match someone
        # already memorized (e.g. first frames were a bad angle): merge
        # instead of creating a duplicate.
        for person in self.people.values():
            if person.id in matched_now:
                continue    # that person is already elsewhere in this frame
            sims = [person.best_similarity(e) for e in pending.embeddings]
            if np.mean(sims) >= MATCH_THRESHOLD:
                room = MAX_SAMPLES_PER_PERSON - len(person.samples)
                person.samples.extend(pending.embeddings[:max(room, 0)])
                person.last_seen = now
                if person.id not in self._present:
                    person.times_seen += 1
                self._dirty = True
                return person

        person_id = self.next_id
        self.next_id += 1

        # Keep a diverse subset of the collected embeddings
        samples = []
        for e in pending.embeddings:
            if all(float(np.dot(s, e)) < SAMPLE_DIVERSITY_THRESHOLD
                   for s in samples):
                samples.append(e)
        samples = samples[:MAX_SAMPLES_PER_PERSON]

        thumbnail = ""
        if pending.best_crop is not None:
            self.db_dir.mkdir(parents=True, exist_ok=True)
            thumbnail = f"face_{person_id}.jpg"
            cv2.imwrite(str(self.db_dir / thumbnail), pending.best_crop)

        person = Person(
            id=person_id,
            name=f"Face {person_id}",
            samples=samples,
            first_seen=now,
            last_seen=now,
            times_seen=1,
            thumbnail=thumbnail,
        )
        self.people[person_id] = person
        self._dirty = True
        self.save()     # persist new faces immediately
        print(f"Memorized new face: {person.name}")
        return person

    # -----------------------------------
    # Drawing
    # -----------------------------------

    @staticmethod
    def draw(frame, results):
        for r in results:
            x, y, w, h = r.box
            if r.person_id is not None:
                color = (0, 200, 255) if r.newly_memorized else (255, 128, 0)
            else:
                color = (180, 180, 180)

            cv2.rectangle(frame, (x, y), (x + w, y + h), color, 2)

            text = r.label
            if r.similarity is not None:
                text += f" ({r.similarity:.2f})"

            cv2.putText(
                frame, text, (x, max(y - 8, 15)),
                cv2.FONT_HERSHEY_SIMPLEX, 0.55, color, 2
            )
        return frame


# -----------------------------------
# Standalone demo
# -----------------------------------

def main():
    memory = FaceMemory()

    camera = cv2.VideoCapture(0)
    camera.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
    camera.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
    if not camera.isOpened():
        raise RuntimeError("Could not open webcam")

    try:
        while True:
            success, frame = camera.read()
            if not success:
                break

            frame = cv2.flip(frame, 1)
            results = memory.process(frame)
            memory.draw(frame, results)

            cv2.putText(
                frame, f"Memorized faces: {len(memory.people)}",
                (20, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2
            )
            cv2.imshow("Face Memory", frame)

            if cv2.waitKey(1) & 0xFF == ord("q"):
                break
    finally:
        memory.save(force=True)
        camera.release()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()

"""
Byte's camera module: a headless version of vision.py for the robot.

Runs the camera in a background thread and keeps the latest VisionSnapshot:
which memorized people are in view, each one's facial expression, and the
hand gesture / palm direction. It only reports what it sees; the top-level
program decides what to do with it (see the proposal, Table I).

    camera = CameraModule()
    camera.start()
    snap = camera.latest()          # VisionSnapshot or None while starting
    camera.known_people()           # everyone in face_memory/faces.json
    camera.rename(3, "Riley")       # safe to call from another thread
    camera.stop()

Depth estimation is not run here (vision.py still shows it for debugging).
Don't run vision.py and the camera module at the same time: both use the
webcam and both write face_memory/faces.json.
"""

import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import cv2
import mediapipe as mp

from face_memory import FaceMemory

BASE_DIR = Path(__file__).parent
MODEL_DIR = BASE_DIR / "models"

FACE_MODEL = MODEL_DIR / "face_landmarker.task"
HAND_MODEL = MODEL_DIR / "gesture_recognizer.task"

FRAME_WIDTH = 640
FRAME_HEIGHT = 480

GESTURE_THRESHOLD = 0.50
SMILE_THRESHOLD = 0.50
ANGRY_BROW_THRESHOLD = 0.45
MOUTH_OPEN_THRESHOLD = 0.50
BROW_RAISE_THRESHOLD = 0.50

# Expressions for several faces at once, matched to FaceMemory's boxes.
MAX_FACES = 4

# Palm x position (0..1) splitting LEFT / CENTER / RIGHT.
LEFT_BOUNDARY = 0.4
RIGHT_BOUNDARY = 0.6


# -----------------------------------
# Classification helpers (same rules and thresholds as vision.py)
# -----------------------------------

def classify_expression(blendshapes):
    """
    blendshapes: {category_name: score} from MediaPipe FaceLandmarker.
    Returns "happy", "angry", "surprised" or "neutral".
    """
    smile = (
        blendshapes.get("mouthSmileLeft", 0) +
        blendshapes.get("mouthSmileRight", 0)
    ) / 2
    brow_down = (
        blendshapes.get("browDownLeft", 0) +
        blendshapes.get("browDownRight", 0)
    ) / 2

    if smile > SMILE_THRESHOLD:
        return "happy"
    if brow_down > ANGRY_BROW_THRESHOLD:
        return "angry"
    if blendshapes.get("jawOpen", 0) > MOUTH_OPEN_THRESHOLD:
        return "surprised"
    if blendshapes.get("browInnerUp", 0) > BROW_RAISE_THRESHOLD:
        return "surprised"
    return "neutral"


def palm_direction(x):
    if x < LEFT_BOUNDARY:
        return "LEFT"
    if x > RIGHT_BOUNDARY:
        return "RIGHT"
    return "CENTER"


# -----------------------------------
# Output data
# -----------------------------------

@dataclass
class SeenFace:
    person_id: Optional[int]    # None until the face is memorized
    name: str
    expression: str             # happy | neutral | angry | surprised | unknown
    box: tuple                  # (x, y, w, h) in pixels
    newly_memorized: bool = False


@dataclass
class HandInfo:
    gesture: str = "None"       # MediaPipe gesture name, e.g. "Open_Palm"
    confidence: float = 0.0
    direction: str = "NONE"     # LEFT | CENTER | RIGHT, only for a confident open palm
    palm: Optional[tuple] = None    # normalized (x, y), only for a confident open palm


@dataclass
class VisionSnapshot:
    timestamp: float            # time.time() when the frame was processed
    frame_index: int
    faces: list = field(default_factory=list)       # list[SeenFace]
    hand: HandInfo = field(default_factory=HandInfo)
    fps: float = 0.0


@dataclass
class KnownPerson:
    id: int
    name: str
    first_seen: float           # unix seconds
    last_seen: float
    times_seen: int


# -----------------------------------
# Camera module
# -----------------------------------

class CameraModule:
    def __init__(self, camera_index=0, mirror=True,
                 width=FRAME_WIDTH, height=FRAME_HEIGHT):
        # mirror=True matches vision.py, so LEFT/RIGHT are from the
        # person's point of view and existing face samples stay consistent.
        self.camera_index = camera_index
        self.mirror = mirror
        self.width = width
        self.height = height

        self.face_memory = FaceMemory()
        self._lock = threading.Lock()       # guards face_memory and _latest
        self._latest = None
        self._stop = threading.Event()
        self._thread = None
        self.error = None                   # set if the loop dies

    # --- lifecycle ---------------------------------------------------------

    def start(self):
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run, name="camera-module", daemon=True
        )
        self._thread.start()

    def stop(self, timeout=5.0):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)
            self._thread = None

    @property
    def running(self):
        return self._thread is not None and self._thread.is_alive()

    # --- queries (any thread) ----------------------------------------------

    def latest(self):
        with self._lock:
            return self._latest

    def known_people(self):
        with self._lock:
            return [
                KnownPerson(p.id, p.name, p.first_seen, p.last_seen, p.times_seen)
                for p in self.face_memory.people.values()
            ]

    def rename(self, person_id, name):
        with self._lock:
            person = self.face_memory.people.get(person_id)
            if person is None:
                return False
            person.name = name
            self.face_memory.save(force=True)
            return True

    # --- camera loop -------------------------------------------------------

    def _run(self):
        try:
            self._loop()
        except Exception as exc:    # report instead of dying silently
            self.error = f"{type(exc).__name__}: {exc}"
            print(f"Camera module stopped: {self.error}")
        finally:
            with self._lock:
                self.face_memory.save(force=True)

    def _loop(self):
        face_options = mp.tasks.vision.FaceLandmarkerOptions(
            base_options=mp.tasks.BaseOptions(model_asset_path=str(FACE_MODEL)),
            running_mode=mp.tasks.vision.RunningMode.VIDEO,
            output_face_blendshapes=True,
            num_faces=MAX_FACES,
        )
        hand_options = mp.tasks.vision.GestureRecognizerOptions(
            base_options=mp.tasks.BaseOptions(model_asset_path=str(HAND_MODEL)),
            running_mode=mp.tasks.vision.RunningMode.VIDEO,
            num_hands=1,
        )

        camera = cv2.VideoCapture(self.camera_index)
        camera.set(cv2.CAP_PROP_FRAME_WIDTH, self.width)
        camera.set(cv2.CAP_PROP_FRAME_HEIGHT, self.height)
        if not camera.isOpened():
            raise RuntimeError(f"Could not open camera {self.camera_index}")

        start = time.monotonic()
        last_timestamp = -1
        frame_index = 0

        try:
            with (
                mp.tasks.vision.FaceLandmarker.create_from_options(face_options) as face_landmarker,
                mp.tasks.vision.GestureRecognizer.create_from_options(hand_options) as hand_recognizer,
            ):
                while not self._stop.is_set():
                    loop_start = time.monotonic()
                    success, frame = camera.read()
                    if not success:
                        raise RuntimeError("Camera stopped sending frames")
                    if self.mirror:
                        frame = cv2.flip(frame, 1)

                    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                    image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
                    # MediaPipe VIDEO mode needs strictly increasing timestamps
                    timestamp = max(
                        last_timestamp + 1,
                        int((time.monotonic() - start) * 1000)
                    )
                    last_timestamp = timestamp

                    face_result = face_landmarker.detect_for_video(image, timestamp)
                    hand_result = hand_recognizer.recognize_for_video(image, timestamp)

                    with self._lock:
                        memory_results = self.face_memory.process(frame)

                    faces = self._attach_expressions(
                        memory_results, face_result, frame.shape
                    )
                    hand = self._read_hand(hand_result)

                    frame_index += 1
                    elapsed = time.monotonic() - loop_start
                    snapshot = VisionSnapshot(
                        timestamp=time.time(),
                        frame_index=frame_index,
                        faces=faces,
                        hand=hand,
                        fps=1.0 / max(elapsed, 1e-6),
                    )
                    with self._lock:
                        self._latest = snapshot
        finally:
            camera.release()

    @staticmethod
    def _attach_expressions(memory_results, face_result, shape):
        """
        FaceMemory (YuNet) finds and recognizes faces; MediaPipe reads their
        expressions. Pair them by checking which YuNet box contains the
        center of each MediaPipe face.
        """
        height, width = shape[:2]

        expressions = []    # list of ((cx, cy), expression)
        for landmarks, blendshapes in zip(
            face_result.face_landmarks or [],
            face_result.face_blendshapes or [],
        ):
            xs = [lm.x * width for lm in landmarks]
            ys = [lm.y * height for lm in landmarks]
            center = ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2)
            scores = {c.category_name: c.score for c in blendshapes}
            expressions.append((center, classify_expression(scores)))

        faces = []
        used = set()
        for r in memory_results:
            x, y, w, h = r.box
            best, best_dist = None, None
            for i, ((cx, cy), _) in enumerate(expressions):
                if i in used or not (x <= cx <= x + w and y <= cy <= y + h):
                    continue
                dist = (cx - (x + w / 2)) ** 2 + (cy - (y + h / 2)) ** 2
                if best_dist is None or dist < best_dist:
                    best, best_dist = i, dist
            expression = "unknown"
            if best is not None:
                used.add(best)
                expression = expressions[best][1]

            faces.append(SeenFace(
                person_id=r.person_id,
                name=r.label,
                expression=expression,
                box=r.box,
                newly_memorized=r.newly_memorized,
            ))
        return faces

    @staticmethod
    def _read_hand(hand_result):
        if not hand_result.hand_landmarks:
            return HandInfo()

        gesture, confidence = "Unknown", 0.0
        if hand_result.gestures and hand_result.gestures[0]:
            top = hand_result.gestures[0][0]
            gesture, confidence = top.category_name, top.score

        info = HandInfo(gesture=gesture, confidence=confidence)
        # Only track a confidently recognized open palm (same rule as vision.py)
        if gesture == "Open_Palm" and confidence >= GESTURE_THRESHOLD:
            palm = hand_result.hand_landmarks[0][9]     # base of middle finger
            info.palm = (palm.x, palm.y)
            info.direction = palm_direction(palm.x)
        return info


# -----------------------------------
# Standalone check: print what the module reports
# -----------------------------------

def main():
    camera = CameraModule()
    camera.start()
    print("Camera module running. Ctrl+C to stop.")
    try:
        while True:
            time.sleep(1.0)
            if camera.error:
                break
            snap = camera.latest()
            if snap is None:
                continue
            faces = ", ".join(
                f"{f.name} ({f.expression})" for f in snap.faces
            ) or "nobody"
            print(f"{snap.fps:5.1f} fps | {faces} | hand: {snap.hand.direction}")
    except KeyboardInterrupt:
        pass
    finally:
        camera.stop()


if __name__ == "__main__":
    main()

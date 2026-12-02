"""
People-only perception for Byte.

  YuNet      -> finds faces (box + 5 landmarks)
  SFace      -> 128-number "face fingerprint" -> who is it? (face_db.json remembers people)
  MediaPipe  -> face landmarker (smile, frown, ...) + gesture recognizer (thumbs up, ...)
  geometry   -> face size -> distance; + IMU pose -> where they are in the room

Turns all of that into a few, debounced events for dog_brain:
  new_person / mood / gesture / location / leave   (each with "where")
"""
import collections
import json
import math
import os
import time

import cv2
import numpy as np

import geometry as geo

# ---------------- tuning ----------------
FACE_W_M = 0.16          # real face width (m) matching a YuNet box -> distance. To calibrate: stand exactly
                         # 1.0 m from the camera; if it shows D m, set FACE_W_M = 0.16 / D
DET_SCORE = 0.8          # YuNet face confidence
MATCH_THR = 0.363        # SFace cosine similarity: >= this = same person (OpenCV's recommended value)
MIN_ID_FACE_PX = 40      # faces smaller than this are too far to identify (still tracked)
ID_VOTES = 3             # matching frames needed to confirm who a face is
ENROLL_FRAMES = 10       # unmatched frames needed before a new person is created
DB_MAX_PER_PERSON = 20   # face fingerprints kept per person (different angles / lighting)
DB_ADD_EVERY_S = 2.0

MOOD_HOLD_S = 1.2        # expression must hold this long before it counts
MOOD_COOLDOWN_S = 8.0    # min time between mood events for one person
GESTURE_SCORE = 0.6
GESTURE_HOLD_S = 0.5
GESTURE_COOLDOWN_S = 5.0
MOVE_REPORT_M = 1.0      # report a new location after moving this far ...
MOVE_REPORT_S = 3.0      # ... at most this often
LEAVE_S = 12.0           # unseen this long = left
TRACK_LOST_S = 0.7       # face track dropped after this long unseen

GESTURE_MAP = {"Thumb_Up": "thumbs_up", "Thumb_Down": "thumbs_down", "Open_Palm": "open_palm",
               "Closed_Fist": "fist", "Pointing_Up": "point", "Victory": "peace", "ILoveYou": "love"}


# ---------------- face memory ----------------
class FaceDB:
    def __init__(self, path):
        self.path = path
        self.db = {}
        if os.path.exists(path):
            with open(path) as f:
                self.db = {k: [np.array(e, np.float32) for e in v] for k, v in json.load(f).items()}
        self.next_id = 1 + max([int(k.split("_")[1]) for k in self.db
                                if k.startswith("person_") and k.split("_")[1].isdigit()] or [0])

    def save(self):
        with open(self.path, "w") as f:
            json.dump({k: [e.round(5).tolist() for e in v] for k, v in self.db.items()}, f)

    def match(self, emb):
        best, score = None, -1.0
        for name, embs in self.db.items():
            s = max(float(np.dot(emb, e)) for e in embs)
            if s > score:
                best, score = name, s
        return best, score

    def enroll(self, embs):
        name = f"person_{self.next_id}"
        self.next_id += 1
        self.db[name] = list(embs)[-DB_MAX_PER_PERSON:]
        self.save()
        return name

    def add(self, name, emb):
        lst = self.db.setdefault(name, [])
        lst.append(emb)
        del lst[:-DB_MAX_PER_PERSON]
        self.save()

    def rename(self, old, new):
        if old in self.db and new not in self.db:
            self.db[new] = self.db.pop(old)
            self.save()
            return True
        return False


# ---------------- expression from MediaPipe blendshapes ----------------
def expression(bs):
    g = lambda k: bs.get(k, 0.0)
    smile = (g("mouthSmileLeft") + g("mouthSmileRight")) / 2
    frown = (g("mouthFrownLeft") + g("mouthFrownRight")) / 2
    brow_down = (g("browDownLeft") + g("browDownRight")) / 2
    blink = (g("eyeBlinkLeft") + g("eyeBlinkRight")) / 2
    if smile > 0.5:
        return "happy"
    if brow_down > 0.45:
        return "angry"
    if frown > 0.35:
        return "sad"
    if g("jawOpen") > 0.5:
        return "excited"
    if blink > 0.6:
        return "tired"
    return "neutral"


def iou(a, b):
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    ix = max(0, min(ax + aw, bx + bw) - max(ax, bx))
    iy = max(0, min(ay + ah, by + bh) - max(ay, by))
    inter = ix * iy
    return inter / (aw * ah + bw * bh - inter + 1e-6)


class Track:
    """One face seen in consecutive frames (short-term)."""
    _n = 0

    def __init__(self, row, now):
        Track._n += 1
        self.tid = Track._n
        self.row = row
        self.box = tuple(row[:4])
        self.last = now
        self.votes = collections.Counter()
        self.frames = 0
        self.embs = []
        self.name = None
        self.expr = "neutral"


class PersonState:
    """What we know about one identified person this session."""

    def __init__(self, name):
        self.name = name
        self.present = False
        self.last_seen = 0.0
        self.where = None
        self.reported_pos = None
        self.last_loc_ev = 0.0
        self.mood = None               # last reported to the brain
        self.mood_cand, self.mood_since = None, 0.0
        self.last_mood_ev = -1e9
        self.gest_cand, self.gest_since = None, 0.0
        self.last_gest, self.last_gest_ev = None, -1e9
        self.last_db_add = 0.0


# ---------------- main perception ----------------
class Perception:
    def __init__(self, model_dir, db_path, w=geo.FRAME_W, h=geo.FRAME_H, use_mediapipe=True):
        md = str(model_dir)
        self.det = cv2.FaceDetectorYN.create(os.path.join(md, "face_detection_yunet_2023mar.onnx"),
                                             "", (w, h), DET_SCORE, 0.3, 5)
        self.rec = cv2.FaceRecognizerSF.create(os.path.join(md, "face_recognition_sface_2021dec.onnx"), "")
        self.db = FaceDB(db_path)
        self.tracks = []
        self.people = {}
        self.mp = None
        if use_mediapipe:
            try:
                import mediapipe as mp
                V = mp.tasks.vision
                self.face_lm = V.FaceLandmarker.create_from_options(V.FaceLandmarkerOptions(
                    base_options=mp.tasks.BaseOptions(model_asset_path=os.path.join(md, "face_landmarker.task")),
                    running_mode=V.RunningMode.VIDEO, output_face_blendshapes=True, num_faces=4))
                self.gest = V.GestureRecognizer.create_from_options(V.GestureRecognizerOptions(
                    base_options=mp.tasks.BaseOptions(model_asset_path=os.path.join(md, "gesture_recognizer.task")),
                    running_mode=V.RunningMode.VIDEO, num_hands=4))
                self.mp = mp
            except Exception as e:      # e.g. not installed, or a Windows app-control policy blocks its DLL
                print(f"[vision] moods + gestures off: MediaPipe unavailable ({e}); faces still work")
        self.t0 = time.monotonic()
        self.last_ts = -1

    # ---- helpers ----
    def _embed(self, frame, row):
        f = self.rec.feature(self.rec.alignCrop(frame, row)).flatten().astype(np.float32)
        return f / (np.linalg.norm(f) + 1e-9)

    def _where(self, box, bot_pos, R):
        x, y, w, h = box
        z = geo.FX * FACE_W_M / max(w, 1)
        z = float(np.clip(z, 0.3, 8.0))
        pb = geo.camera_to_body(x + w / 2, y + h / 2, z)
        pw = geo.body_to_world(pb, bot_pos, R)
        dist = math.hypot(pb[0], pb[1])
        bearing = math.degrees(math.atan2(pb[1], pb[0]))       # + = left
        if abs(bearing) < 8:
            side = "straight ahead"
        else:
            side = f"{abs(bearing):.0f} deg to your {'left' if bearing > 0 else 'right'}"
        return {"x": float(pw[0]), "y": float(pw[1]), "z": float(pw[2]),
                "dist": round(dist, 2), "bearing": round(bearing, 1),
                "desc": f"{dist:.1f} m away, {side}"}

    def rename(self, old, new):
        ok = self.db.rename(old, new)
        if old in self.people:
            st = self.people.pop(old)
            st.name = new
            self.people[new] = st
        for t in self.tracks:
            if t.name == old:
                t.name = new
        return ok

    # ---- per frame ----
    def process(self, frame, now, bot_pos=None, R=None):
        """Returns (events, annotated frame)."""
        bot_pos = np.zeros(3) if bot_pos is None else bot_pos
        R = np.eye(3) if R is None else R
        H, W = frame.shape[:2]
        events = []

        # 1) faces
        _, faces = self.det.detect(frame)
        faces = [] if faces is None else list(faces)

        # 2) associate with short-term tracks (IoU)
        pairs = sorted(((iou(tuple(f[:4]), t.box), fi, ti) for fi, f in enumerate(faces)
                        for ti, t in enumerate(self.tracks)), reverse=True)
        used_f, used_t, matched = set(), set(), {}
        for v, fi, ti in pairs:
            if v < 0.3:
                break
            if fi in used_f or ti in used_t:
                continue
            used_f.add(fi); used_t.add(ti); matched[fi] = self.tracks[ti]
        for fi, f in enumerate(faces):
            t = matched.get(fi)
            if t is None:
                t = Track(f, now)
                self.tracks.append(t)
                matched[fi] = t
            t.row, t.box, t.last = f, tuple(f[:4]), now
            t.frames += 1
        self.tracks = [t for t in self.tracks if now - t.last < TRACK_LOST_S]
        active = [matched[fi] for fi in range(len(faces))]

        # 3) identity: vote over frames, enroll strangers
        taken = {t.name for t in active if t.name}
        for t in active:
            if t.box[2] < MIN_ID_FACE_PX:
                continue
            emb = self._embed(frame, t.row)
            t.embs = (t.embs + [emb])[-ENROLL_FRAMES:]
            name, score = self.db.match(emb)
            if t.name is None:
                t.votes[name if score >= MATCH_THR else None] += 1
                top, cnt = t.votes.most_common(1)[0]
                if top is not None and cnt >= ID_VOTES and top not in taken:
                    t.name = top
                    taken.add(top)
                elif t.votes[None] >= ENROLL_FRAMES and t.votes[None] >= 0.7 * sum(t.votes.values()):
                    t.name = self.db.enroll(t.embs)
                    taken.add(t.name)
                    print(f"[vision] new face enrolled as {t.name}")
            elif name == t.name and MATCH_THR <= score < 0.6:
                st = self.people.get(t.name)
                if st and now - st.last_db_add > DB_ADD_EVERY_S:   # learn new angles/lighting
                    self.db.add(t.name, emb)
                    st.last_db_add = now

        # 4) MediaPipe expressions + gestures
        hands = []
        if self.mp is not None and active:
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            img = self.mp.Image(image_format=self.mp.ImageFormat.SRGB, data=rgb)
            ts = max(self.last_ts + 1, int((now - self.t0) * 1000))
            self.last_ts = ts
            fl = self.face_lm.detect_for_video(img, ts)
            for lms, bs in zip(fl.face_landmarks, fl.face_blendshapes or []):
                xs = [p.x * W for p in lms]
                ys = [p.y * H for p in lms]
                cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
                t = min(active, key=lambda t: math.hypot(t.box[0] + t.box[2] / 2 - cx, t.box[1] + t.box[3] / 2 - cy))
                if math.hypot(t.box[0] + t.box[2] / 2 - cx, t.box[1] + t.box[3] / 2 - cy) < t.box[2]:
                    t.expr = expression({c.category_name: c.score for c in bs})
            gr = self.gest.recognize_for_video(img, ts)
            for lms, gs in zip(gr.hand_landmarks, gr.gestures):
                if not gs:
                    continue
                g = gs[0]
                if g.category_name not in GESTURE_MAP or g.score < GESTURE_SCORE:
                    continue
                hx, hy = lms[9].x * W, lms[9].y * H
                # whose hand? nearest face sideways, hand not far above the face
                best, bd = None, 1e9
                for t in active:
                    fx = t.box[0] + t.box[2] / 2
                    d = abs(hx - fx)
                    if d < 3.5 * t.box[2] and hy > t.box[1] - t.box[3] and d < bd:
                        best, bd = t, d
                if best is not None:
                    hands.append((best, GESTURE_MAP[g.category_name], (int(hx), int(hy))))

        # 5) per-person state -> events
        gest_by_track = {}
        for t, gname, _ in hands:
            gest_by_track.setdefault(t.tid, gname)
        for t in active:
            if t.name is None:
                continue
            st = self.people.get(t.name)
            if st is None:
                st = self.people[t.name] = PersonState(t.name)
            where = self._where(t.box, bot_pos, R)
            st.where = where
            st.last_seen = now
            if not st.present:
                st.present = True
                st.reported_pos = np.array([where["x"], where["y"], where["z"]])
                st.last_loc_ev = now
                events.append({"event": "new_person", "person": st.name, "value": "", "where": where})
            # location
            pos = np.array([where["x"], where["y"], where["z"]])
            if (np.linalg.norm(pos - st.reported_pos) > MOVE_REPORT_M and
                    now - st.last_loc_ev > MOVE_REPORT_S):
                st.reported_pos, st.last_loc_ev = pos, now
                events.append({"event": "location", "person": st.name, "value": "", "where": where})
            # mood (stable + changed + not too often)
            if t.expr != st.mood_cand:
                st.mood_cand, st.mood_since = t.expr, now
            elif (now - st.mood_since >= MOOD_HOLD_S and t.expr != st.mood and
                  now - st.last_mood_ev >= MOOD_COOLDOWN_S and not (st.mood is None and t.expr == "neutral")):
                st.mood, st.last_mood_ev = t.expr, now
                events.append({"event": "mood", "person": st.name, "value": t.expr, "where": where})
            # gesture (held, not repeated too often)
            g = gest_by_track.get(t.tid)
            if g != st.gest_cand:
                st.gest_cand, st.gest_since = g, now
            elif (g is not None and now - st.gest_since >= GESTURE_HOLD_S and
                  (g != st.last_gest or now - st.last_gest_ev >= GESTURE_COOLDOWN_S)):
                st.last_gest, st.last_gest_ev = g, now
                st.gest_since = now + 1e9          # one event per hold
                events.append({"event": "gesture", "person": st.name, "value": g, "where": where})

        # 6) leaving
        for st in self.people.values():
            if st.present and now - st.last_seen > LEAVE_S:
                st.present = False
                st.mood, st.last_gest = None, None
                events.append({"event": "leave", "person": st.name, "value": "", "where": st.where})

        # 7) draw
        for t in active:
            x, y, w, h = [int(v) for v in t.box]
            known = t.name is not None
            color = (0, 255, 0) if known else (0, 200, 255)
            cv2.rectangle(frame, (x, y), (x + w, y + h), color, 2)
            label = t.name.replace("_", " ") if known else f"identifying... {t.frames}"
            st = self.people.get(t.name) if known else None
            lines = [label]
            if st and st.where:
                lines.append(f"{st.where['dist']:.1f} m  {t.expr}")
            for i, s in enumerate(lines):
                cv2.putText(frame, s, (x, max(15, y - 8 - 18 * (len(lines) - 1 - i))),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.55, color, 2)
        for t, gname, (hx, hy) in hands:
            cv2.circle(frame, (hx, hy), 7, (255, 0, 255), -1)
            cv2.putText(frame, gname, (hx + 8, hy), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 0, 255), 2)

        return events, frame

    def map_objects(self, now):
        out = []
        for st in self.people.values():
            if st.where is None:
                continue
            out.append({"label": "person", "name": st.name.replace("_", " "),
                        "pos": np.array([st.where["x"], st.where["y"], st.where["z"]]),
                        "movable": True, "age": now - st.last_seen})
        return out

import os as _os, sys as _sys
HERE = _os.path.dirname(_os.path.abspath(__file__))
ROOT = _os.path.dirname(HERE)
_sys.path.insert(0, ROOT); _sys.path.insert(0, HERE)
import sys, types, numpy as np, cv2
sys.path.insert(0, ROOT)
rng = np.random.default_rng(0)
IDS = {}            # face-x -> identity vector
def ident(seed):
    v = np.random.default_rng(seed).normal(size=128); return v / np.linalg.norm(v)
A, B = ident(1), ident(2)
SCENE = {"faces": []}   # list of (x,y,w,identity_vec, expr, gesture)

class FakeDet:
    def detect(self, frame):
        rows = []
        for x, y, w, emb, expr, g in SCENE["faces"]:
            r = np.zeros(15, np.float32); r[:4] = [x, y, w, w * 1.2]; r[14] = 0.95
            rows.append(r)
        return 1, (np.array(rows) if rows else None)
class FakeRec:
    def alignCrop(self, frame, row): return row
    def feature(self, row):
        for x, y, w, emb, expr, g in SCENE["faces"]:
            if abs(row[0] - x) < 1:
                v = emb + rng.normal(0, 0.03, 128)   # same person, slightly different each frame
                return (v / np.linalg.norm(v)).reshape(1, -1).astype(np.float32)
cv2.FaceDetectorYN.create = staticmethod(lambda *a, **k: FakeDet())
cv2.FaceRecognizerSF.create = staticmethod(lambda *a, **k: FakeRec())

NS = types.SimpleNamespace
BS = {"happy": {"mouthSmileLeft": .8, "mouthSmileRight": .8}, "sad": {"mouthFrownLeft": .5, "mouthFrownRight": .5},
      "neutral": {}, "angry": {"browDownLeft": .6, "browDownRight": .6}}
class FakeFL:
    def detect_for_video(self, img, ts):
        lms, bss = [], []
        for x, y, w, emb, expr, g in SCENE["faces"]:
            lms.append([NS(x=(x + w * a) / 640, y=(y + w * 1.2 * b) / 480) for a, b in ((0.1, .1), (.9, .9))])
            bss.append([NS(category_name=k, score=v) for k, v in BS[expr].items()])
        return NS(face_landmarks=lms, face_blendshapes=bss)
class FakeGR:
    def recognize_for_video(self, img, ts):
        lm, gs = [], []
        for x, y, w, emb, expr, g in SCENE["faces"]:
            if g:
                pts = [NS(x=(x + w * 1.3) / 640, y=(y + w * 1.5) / 480)] * 21
                lm.append(pts); gs.append([NS(category_name=g, score=0.9)])
        return NS(hand_landmarks=lm, gestures=gs)
fake_mp = NS(Image=lambda image_format, data: None, ImageFormat=NS(SRGB=1))

def make_perception(dbpath):
    from perception import Perception
    p = Perception("/nonexistent", dbpath, use_mediapipe=False)
    p.mp, p.face_lm, p.gest = fake_mp, FakeFL(), FakeGR()
    return p

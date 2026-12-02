import os, numpy as np
import fakes as F
if os.path.exists("db.json"): os.remove("db.json")
p = F.make_perception("db.json")
frame = np.zeros((480, 640, 3), np.uint8)
timeline = [  # (t_start, t_end, faces)
    (0, 6,   [(200, 150, 80, F.A, "neutral", None)]),
    (6, 9,   [(200, 150, 80, F.A, "happy", None)]),
    (9, 11,  [(200, 150, 80, F.A, "happy", "Thumb_Up")]),
    (11, 16, [(450, 160, 50, F.A, "happy", None)]),
    (16, 30, []),
    (30, 36, [(450, 160, 60, F.A, "sad", None), (100, 140, 90, F.B, "neutral", None)]),
]
t = 0.0
while t < 36:
    for a, b, faces in timeline:
        if a <= t < b: F.SCENE["faces"] = faces
    evs, _ = p.process(frame.copy(), t)
    for e in evs:
        print(f"t={t:5.1f}  {e['event']:10s} {e['person']:9s} {e['value']:10s} {e['where']['desc'] if e.get('where') else ''}")
    t = round(t + 0.1, 2)
print("face db people:", list(p.db.db))

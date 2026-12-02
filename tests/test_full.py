import os as _os, sys as _sys
HERE = _os.path.dirname(_os.path.abspath(__file__))
ROOT = _os.path.dirname(HERE)
_sys.path.insert(0, ROOT); _sys.path.insert(0, HERE)
_sys.modules["gpiozero"] = None   # fake motors/eyes only, even on the Pi (never toggle the real pins)
import builtins, json, os, sys, threading, time, http.server, numpy as np
import fakes as F
import cv2
# ---- fake Ollama ----
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        props = (body.get("format") or {}).get("properties", {})
        time.sleep(0.3)
        if "profile" in props:
            out = {"profile": "Alice smiles a lot and gave me a thumbs up. My new favorite human!"}
        elif "event" in props:
            out = {"event": "unknown", "person": "", "value": ""}
        else:
            out = {"thought": "Ooh, who's that? Gotta check them out!", "extras": ["wag_tail"],
                   "does": "Byte rolls toward them on his treads."}
            if "action" in props: out["action"] = "follow"
        self.send_response(200); self.end_headers()
        self.wfile.write(json.dumps({"message": {"content": json.dumps(out)}}).encode())
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 11434), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()

os.chdir(HERE)
import perception as P
P.LEAVE_S = 4.0
import robodog as RD
import tempfile as _tf, dog_brain as _B
_TMP = _tf.mkdtemp(prefix="byte_test_")          # never touch the real memory files
_B.MEM = _os.path.join(_TMP, "dog_memory.json"); _B.S = _B.default_state(); _B.D = _B.S["dog"]
RD.FACE_DB = _os.path.join(_TMP, "face_db.json")
RD.USE_IMU = False
RD.Camera = type("C", (), {"__init__": lambda s: None, "read": lambda s: (True, np.zeros((480, 640, 3), np.uint8)),
                           "release": lambda s: None})
RD.Perception = lambda m, d: F.make_perception(d)
T0 = time.monotonic()
timeline = [(0, 5, [(200, 150, 80, F.A, "neutral", None)]), (5, 8, [(200, 150, 80, F.A, "happy", None)]),
            (8, 10, [(200, 150, 80, F.A, "happy", "Thumb_Up")]), (10, 13, [(450, 160, 50, F.A, "happy", "Open_Palm")]),
            (13, 19, []), (19, 24, [(450, 160, 60, F.A, "neutral", None), (100, 140, 90, F.B, "angry", None)])]
def scene():
    t = time.monotonic() - T0
    for a, b, faces in timeline:
        if a <= t < b: F.SCENE["faces"] = faces
cv2.imshow = lambda n, img: scene()
cv2.waitKey = lambda d: (time.sleep(0.05), ord("q") if time.monotonic() - T0 > 26 else 255)[1]
cv2.destroyAllWindows = lambda: None
script = [(3.0, "who"), (12.0, "name person_1 alice"), (25.0, "status")]
def fake_input(prompt=""):
    if not script:
        time.sleep(100); return ""
    t, line = script.pop(0)
    time.sleep(max(0, t - (time.monotonic() - T0)))
    print(f"\n>>> typed: {line}")
    return line
builtins.input = fake_input
RD.main()
time.sleep(1)
print("\nface_db:", list(json.load(open(RD.FACE_DB))))

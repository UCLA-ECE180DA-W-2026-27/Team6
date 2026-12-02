import os as _os, sys as _sys
HERE = _os.path.dirname(_os.path.abspath(__file__))
ROOT = _os.path.dirname(HERE)
_sys.path.insert(0, ROOT); _sys.path.insert(0, HERE)
_sys.modules["gpiozero"] = None   # fake motors/eyes only, even on the Pi (never toggle the real pins)
import builtins, json, os, sys, threading, time, http.server, random, numpy as np
import fakes as F
import cv2
calls = {"n": 0}
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        props = (body.get("format") or {}).get("properties", {})
        prompt = body["messages"][-1]["content"]
        time.sleep(0.2)
        if "profile" in props:
            out = {"profile": "Talks to me a lot. Mostly nice!"}
        elif "event" in props:
            out = {"event": "unknown", "person": "", "value": ""}
        else:
            calls["n"] += 1
            snd = ["happy_bark", "angry_growl", "sad_whine"][calls["n"] % 3]   # sometimes a bad pick
            out = {"thought": "Words! I hear words!", "extras": [], "sound": snd, "does": "Byte perks up."}
            if "action" in props: out["action"] = "play_bow"
            if "said" in prompt or "praised" in prompt or "scolded" in prompt or "says to you" in prompt:
                heard = prompt.split("What just happened: ")[1].split("\n")[0]
                print(f"      [LLM was told] {heard}")
        self.send_response(200); self.end_headers()
        self.wfile.write(json.dumps({"message": {"content": json.dumps(out)}}).encode())
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 11434), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()

import perception as P
P.LEAVE_S = 3.0
import robodog as RD
import tempfile as _tf, dog_brain as _B
_TMP = _tf.mkdtemp(prefix="byte_test_")          # never touch the real memory files
_B.MEM = _os.path.join(_TMP, "dog_memory.json"); _B.S = _B.default_state(); _B.D = _B.S["dog"]
RD.FACE_DB = _os.path.join(_TMP, "face_db.json")
RD.USE_VOICE = RD.USE_SOUND = True          # this test exercises the audio path
import dog_brain as B
RD.USE_IMU = False
RD.Camera = type("C", (), {"__init__": lambda s: None, "read": lambda s: (True, np.zeros((480, 640, 3), np.uint8)),
                           "release": lambda s: None})
RD.Perception = lambda m, d: F.make_perception(d)
B.random.random = lambda: 0.0          # always obey, to make output deterministic
T0 = time.monotonic()
# --- fake microphone (real VoiceListener class, fake audio_module) ---
import types
said = [(3.0, "Hey Byte, sit!"), (6.0, "Good boy!"), (9.0, "Bad dog."), (12.0, "What are you looking at, buddy?"),
        (15.0, "Woof"), (18.5, "roll over")]
def fake_transcribe(**k):
    for t, text in said:
        time.sleep(max(0, t - (time.monotonic() - T0)))
        yield text
    time.sleep(100)
am = types.ModuleType("audio_module.whisper_audio2txt")
am.transcribe_sentences = fake_transcribe
am.find_respeaker = lambda: (_ for _ in ()).throw(RuntimeError("no hat"))
sys.modules["audio_module.whisper_audio2txt"] = am
# --- speaker: real SoundPlayer, record plays; make it 'busy' around t=15 to test mute ---
import sounds
played = []
orig_play = sounds.SoundPlayer.play
def play(self, name):
    played.append(name); orig_play(self, name)
    if 14.0 < time.monotonic() - T0 < 15.5: self.busy_until = time.monotonic() + 3
sounds.SoundPlayer.play = play
timeline = [(0, 17, [(250, 150, 80, F.A, "neutral", None)]), (17, 30, [])]
def scene():
    t = time.monotonic() - T0
    for a, b, faces in timeline:
        if a <= t < b: F.SCENE["faces"] = faces
cv2.imshow = lambda n, img: scene()
cv2.waitKey = lambda d: (time.sleep(0.05), ord("q") if time.monotonic() - T0 > 24 else 255)[1]
cv2.destroyAllWindows = lambda: None
builtins.input = lambda p="": time.sleep(100) or ""
RD.main()
print("\nsounds played:", played)

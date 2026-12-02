import os as _os, sys as _sys
HERE = _os.path.dirname(_os.path.abspath(__file__))
ROOT = _os.path.dirname(HERE)
_sys.path.insert(0, ROOT); _sys.path.insert(0, HERE)
"""Run the real gui.py under a virtual display with fake camera/IMU/mic/Ollama and take screenshots."""
import json, os, sys, threading, time, types, http.server, subprocess, numpy as np
sys.path.insert(0, HERE); sys.path.insert(0, ROOT)
import fakes as F
# fake Ollama with varied, realistic-ish replies
TH = ["Ooh, a new human! They smell like snacks. Gotta investigate!", "VARISH IS SMILING! Best day ever, spin time!",
      "A thumbs up! That means I'm a good boy, right? RIGHT?", "Sit? Okay okay, for you I'll sit. Treat later?"]
k = {"n": 0}
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        props = (body.get("format") or {}).get("properties", {})
        time.sleep(1.2)
        if "profile" in props: out = {"profile": "Varish smiles a lot and gives me thumbs ups. Definitely my favorite human."}
        elif "event" in props: out = {"event": "unknown", "person": "", "value": ""}
        else:
            out = {"thought": TH[k["n"] % len(TH)], "extras": ["wag_tail"], "sound": "excited_bark",
                   "does": "Byte wiggles toward them on his treads."}; k["n"] += 1
            if "action" in props: out["action"] = "play_bow"
        self.send_response(200); self.end_headers()
        self.wfile.write(json.dumps({"message": {"content": json.dumps(out)}}).encode())
threading.Thread(target=http.server.ThreadingHTTPServer(("127.0.0.1", 11434), H).serve_forever, daemon=True).start()
T0 = time.monotonic()
# fake IMU: sits still, then moves 1 m forward and 0.6 m left
bi = types.ModuleType("berryimu")
class FakeIMU:
    has_baro = False
    def __init__(self, **kw): pass
    def read_ag(self):
        t = time.monotonic() - T0
        a = np.array([0, 0, 1.0]) + np.random.normal(0, .002, 3)
        def mj(t0, T, D):
            s = (t - t0) / T
            return D / T**2 * (60*s - 180*s**2 + 120*s**3) / 9.80665 if 0 < s < 1 else 0
        a[0] += mj(6, 2.0, 1.0); a[1] += mj(10, 2.0, 0.6)
        return a.tolist(), np.random.normal(0, .03, 3).tolist()
    def close(self): pass
bi.BerryIMU = FakeIMU; bi.pressure_to_alt = lambda p: 0.0
sys.modules["berryimu"] = bi
# fake mic
am = types.ModuleType("audio_module.whisper_audio2txt")
def tr(**kw):
    for t, s in [(14.0, "Hey Byte, sit!")]:
        time.sleep(max(0, t - (time.monotonic() - T0))); yield s
    time.sleep(999)
am.transcribe_sentences = tr; am.find_respeaker = lambda: 3
sys.modules["audio_module.whisper_audio2txt"] = am

# ---- fake GPIO + SPI so drive.py and eyes.py run for real ----
SPI_BYTES = {"n": 0}
gz = types.ModuleType("gpiozero")
class _Dev:
    def __init__(self, pin, frequency=None, initial_value=0): self.pin = pin; self.value = initial_value
    def on(self): self.value = 1
    def off(self): self.value = 0
    def close(self): pass
gz.DigitalOutputDevice = _Dev; gz.PWMOutputDevice = _Dev
sys.modules["gpiozero"] = gz
sp = types.ModuleType("spidev")
class _Spi:
    def open(self, b, d): pass
    def writebytes2(self, data): SPI_BYTES["n"] += len(data)
    def close(self): pass
sp.SpiDev = _Spi
sys.modules["spidev"] = sp
import perception as P
import robodog as RD
import tempfile as _tf, dog_brain as _B
_TMP = _tf.mkdtemp(prefix="byte_test_")          # never touch the real memory files
_B.MEM = _os.path.join(_TMP, "dog_memory.json"); _B.S = _B.default_state(); _B.D = _B.S["dog"]
RD.FACE_DB = _os.path.join(_TMP, "face_db.json")
RD.Camera = type("C", (), {"__init__": lambda s: None, "release": lambda s: None,
                           "read": lambda s: (time.sleep(0.05), (True, np.full((480, 640, 3), 40, np.uint8)))[1]})
RD.Perception = lambda m, d: F.make_perception(d)
timeline = [(0, 4, []), (4, 9, [(260, 140, 90, F.A, "neutral", None)]), (9, 12, [(260, 140, 90, F.A, "happy", None)]),
            (12, 40, [(260, 140, 90, F.A, "happy", "Thumb_Up"), (470, 170, 60, F.B, "neutral", None)])]
def scene():
    while True:
        t = time.monotonic() - T0
        for a, b, faces in timeline:
            if a <= t < b: F.SCENE["faces"] = faces
        time.sleep(0.05)
threading.Thread(target=scene, daemon=True).start()
import gui
def shots():
    for t, name in [(3, "boot"), (30, "running")]:
        time.sleep(max(0, t - (time.monotonic() - T0)))
        subprocess.run(["import", "-window", "root", _os.path.join(HERE, f"gui_{name}.png")])
        print(f"[test] screenshot {name}", file=sys.__stdout__)
    time.sleep(0.5); os._exit(0)
threading.Thread(target=shots, daemon=True).start()
# exercise the rename path from the GUI side at t=18
def rename():
    time.sleep(18); RD.handle_line("name person_1 varish", gui_be["be"].bus, gui_be["be"].perc)
gui_be = {}
orig = gui.Backend.__init__
def init(self): orig(self); gui_be["be"] = self
gui.Backend.__init__ = init
threading.Thread(target=rename, daemon=True).start()
def report():
    time.sleep(8); gui_be["be"].drive.enable(True)
    seen = set(); moods = set()
    t_end = time.monotonic() + 20
    while time.monotonic() < t_end:
        be = gui_be["be"]
        if be.drive and be.drive.moving(): seen.add((be.drive.left, be.drive.right))
        if be.eyes: moods.add(be.eyes.current())
        time.sleep(0.05)
    print(f"[test] motor commands seen: {sorted(seen)}", file=sys.__stdout__)
    print(f"[test] eye moods shown: {sorted(moods)}  | SPI bytes sent to display: {SPI_BYTES['n']}", file=sys.__stdout__)
    print(f"[test] voice listener: {gui_be['be'].listener}  sound player: {gui_be['be'].player}", file=sys.__stdout__)
threading.Thread(target=report, daemon=True).start()
gui.main()

#!/usr/bin/env python3
"""
Step 3: the whole demo routine end to end, no hardware.

  Pi side   : body_server.BodyServer with a fake camera, drive.py in simulation, fake eye display
  link      : remote_body.BodyClient over 127.0.0.1 (the real wire protocol)
  laptop    : real perception.py (fake face/hand detectors), demo_logic worker, real dog_brain
              with a fake Ollama, fake mic lines, fake laptop speaker

Script: start-up checks -> face appears -> "Byte, spin!" -> open palm -> thumbs up -> thumbs down.
The fake AI answers like a real one would, including one off-script pick (growling at "spin"),
which the demo must correct.

  python3 demo/test_demo.py              fake AI (no Ollama needed)
  python demo\\test_demo.py --real-ai    your real Ollama 'robodog' model picks the reactions
                                         (sound/eye checks then accept any on-script pick)
Needs numpy + opencv (laptop venv, or audio_module/venv on the Pi).
"""
import http.server
import json
import os
import socket
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT); sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(ROOT, "tests"))
sys.modules["gpiozero"] = None                   # simulated motors only, even on the Pi

REAL_AI = "--real-ai" in sys.argv
# ---- fake Ollama on a free port (a real Ollama on 11434 can keep running) ----
s = socket.socket(); s.bind(("127.0.0.1", 0)); PORT = s.getsockname()[1]; s.close()
if not REAL_AI:
    os.environ["OLLAMA_URL"] = f"http://127.0.0.1:{PORT}/api/chat"
LLM = []
PICK = {"you see": "happy_bark", "spin": "angry_growl", "stop": "none",      # spin: off-script on purpose
        "thumbs up": "excited_bark", "thumbs down": "scared_whimper"}


class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):                            # /api/tags: which models exist
        self.send_response(200); self.end_headers()
        self.wfile.write(json.dumps({"models": [{"name": "robodog:latest"}]}).encode())

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        props = (body.get("format") or {}).get("properties", {})
        prompt = body["messages"][-1]["content"]
        time.sleep(0.3)                          # a slowish model
        if "profile" in props:
            out = {"profile": "Shows me lots of hand signs."}
        elif not props:
            self.send_response(200); self.end_headers()
            self.wfile.write(json.dumps({"message": {"content": "Hi! Hi! Hi!"}}).encode())
            return
        else:
            what = prompt.split("What just happened: ")[1].split("\n")[0]
            LLM.append(what)
            pick = next((v for k, v in PICK.items() if k in what), "none")
            out = {"thought": f"(thinking about: {what})", "extras": [], "sound": pick, "does": "Byte reacts."}
        self.send_response(200); self.end_headers()
        self.wfile.write(json.dumps({"message": {"content": json.dumps(out)}}).encode())


srv = http.server.ThreadingHTTPServer(("127.0.0.1", PORT), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()

import numpy as np                               # noqa: E402
import fakes as F                                # noqa: E402  (patches cv2 face detectors)
import dog_brain as brain                        # noqa: E402
_TMP = tempfile.mkdtemp(prefix="byte_demo_")     # never touch the real memory files
brain.MEM = os.path.join(_TMP, "dog_memory.json"); brain.S = brain.default_state(); brain.D = brain.S["dog"]
import body_server as BS                         # noqa: E402
import drive as DR                               # noqa: E402
import robodog as RD                             # noqa: E402
import remote_body as RB                         # noqa: E402
import demo_logic as DL                          # noqa: E402

FAILS = []


def check(cond, what):
    print(("  ok   " if cond else "  FAIL ") + what, flush=True)
    if not cond:
        FAILS.append(what)


def wait(cond, timeout):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.02)
    return cond()


class FakeCamera:
    def read(self):
        time.sleep(1 / 15)
        return True, np.zeros((480, 640, 3), np.uint8)


class PiIMU:                                      # yaw turns while the right track runs (counter-clockwise)
    RATE = 120.0                                  # deg/s at full power on one track

    def __init__(self, drive):
        self.drive, self.ready, self.status = drive, True, ""
        self.yaw, self.t = 0.0, time.monotonic()

    def get(self):
        now = time.monotonic()
        self.yaw += self.RATE * (self.drive.right - self.drive.left) / 2 * (now - self.t)
        self.t = now
        a = np.radians(self.yaw)
        R = np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]])
        return np.zeros(3), R, self.drive.right == 0

    def reset(self):
        self.yaw = 0.0


class PiEyes:                                    # the display on the Pi
    def __init__(self):
        self.log = []

    def current(self):
        return self.log[-1] if self.log else "neutral"

    def set_mood(self, m, hold_s=8.0):
        self.log.append(m)

    def mood_from_sound(self, s):
        pass

    def stop(self):
        pass


class LaptopSpeaker:
    def __init__(self):
        self.played = []

    def play(self, name):
        self.played.append((time.monotonic(), name))

    def is_busy(self):
        return False


# ---- Pi body ----
pi_drive = DR.Drive()
DRV = []                                          # (time, left, right) as the Pi's motors get them
_set = pi_drive.set
def rec_set(l, r):
    DRV.append((time.monotonic(), float(l), float(r)) if pi_drive.enabled else (time.monotonic(), 0.0, 0.0))
    _set(l, r)
pi_drive.set = rec_set
pi_eyes = PiEyes()
pi_imu = PiIMU(pi_drive)
server = BS.BodyServer(FakeCamera(), pi_imu, pi_drive, pi_eyes, None, fps=15)
port = server.start("127.0.0.1", 0)

# ---- laptop brain, wired like demo.py / gui.Backend --body ----
DL.install()
client = RB.BodyClient("127.0.0.1", port, verbose=False)
assert client.wait_connected(5), "no link"
perc = F.make_perception(os.path.join(_TMP, "face_db.json"))
import navigator                                  # noqa: E402  (DL.install() swapped in DemoNav)
nav = navigator.Navigator(client.drive, lambda: perc, None)
speaker = LaptopSpeaker()


class Be:                                         # the parts of gui.Backend the demo + checks use
    def pose(self):
        if self.tracker and self.tracker.ready:
            return self.tracker.get()
        return np.zeros(3), np.eye(3), True


class Listener:
    ok, state = True, "listening"


be = Be()
be.nav, be.eyes, be.player, be.perc, be.bus = nav, client.eyes, speaker, perc, RD.EventBus()
be.body, be.tracker, be.drive, be.listener = client, client.tracker, client.drive, Listener()
be.cam_ok, be.fps, be.cam_status = False, 0.0, "starting"
speaker.dev = None
DL.STATE["be"] = be
threading.Thread(target=RD.brain_worker, args=(be.bus,), daemon=True).start()   # = DL.worker
running = True


def vision():                                     # gui.Backend's vision loop, with the IMU pose
    prev = time.monotonic()
    while running:
        ok, frame = client.camera.read()
        if ok:
            now = time.monotonic()
            be.cam_ok, be.fps = True, 0.9 * be.fps + 0.1 / max(now - prev, 1e-6)
            prev = now
            pos, R, _ = be.pose()
            for ev in perc.process(frame, now, pos, R)[0]:
                be.bus.put(ev)


threading.Thread(target=vision, daemon=True).start()


def scene(gesture):
    F.SCENE["faces"] = [(250, 150, 80, F.A, "neutral", gesture)]


def mic(text):                                    # what gui.Backend._on_speech does
    be.bus.put({"event": "_speech", "value": text, "person": RD.current_speaker(perc)})


def moving(after):
    return [(l, r) for t, l, r in DRV if t > after and (l, r) != (0.0, 0.0)]


def played_after(t):
    return [n for tt, n in speaker.played if tt > t]


def expect_reaction(kind, t, timeout=60 if REAL_AI else 5):
    """Byte reacted to `kind` after time t: one allowed sound, eyes to match. Returns the sound."""
    step = DL.STEPS[kind]
    check(wait(lambda: DL.PROGRESS.get(kind, (0,))[0] > t, timeout), f"{kind}: the AI answered, step ticked")
    snd = next(iter(played_after(t)), "none")
    check(snd in step.allowed, f"{kind}: sound {snd} is one of {list(step.allowed)}")
    if not REAL_AI:
        want = DL.STEPS[kind].sound if PICK_FOR[kind] not in step.allowed else PICK_FOR[kind]
        check(snd == want, f"{kind}: plays the AI's pick (or the corrected one): {want}")
    mood = DL.mood_for(step, snd)
    check(wait(lambda: pi_eyes.log[-1:] == [mood], 2), f"{kind}: eyes on the Pi show {mood}")
    return snd


PICK_FOR = {"greet": PICK["you see"], "spin": PICK["spin"], "stop": PICK["stop"],
            "happy": PICK["thumbs up"], "sad": PICK["thumbs down"]}
print(f"AI: {'REAL ' + brain.URL if REAL_AI else 'fake (test server)'}")

print("\n=== 0. start-up checks (the checklist window's code) ===")
import checklist as CL                            # noqa: E402
results = {}
CL.run_checks(be, lambda k, st, d="": results.__setitem__(k, (st, d)), remote=True)
check(wait(lambda: results.get("ai", ("wait",))[0] != "wait", 60), "AI check finished")
for k, name in CL.CHECKS:
    st, d = results.get(k, ("?", ""))
    print(f"    {name:24} {st:5} {d}")
need = ["body", "cam", "imu", "eyes", "drive", "mic", "speaker", "ai"]
check(all(results[k][0] in ("ok", "warn") for k in need), "every check passes (vision: fake MediaPipe)")

T0 = time.monotonic()
client.drive.enable(True)
wait(lambda: pi_drive.enabled, 2)

print("\n=== 1. face appears ===")
t = time.monotonic()
scene(None)
check(wait(lambda: "person_1" in brain.S["here"], 8), "camera recognises Person 1 (shown on the dashboard)")
check(perc.map_objects(time.monotonic()) and perc.map_objects(time.monotonic())[0]["name"] == "person 1",
      "Person 1 is on the 3D map")
expect_reaction("greet", t)
check(not moving(T0), "greeting doesn't drive")

print("\n=== 2. \"Byte, spin!\" ===")
t = time.monotonic()
mic("Hey Byte, spin!")
check(wait(lambda: len(moving(t)) > 5, 1.5), "Pi motors start spinning at once (before the AI answers)")
check(set(moving(t)) == {(0.0, 1.0)}, "only the RIGHT track, forward (counter-clockwise)")
expect_reaction("spin", t)
y0 = be.pose()[1]
time.sleep(1.5)
yaw = lambda R: np.degrees(np.arctan2(R[1, 0], R[0, 0]))
dy = (yaw(be.pose()[1]) - yaw(y0) + 180) % 360 - 180
check(dy > 20, f"IMU pose over the link turns counter-clockwise while spinning ({dy:+.0f} deg in 1.5 s) - the map follows")
check(nav.status().startswith("spinning") and abs(pi_drive.right) > 0, "still spinning (continuous)")

print("\n=== 3. open palm ===")
t = time.monotonic()
scene("Open_Palm")
check(wait(lambda: pi_drive.right == 0.0 and not nav.status().startswith("spinning"), 3), "spin stops")
t_stop = next((tt for tt, l, r in DRV if tt > t and (l, r) == (0.0, 0.0)), None)
lat = (t_stop - t) if t_stop else 99
check(lat < 1.5, f"stopped {lat:.2f} s after the palm appeared (gesture hold {DL.GESTURE_HOLD_S} s + frames + link)")
expect_reaction("stop", t)
time.sleep(0.5)
scene(None)
time.sleep(1.0)

print("\n=== 4. thumbs up ===")
t = time.monotonic()
scene("Thumb_Up")
expect_reaction("happy", t)
check(not moving(t), "no driving")
time.sleep(0.5); scene(None); time.sleep(1.0)

print("\n=== 5. thumbs down ===")
t = time.monotonic()
scene("Thumb_Down")
expect_reaction("sad", t)
check(not moving(t), "no driving")
time.sleep(0.5); scene(None)

print("\n=== whole routine ===")
check(all(k in DL.PROGRESS for k, _ in CL.ROUTINE), "checklist: all 5 routine steps ticked")
if not REAL_AI:
    for w in LLM:
        print("   AI was told:", w)
    check(len(LLM) >= 5, f"the AI was asked about every step ({len(LLM)})")
check("angry_growl" not in [n for _, n in speaker.played], "the AI's off-script growl was corrected, never played")
check(set(moving(T0)) == {(0.0, 1.0)}, "the right track forward is the ONLY motion in the whole demo")
check("person_1" in brain.S["people"], "Byte's memory has Person 1 (temp file)")

print("\n=== link loss while spinning ===")
mic("spin")
wait(lambda: abs(pi_drive.right) > 0, 3)
client.close()
check(wait(lambda: not pi_drive.enabled and pi_drive.right == 0.0, 3), "Pi disables the motors when the laptop goes away")

running = False
server.close()
srv.shutdown()
print("\nALL PASSED" if not FAILS else f"\n{len(FAILS)} FAILED: {FAILS}")
sys.exit(1 if FAILS else 0)

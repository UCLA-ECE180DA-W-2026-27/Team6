import os as _os, sys as _sys
HERE = _os.path.dirname(_os.path.abspath(__file__))
ROOT = _os.path.dirname(HERE)
_sys.path.insert(0, ROOT); _sys.path.insert(0, HERE)
import math, sys, threading, time, types, numpy as np
sys.path.insert(0, ROOT)
sys.modules["gpiozero"] = None          # simulated motors only, even on the Pi (never toggle the real pins)
import drive as DR, navigator as NV
TRACK_W = 0.15; TOP_SPEED = 0.5    # m between tracks, m/s at full PWM
class World:
    def __init__(self, person=(2.0, 1.0)):
        self.x = self.y = self.yaw = 0.0; self.person = np.array(person, float); self.lock = threading.Lock()
        self.t = time.monotonic(); self.person_vel = np.zeros(2); self.visible = True
    def step(self, d):
        now = time.monotonic(); dt = now - self.t; self.t = now
        vl, vr = d.left * TOP_SPEED, d.right * TOP_SPEED
        v, w = (vl + vr) / 2, (vr - vl) / TRACK_W
        with self.lock:
            self.yaw += w * dt; self.x += v * math.cos(self.yaw) * dt; self.y += v * math.sin(self.yaw) * dt
            self.person += self.person_vel * dt
    def where(self):
        with self.lock:
            dx, dy = self.person - [self.x, self.y]
            c, s = math.cos(-self.yaw), math.sin(-self.yaw)
            bx, by = c * dx - s * dy, s * dx + c * dy           # person in body frame
        if bx <= 0.1 or abs(math.degrees(math.atan2(by, bx))) > 27 or not self.visible:
            return None                                       # outside the camera's ~54 deg view
        return {"dist": math.hypot(bx, by), "bearing": math.degrees(math.atan2(by, bx)), "desc": ""}
class FakePerc:
    def __init__(self, w): self.w = w; self.people = {}
    def tick(self):
        wh = self.w.where()
        st = self.people.setdefault("varish", types.SimpleNamespace(where=None, last_seen=0))
        if wh: st.where, st.last_seen = wh, time.monotonic()
class FakeTracker:
    ready = True
    def __init__(self, w): self.w = w
    def get(self):
        c, s = math.cos(self.w.yaw), math.sin(self.w.yaw)
        return np.zeros(3), np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]]), False

def run(title, action, person=(2.0, 0.6), secs=12, enabled=True, person_vel=(0, 0), use_imu=True):
    d = DR.Drive(); d.enable(enabled)
    w = World(person); w.person_vel = np.array(person_vel, float)
    perc = FakePerc(w)
    nav = NV.Navigator(d, lambda: perc, FakeTracker(w) if use_imu else None)
    def physics():
        while not stop[0]:
            w.step(d); perc.tick(); time.sleep(0.01)
    stop = [False]; threading.Thread(target=physics, daemon=True).start()
    time.sleep(0.1); nav.do(action, "varish")
    t0 = time.monotonic(); yaw_total = 0; prev = w.yaw
    while time.monotonic() - t0 < secs and (nav.status() != "idle" or time.monotonic() - t0 < 0.3):
        time.sleep(0.05); yaw_total += w.yaw - prev; prev = w.yaw
    stop[0] = True; d.stop()
    dist = float(np.hypot(*(w.person - [w.x, w.y])))
    print(f"{title:42s} took {time.monotonic()-t0:4.1f}s  robot=({w.x:+.2f},{w.y:+.2f}) turned={math.degrees(yaw_total):+6.0f} deg  dist to person={dist:.2f} m")
    return w, dist

print("--- closed-loop driving in simulation ---")
run("follow: person 2.0 m ahead, 17 deg left", "follow", (2.0, 0.6), secs=8)
run("sniff: person 1.5 m, 20 deg right", "sniff", (1.4, -0.5))
run("nuzzle: person off to the side (45 deg)", "nuzzle", (1.2, 1.0))
run("spin with IMU (expect ~360)", "spin")
run("spin without IMU (timed)", "spin", use_imu=False)
run("follow a walking person (0.15 m/s sideways)", "follow", (1.8, 0.0), secs=10, person_vel=(0.0, 0.15))
run("back_away", "back_away")
run("motors DISABLED + follow (must not move)", "follow", enabled=False, secs=3)
# watchdog: command once then go silent
d = DR.Drive(); d.enable(True); d.set(0.8, 0.8); time.sleep(0.6)
print("watchdog: motors after 0.6 s with no new command ->", (d.left, d.right))

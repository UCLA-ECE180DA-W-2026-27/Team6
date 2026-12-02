"""
Pi body <-> laptop brain link, no hardware needed (runs on the Pi or the laptop).

Starts body_server.BodyServer on 127.0.0.1 with a fake camera, fake IMU tracker and drive.py in
simulation, then talks to it with remote_body.BodyClient and checks frames, pose, drive commands,
the watchdogs, link-loss safety, the token and Navigator running on the proxies.

Run:  python3 tests/test_remote_body.py
"""
import os as _os, sys as _sys
HERE = _os.path.dirname(_os.path.abspath(__file__))
ROOT = _os.path.dirname(HERE)
_sys.path.insert(0, ROOT); _sys.path.insert(0, HERE)
import socket, sys, threading, time
import numpy as np

sys.modules["gpiozero"] = None          # force drive.py into simulation, even on the Pi
import body_server as BS
import drive as DR
import link
import remote_body as RB
from navigator import Navigator

FAILS = []


def check(cond, what):
    print(("  ok   " if cond else "  FAIL ") + what, flush=True)
    if not cond:
        FAILS.append(what)


def wait(cond, timeout, step=0.02):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(step)
    return cond()


class FakeCamera:
    """640x480 BGR: blue left half, red right half, plus a moving bar."""
    def __init__(self):
        self.i = 0

    def read(self):
        time.sleep(1 / 30)
        f = np.zeros((480, 640, 3), np.uint8)
        f[:, :320] = (255, 0, 0)
        f[:, 320:] = (0, 0, 255)
        x = (self.i * 8) % 600
        f[200:280, x:x + 40] = 255
        self.i += 1
        return True, f


class FakeTracker:
    def __init__(self):
        self.ready, self.status, self.resets = True, "", 0
        self.t0 = time.monotonic()

    def get(self):
        t = time.monotonic() - self.t0
        return np.array([0.1 * t, 0.0, 0.0]), np.eye(3), False

    def reset(self):
        self.resets += 1


class RecordingDrive(DR.Drive):
    def __init__(self):
        super().__init__()
        self.log = []

    def set(self, left, right):
        super().set(left, right)
        self.log.append((time.monotonic(), self.left, self.right))


class FakeEyes:
    def __init__(self):
        self.mood = "neutral"

    def current(self):
        return self.mood

    def set_mood(self, m, hold_s=8.0):
        self.mood = m

    def mood_from_sound(self, s):
        self.mood = {"happy_bark": "happy"}.get(s, self.mood)


def make_server(token=None):
    drv = RecordingDrive()
    srv = BS.BodyServer(FakeCamera(), FakeTracker(), drv, FakeEyes(), None, fps=15, token=token)
    port = srv.start("127.0.0.1", 0)
    return srv, drv, port


def gui_backend():
    """gui.py's Backend in --body mode, without opening a window (needs cv2/matplotlib/pillow: laptop deps)."""
    try:
        import cv2, matplotlib, PIL.ImageTk  # noqa: F401
    except ImportError as e:
        print(f"7. gui Backend over the link: SKIPPED ({e}; laptop-only deps)")
        return
    print("7. gui Backend over the link")
    import tempfile
    import fakes as F
    import dog_brain as B
    import robodog as RD
    import gui
    sys.stdout = sys.__stdout__                     # gui tees print() into its log window
    tmp = tempfile.mkdtemp(prefix="byte_test_")     # never touch the real memory files
    B.MEM = _os.path.join(tmp, "dog_memory.json"); B.S = B.default_state(); B.D = B.S["dog"]
    B.URL = "http://127.0.0.1:9/api/chat"           # no LLM needed (and never a real Ollama)
    RD.FACE_DB = _os.path.join(tmp, "face_db.json")
    RD.Perception = lambda m, d: F.make_perception(d)
    RD.Camera = None                                # must not be used in --body mode
    srv, drv, port = make_server()
    RD.BODY_HOST = f"127.0.0.1:{port}"
    be = gui.Backend()
    check(wait(lambda: be.frame is not None, 15), "frames reach the perception loop")
    check(be.cam_ok and wait(lambda: be.fps > 5, 3), f"camera running ({be.fps:.1f} fps)")
    b = be.body
    check(b is not None and be.drive is b.drive and be.tracker is b.tracker and be.eyes is b.eyes,
          "drive/tracker/eyes are the Pi proxies")
    check(be.player is None, "no speaker on the Pi -> SOUND off")
    check(be.nav is not None and RD.ROBOT["drive"] is b.drive, "navigator + typed commands use the Pi drive")
    RD.handle_line("drive on", be.bus, be.perc)
    check(wait(lambda: drv.enabled, 1), "'drive on' typed on the laptop enables the Pi motors")
    n0 = len(drv.log)
    be.nav.do("back_away")
    check(wait(lambda: any(l == -1 and r == -1 for _, l, r in drv.log[n0:]), 1.5), "brain action -> Pi tracks")
    be.stop()
    check(wait(lambda: not drv.enabled, 1.5), "closing the dashboard disables the Pi motors")
    srv.close()


def main():
    srv, drv, port = make_server()
    c = RB.BodyClient("127.0.0.1", port, token="", verbose=False)
    check(c.wait_connected(5), "client connects")

    print("1. frames + pose")
    ok, frame = c.camera.read()
    check(ok and frame is not None and frame.shape == (480, 640, 3), f"camera.read() -> 640x480x3 ({None if frame is None else frame.shape})")
    if frame is not None:
        left, right = frame[240, 100].astype(int), frame[240, 540].astype(int)
        check(left[0] > 200 and left[2] < 60 and right[2] > 200 and right[0] < 60,
              f"colors arrive as BGR (left {left}, right {right})")
    n0 = c.rx_frames
    time.sleep(1.0)
    rate = c.rx_frames - n0
    check(8 <= rate <= 17, f"frame rate capped near 15 fps ({rate}/s)")
    check(wait(lambda: c.tracker.ready, 2), "tracker proxy ready")
    pos, R, still = c.tracker.get()
    check(pos[0] > 0 and R.shape == (3, 3), f"pose arrives ({pos.round(2)})")
    check(len(c.tracker.get_trail()) > 5, f"trail builds on the laptop ({len(c.tracker.get_trail())} pts)")
    check(wait(lambda: c.pi_temp is not None or c.telem.get("t") == "telem", 2), "telemetry arrives")
    c.tracker.reset()
    check(wait(lambda: srv.tracker.resets == 1, 1), "imu_reset reaches the Pi")
    c.eyes.mood_from_sound("happy_bark")
    check(wait(lambda: c.eyes.current() == "happy", 1), "eyes mood set on Pi and mirrored back")

    print("2. enable + drive")
    check(not drv.enabled, "motors start disabled")
    c.drive.set(1, 1)
    time.sleep(0.2)
    check(drv.left == 0 and drv.right == 0, "drive ignored while disabled")
    c.drive.enable(True)
    check(wait(lambda: drv.enabled, 1), "enable reaches the Pi")
    c.drive.set(1, 1)
    check(wait(lambda: drv.left == 1 and drv.right == 1, 1), "set(1,1) -> Pi drive left/right == 1")
    check(wait(lambda: c.drive.enabled and c.drive.left == 1, 1), "mirrored enabled/left on the laptop")
    c.drive.set(float("nan"), 1)
    check(wait(lambda: drv.left == 0, 1), "NaN speed treated as stop")

    print("3. watchdog: commands stop")
    c.drive.set(1, 1)
    wait(lambda: drv.moving(), 1)
    t0 = time.monotonic()
    check(wait(lambda: not drv.moving(), 1.0), "Pi watchdog stops the motors")
    dt = time.monotonic() - t0
    check(dt < 0.6, f"... within ~0.4 s ({dt:.2f} s)")
    check(drv.enabled, "... but stays enabled (only a pause)")

    print("4. link loss -> motors disabled")
    c.drive.set(1, 1)
    wait(lambda: drv.moving(), 1)
    c.running = False                     # stop pinging / reconnecting
    c.sock.close()                        # laptop vanishes
    t0 = time.monotonic()
    check(wait(lambda: not drv.enabled, 1.5), "client gone -> Pi disables motors")
    check(time.monotonic() - t0 < 1.2 and not drv.moving(), f"... within ~1 s ({time.monotonic() - t0:.2f} s), stopped")
    # a client that connects, enables, then goes silent (no pings)
    s = socket.create_connection(("127.0.0.1", port))
    link.send_msg(s, {"t": "hello", "token": ""})
    hdr, _ = link.recv_msg(s)
    check(hdr.get("t") == "hello_ok", "raw client handshake")
    link.send_msg(s, {"t": "enable", "on": True})
    check(wait(lambda: drv.enabled, 1), "raw client enables motors")
    t0 = time.monotonic()
    check(wait(lambda: not drv.enabled, 2.0), "silent client -> Pi disables motors")
    dt = time.monotonic() - t0
    check(0.7 < dt < 1.5, f"... after ~LINK_TIMEOUT_S ({dt:.2f} s)")
    s.close()
    c2 = RB.BodyClient("127.0.0.1", port, token="", verbose=False)
    check(c2.wait_connected(5), "reconnect works")
    time.sleep(0.4)
    check(not drv.enabled and not c2.drive.enabled, "motors still off after reconnect")
    c2.drive.set(1, 1)
    time.sleep(0.2)
    check(not drv.moving(), "drive ignored until re-enabled")

    print("6. Navigator on the proxies")
    log0 = len(drv.log)
    c2.drive.enable(True)
    wait(lambda: drv.enabled, 1)
    nav = Navigator(c2.drive, lambda: None, c2.tracker)
    nav.do("back_away")
    time.sleep(0.6)
    seg = drv.log[log0:]
    check(any(l == -1 and r == -1 for _, l, r in seg), "back_away -> (-1,-1) on the Pi")
    wait(lambda: nav.status() == "idle", 2)
    log1 = len(drv.log)
    nav.do("spin")
    time.sleep(0.6)
    seg = drv.log[log1:]
    check(any(l == -1 and r == 1 for _, l, r in seg), "spin -> (-1,+1) on the Pi")
    nav.cancel()
    check(wait(lambda: not drv.moving(), 0.6), "cancel stops the tracks")
    c2.close()
    check(wait(lambda: not drv.enabled, 1.5), "client close() disables motors")
    srv.close()

    print("5. token")
    srv2, drv2, port2 = make_server(token="s3cret")
    bad = RB.BodyClient("127.0.0.1", port2, token="wrong", verbose=False)
    check(not bad.wait_connected(1.5), "wrong token refused")
    check("bad token" in bad.error, f"... with a clear error ({bad.error!r})")
    bad.running = False
    good = RB.BodyClient("127.0.0.1", port2, token="s3cret", verbose=False)
    check(good.wait_connected(5), "right token accepted")
    good.close()
    srv2.close()

    gui_backend()

    print()
    if FAILS:
        print(f"FAILED {len(FAILS)}: " + "; ".join(FAILS))
        sys.exit(1)
    print("ALL PASSED")


if __name__ == "__main__":
    main()

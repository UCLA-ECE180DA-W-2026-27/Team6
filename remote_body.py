#!/usr/bin/env python3
"""
Byte's body, seen from the laptop. Connects to body_server.py on the Pi and gives the rest of the
code objects that look exactly like the local hardware classes:

  client.camera   like camera.Camera        read() -> (ok, BGR 640x480 frame), release()
  client.tracker  like imu_pose.PoseTracker ready, status, get(), get_trail(), reset(), stop()
  client.drive    like drive.Drive          set(l, r), stop(), enable(on), moving(), close(), enabled/left/right/sim
  client.eyes     like eyes.Eyes            current(), set_mood(), mood_from_sound(), stop()
  client.player   like sounds.SoundPlayer   play(name), is_busy()

So Navigator, Perception, the brain and gui.py run unchanged on the laptop.
If the Wi-Fi drops, commands are dropped here and the Pi has already disabled the motors itself.

Check the link:   python remote_body.py rp4-langone.local
Motor test:       python remote_body.py rp4-langone.local --drive-test     (tracks OFF the ground!)
"""
import argparse
import collections
import os
import select
import socket
import threading
import time

import numpy as np

import link

CONNECT_TIMEOUT_S = 3.0
RX_TIMEOUT_S = 2.0            # no telemetry/frames for this long -> link considered down, reconnect
FRAME_WAIT_S = 2.0
RETRY_S = 1.0


def _decoder():
    try:
        import cv2

        def dec(buf):
            return cv2.imdecode(np.frombuffer(buf, np.uint8), cv2.IMREAD_COLOR)
        return dec
    except ImportError:
        import simplejpeg

        def dec(buf):
            return simplejpeg.decode_jpeg(buf, colorspace="BGR")
        return dec


def _pose(p):
    """Wire pose dict -> (pos, R, still) like PoseTracker.get()."""
    return np.array(p["pos"], float), np.array(p["R"], float), bool(p["still"])


# ---------------- proxies ----------------
class RemoteCamera:
    def __init__(self, client):
        self.c = client
        self.last_seq = None

    def read(self):
        """Next frame from the Pi. While the link is down: (False, None) after FRAME_WAIT_S, never raises."""
        c = self.c
        with c.cv:
            if not c.cv.wait_for(lambda: c.jpeg is not None and c.jpeg_seq != self.last_seq and c.connected,
                                 FRAME_WAIT_S):
                return False, None
            buf, self.last_seq = c.jpeg, c.jpeg_seq
        try:
            frame = c.decode(buf)
        except Exception as e:
            print(f"[body] bad JPEG ({e})")
            return False, None
        return (frame is not None), frame

    def release(self):
        pass


class RemoteTracker:
    def __init__(self, client):
        self.c = client
        self.lock = threading.Lock()
        self.trail = collections.deque(maxlen=3000)
        self._snap = (np.zeros(3), np.eye(3), True)
        self._next_trail = 0.0
        self.ready = False
        self.status = ""

    def _update(self, p):
        if p is None:
            return
        snap = _pose(p)
        now = time.monotonic()
        with self.lock:
            self._snap = snap
            if now >= self._next_trail:
                self._next_trail = now + 0.05
                self.trail.append(snap[0].copy())

    def get(self):
        with self.lock:
            p, R, s = self._snap
            return p.copy(), R.copy(), s

    def get_trail(self):
        with self.lock:
            return np.array(self.trail) if self.trail else np.zeros((0, 3))

    def reset(self):
        with self.lock:
            self.trail.clear()
        self.c.send({"t": "imu_reset"})

    def stop(self):
        pass                                 # the IMU keeps running on the Pi


class RemoteDrive:
    """Commands go to the Pi; enabled/left/right/sim mirror the Pi's telemetry, so a
    link-loss auto-disable on the Pi shows up here (and in the dashboard)."""

    def __init__(self, client):
        self.c = client
        self.enabled = False
        self.sim = False
        self.left = self.right = 0.0

    def set(self, left, right):
        self.c.send({"t": "drive", "l": float(left), "r": float(right)})

    def stop(self):
        self.c.send({"t": "stop"})

    def enable(self, on):
        on = bool(on)
        if self.c.send({"t": "enable", "on": on}):
            self.enabled = on                # optimistic; the next telemetry confirms it
            print(f"[drive] motors {'ENABLED' if on else 'disabled'} (on the Pi)")
        else:
            self.enabled = False
            print("[drive] Pi not connected - motors stay off")

    def moving(self):
        return self.left != 0.0 or self.right != 0.0

    def close(self):
        self.c.send({"t": "enable", "on": False})
        self.enabled = False


class RemoteEyes:
    def __init__(self, client):
        self.c = client
        self.mood = "neutral"

    def current(self):
        return self.mood

    def set_mood(self, mood, hold_s=8.0):
        self.c.send({"t": "mood", "name": mood, "hold": float(hold_s)})

    def mood_from_sound(self, sound):
        try:
            from eyes import SOUND_TO_MOOD
        except Exception:
            return
        if sound in SOUND_TO_MOOD:
            self.set_mood(SOUND_TO_MOOD[sound])

    def stop(self):
        pass                                 # the eyes keep animating on the Pi


class RemotePlayer:
    def __init__(self, client):
        self.c = client
        self.busy = False

    def play(self, name):
        self.c.send({"t": "sound", "name": name})

    def is_busy(self):
        return self.busy


# ---------------- the client ----------------
class BodyClient:
    def __init__(self, host, port=link.PORT, token=None, verbose=True):
        self.host, self.port = host, port
        self.token = token if token is not None else os.environ.get("BYTE_TOKEN", "")
        self.verbose = verbose
        self.decode = _decoder()
        self.sock = None
        self.send_lock = threading.Lock()
        self.connected = False
        self.ever_connected = threading.Event()
        self.caps = {}
        self.running = True
        self.error = ""
        # newest frame (kept as JPEG; decoded only when someone reads it)
        self.cv = threading.Condition()
        self.jpeg, self.jpeg_seq = None, None
        self.rx_frames = 0
        self.fps = 0.0
        # Pi health
        self.pi_temp = self.throttled = None
        self.cam_fps = 0.0
        self.rtt_ms = None
        self.telem = {}

        self.camera = RemoteCamera(self)
        self.tracker = RemoteTracker(self)
        self.drive = RemoteDrive(self)
        self.eyes = RemoteEyes(self)
        self.player = RemotePlayer(self)

        threading.Thread(target=self._run, daemon=True).start()
        threading.Thread(target=self._ping, daemon=True).start()

    def log(self, msg):
        if self.verbose:
            print(msg, flush=True)

    def wait_connected(self, timeout):
        return self.ever_connected.wait(timeout)

    # ---- sending ----
    def send(self, hdr):
        """Fire-and-forget. Returns False (and drops the command) while the link is down."""
        sock = self.sock
        if not self.connected or sock is None:
            return False
        try:
            link.send_msg(sock, hdr, b"", self.send_lock)
            return True
        except OSError as e:
            self._drop(sock, f"send failed ({e})")
            return False

    def _ping(self):
        while self.running:
            time.sleep(1.0 / link.PING_HZ)
            if self.connected:
                self.send({"t": "ping", "ts": time.monotonic()})

    # ---- connection ----
    def _drop(self, sock, why):
        if self.sock is not sock:
            return
        was = self.connected
        self.connected = False
        self.sock = None
        try:
            sock.close()
        except OSError:
            pass
        self.drive.enabled = False           # the Pi disables the motors when the link drops
        self.drive.left = self.drive.right = 0.0
        with self.cv:
            self.cv.notify_all()
        if was and not self.running:
            self.log(f"[body] disconnected from {self.host} (motors off)")
        elif was:
            self.log(f"[body] link to {self.host} LOST ({why}) - Pi stops the motors; reconnecting...")

    def _connect(self):
        sock = socket.create_connection((self.host, self.port), timeout=CONNECT_TIMEOUT_S)
        link.tune(sock)
        sock.settimeout(CONNECT_TIMEOUT_S)
        link.send_msg(sock, {"t": "hello", "token": self.token})
        hdr, _ = link.recv_msg(sock)
        if hdr.get("t") == "error":
            sock.close()
            raise PermissionError(hdr.get("msg", "refused"))
        if hdr.get("t") != "hello_ok":
            sock.close()
            raise ValueError(f"unexpected reply {hdr.get('t')!r}")
        self.caps = hdr.get("caps", {})
        return sock

    def _run(self):
        last_err = None
        while self.running:
            try:
                sock = self._connect()
            except Exception as e:
                msg = f"{type(e).__name__}: {e}"
                self.error = msg
                if msg != last_err:
                    self.log(f"[body] can't reach {self.host}:{self.port} ({msg}); retrying...")
                    last_err = msg
                time.sleep(RETRY_S if not isinstance(e, PermissionError) else 5.0)
                continue
            last_err, self.error = None, ""
            self.sock, self.connected = sock, True
            self.ever_connected.set()
            on = [k for k in ("camera", "imu", "drive", "eyes", "sound") if self.caps.get(k)]
            self.log(f"[body] connected to {self.host} (Pi has: {', '.join(on) or 'nothing'})")
            self._read(sock)
            time.sleep(RETRY_S)

    def _read(self, sock):
        last_rx = time.monotonic()
        prev_frame = None
        try:
            while self.running and self.sock is sock:
                r, _, _ = select.select([sock], [], [], 0.2)
                now = time.monotonic()
                if not r:
                    if now - last_rx > RX_TIMEOUT_S:
                        raise TimeoutError(f"nothing from the Pi for {RX_TIMEOUT_S:.0f} s")
                    continue
                hdr, payload = link.recv_msg(sock)
                last_rx = now
                t = hdr.get("t")
                if t == "frame":
                    if hdr.get("pose"):
                        self.tracker._update(hdr["pose"])
                    with self.cv:
                        self.jpeg, self.jpeg_seq = payload, hdr.get("seq")
                        self.cv.notify_all()
                    self.rx_frames += 1
                    if prev_frame is not None:
                        self.fps = 0.9 * self.fps + 0.1 / max(now - prev_frame, 1e-6)
                    prev_frame = now
                elif t == "telem":
                    self._telem(hdr)
                elif t == "pong" and isinstance(hdr.get("ts"), (int, float)):
                    self.rtt_ms = (time.monotonic() - hdr["ts"]) * 1000.0
        except Exception as e:
            self._drop(sock, str(e) or type(e).__name__)

    def _telem(self, h):
        self.telem = h
        self.pi_temp, self.throttled, self.cam_fps = h.get("temp"), h.get("throttled"), h.get("cam_fps") or 0.0
        imu = h.get("imu")
        if imu:
            self.tracker.ready, self.tracker.status = bool(imu.get("ready")), imu.get("status") or ""
            self.tracker._update(imu.get("pose"))
        d = h.get("drive")
        if d:
            self.drive.enabled, self.drive.sim = bool(d.get("enabled")), bool(d.get("sim"))
            self.drive.left, self.drive.right = float(d.get("left", 0.0)), float(d.get("right", 0.0))
        if h.get("mood"):
            self.eyes.mood = h["mood"]
        self.player.busy = bool(h.get("sound_busy"))

    def close(self):
        """Disable the motors on the Pi, then disconnect."""
        if self.connected:
            self.drive.close()
            time.sleep(0.1)
        self.running = False
        sock = self.sock
        if sock is not None:
            self._drop(sock, "closed")

    def summary(self):
        if not self.connected:
            return f"LINK DOWN ({self.error or 'connecting'})"
        pos, R, still = self.tracker.get()
        yaw = np.degrees(np.arctan2(R[1, 0], R[0, 0]))
        d = self.drive
        parts = [f"rx {self.fps:4.1f} fps (Pi cam {self.cam_fps:.0f})"]
        if self.rtt_ms is not None:
            parts.append(f"rtt {self.rtt_ms:.0f} ms")
        if self.caps.get("imu"):
            parts.append(f"pose ({pos[0]:+.2f}, {pos[1]:+.2f}) m yaw {yaw:+.0f}"
                         + ("" if self.tracker.ready else " [calibrating]") + (" still" if still else ""))
        if self.caps.get("drive"):
            parts.append(f"motors {'ON' if d.enabled else 'off'}{' (sim)' if d.sim else ''} L{d.left:+.0f} R{d.right:+.0f}")
        if self.pi_temp is not None:
            parts.append(f"Pi {self.pi_temp:.0f} C")
        if self.throttled:
            parts.append(f"THROTTLED 0x{self.throttled:x}")
        return " | ".join(parts)


# ---------------- command line ----------------
def drive_test(client):
    steps = [("forward", 0.6, 0.6), ("backward", -0.6, -0.6), ("spin left", -0.6, 0.6),
             ("spin right", 0.6, -0.6), ("right track only", 0, 0.6), ("left track only", 0.6, 0)]
    d = client.drive
    d.enable(True)
    time.sleep(0.3)
    try:
        for name, l, r in steps:
            print(f"{name} ...")
            t_end = time.monotonic() + 1.5
            while time.monotonic() < t_end:
                d.set(l, r)
                time.sleep(0.05)
            d.stop()
            time.sleep(0.8)
    finally:
        d.enable(False)
        print("done")


def main():
    ap = argparse.ArgumentParser(description="Check the link to Byte's body (Pi running body_server.py)")
    ap.add_argument("host", help="Pi hostname or IP, e.g. rp4-langone.local")
    ap.add_argument("--port", type=int, default=link.PORT)
    ap.add_argument("--drive-test", action="store_true", help="run drive.py's motor test over the network")
    ap.add_argument("--yes", action="store_true", help="don't ask before --drive-test")
    args = ap.parse_args()

    c = BodyClient(args.host, args.port)
    print(f"Connecting to {args.host}:{args.port} ...")
    if not c.wait_connected(15):
        print("Couldn't connect. Is body_server.py running on the Pi, and are you on the same network?")
        c.running = False
        return
    try:
        if args.drive_test:
            if not args.yes:
                ans = input("Motor test: are the tracks OFF the ground? [y/N] ")
                if ans.strip().lower() != "y":
                    return
            drive_test(c)
            return
        # pull frames like the dashboard would, and print a status line every second
        stop = threading.Event()

        def reader():
            while not stop.is_set():
                c.camera.read()
        threading.Thread(target=reader, daemon=True).start()
        while True:
            time.sleep(1.0)
            print(c.summary(), flush=True)
    except KeyboardInterrupt:
        pass
    finally:
        c.close()


if __name__ == "__main__":
    main()

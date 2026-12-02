#!/usr/bin/env python3
"""
Byte's BODY: runs on the Pi 4. Owns the hardware, the laptop does the thinking.

  camera frames + IMU pose ---> laptop (remote_body.py: perception, brain, navigator, dashboard)
  motors, eyes, speaker   <--- laptop (drive / enable / mood / sound commands)

Run:   python3 body_server.py [--port 8765] [--no-imu] [--no-eyes] [--no-drive] [--sound] [--fps 15]
Then on the laptop:   python gui.py --body <pi-hostname-or-ip>

SAFETY
  - Motors start DISABLED. Only an explicit "enable" from the laptop (Motors button / "drive on") turns them on.
  - drive.py's 0.4 s watchdog still stops the tracks if drive commands stop coming.
  - Laptop disconnects, or sends nothing for link.LINK_TIMEOUT_S (it pings at 5 Hz) -> motors DISABLED,
    and they stay off until the laptop enables them again.
  - Optional shared secret: set BYTE_TOKEN on the Pi (and on the laptop); clients without it are refused.
  - Only one laptop at a time: a new (authenticated) connection stops the motors and replaces the old one.

This file never imports OpenCV, MediaPipe, perception or the brain: the Pi 4 has no cv2 and little RAM.
"""
import argparse
import hmac
import math
import os
import select
import signal
import socket
import subprocess
import threading
import time

import numpy as np

import link

HELLO_TIMEOUT_S = 3.0
SEND_TIMEOUT_S = 3.0          # a single frame/telemetry send stalled this long -> drop the client
TELEM_HZ = 10


def log(msg):
    print(msg, flush=True)


# ---------------- JPEG ----------------
def _make_encoder(quality):
    try:
        import simplejpeg

        def enc(frame):
            return simplejpeg.encode_jpeg(np.ascontiguousarray(frame), quality=quality, colorspace="BGR")
        return enc
    except ImportError:
        import cv2                                   # laptop/dev fallback

        def enc(frame):
            ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, quality])
            return buf.tobytes()
        return enc


# ---------------- Pi health ----------------
def cpu_temp():
    try:
        with open("/sys/class/thermal/thermal_zone0/temp") as f:
            return round(int(f.read()) / 1000.0, 1)
    except Exception:
        return None


def throttled():
    """vcgencmd get_throttled -> int bitmask (0 = healthy), or None if unavailable."""
    try:
        out = subprocess.run(["vcgencmd", "get_throttled"], capture_output=True, text=True, timeout=1).stdout
        return int(out.strip().split("=")[1], 16)
    except Exception:
        return None


def _num(v, lo, hi, default=0.0):
    """Network value -> float clamped to lo..hi. Anything odd (NaN, inf, text) gives default."""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, v)) if math.isfinite(v) else default


def _speed(v):
    return _num(v, -1.0, 1.0)                    # odd values mean stop


def _pose_dict(tracker):
    if tracker is None or not getattr(tracker, "ready", False):
        return None
    pos, R, still = tracker.get()
    return {"pos": [round(float(v), 4) for v in pos],
            "R": [[round(float(v), 5) for v in row] for row in R], "still": bool(still)}


# ---------------- one connected laptop ----------------
class Session:
    def __init__(self, server, sock, addr):
        self.srv, self.sock, self.addr = server, sock, addr
        self.send_lock = threading.Lock()
        self.alive = True
        self.last_rx = time.monotonic()

    def send(self, hdr, payload=b""):
        link.send_msg(self.sock, hdr, payload, self.send_lock)

    def close(self, why=""):
        if not self.alive:
            return
        self.alive = False
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass
        self.srv._session_ended(self, why)

    def start(self):
        for fn in (self._reader, self._frames, self._telemetry):
            threading.Thread(target=fn, daemon=True).start()

    # ---- laptop -> Pi ----
    def _reader(self):
        try:
            while self.alive:
                r, _, _ = select.select([self.sock], [], [], 0.1)
                if r:
                    hdr, _ = link.recv_msg(self.sock)
                    self.last_rx = time.monotonic()
                    self.srv.handle(self, hdr)
                elif time.monotonic() - self.last_rx > self.srv.link_timeout:
                    self.close(f"silent for {self.srv.link_timeout:.1f} s")
                    return
        except (link.LinkClosed, OSError, ValueError) as e:
            self.close(str(e) or type(e).__name__)

    # ---- Pi -> laptop ----
    def _frames(self):
        srv = self.srv
        last_seq, next_t = -1, 0.0
        try:
            while self.alive and srv.camera is not None:
                item = srv.wait_frame(last_seq, timeout=0.5)
                if item is None:
                    continue
                now = time.monotonic()
                if now < next_t:
                    time.sleep(next_t - now)
                    continue                            # skip to the newest frame after the pause
                frame, pose, seq = item
                last_seq = seq
                next_t = time.monotonic() + 1.0 / srv.fps
                jpg = srv.encode(frame)
                self.send({"t": "frame", "seq": seq, "pose": pose}, jpg)   # blocks on slow Wi-Fi = natural frame drop
                srv.sent_frames += 1
        except (OSError, ValueError) as e:
            self.close(f"frame send failed ({e})")

    def _telemetry(self):
        try:
            while self.alive:
                self.send(self.srv.telemetry())
                time.sleep(1.0 / TELEM_HZ)
        except (OSError, ValueError) as e:
            self.close(f"telemetry send failed ({e})")


# ---------------- the server ----------------
class BodyServer:
    def __init__(self, camera=None, tracker=None, drive=None, eyes=None, player=None,
                 fps=15, quality=75, token=None, link_timeout=link.LINK_TIMEOUT_S):
        self.camera, self.tracker, self.drive, self.eyes, self.player = camera, tracker, drive, eyes, player
        self.fps = max(1.0, float(fps))
        self.encode = _make_encoder(quality)
        self.token = token or None
        self.link_timeout = link_timeout
        self.lock = threading.Lock()
        self.session = None
        self.running = True
        self.lsock = None
        # newest camera frame + pose at capture time
        self.cv = threading.Condition()
        self.latest = None                               # (frame, pose, seq)
        self.seq = 0
        self.cap_fps = 0.0
        self.sent_frames = 0
        self._health = (cpu_temp(), throttled(), 0.0)

    # ---- camera ----
    def _capture(self):
        prev = time.monotonic()
        while self.running:
            try:
                ok, frame = self.camera.read()
            except Exception as e:
                log(f"[camera] read failed ({e})")
                time.sleep(0.5)
                continue
            if not ok or frame is None:
                time.sleep(0.05)
                continue
            pose = _pose_dict(self.tracker)
            now = time.monotonic()
            self.cap_fps = 0.9 * self.cap_fps + 0.1 / max(now - prev, 1e-6)
            prev = now
            with self.cv:
                self.seq += 1
                self.latest = (frame, pose, self.seq)
                self.cv.notify_all()

    def wait_frame(self, after_seq, timeout):
        with self.cv:
            if not self.cv.wait_for(lambda: self.latest is not None and self.latest[2] != after_seq, timeout):
                return None
            return self.latest

    # ---- state for the laptop ----
    def telemetry(self):
        now = time.monotonic()
        temp, thr, t_h = self._health
        if now - t_h > 2.0:
            self._health = temp, thr, t_h = cpu_temp(), throttled(), now
        tr, d = self.tracker, self.drive
        imu = None
        if tr is not None:
            imu = {"ready": bool(tr.ready), "status": tr.status or "", "pose": _pose_dict(tr)}
        drv = None
        if d is not None:
            drv = {"enabled": bool(d.enabled), "left": d.left, "right": d.right, "sim": bool(d.sim)}
        return {"t": "telem", "imu": imu, "drive": drv,
                "mood": self.eyes.current() if self.eyes is not None else None,
                "sound_busy": bool(self.player.is_busy()) if self.player is not None else None,
                "temp": temp, "throttled": thr, "cam_fps": round(self.cap_fps, 1)}

    def caps(self):
        return {"camera": self.camera is not None, "imu": self.tracker is not None,
                "drive": self.drive is not None, "eyes": self.eyes is not None,
                "sound": self.player is not None, "fps": self.fps}

    # ---- commands from the laptop ----
    def handle(self, sess, hdr):
        if sess is not self.session:
            return
        t = hdr.get("t")
        d = self.drive
        if t == "ping":
            sess.send({"t": "pong", "ts": hdr.get("ts")})
        elif t == "drive":
            if d is not None:
                d.set(_speed(hdr.get("l")), _speed(hdr.get("r")))
        elif t == "enable":
            if d is not None:
                d.enable(bool(hdr.get("on")))
        elif t == "stop":
            if d is not None:
                d.stop()
        elif t == "mood":
            if self.eyes is not None:
                self.eyes.set_mood(str(hdr.get("name")), _num(hdr.get("hold"), 0.0, 60.0, 8.0))
        elif t == "sound":
            name = str(hdr.get("name"))
            if self.eyes is not None:
                self.eyes.mood_from_sound(name)
            if self.player is not None:
                self.player.play(name)
        elif t == "imu_reset":
            if self.tracker is not None:
                log("[imu] re-zero requested by the laptop: don't touch Byte")
                self.tracker.reset()
        elif t == "hello":
            pass
        else:
            log(f"[link] unknown command {t!r}")

    def _motors_off(self):
        d = self.drive
        if d is not None and (d.enabled or d.moving()):
            d.enable(False)

    def _session_ended(self, sess, why):
        with self.lock:
            active = self.session is sess
            if active:
                self.session = None
        if active:
            self._motors_off()
            log(f"[link] laptop {sess.addr[0]} gone ({why}) - motors DISABLED")

    def _handshake(self, sock, addr):
        try:
            link.tune(sock)
            sock.settimeout(HELLO_TIMEOUT_S)
            hdr, _ = link.recv_msg(sock)
            if hdr.get("t") != "hello":
                raise ValueError("expected hello")
            if self.token and not hmac.compare_digest(str(hdr.get("token") or ""), self.token):
                log(f"[link] {addr[0]} refused: wrong BYTE_TOKEN")
                link.send_msg(sock, {"t": "error", "msg": "bad token"})
                sock.close()
                return
            sock.settimeout(SEND_TIMEOUT_S)
            sess = Session(self, sock, addr)
            with self.lock:
                old, self.session = self.session, sess
            self._motors_off()                           # new laptop: always start with motors off
            if old is not None:
                old.close("replaced by a new connection")
            sess.send({"t": "hello_ok", "caps": self.caps()})
            log(f"[link] laptop connected from {addr[0]}")
            sess.start()
        except Exception as e:
            log(f"[link] {addr[0]} handshake failed ({e})")
            try:
                sock.close()
            except OSError:
                pass

    # ---- lifecycle ----
    def start(self, host="0.0.0.0", port=link.PORT):
        """Bind and serve in background threads. Returns the bound port (pass port=0 for a free one)."""
        if self.camera is not None:
            threading.Thread(target=self._capture, daemon=True).start()
        self.lsock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.lsock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.lsock.bind((host, port))
        self.lsock.listen(2)
        threading.Thread(target=self._accept, daemon=True).start()
        return self.lsock.getsockname()[1]

    def _accept(self):
        while self.running:
            try:
                sock, addr = self.lsock.accept()
            except OSError:
                return
            threading.Thread(target=self._handshake, args=(sock, addr), daemon=True).start()

    def close(self):
        self.running = False
        with self.lock:
            sess = self.session
        if sess is not None:
            sess.close("server shutting down")
        self._motors_off()
        if self.lsock is not None:
            try:
                self.lsock.close()
            except OSError:
                pass


# ---------------- run on the Pi ----------------
def main():
    ap = argparse.ArgumentParser(description="Byte body server (Pi): camera/IMU/motors/eyes over the network")
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=link.PORT)
    ap.add_argument("--fps", type=float, default=15, help="max camera frames per second sent to the laptop")
    ap.add_argument("--quality", type=int, default=75, help="JPEG quality")
    ap.add_argument("--no-imu", action="store_true")
    ap.add_argument("--no-eyes", action="store_true")
    ap.add_argument("--no-drive", action="store_true")
    ap.add_argument("--no-camera", action="store_true")
    ap.add_argument("--sound", action="store_true", help="play barks on the Pi's speaker (off by default)")
    args = ap.parse_args()

    camera = imu = tracker = drive = eyes = player = None
    if not args.no_camera:
        try:
            from camera import Camera
            camera = Camera()
        except Exception as e:
            log(f"[camera] off ({e})")
    if not args.no_imu:
        try:
            from berryimu import BerryIMU
            from imu_pose import PoseTracker
            imu = BerryIMU(use_baro=False)            # ground robot: flat map, no barometer
            tracker = PoseTracker(imu, ground_robot=True)
            tracker.start()
        except Exception as e:
            log(f"[imu] off ({e})")
            tracker = None
    if not args.no_drive:
        try:
            from drive import Drive
            drive = Drive()
        except Exception as e:
            log(f"[drive] off ({e})")
    if not args.no_eyes:
        from eyes import start_eyes
        eyes = start_eyes()
    if args.sound:
        try:
            from sounds import SoundPlayer
            player = SoundPlayer()
        except Exception as e:
            log(f"[sound] off ({e})")

    token = os.environ.get("BYTE_TOKEN") or None
    srv = BodyServer(camera, tracker, drive, eyes, player, fps=args.fps, quality=args.quality, token=token)

    def on_signal(signum, frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, on_signal)

    try:
        port = srv.start(args.host, args.port)
        log(f"[body] listening on {args.host}:{port}  "
            f"(camera {'on' if camera else 'off'}, IMU {'on' if tracker else 'off'}, "
            f"drive {'on' if drive else 'off'}{' (sim)' if drive and drive.sim else ''}, "
            f"eyes {'on' if eyes else 'off'}, sound {'on' if player else 'off'}, "
            f"token {'required' if token else 'not set'})  - motors DISABLED")
        last = 0
        while True:
            time.sleep(10)
            sent = srv.sent_frames
            temp = cpu_temp()
            log(f"[body] {'laptop connected' if srv.session else 'waiting for laptop'}  "
                f"cam {srv.cap_fps:.0f} fps, sent {(sent - last) / 10:.1f} fps"
                + (f", CPU {temp:.0f} C" if temp is not None else ""))
            last = sent
    except KeyboardInterrupt:
        pass
    finally:
        log("[body] shutting down: motors off")
        srv.close()
        if drive:
            drive.close()
        if eyes:
            eyes.stop()
        if tracker:
            tracker.stop()
        if imu:
            try:
                imu.close()
            except Exception:
                pass
        if camera:
            try:
                camera.release()
            except Exception:
                pass


if __name__ == "__main__":
    main()

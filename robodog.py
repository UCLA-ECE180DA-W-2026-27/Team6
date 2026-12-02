#!/usr/bin/env python3
"""
Byte, integrated: camera + microphone + IMU + dog brain + speaker.

  camera (faces, identity, mood, gestures, location) --+
  microphone (what people say: sit, good boy, ...)  ---+--> dog_brain (rules + LLM) --> action, NAV, bark
  IMU (where Byte is) ---> locations in the room ------+

Window: camera on the left, 3D map on the right (red dot = Byte, circles = people).
Keys in the window: q quit | r re-zero IMU | a/d w/s rotate map
You can still type in the terminal, same as dog_brain.py, plus:
  name person_3 alex   -> give a camera-found person their real name
  who                  -> who the camera sees right now
"""
import collections
import os
import sys
import threading
import time
from pathlib import Path

import cv2
import numpy as np

import dog_brain as brain
import geometry as geo
from camera import Camera
from perception import Perception

BASE = Path(__file__).parent
MODELS = BASE / "models"
FACE_DB = BASE / "face_db.json"

USE_IMU = True
USE_VOICE = False          # microphone in  (off until the ReSpeaker HAT works; True to turn on)
USE_SOUND = False          # barks out      (off until the HAT speaker works; True to turn on)
USE_DRIVE = True           # tank drive (motors still start DISABLED until you enable them)
USE_EYES = True            # animated eyes on the SPI display (eyes.py)
GROUND_ROBOT = True        # Byte drives on the floor: keeps the map flat
BODY_HOST = os.environ.get("BYTE_BODY", "")   # Pi running body_server.py: use its camera/IMU/motors/eyes
                                              # over the network instead of local hardware ("" = local)

ROBOT = {"nav": None, "drive": None}   # filled in at startup so typed commands can reach them
MAP_REFRESH_S = 0.3
STALE_EVENT_S = 15.0       # mood/gesture events older than this are skipped (brain was busy)


# ---------------- event queue: camera -> brain ----------------
class EventBus:
    """Newest mood/gesture/location per person replaces an older unhandled one,
    so a slow LLM never builds up a backlog of stale reactions."""

    def __init__(self):
        self.q = collections.OrderedDict()
        self.cv = threading.Condition()
        self.n = 0

    def put(self, ev):
        with self.cv:
            self.n += 1
            e = ev.get("event")
            key = (ev.get("person"), e) if e in ("mood", "gesture", "location") else ("_", self.n)
            self.q.pop(key, None)
            ev["_t"] = time.monotonic()
            self.q[key] = ev
            self.cv.notify()

    def get(self):
        with self.cv:
            while not self.q:
                self.cv.wait()
            return self.q.popitem(last=False)[1]


def brain_worker(bus):
    while True:
        ev = bus.get()
        age = time.monotonic() - ev.pop("_t", time.monotonic())
        if ev.get("event") in ("mood", "gesture") and age > STALE_EVENT_S:
            continue
        with brain.lock:
            if ev.get("event") == "_text":                   # typed line
                ev = brain.parse(ev["value"])
            elif ev.get("event") == "_speech":               # heard through the microphone
                print(f"\n[voice] {ev['person']} said: \"{ev['value']}\"")
                ev = brain.parse_speech(ev["value"], ev["person"])
                pw = brain.S["people"].get(ev["person"], {}).get("where")
                if pw:
                    ev["where"] = pw
            else:
                where = ev.get("where") or {}
                print(f"\n[camera] {ev['person']}: {ev['event']} {ev.get('value', '')}"
                      f"  ({where.get('desc', '?')})")
            brain.handle(ev)
            brain.last_input = time.time()
        print(brain.PROMPT, end="", flush=True)


def current_speaker(perc):
    """Who is talking? The closest person in view; else whoever was seen last (30 s); else 'someone'."""
    now = time.monotonic()
    here = [st for st in perc.people.values() if st.where and now - st.last_seen < 2.0]
    if here:
        return min(here, key=lambda st: st.where["dist"]).name
    recent = [st for st in perc.people.values() if now - st.last_seen < 30.0]
    if recent:
        return max(recent, key=lambda st: st.last_seen).name
    return "someone"


def connect_body(host, wait_s=15.0):
    """Laptop brain mode: connect to the Pi body (body_server.py). Returns a remote_body.BodyClient whose
    .camera/.tracker/.drive/.eyes/.player stand in for the local hardware. It keeps reconnecting by itself."""
    from remote_body import BodyClient
    port = None
    if host.count(":") == 1:                 # "host:port"
        host, port = host.split(":")
        port = int(port)
    client = BodyClient(host, port) if port else BodyClient(host)
    print(f"[body] connecting to {host} ...")
    if not client.wait_connected(wait_s):
        print(f"[body] {host} isn't answering yet; still trying in the background")
    return client


def body_parts(client):
    """(camera, tracker, drive, eyes, player) proxies for what the Pi actually has (None = not on the Pi).
    Before the first connection, assume the usual body: camera, IMU, drive and eyes, no speaker."""
    caps = client.caps or {"camera": True, "imu": True, "drive": True, "eyes": True, "sound": False}
    return (client.camera,
            client.tracker if USE_IMU and caps.get("imu") else None,
            client.drive if USE_DRIVE and caps.get("drive") else None,
            client.eyes if USE_EYES and caps.get("eyes") else None,
            client.player if caps.get("sound") else None)


def handle_line(line, bus, perc):
    """One typed line (terminal or GUI). Returns False if the user asked to quit."""
    brain.last_input = time.time()
    line = line.strip()
    if not line:
        return True
    cmd = line.lower()
    parts = cmd.split()
    if cmd in ("quit", "exit"):
        return False
    if parts[:1] == ["name"] and len(parts) == 3:
        old, new = parts[1], parts[2]
        with brain.lock:
            ok_b = brain.rename(old, new)
        ok_f = perc.rename(old, new) if perc else False
        print(f"  {old} is now {new}" if (ok_b or ok_f) else f"  couldn't rename {old} (unknown, or {new} exists)")
        return True
    nav, drv = ROBOT["nav"], ROBOT["drive"]
    if cmd in ("stop", "drive stop"):
        if nav:
            nav.cancel()
        print("  STOP")
        return True
    if cmd in ("drive on", "motors on", "drive off", "motors off"):
        if drv:
            drv.enable(cmd.endswith("on"))
        else:
            print("  (no drivetrain)")
        return True
    if parts[:1] == ["go"] and len(parts) >= 2 and nav:
        nav.do({"to": "follow", "spin": "spin", "explore": "explore", "back": "back_away"}.get(parts[1], "sit"),
               parts[2] if len(parts) > 2 else None)
        return True
    if cmd == "who":
        now = time.monotonic()
        here = [st for st in (perc.people.values() if perc else []) if st.present]
        for st in here:
            print(f"  {st.name}: {st.where['desc'] if st.where else '?'} (seen {now - st.last_seen:.1f}s ago)")
        if not here:
            print("  nobody in view")
        return True
    with brain.lock:
        if cmd == "help":
            print(brain.HELP + "\n  name person_3 alex | who\n  drive on | drive off | stop | go to varish | go spin | go explore | go back")
            return True
        if cmd == "status":
            brain.status(); return True
        if cmd == "quiet":
            brain.narrate = False; print("  narration off"); return True
        if cmd == "loud":
            brain.narrate = True; print("  narration on"); return True
        if cmd == "reset":
            brain.S = brain.default_state(); brain.D = brain.S["dog"]; brain.save()
            print("  dog memory wiped (faces are still remembered; delete face_db.json to forget them)")
            return True
    bus.put({"event": "_text", "value": line})
    return True


def console(bus, perc, state):
    while state["running"]:
        try:
            line = input("> ")
        except (EOFError, KeyboardInterrupt):
            state["running"] = False
            break
        if not handle_line(line, bus, perc):
            state["running"] = False
            break


def main():
    if sys.platform.startswith("linux") and not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
        print("No display found. Run on the Pi desktop/VNC, or over SSH: DISPLAY=:0 python3 robodog.py")

    tracker = imu = body = None
    if BODY_HOST:
        body = connect_body(BODY_HOST)
        camera, tracker, body_drive, body_eyes, body_player = body_parts(body)
    elif USE_IMU:
        try:
            from berryimu import BerryIMU
            from imu_pose import PoseTracker
            imu = BerryIMU(use_baro=not GROUND_ROBOT)
            tracker = PoseTracker(imu, ground_robot=GROUND_ROBOT)
            tracker.start()
        except Exception as e:
            print(f"IMU off ({e}): locations will be relative to where Byte is facing")
            tracker = None

    if not body:
        camera = Camera()
    perc = Perception(MODELS, FACE_DB)
    bus = EventBus()
    state = {"running": True}

    if tracker:
        t_end = time.monotonic() + 20.0
        while not tracker.ready and (not body or time.monotonic() < t_end):
            time.sleep(0.05)

    brain.S["here"] = []                     # nobody is confirmed here until the camera sees them

    player = None
    if body:
        player = body_player
        if player:
            brain.on_sound = player.play
    elif USE_SOUND:
        try:
            from sounds import SoundPlayer
            player = SoundPlayer()
            brain.on_sound = player.play
        except Exception as e:
            print(f"[sound] off ({e})")
    eyes = None
    if body:
        eyes = body_eyes
    elif USE_EYES:
        from eyes import start_eyes
        eyes = start_eyes()
    if eyes:
        play = brain.on_sound
        def on_sound(sound, play=play):
            eyes.mood_from_sound(sound)
            if play:
                play(sound)
        brain.on_sound = on_sound
    listener = None
    if USE_VOICE:
        from voice import VoiceListener
        listener = VoiceListener(
            on_text=lambda text: bus.put({"event": "_speech", "value": text, "person": current_speaker(perc)}),
            is_muted=(player.is_busy if player else (lambda: False)))
        listener.start()
    drive = nav = None
    use_drive = (body_drive is not None) if body else USE_DRIVE
    if use_drive:
        from navigator import Navigator
        if body:
            drive = body_drive
        else:
            from drive import Drive
            drive = Drive()
        nav = Navigator(drive, lambda: perc, tracker)
        ROBOT.update(nav=nav, drive=drive)
        brain.on_action = nav.do
    print(brain.HELP + "\n  name person_3 alex | who | drive on | drive off | stop")
    print("Window keys: m = motors on/off, space = STOP, i/j/k/l = drive by hand")
    threading.Thread(target=brain_worker, args=(bus,), daemon=True).start()
    threading.Thread(target=brain.idle_loop, daemon=True).start()
    threading.Thread(target=console, args=(bus, perc, state), daemon=True).start()

    from map_view import MapView
    view = MapView(geo.FRAME_W, geo.FRAME_H)
    map_img = np.zeros((geo.FRAME_H, geo.FRAME_W, 3), np.uint8)
    next_map = 0.0
    fps = 0.0
    prev = time.monotonic()

    try:
        while state["running"]:
            ok, frame = camera.read()
            if not ok:
                if body:                   # Wi-Fi hiccup: the Pi has stopped the motors; keep waiting
                    if cv2.waitKey(1) & 0xFF == ord("q"):
                        break
                    continue
                break
            now = time.monotonic()
            if tracker:
                pos, R, still = tracker.get()
            else:
                pos, R, still = np.zeros(3), np.eye(3), True

            events, frame = perc.process(frame, now, pos, R)
            for ev in events:
                bus.put(ev)

            fps = 0.9 * fps + 0.1 / max(now - prev, 1e-6)
            prev = now
            cv2.putText(frame, f"{fps:.1f} FPS", (10, geo.FRAME_H - 12),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)

            if now >= next_map:
                next_map = now + MAP_REFRESH_S
                status = (tracker.status if tracker and tracker.status else
                          f"Byte ({pos[0]:+.2f}, {pos[1]:+.2f}) m   people in view: "
                          f"{sum(st.present for st in perc.people.values())}")
                trail = tracker.get_trail() if tracker else np.zeros((0, 3))
                map_img = view.render(pos, R, trail, perc.map_objects(now), status)

            cv2.imshow("Byte  [q quit | r reset IMU | a/d w/s rotate map]", cv2.hconcat([frame, map_img]))
            key = cv2.waitKey(1) & 0xFF
            if key == ord("q"):
                break
            elif key == ord("r") and tracker:
                print("Reset: set Byte down and don't touch it")
                tracker.reset()
            elif key == ord("a"):
                view.rotate(d_azim=-10)
            elif key == ord("d"):
                view.rotate(d_azim=10)
            elif key == ord("w"):
                view.rotate(d_elev=5)
            elif key == ord("s"):
                view.rotate(d_elev=-5)
            elif key == ord(" ") and nav:
                nav.cancel(); print("STOP")
            elif key == ord("m") and drive:
                drive.enable(not drive.enabled)
            elif nav and key in (ord("i"), ord("j"), ord("k"), ord("l")):
                nav.drive_manual(*{ord("i"): (1, 1), ord("k"): (-1, -1),
                                   ord("j"): (-0.8, 0.8), ord("l"): (0.8, -0.8)}[key])
    finally:
        state["running"] = False
        if listener:
            listener.stop()
        with brain.lock:
            brain.save()
        if drive:
            drive.close()
        if eyes:
            eyes.stop()
        if tracker:
            tracker.stop()
        if imu:
            imu.close()
        camera.release()
        if body:
            body.close()
        cv2.destroyAllWindows()
        print("\nBye! Byte's memory is saved.")


if __name__ == "__main__":
    main()

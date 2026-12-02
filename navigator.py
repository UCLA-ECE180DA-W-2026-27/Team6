"""
Turns Byte's chosen ACTION into tank-drive motion.

  follow / nuzzle / sniff / shake / play_bow-ish  -> drive to the person, steering with the camera's live bearing
  back_away                                        -> reverse away
  spin / roll_over                                 -> turn in place (measured with the IMU gyro when available)
  jump / play_bow / wag_tail / bark                -> little wiggles
  explore                                          -> wander a bit
  sit / lie_down / nap / ignore / ...              -> stop

Every behavior is a small generator that yields (left, right) motor commands at TICK_HZ.
A new action replaces the current one. Manual driving (arrow keys) overrides everything.
"""
import math
import random
import threading
import time

TICK_HZ = 20
STEER_DEG = 8            # person more than this off-center while driving -> stop the inner track to pivot
FACE_FIRST_DEG = 25      # person more than this off-center -> turn in place (in pulses) before driving
TURN_PULSE = (2, 3)      # turning in place: ticks ON at full power, ticks OFF (at 20 Hz: 0.10 s on, 0.15 s off)
STOP_DIST = {"follow": 0.8, "nuzzle": 0.45, "sniff": 0.6, "shake": 0.5, "play_bow": 0.9}
APPROACH_TIMEOUT_S = 10.0
FOLLOW_TIMEOUT_S = 20.0
LOST_S = 1.5             # person not seen this long -> search for them
SEARCH_S = 3.0           # turn toward where they were last seen for up to this long, then give up
SPIN_S_PER_TURN = 1.5    # time for one full spin at full speed, only used without the IMU (measure yours!)


def _yaw(R):
    return math.degrees(math.atan2(R[1, 0], R[0, 0]))


class Navigator:
    def __init__(self, drive, perc_ref, tracker=None):
        self.drive = drive
        self.perc_ref = perc_ref          # callable returning the Perception object (or None)
        self.tracker = tracker
        self.lock = threading.Lock()
        self.task, self.task_name = None, "idle"
        self.manual, self.manual_until = (0.0, 0.0), 0.0
        self._pulse = 0
        threading.Thread(target=self._loop, daemon=True).start()

    # ---------- public ----------
    def do(self, action, person_key=None):
        """Called by the brain after it picks an action."""
        gen, name = self._behavior(action, person_key)
        with self.lock:
            self.task, self.task_name = gen, name
        if gen is not None:
            tag = "" if self.drive.enabled else "  (motors off - simulated)"
            print(f"[drive] {name}{tag}")

    def cancel(self):
        with self.lock:
            self.task, self.task_name = None, "idle"
        self.drive.stop()

    def drive_manual(self, left, right):
        """Arrow keys: hold to drive; releases after 0.25 s without a repeat."""
        with self.lock:
            self.manual, self.manual_until = (left, right), time.monotonic() + 0.25
            self.task, self.task_name = None, "manual"

    def status(self):
        with self.lock:
            return self.task_name

    # ---------- helpers ----------
    def _person(self, key):
        perc = self.perc_ref()
        if perc is None or key is None:
            return None
        st = perc.people.get(key)
        if st is None or st.where is None or time.monotonic() - st.last_seen > LOST_S:
            return None
        return st

    def _last_known(self, key):
        perc = self.perc_ref()
        st = perc.people.get(key) if perc and key else None
        return st.where if st is not None else None

    def _yaw_now(self):
        if self.tracker is not None and getattr(self.tracker, "ready", False):
            _, R, _ = self.tracker.get()
            return _yaw(R)
        return None

    def _turn_pulse(self, left):
        """Full-power turn in place, chopped into pulses so the camera can keep up."""
        on, off = TURN_PULSE
        self._pulse = (self._pulse + 1) % (on + off)
        if self._pulse >= on:
            return 0.0, 0.0
        return (-1.0, 1.0) if left else (1.0, -1.0)

    # ---------- behaviors ----------
    def _behavior(self, action, key):
        if action in ("follow", "nuzzle", "sniff", "shake") and key:
            return self._approach(key, STOP_DIST.get(action, 0.7),
                                  FOLLOW_TIMEOUT_S if action == "follow" else APPROACH_TIMEOUT_S,
                                  hold=(action == "follow")), f"{action}: driving to {key}"
        if action == "back_away":
            return self._timed([(-1.0, -1.0, 1.0), (0, 0, 0.2)]), "backing away"
        if action == "spin":
            return self._spin(360, left=True), "spinning"
        if action == "roll_over":
            return self._spin(360, left=False), "rolling over (spin)"
        if action == "play_bow":
            return self._timed([(-1.0, -1.0, 0.25), (1.0, 1.0, 0.25)] * 2), "play bow wiggle"
        if action == "jump":
            return self._timed([(1.0, 1.0, 0.15), (-1.0, -1.0, 0.15)] * 2), "jump wiggle"
        if action in ("wag_tail", "bark"):
            return self._timed([(-1.0, 1.0, 0.15), (1.0, -1.0, 0.15)] * 2), "tail wiggle"
        if action == "whimper":
            return self._timed([(-1.0, -1.0, 0.3)]), "shrinking back"
        if action == "explore":
            return self._explore(), "exploring"
        self.drive.stop()                     # sit, lie_down, nap, ignore, ...
        return None, action

    def _timed(self, steps):
        for l, r, dur in steps:
            end = time.monotonic() + dur
            while time.monotonic() < end:
                yield l, r

    def _spin(self, degrees, left=True):
        sgn = 1 if left else -1
        y0 = self._yaw_now()
        if y0 is None:                        # no IMU: timed spin
            yield from self._timed([(-1.0 * sgn, 1.0 * sgn, SPIN_S_PER_TURN * degrees / 360)])
            return
        turned, prev = 0.0, y0
        end = time.monotonic() + SPIN_S_PER_TURN * degrees / 360 * 2.5   # safety timeout
        while abs(turned) < degrees and time.monotonic() < end:
            y = self._yaw_now()
            d = (y - prev + 180) % 360 - 180
            turned += d
            prev = y
            yield -1.0 * sgn, 1.0 * sgn

    def _approach(self, key, stop_dist, timeout, hold=False):
        end = time.monotonic() + timeout
        search_end = None
        while time.monotonic() < end:
            st = self._person(key)
            if st is None:                                        # out of view: turn toward last bearing
                last = self._last_known(key)
                if search_end is None:
                    search_end = time.monotonic() + SEARCH_S
                if last is None or time.monotonic() > search_end:
                    print(f"[drive] lost sight of {key}, stopping")
                    return
                yield self._turn_pulse(left=last["bearing"] >= 0)
                continue
            search_end = None
            b, d = st.where["bearing"], st.where["dist"]          # deg (+ = left), m
            if abs(b) > FACE_FIRST_DEG:
                yield self._turn_pulse(left=b > 0)                # face them first
                continue
            if d <= stop_dist:
                if not hold:
                    print(f"[drive] reached {key} ({d:.1f} m)")
                    return
                if abs(b) > STEER_DEG:                             # following: stay pointed at them
                    yield self._turn_pulse(left=b > 0)
                else:
                    yield 0.0, 0.0
                continue
            if b > STEER_DEG:                                      # person on the left: stop left track
                yield 0.0, 1.0
            elif b < -STEER_DEG:                                   # person on the right: stop right track
                yield 1.0, 0.0
            else:
                yield 1.0, 1.0
        print(f"[drive] {key}: time's up, stopping")

    def _explore(self):
        yield from self._timed([(1.0, 1.0, 1.2)])
        yield from self._spin(random.choice([60, 90, 120]), left=random.random() < 0.5)
        yield from self._timed([(1.0, 1.0, 0.8)])

    # ---------- loop ----------
    def _loop(self):
        period = 1.0 / TICK_HZ
        while True:
            t0 = time.monotonic()
            with self.lock:
                manual = t0 < self.manual_until
                cmd_manual = self.manual
                task = self.task
            if manual:
                self.drive.set(*cmd_manual)
            elif task is not None:
                try:
                    l, r = next(task)
                    self.drive.set(l, r)
                except StopIteration:
                    with self.lock:
                        if self.task is task:
                            self.task, self.task_name = None, "idle"
                    self.drive.stop()
                except Exception as e:
                    print(f"[drive] behavior error: {e}")
                    with self.lock:
                        self.task, self.task_name = None, "idle"
                    self.drive.stop()
            else:
                with self.lock:
                    if self.task_name == "manual":
                        self.task_name = "idle"
            time.sleep(max(0.0, period - (time.monotonic() - t0)))

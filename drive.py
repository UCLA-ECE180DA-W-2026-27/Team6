"""
Byte's tank drive (dual H-bridge, 4 control pins).

  right motor A: AIN1 = GPIO16 (pin 36), AIN2 = GPIO26 (pin 37)   (not GPIO5/6: pulled up at boot)
  left  motor B: BIN1 = GPIO22 (pin 15), BIN2 = GPIO23 (pin 16)
  IN1=1 IN2=0 forward | IN1=0 IN2=1 backward | both 0 stop.  Speed = PWM on the active pin.

SAFETY
  - Motors start DISABLED. Enable from the dashboard ("Motors" button) or type: drive on
  - Watchdog: if no new command arrives for WATCHDOG_S, the motors stop by themselves.
  - Without GPIO (e.g. on a laptop) it runs in simulation and just remembers the commands.
"""
import threading
import time

PIN_A = (16, 26)        # right motor: AIN1, AIN2
PIN_B = (22, 23)        # left motor:  BIN1, BIN2
INVERT_RIGHT = False    # a track runs backwards when it should go forward? flip its flag
INVERT_LEFT = False
FULL_POWER = True       # True: each track is only ever full forward, full backward or stopped (no partial speed)
DEADBAND = 0.3          # with FULL_POWER, commands smaller than this mean "stop"
MAX_SPEED = 1.0         # used only when FULL_POWER = False: cap 0..1
MIN_SPEED = 0.7         # used only when FULL_POWER = False: smallest non-zero speed
PWM_HZ = 200
WATCHDOG_S = 0.4


class Drive:
    def __init__(self):
        self.enabled = False
        self.sim = False
        self.left = self.right = 0.0          # last applied (-1..1)
        self.last_cmd = 0.0
        self.lock = threading.Lock()
        try:
            from gpiozero import PWMOutputDevice
            self.pa = [PWMOutputDevice(p, frequency=PWM_HZ, initial_value=0) for p in PIN_A]
            self.pb = [PWMOutputDevice(p, frequency=PWM_HZ, initial_value=0) for p in PIN_B]
            print(f"[drive] motor driver ready on GPIO {PIN_A} (right) and {PIN_B} (left) - motors DISABLED")
        except Exception as e:
            self.sim = True
            self.pa = self.pb = None
            print(f"[drive] no GPIO ({e}); simulating the motors")
        threading.Thread(target=self._watchdog, daemon=True).start()

    @staticmethod
    def _shape(v):
        if FULL_POWER:
            return 0.0 if abs(v) < DEADBAND else (1.0 if v > 0 else -1.0)
        v = max(-1.0, min(1.0, v)) * MAX_SPEED
        if 0 < abs(v) < MIN_SPEED * MAX_SPEED * 0.5:
            return 0.0
        if 0 < abs(v) < MIN_SPEED:
            v = MIN_SPEED if v > 0 else -MIN_SPEED
        return v

    def _apply(self, pins, v):
        if pins is None:
            return
        in1, in2 = pins
        if v > 0:
            in2.value = 0
            in1.value = v
        elif v < 0:
            in1.value = 0
            in2.value = -v
        else:
            in1.value = 0
            in2.value = 0

    def set(self, left, right):
        """left/right in -1..1 (positive = forward)."""
        with self.lock:
            self.last_cmd = time.monotonic()
            if not self.enabled:
                left = right = 0.0
            l, r = self._shape(left), self._shape(right)
            self.left, self.right = l, r
            self._apply(self.pb, -l if INVERT_LEFT else l)
            self._apply(self.pa, -r if INVERT_RIGHT else r)

    def stop(self):
        self.set(0.0, 0.0)

    def enable(self, on):
        self.enabled = bool(on)
        self.stop()
        print(f"[drive] motors {'ENABLED' if on else 'disabled'}")

    def moving(self):
        return self.left != 0.0 or self.right != 0.0

    def _watchdog(self):
        while True:
            time.sleep(0.05)
            if self.moving() and time.monotonic() - self.last_cmd > WATCHDOG_S:
                self.stop()

    def close(self):
        self.enabled = False
        self.stop()
        for d in (self.pa or []) + (self.pb or []):
            d.close()


if __name__ == "__main__":
    # Motor test: python3 drive.py   (wheels OFF the ground!)
    d = Drive()
    d.enable(True)
    steps = [("forward", 0.6, 0.6), ("backward", -0.6, -0.6), ("spin left", -0.6, 0.6),
             ("spin right", 0.6, -0.6), ("right track only", 0, 0.6), ("left track only", 0.6, 0)]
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
        d.close()
        print("done")

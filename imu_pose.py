"""
IMU pose tracker: orientation (Mahony filter) + position (double integration
with zero-velocity updates). Optional barometer pins down height.

World frame: X = forward at startup, Y = left, Z = up. Origin = start point.
"""
import collections
import math
import threading
import time

import numpy as np

G = 9.80665

# Rotation from IMU axes to robot body axes (X forward, Y left, Z up).
# Identity = BerryIMU lying flat, chips up, its X arrow pointing forward
# (the same way the camera looks). Change this if you mount it differently.
IMU_TO_BODY = np.eye(3)

# --- orientation (Mahony filter) ---
KP_STILL = 1.0       # tilt correction while still (trust accel as "down")
KP_SLOW = 0.05       # ... while moving gently
KP_FAST = 0.0        # ... during a real push (accel includes motion, trust gyro)
FAST_ACC = 0.5       # m/s^2: smoothed gravity-removed accel above this = "real push"
KI = 0.02            # gyro-bias learning (only when still)

# --- "is it still?" uses SMOOTHED signals so hand tremor (fast, averages to 0) is ignored ---
SMOOTH_TAU = 0.08      # s   low-pass (~2 Hz) on accel/gyro before the still test
STILL_LIN_TOL = 0.3    # m/s^2 smoothed gravity-removed accel below this ...
STILL_GYRO_TOL = 10.0  # dps   ... smoothed rotation below this ...
STILL_WINDOW_S = 0.3   # s     ... for this long = still -> velocity reset to 0
BIAS_RATE = 0.005      # how fast leftover accel offset (tilt leak) is learned while still

# --- integration safety ---
ACC_DEADBAND = 0.03    # m/s^2: smaller smoothed accel counts as 0
COAST_TAU = 2.0        # s: with no real accel, velocity fades with this time constant
VEL_TAU = None         # s: optional always-on velocity fade (None = off)
MAX_SPEED = 2.0        # m/s velocity clamp
MAX_MOVE_S = 6.0       # s: never still for longer than this = position can't be trusted:
KP_RECOVER = 0.3       #    re-level with accel at this gain and stop integrating until still
CAL_ACC_STD = 0.01     # g:   calibration rejected if accel wobbles more than this ...
CAL_GYRO_STD = 1.0     # dps: ... or gyro wobbles more than this (= it was moving)
BARO_GAIN = 0.03      # how hard the barometer pulls Z toward its altitude


def quat_mul(p, r):
    pw, px, py, pz = p
    rw, rx, ry, rz = r
    return np.array([
        pw * rw - px * rx - py * ry - pz * rz,
        pw * rx + px * rw + py * rz - pz * ry,
        pw * ry - px * rz + py * rw + pz * rx,
        pw * rz + px * ry - py * rx + pz * rw,
    ])


def quat_to_R(q):
    """Body -> world rotation matrix."""
    w, x, y, z = q
    return np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
        [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
        [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)],
    ])


def quat_from_accel(a):
    """Level the quaternion using gravity; yaw = 0."""
    ax, ay, az = a
    roll = math.atan2(ay, az)
    pitch = math.atan2(-ax, math.hypot(ay, az))
    cr, sr = math.cos(roll / 2), math.sin(roll / 2)
    cp, sp = math.cos(pitch / 2), math.sin(pitch / 2)
    return np.array([cr * cp, sr * cp, cr * sp, -sr * sp])


class PoseFilter:
    """Pure math, no hardware: feed it samples with step()."""

    def __init__(self, rate_hz=200, ground_robot=False):
        self.ground_robot = ground_robot
        self.win = collections.deque(maxlen=max(2, int(STILL_WINDOW_S * rate_hz)))
        self.gyro_bias = np.zeros(3)   # dps, IMU axes
        self.acc_scale = 1.0
        self.reset(np.array([0.0, 0.0, 1.0]))

    def calibrate(self, acc_samples, gyro_samples):
        a = np.mean(acc_samples, axis=0)
        self.gyro_bias = np.mean(gyro_samples, axis=0)
        self.acc_scale = 1.0 / np.linalg.norm(a)
        self.reset(IMU_TO_BODY @ (a * self.acc_scale))

    def reset(self, acc_body):
        self.q = quat_from_accel(acc_body)
        self.e_int = np.zeros(3)
        self.vel = np.zeros(3)
        self.pos = np.zeros(3)
        self.lin_bias = np.zeros(3)
        self.lp_a = np.zeros(3)    # smoothed gravity-removed accel, world frame
        self.lp_g = np.zeros(3)    # smoothed rotation rate, dps
        self.stationary = True
        self.moving_s = 0.0
        self.win.clear()

    def step(self, a_raw, g_raw, dt):
        a = IMU_TO_BODY @ (np.asarray(a_raw) * self.acc_scale)                 # g
        g_dps = IMU_TO_BODY @ (np.asarray(g_raw) - self.gyro_bias)            # dps
        w = np.radians(g_dps)                                                  # rad/s
        k = min(1.0, dt / SMOOTH_TAU)

        # ---- orientation: Mahony ----
        qw, qx, qy, qz = self.q
        an = np.linalg.norm(a)
        if 0.85 < an < 1.15:
            v = np.array([2 * (qx * qz - qw * qy),
                          2 * (qw * qx + qy * qz),
                          qw * qw - qx * qx - qy * qy + qz * qz])
            e = np.cross(a / an, v)
            if self.stationary:
                kp = KP_STILL
                self.e_int += KI * e * dt
            elif self.moving_s > MAX_MOVE_S:
                kp = KP_RECOVER
            elif np.linalg.norm(self.lp_a) < FAST_ACC:
                kp = KP_SLOW
            else:
                kp = KP_FAST
            w = w + kp * e + self.e_int
        self.q = self.q + 0.5 * quat_mul(self.q, np.array([0.0, *w])) * dt
        self.q /= np.linalg.norm(self.q)

        # ---- gravity-removed accel, smoothed ----
        R = quat_to_R(self.q)
        a_world = R @ a * G - np.array([0.0, 0.0, G]) - self.lin_bias          # m/s^2
        self.lp_a += k * (a_world - self.lp_a)
        self.lp_g += k * (g_dps - self.lp_g)

        # ---- still test on smoothed signals ----
        self.win.append((np.linalg.norm(self.lp_a), np.linalg.norm(self.lp_g)))
        self.stationary = (len(self.win) == self.win.maxlen and
                           max(s[0] for s in self.win) < STILL_LIN_TOL and
                           max(s[1] for s in self.win) < STILL_GYRO_TOL)

        # ---- integrate ----
        self.moving_s = 0.0 if self.stationary else self.moving_s + dt
        if self.stationary:
            self.vel[:] = 0.0                                                  # ZUPT
            self.lin_bias += BIAS_RATE * self.lp_a                             # learn tilt leak
        elif self.moving_s > MAX_MOVE_S:                           # runaway guard
            self.vel *= math.exp(-dt / 0.5)
            self.pos += self.vel * dt
        else:
            mag = np.linalg.norm(self.lp_a)
            if mag < ACC_DEADBAND:
                self.vel *= math.exp(-dt / COAST_TAU)
            else:
                self.vel += self.lp_a * dt
            if VEL_TAU:
                self.vel *= math.exp(-dt / VEL_TAU)
            sp = np.linalg.norm(self.vel)
            if sp > MAX_SPEED:
                self.vel *= MAX_SPEED / sp
            self.pos += self.vel * dt

        if self.ground_robot:
            self.vel[2] = 0.0
            self.pos[2] = 0.0

    def baro_update(self, rel_alt):
        if not self.ground_robot:
            self.pos[2] += BARO_GAIN * (rel_alt - self.pos[2])


class PoseTracker(threading.Thread):
    """Runs the BerryIMU + PoseFilter in the background at ~200 Hz."""

    def __init__(self, imu, rate_hz=200, ground_robot=False):
        super().__init__(daemon=True)
        self.imu = imu
        self.rate = rate_hz
        self.f = PoseFilter(rate_hz, ground_robot)
        self.lock = threading.Lock()
        self.trail = collections.deque(maxlen=3000)
        self.running = True
        self.ready = False
        self.status = ""
        self._reset_req = False
        self._snap = (np.zeros(3), np.eye(3), True)

    def _calibrate(self, seconds=2.0, tries=6):
        for attempt in range(1, tries + 1):
            self.status = "CALIBRATING - set the IMU down, don't touch it"
            print(f"IMU: calibrating, set it on a table and don't touch it ({seconds:.0f} s)...")
            A, Gy = [], []
            t_end = time.monotonic() + seconds
            while time.monotonic() < t_end:
                a, g = self.imu.read_ag()
                A.append(a)
                Gy.append(g)
                time.sleep(1.0 / self.rate)
            A, Gy = np.array(A), np.array(Gy)
            a_std = float(np.linalg.norm(A.std(axis=0)))     # g
            g_std = float(np.linalg.norm(Gy.std(axis=0)))    # dps
            if a_std < CAL_ACC_STD and g_std < CAL_GYRO_STD:
                break
            print(f"IMU: it moved during calibration (accel std {a_std:.4f} g, gyro std {g_std:.2f} dps) "
                  f"- retrying {attempt}/{tries}")
        else:
            print("IMU: WARNING never got a still calibration; position will drift. "
                  "Check for vibration (motors running?) or loose mounting.")
        print(f"IMU: gyro bias = {np.round(Gy.mean(axis=0), 2)} dps, |g| = {np.linalg.norm(A.mean(axis=0)):.3f}")
        self.f.calibrate(A, Gy)
        self.status = ""
        self.alt0 = None
        if self.imu.has_baro:
            ps = [self.imu.read_pressure() for _ in range(10)]
            from berryimu import pressure_to_alt
            self.alt0 = pressure_to_alt(float(np.median(ps)))
            self.alt_f = 0.0
        print("IMU: ready.")

    def reset(self):
        self._reset_req = True

    def get(self):
        """(position [m], body->world rotation, stationary) — thread-safe copy."""
        with self.lock:
            p, R, s = self._snap
            return p.copy(), R.copy(), s

    def get_trail(self):
        with self.lock:
            return np.array(self.trail) if self.trail else np.zeros((0, 3))

    def run(self):
        from berryimu import pressure_to_alt
        self._calibrate()
        self.ready = True
        period = 1.0 / self.rate
        t_prev = time.monotonic()
        next_baro = t_prev
        next_trail = t_prev
        while self.running:
            if self._reset_req:
                self._reset_req = False
                self._calibrate(1.0)
                with self.lock:
                    self.trail.clear()
                t_prev = time.monotonic()

            a, g = self.imu.read_ag()
            now = time.monotonic()
            dt = min(max(now - t_prev, 1e-4), 0.05)
            t_prev = now
            self.f.step(a, g, dt)

            if self.alt0 is not None and now >= next_baro:
                next_baro = now + 0.08
                alt = pressure_to_alt(self.imu.read_pressure()) - self.alt0
                self.alt_f = 0.8 * self.alt_f + 0.2 * alt
                self.f.baro_update(self.alt_f)

            with self.lock:
                self._snap = (self.f.pos.copy(), quat_to_R(self.f.q), self.f.stationary)
                if now >= next_trail:
                    next_trail = now + 0.05
                    self.trail.append(self.f.pos.copy())

            sleep = period - (time.monotonic() - now)
            if sleep > 0:
                time.sleep(sleep)

    def stop(self):
        self.running = False

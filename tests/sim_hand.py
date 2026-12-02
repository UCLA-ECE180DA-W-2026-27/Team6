import os as _os, sys as _sys
HERE = _os.path.dirname(_os.path.abspath(__file__))
ROOT = _os.path.dirname(HERE)
_sys.path.insert(0, ROOT); _sys.path.insert(0, HERE)
"""Hand-held IMU sim: tremor, wobble, gyro bias drift after calibration."""
import math
import sys

import numpy as np

sys.path.insert(0, ROOT)
import imu_pose  # noqa: E402
from imu_pose import PoseFilter, G  # noqa: E402

RATE = 200
DT = 1.0 / RATE


def euler_R(r, p, y):
    cr, sr, cp, sp, cy, sy = math.cos(r), math.sin(r), math.cos(p), math.sin(p), math.cos(y), math.sin(y)
    Rz = np.array([[cy, -sy, 0], [sy, cy, 0], [0, 0, 1]])
    Ry = np.array([[cp, 0, sp], [0, 1, 0], [-sp, 0, cp]])
    Rx = np.array([[1, 0, 0], [0, cr, -sr], [0, sr, cr]])
    return Rz @ Ry @ Rx


def simulate(duration=60.0, moves=(), seed=0, tremor_deg=0.5, bias_shift=0.3, acc_noise=0.008, jitter=0.001):
    """moves: list of (t_start, T, displacement vec). Returns truth, estimate, max |pos| seen."""
    rng = np.random.default_rng(seed)
    n = int(duration * RATE)
    t = np.arange(n) * DT
    # smooth random tremor: sum of sines
    def wob(amp, seed2):
        r = np.random.default_rng(seed2)
        f = r.uniform(0.3, 4.0, 5); ph = r.uniform(0, 2 * np.pi, 5); a = r.uniform(0.3, 1.0, 5)
        return amp * sum(ai * np.sin(2 * np.pi * fi * t + p) for ai, fi, p in zip(a, f, ph)) / a.sum()
    env = np.clip((t - 2.2) / 0.5, 0, 1)   # still on the table for calibration, then picked up
    roll = wob(math.radians(tremor_deg), seed + 1)
    pitch = wob(math.radians(tremor_deg), seed + 2)
    yaw = wob(math.radians(tremor_deg * 2), seed + 3)
    roll, pitch, yaw = roll * env, pitch * env, yaw * env
    jit = np.stack([wob(jitter, seed + 4 + k) * env for k in range(3)], 1)    # hand jitter
    pos = jit.copy()
    for ts, T, d in moves:
        s = np.clip((t - ts) / T, 0, 1)
        pos += np.outer(10 * s**3 - 15 * s**4 + 6 * s**5, d)
    vel = np.gradient(pos, DT, axis=0)
    acc = np.gradient(vel, DT, axis=0)
    ang = np.stack([roll, pitch, yaw], 1)
    angd = np.gradient(ang, DT, axis=0)

    gyro_bias = np.array([0.5, -0.4, 0.7])
    acc_bias = np.array([0.006, -0.005, 0.004])
    f = PoseFilter(RATE)
    cal_a, cal_g = [], []
    maxp = 0.0
    Rs = [euler_R(*ang[i]) for i in range(n)]
    for i in range(n):
        R = Rs[i]
        spec = R.T @ (acc[i] + np.array([0, 0, G])) / G
        # body rates from the rotation matrices themselves: skew(w) = R^T dR/dt
        i0, i1 = max(i - 1, 0), min(i + 1, n - 1)
        W = R.T @ (Rs[i1] - Rs[i0]) / ((i1 - i0) * DT)
        wb = np.array([W[2, 1] - W[1, 2], W[0, 2] - W[2, 0], W[1, 0] - W[0, 1]]) / 2
        gb = gyro_bias + (bias_shift * np.array([1, -1, 0.5]) if t[i] > 2.0 else 0)
        a_m = spec + acc_bias + rng.normal(0, acc_noise, 3)
        g_m = np.degrees(wb) + gb + rng.normal(0, 0.15, 3)
        if t[i] < 2.0:
            cal_a.append(a_m); cal_g.append(g_m)
            if len(cal_a) == int(2.0 * RATE) - 1:
                f.calibrate(np.array(cal_a), np.array(cal_g))
            continue
        f.step(a_m, g_m, DT)
        maxp = max(maxp, np.linalg.norm(f.pos))
    return pos[-1], f.pos.copy(), maxp


if __name__ == "__main__":
    tr, est, mx = simulate(60, moves=())
    print(f"hand-held, no real motion, 60 s : est={np.round(est, 2)}  max|pos|={mx:.2f} m")
    moves = [(5, 1.5, np.array([0.6, 0, 0])), (12, 1.5, np.array([0, 0.5, 0])), (20, 1.5, np.array([-0.3, 0, 0.3]))]
    tr, est, mx = simulate(30, moves=moves, seed=3)
    print(f"hand-held, 3 real moves, 30 s   : truth={np.round(tr, 2)} est={np.round(est, 2)} err={np.linalg.norm(est - tr):.2f} m")

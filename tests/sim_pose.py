import os as _os, sys as _sys
HERE = _os.path.dirname(_os.path.abspath(__file__))
ROOT = _os.path.dirname(HERE)
_sys.path.insert(0, ROOT); _sys.path.insert(0, HERE)
import math
import sys

import numpy as np

sys.path.insert(0, ROOT)
from imu_pose import PoseFilter, quat_to_R, G  # noqa: E402

RATE = 200
DT = 1.0 / RATE
rng = np.random.default_rng(0)
GYRO_BIAS = np.array([0.5, -0.3, 0.8])     # dps, calibrated out
ACC_BIAS = np.array([0.004, -0.003, 0.0])  # g, NOT calibrated out (realistic)


def Rz(yaw):
    c, s = math.cos(yaw), math.sin(yaw)
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])


def Rx(r):
    c, s = math.cos(r), math.sin(r)
    return np.array([[1, 0, 0], [0, c, -s], [0, s, c]])


def minjerk_acc(t, T, D):
    s = t / T
    return D / T**2 * (60 * s - 180 * s**2 + 120 * s**3)


def build(roll0=0.0):
    """Segments -> per-sample (world accel, yaw rate) with truth."""
    seg = []
    seg += [("still", 3.0)]
    seg += [("move", 2.0, np.array([1.0, 0, 0]))]
    seg += [("still", 1.0)]
    seg += [("yaw", 1.0, math.pi / 2)]
    seg += [("still", 1.0)]
    seg += [("move_body", 2.0, 1.0)]
    seg += [("still", 1.0)]
    seg += [("move", 1.5, np.array([0, 0, 0.5]))]
    seg += [("still", 2.0)]
    return seg


def run(roll0=0.0, ground=False):
    f = PoseFilter(RATE, ground_robot=ground)
    yaw = 0.0
    Rtilt = Rx(roll0)
    truth = np.zeros(3)
    samples = []

    def emit(a_world, yaw_rate):
        R = Rz(yaw) @ Rtilt
        spec = R.T @ (a_world + np.array([0, 0, G])) / G
        gyro_body = R.T @ np.array([0, 0, math.degrees(yaw_rate)])
        a_meas = spec + ACC_BIAS + rng.normal(0, 0.003, 3)
        g_meas = gyro_body + GYRO_BIAS + rng.normal(0, 0.05, 3)
        samples.append((a_meas, g_meas))

    for s in build(roll0):
        n = int(s[1] * RATE)
        for i in range(n):
            t = (i + 0.5) * DT
            if s[0] == "still":
                emit(np.zeros(3), 0.0)
            elif s[0] == "move":
                emit(s[2] * minjerk_acc(t, s[1], 1.0), 0.0)
            elif s[0] == "move_body":
                d = Rz(yaw) @ np.array([1.0, 0, 0])
                emit(d * minjerk_acc(t, s[1], s[2]), 0.0)
            elif s[0] == "yaw":
                T = s[1]
                rate = s[2] / T * 2 * math.sin(math.pi * t / T) ** 2
                emit(np.zeros(3), rate)
                yaw += rate * DT
        if s[0] == "move":
            truth = truth + s[2]
        elif s[0] == "move_body":
            truth = truth + Rz(yaw) @ np.array([s[2], 0, 0])

    cal = samples[: 2 * RATE]
    f.calibrate(np.array([c[0] for c in cal]), np.array([c[1] for c in cal]))
    stills = 0
    for a, g in samples[2 * RATE:]:
        f.step(a, g, DT)
        stills += f.stationary
    R = quat_to_R(f.q)
    heading = math.degrees(math.atan2(R[1, 0], R[0, 0]))
    return truth, f.pos, heading, stills / (len(samples) - 2 * RATE)


for roll in (0.0, math.radians(20)):
    truth, est, hdg, still_frac = run(roll)
    print(f"roll0={math.degrees(roll):4.0f} deg  truth={np.round(truth, 2)}  est={np.round(est, 2)}  "
          f"err={np.linalg.norm(est - truth):.3f} m  heading={hdg:.1f} deg (truth 90)  still%={still_frac*100:.0f}")

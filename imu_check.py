"""
IMU-only check: no camera, prints what the pose tracker thinks twice a second.
Use it to see if the IMU drifts while sitting still, before running robot_map.py.
  python3 imu_check.py        (Ctrl+C to stop)
"""
import time

import numpy as np

from berryimu import BerryIMU
from imu_pose import PoseTracker

imu = BerryIMU()
tr = PoseTracker(imu)
tr.start()
while not tr.ready:
    time.sleep(0.05)

print("\n   time |   x      y      z   (m) | speed  | state")
t0 = time.monotonic()
try:
    while True:
        time.sleep(0.5)
        p, R, still = tr.get()
        f = tr.f
        state = "STILL" if still else ("GUARD (moving too long)" if f.moving_s > 6 else "moving")
        print(f"{time.monotonic() - t0:7.1f} | {p[0]:+6.2f} {p[1]:+6.2f} {p[2]:+6.2f}      | "
              f"{np.linalg.norm(f.vel):5.2f}  | {state}")
except KeyboardInterrupt:
    pass
finally:
    tr.stop()
    imu.close()

"""Camera model, distance estimation, and camera -> world projection."""
import math

import numpy as np

FRAME_W, FRAME_H = 640, 480

# OV5647 stock lens: ~53.5 deg horizontal, ~41.4 deg vertical.
# Arducam sells OV5647s with other lenses (wide / fisheye) — check yours and edit.
HFOV_DEG = 53.5
VFOV_DEG = 41.4

FX = (FRAME_W / 2) / math.tan(math.radians(HFOV_DEG) / 2)
FY = (FRAME_H / 2) / math.tan(math.radians(VFOV_DEG) / 2)
CX, CY = FRAME_W / 2, FRAME_H / 2

# Camera position relative to the IMU in body axes (X fwd, Y left, Z up), meters
CAM_OFFSET = np.array([0.0, 0.0, 0.0])

MIN_RANGE, MAX_RANGE = 0.2, 8.0

# Typical real size of COCO objects (meters) and which box side to compare it to
KNOWN_SIZES = {
    "person": (1.70, "h"),
    "chair": (0.90, "h"),
    "couch": (2.00, "w"),
    "dining table": (1.50, "w"),
    "bed": (2.00, "w"),
    "tv": (0.90, "w"),
    "laptop": (0.33, "w"),
    "keyboard": (0.45, "w"),
    "mouse": (0.10, "max"),
    "cell phone": (0.15, "max"),
    "remote": (0.18, "max"),
    "book": (0.23, "max"),
    "bottle": (0.25, "h"),
    "cup": (0.10, "h"),
    "wine glass": (0.20, "h"),
    "bowl": (0.18, "w"),
    "potted plant": (0.40, "h"),
    "vase": (0.30, "h"),
    "clock": (0.30, "max"),
    "backpack": (0.45, "h"),
    "handbag": (0.30, "max"),
    "suitcase": (0.65, "h"),
    "sports ball": (0.22, "max"),
    "teddy bear": (0.30, "max"),
    "dog": (0.60, "max"),
    "cat": (0.45, "max"),
    "refrigerator": (1.75, "h"),
    "microwave": (0.50, "w"),
    "toilet": (0.75, "h"),
    "sink": (0.55, "w"),
}


def range_from_size(label, box):
    """Pinhole model: Z = f * real_size / pixel_size. box = (x, y, w, h) pixels."""
    if label not in KNOWN_SIZES:
        return None
    size, dim = KNOWN_SIZES[label]
    x, y, w, h = box
    touches_lr = x <= 2 or x + w >= FRAME_W - 2
    touches_tb = y <= 2 or y + h >= FRAME_H - 2
    if dim == "h":
        if touches_tb:
            return None          # cut off -> size is wrong
        z = FY * size / max(h, 1)
    elif dim == "w":
        if touches_lr:
            return None
        z = FX * size / max(w, 1)
    else:
        if touches_lr or touches_tb:
            return None
        z = FX * size / max(w, 1) if w >= h else FY * size / max(h, 1)
    return z if MIN_RANGE <= z <= MAX_RANGE else None


def box_disparity(depth, box):
    """Median Depth-Anything value over the middle of the box (bigger = closer)."""
    x, y, w, h = box
    x0, x1 = int(x + 0.25 * w), int(x + 0.75 * w) + 1
    y0, y1 = int(y + 0.25 * h), int(y + 0.75 * h) + 1
    H, W = depth.shape
    reg = depth[max(0, y0):min(H, y1), max(0, x0):min(W, x1)]
    reg = reg[np.isfinite(reg)]
    if reg.size == 0:
        return None
    d = float(np.median(reg))
    return d if d > 1e-6 else None


def camera_to_body(u, v, z):
    """Pixel (u, v) at forward distance z -> point in body frame (X fwd, Y left, Z up)."""
    xc = (u - CX) / FX * z   # right
    yc = (v - CY) / FY * z   # down
    return CAM_OFFSET + np.array([z, -xc, -yc])


def body_to_world(p_body, bot_pos, R):
    return bot_pos + R @ p_body

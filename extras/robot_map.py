"""
3D room map: BerryIMU tracks the bot (red dot), the camera detects objects,
estimates their distance, and places them in the same 3D space.

Keys (click the window first):
  q quit | r re-zero bot + clear map | a/d rotate view | w/s tilt view
"""
import os
import sys
import threading
import time
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # shared modules live in the repo root

import geometry as geo
from berryimu import BerryIMU
from imu_pose import PoseTracker
from map_view import MapView
from object_map import MOVABLE, ObjectMap

BASE_DIR = Path(__file__).resolve().parent.parent
MODEL_DIR = BASE_DIR / "models"
OBJ_MODEL = MODEL_DIR / "efficientdet_lite0.tflite"
DEPTH_MODEL = MODEL_DIR / "depth_anything_v2_vits.pth"
DEPTH_REPO = BASE_DIR / "Depth-Anything-V2"

USE_CAMERA = True
USE_DEPTH = True          # Depth Anything fallback for objects with no known size
GROUND_ROBOT = False      # True once it's on the tank: locks Z to the floor
DET_SCORE = 0.5
DEPTH_INPUT_SIZE = 224
DEPTH_THREADS = 2
MAP_REFRESH_S = 0.25


# -----------------------------------
# Camera (Pi ribbon camera via Picamera2, USB fallback)
# -----------------------------------

class Camera:
    def __init__(self):
        self.picam = self.cap = None
        try:
            from picamera2 import Picamera2
            self.picam = Picamera2()
            main = {"format": "RGB888", "size": (geo.FRAME_W, geo.FRAME_H)}
            try:  # binned full-sensor mode = full field of view
                cfg = self.picam.create_preview_configuration(main=main, raw={"size": (1296, 972)})
                self.picam.configure(cfg)
            except Exception:
                self.picam.configure(self.picam.create_preview_configuration(main=main))
            self.picam.start()
            time.sleep(1.0)
            print("Camera: Picamera2")
        except Exception as e:
            print(f"Picamera2 unavailable ({e}); trying USB webcam")
            self.picam = None
            self.cap = cv2.VideoCapture(0)
            self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, geo.FRAME_W)
            self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, geo.FRAME_H)
            if not self.cap.isOpened():
                raise RuntimeError("no camera")

    def read(self):
        if self.picam is not None:
            return True, self.picam.capture_array()   # RGB888 = BGR byte order
        ok, f = self.cap.read()
        if ok and f.shape[:2] != (geo.FRAME_H, geo.FRAME_W):
            f = cv2.resize(f, (geo.FRAME_W, geo.FRAME_H))
        return ok, f

    def release(self):
        if self.picam is not None:
            self.picam.stop()
            self.picam.close()
        if self.cap is not None:
            self.cap.release()


# -----------------------------------
# Depth Anything V2 in the background
# -----------------------------------

class DepthWorker(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        import torch
        sys.path.insert(0, str(DEPTH_REPO))
        from depth_anything_v2.dpt import DepthAnythingV2
        torch.set_num_threads(DEPTH_THREADS)
        self.torch = torch
        m = DepthAnythingV2(encoder="vits", features=64, out_channels=[48, 96, 192, 384])
        m.load_state_dict(torch.load(DEPTH_MODEL, map_location="cpu", weights_only=True))
        self.model = m.eval()
        self.lock = threading.Lock()
        self.job = None
        self.result = None     # (depth map, frame time)
        self.running = True

    def submit(self, frame, t):
        with self.lock:
            self.job = (frame, t)

    def latest(self):
        with self.lock:
            return self.result

    def run(self):
        while self.running:
            with self.lock:
                job, self.job = self.job, None
            if job is None:
                time.sleep(0.005)
                continue
            frame, t = job
            with self.torch.inference_mode():
                d = self.model.infer_image(frame, input_size=DEPTH_INPUT_SIZE)
            with self.lock:
                self.result = (d, t)


# -----------------------------------
# Main
# -----------------------------------

def appearance_hist(frame, box):
    """Color signature of the middle/torso of the box (clothes), hue x saturation, L1-normalized."""
    x, y, w, h = box
    H, W = frame.shape[:2]
    x0, x1 = int(max(0, x + 0.2 * w)), int(min(W, x + 0.8 * w))
    y0, y1 = int(max(0, y + 0.2 * h)), int(min(H, y + 0.6 * h))
    if x1 - x0 < 8 or y1 - y0 < 8:
        return None
    hsv = cv2.cvtColor(frame[y0:y1, x0:x1], cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (0, 0, 30), (180, 255, 255))      # ignore near-black pixels
    hist = cv2.calcHist([hsv], [0, 1], mask, [16, 8], [0, 180, 0, 256]).flatten().astype(np.float64)
    total = hist.sum()
    return hist / total if total > 0 else None


def make_detector():
    import mediapipe as mp
    opts = mp.tasks.vision.ObjectDetectorOptions(
        base_options=mp.tasks.BaseOptions(model_asset_path=str(OBJ_MODEL)),
        running_mode=mp.tasks.vision.RunningMode.VIDEO,
        max_results=8,
        score_threshold=DET_SCORE,
    )
    return mp, mp.tasks.vision.ObjectDetector.create_from_options(opts)


def main():
    if not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
        print("No display found. Run on the Pi desktop/VNC, or over SSH: DISPLAY=:0 python3 robot_map.py")

    imu = BerryIMU(use_baro=not GROUND_ROBOT)
    tracker = PoseTracker(imu, ground_robot=GROUND_ROBOT)
    tracker.start()

    camera = detector = mp = depth_worker = None
    if USE_CAMERA:
        try:
            camera = Camera()
            mp, detector = make_detector()
        except Exception as e:
            print(f"Camera/detector off ({e}) -> IMU-only mode")
            camera = None
    if camera and USE_DEPTH:
        try:
            depth_worker = DepthWorker()
            depth_worker.start()
        except Exception as e:
            print(f"Depth off ({e}); using known object sizes only")

    while not tracker.ready:
        time.sleep(0.05)

    omap = ObjectMap()
    view = MapView(geo.FRAME_W, geo.FRAME_H)
    map_img = np.zeros((geo.FRAME_H, geo.FRAME_W, 3), np.uint8)
    cam_img = np.zeros((geo.FRAME_H, geo.FRAME_W, 3), np.uint8)
    cv2.putText(cam_img, "IMU-only mode", (20, 40), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)

    depth_k = None            # Z ~ K / disparity, learned from known-size objects
    start = time.monotonic()
    last_ts = -1
    next_map = 0.0

    try:
        while True:
            now = time.monotonic()
            pos, R, still = tracker.get()

            if camera:
                ok, frame = camera.read()
                if not ok:
                    break
                if depth_worker:
                    depth_worker.submit(frame.copy(), now)

                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                ts = max(last_ts + 1, int((now - start) * 1000))
                last_ts = ts
                res = detector.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb), ts)

                depth = None
                dr = depth_worker.latest() if depth_worker else None
                if dr is not None and now - dr[1] < 1.5:
                    depth = dr[0]

                # first pass: learn depth scale K from objects with known size
                dets = []
                for det in res.detections:
                    bb = det.bounding_box
                    box = (bb.origin_x, bb.origin_y, bb.width, bb.height)
                    label = det.categories[0].category_name
                    score = det.categories[0].score
                    z_size = geo.range_from_size(label, box)
                    disp = geo.box_disparity(depth, box) if depth is not None else None
                    if z_size is not None and disp is not None:
                        k = z_size * disp
                        depth_k = k if depth_k is None else 0.8 * depth_k + 0.2 * k
                    dets.append((label, score, box, z_size, disp))

                # second pass: pick distance, place in world
                obs, drawn = [], []
                for label, score, box, z_size, disp in dets:
                    if z_size is not None:
                        z, how = z_size, "size"
                    elif disp is not None and depth_k is not None:
                        z, how = depth_k / disp, "depth"
                        if not geo.MIN_RANGE <= z <= geo.MAX_RANGE:
                            z = None
                    else:
                        z, how = None, ""
                    if z is not None:
                        x, y, w, h = box
                        p_body = geo.camera_to_body(x + w / 2, y + h / 2, z)
                        hist = appearance_hist(frame, box) if label in MOVABLE else None
                        obs.append({"label": label, "pos": geo.body_to_world(p_body, pos, R),
                                    "rng": z, "hist": hist})
                        drawn.append((label, score, box, z, how, len(obs) - 1))
                    else:
                        drawn.append((label, score, box, None, "", None))

                names = omap.update(obs, now)

                for label, score, box, z, how, oi in drawn:
                    x, y, w, h = box
                    name = names[oi] if oi is not None else label
                    color = (0, 255, 0) if z is not None else (0, 165, 255)
                    cv2.rectangle(frame, (x, y), (x + w, y + h), color, 2)
                    txt = f"{name} {score:.2f}" + (f" {z:.2f}m ({how})" if z is not None else " ?m")
                    cv2.putText(frame, txt, (x, max(15, y - 6)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 2)

                omap.prune(now)
                k_txt = f"depth K={depth_k:.1f}" if depth_k is not None else "depth K: need a known-size object"
                cv2.putText(frame, k_txt, (10, geo.FRAME_H - 12), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
                cam_img = frame

            if now >= next_map:
                next_map = now + MAP_REFRESH_S
                shown = omap.confirmed(now)
                status = tracker.status or (f"bot ({pos[0]:+.2f}, {pos[1]:+.2f}, {pos[2]:+.2f}) m   "
                                            f"{'STILL' if still else 'MOVING'}   objects: {len(shown)}")
                map_img = view.render(pos, R, tracker.get_trail(), shown, status)

            cv2.imshow("Bot map  [q quit | r reset | a/d w/s rotate]", cv2.hconcat([cam_img, map_img]))
            key = cv2.waitKey(1 if camera else 30) & 0xFF
            if key == ord("q"):
                break
            elif key == ord("r"):
                print("Reset: set the IMU down and don't touch it")
                tracker.reset()
                omap.clear()
            elif key == ord("a"):
                view.rotate(d_azim=-10)
            elif key == ord("d"):
                view.rotate(d_azim=10)
            elif key == ord("w"):
                view.rotate(d_elev=5)
            elif key == ord("s"):
                view.rotate(d_elev=-5)
    finally:
        tracker.stop()
        if depth_worker:
            depth_worker.running = False
        if camera:
            camera.release()
        imu.close()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()

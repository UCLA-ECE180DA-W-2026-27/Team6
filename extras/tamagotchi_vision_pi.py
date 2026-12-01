import os
import sys
import time
import threading
from pathlib import Path

import cv2
import numpy as np
import torch
import mediapipe as mp

# -----------------------------------
# Configuration
# -----------------------------------

BASE_DIR = Path(__file__).parent
MODEL_DIR = BASE_DIR / "models"

FACE_MODEL = MODEL_DIR / "face_landmarker.task"
HAND_MODEL = MODEL_DIR / "gesture_recognizer.task"
DEPTH_MODEL = MODEL_DIR / "depth_anything_v2_vits.pth"

DEPTH_REPO = BASE_DIR / "Depth-Anything-V2"
sys.path.insert(0, str(DEPTH_REPO))
from depth_anything_v2.dpt import DepthAnythingV2

GESTURE_THRESHOLD = 0.50
SMILE_THRESHOLD = 0.50
ANGRY_BROW_THRESHOLD = 0.45

FRAME_WIDTH = 640
FRAME_HEIGHT = 480

# Pi 5 CPU: keep depth small; it runs in its own thread so it never stalls the camera
DEPTH_INPUT_SIZE = 224          # multiple of 14 (ViT patch size)
DEPTH_THREADS = 2               # leave cores free for MediaPipe / Ollama
ENABLE_DEPTH = True

DEVICE = "cuda" if torch.cuda.is_available() else "cpu"
torch.set_num_threads(DEPTH_THREADS)


# -----------------------------------
# Camera: Pi CSI camera (Picamera2) or USB webcam fallback
# -----------------------------------

class Camera:
    def __init__(self, width, height):
        self.picam = None
        self.cap = None
        try:
            from picamera2 import Picamera2
            self.picam = Picamera2()
            cfg = self.picam.create_preview_configuration(
                main={"format": "RGB888", "size": (width, height)}
            )
            self.picam.configure(cfg)
            self.picam.start()
            time.sleep(1.0)  # let auto-exposure settle
            print("Using Pi camera (Picamera2).")
        except Exception as e:
            print(f"Picamera2 unavailable ({e}); trying USB webcam...")
            self.picam = None
            self.cap = cv2.VideoCapture(0)
            self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
            self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
            if not self.cap.isOpened():
                raise RuntimeError("No camera found (Picamera2 and VideoCapture both failed)")
            print("Using USB webcam (VideoCapture).")

    def read(self):
        if self.picam is not None:
            # "RGB888" in Picamera2 is stored B,G,R -> already OpenCV BGR order
            return True, self.picam.capture_array()
        return self.cap.read()

    def release(self):
        if self.picam is not None:
            self.picam.stop()
            self.picam.close()
        if self.cap is not None:
            self.cap.release()


# -----------------------------------
# MediaPipe models
# -----------------------------------

face_options = mp.tasks.vision.FaceLandmarkerOptions(
    base_options=mp.tasks.BaseOptions(model_asset_path=str(FACE_MODEL)),
    running_mode=mp.tasks.vision.RunningMode.VIDEO,
    output_face_blendshapes=True,
    num_faces=1
)

hand_options = mp.tasks.vision.GestureRecognizerOptions(
    base_options=mp.tasks.BaseOptions(model_asset_path=str(HAND_MODEL)),
    running_mode=mp.tasks.vision.RunningMode.VIDEO,
    num_hands=1
)


# -----------------------------------
# Depth Anything V2 (background thread)
# -----------------------------------

def load_depth_model():
    print(f"Loading Depth Anything V2 Small on {DEVICE}...")
    model = DepthAnythingV2(
        encoder="vits",
        features=64,
        out_channels=[48, 96, 192, 384]
    )
    weights = torch.load(DEPTH_MODEL, map_location="cpu", weights_only=True)
    model.load_state_dict(weights)
    model = model.to(DEVICE).eval()
    print("Depth model loaded successfully.")
    return model


def visualize_depth(depth):
    lo, hi = np.min(depth), np.max(depth)
    norm = ((depth - lo) / (hi - lo + 1e-6) * 255).astype(np.uint8)
    return cv2.applyColorMap(norm, cv2.COLORMAP_TURBO)


def sample_hand_depth(depth, palm_position, radius=12):
    height, width = depth.shape

    x = int(np.clip(palm_position[0] * width, 0, width - 1))
    y = int(np.clip(palm_position[1] * height, 0, height - 1))

    region = depth[max(0, y - radius):min(height, y + radius + 1),
                   max(0, x - radius):min(width, x + radius + 1)]

    valid_region = region[np.isfinite(region)]
    valid_scene = depth[np.isfinite(depth)]

    if valid_region.size == 0 or valid_scene.size == 0:
        return x, y, None, None

    hand_depth = float(np.median(valid_region))           # median resists outliers
    near_rank = 100.0 * np.mean(valid_scene <= hand_depth)  # rank vs. rest of frame

    return x, y, hand_depth, near_rank


class DepthWorker(threading.Thread):
    """Always works on the newest frame; main loop never waits for it.
    The palm position is submitted WITH its frame so the depth sample
    always matches the image the depth map was computed from."""

    def __init__(self, model):
        super().__init__(daemon=True)
        self.model = model
        self.lock = threading.Lock()
        self.job = None
        self.vis = None
        self.depth_fps = 0.0
        self.palm_stats = None   # (x, y, hand_depth, near_rank) or None
        self.running = True

    def submit(self, frame, palm_position):
        with self.lock:
            self.job = (frame, palm_position)  # overwrite: drop stale frames

    def latest(self):
        with self.lock:
            return self.vis, self.depth_fps, self.palm_stats

    def run(self):
        while self.running:
            with self.lock:
                job, self.job = self.job, None
            if job is None:
                time.sleep(0.005)
                continue
            frame, palm_position = job

            t0 = time.monotonic()
            with torch.inference_mode():
                depth = self.model.infer_image(frame, input_size=DEPTH_INPUT_SIZE)
            vis = visualize_depth(depth)

            stats = None
            if palm_position is not None:
                x, y, hand_depth, near_rank = sample_hand_depth(depth, palm_position)
                cv2.circle(vis, (x, y), 8, (255, 255, 255), -1)
                if hand_depth is not None:
                    stats = (x, y, hand_depth, near_rank)
                    cv2.putText(vis, f"Palm depth score: {hand_depth:.2f}", (20, 80),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.65, (255, 255, 255), 2)
                    cv2.putText(vis, f"Nearness rank: {near_rank:.1f}/100", (20, 115),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.65, (255, 255, 255), 2)
                    print(f"Palm: ({x}, {y}) | Depth score: {hand_depth:.2f} | "
                          f"Nearness rank: {near_rank:.1f}")
            else:
                cv2.putText(vis, "No confident open palm", (20, 80),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.65, (255, 255, 255), 2)

            dt = time.monotonic() - t0
            with self.lock:
                self.vis = vis
                self.palm_stats = stats
                self.depth_fps = 1.0 / max(dt, 1e-6)

    def stop(self):
        self.running = False


# -----------------------------------
# Facial expression detection
# -----------------------------------

def detect_expression(result):
    if not result.face_blendshapes:
        return "No face detected"

    b = {c.category_name: c.score for c in result.face_blendshapes[0]}

    smile = (b.get("mouthSmileLeft", 0) + b.get("mouthSmileRight", 0)) / 2
    brow_down = (b.get("browDownLeft", 0) + b.get("browDownRight", 0)) / 2
    mouth_open = b.get("jawOpen", 0)
    eyebrows = b.get("browInnerUp", 0)

    if smile > SMILE_THRESHOLD:
        return "Smiling"
    elif brow_down > ANGRY_BROW_THRESHOLD:
        return "Angry Expression"
    elif mouth_open > 0.5:
        return "Mouth Open"
    elif eyebrows > 0.5:
        return "Eyebrows Raised"
    return "Neutral"


# -----------------------------------
# Hand gesture and position detection
# -----------------------------------

def detect_hand(result, frame):
    if not result.hand_landmarks:
        return "No hand detected", "NONE", None

    palm = result.hand_landmarks[0][9]  # base of middle finger
    h, w = frame.shape[:2]
    cv2.circle(frame, (int(palm.x * w), int(palm.y * h)), 8, (0, 255, 0), -1)

    name, conf = "Unknown", 0.0
    if result.gestures and result.gestures[0]:
        g = result.gestures[0][0]
        name, conf = g.category_name, g.score

    if name != "Open_Palm" or conf < GESTURE_THRESHOLD:
        return f"{name}: {conf:.2f}", "NONE", None

    if palm.x < 0.4:
        direction = "LEFT"
    elif palm.x > 0.6:
        direction = "RIGHT"
    else:
        direction = "CENTER"
    return f"{name}: {conf:.2f}", direction, (palm.x, palm.y)


# -----------------------------------
# Main loop
# -----------------------------------

def main():
    if not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
        print("No display found. Run from the Pi desktop/VNC, or over SSH use: DISPLAY=:0 python3 ...")

    depth_worker = None
    if ENABLE_DEPTH:
        depth_worker = DepthWorker(load_depth_model())
        depth_worker.start()

    camera = Camera(FRAME_WIDTH, FRAME_HEIGHT)

    start = time.monotonic()
    last_ts = -1
    prev = time.monotonic()
    fps = 0.0
    blank = np.zeros((FRAME_HEIGHT, FRAME_WIDTH, 3), np.uint8)

    try:
        with (
            mp.tasks.vision.FaceLandmarker.create_from_options(face_options) as face_rec,
            mp.tasks.vision.GestureRecognizer.create_from_options(hand_options) as hand_rec,
        ):
            while True:
                ok, frame = camera.read()
                if not ok:
                    break

                frame = cv2.flip(frame, 1)
                raw_frame = frame.copy()  # unannotated copy for depth

                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)

                ts = max(last_ts + 1, int((time.monotonic() - start) * 1000))
                last_ts = ts

                face_res = face_rec.detect_for_video(image, ts)
                hand_res = hand_rec.recognize_for_video(image, ts)

                expression = detect_expression(face_res)
                gesture, direction, palm_position = detect_hand(hand_res, frame)

                if depth_worker:
                    depth_worker.submit(raw_frame, palm_position)

                h, w = frame.shape[:2]
                lb, rb = int(w * 0.4), int(w * 0.6)
                cv2.line(frame, (lb, 0), (lb, h), (255, 255, 0), 1)
                cv2.line(frame, (rb, 0), (rb, h), (255, 255, 0), 1)

                cv2.putText(frame, f"Face: {expression}", (20, 40),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2)
                cv2.putText(frame, f"Hand: {gesture}", (20, 75),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2)
                cv2.putText(frame, f"Direction: {direction}", (20, 110),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 255), 2)

                now = time.monotonic()
                fps = 0.9 * fps + 0.1 * (1.0 / max(now - prev, 1e-6))
                prev = now
                cv2.putText(frame, f"FPS: {fps:.1f}", (20, h - 20),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)

                if depth_worker:
                    vis, dfps, palm_stats = depth_worker.latest()
                    depth_view = blank.copy() if vis is None else cv2.resize(vis, (w, h))
                    label = "Depth warming up..." if vis is None else f"Relative Depth (NOT meters)  {dfps:.1f} FPS"
                    cv2.putText(depth_view, label, (20, 40),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
                    combined = cv2.hconcat([frame, depth_view])
                else:
                    combined = frame

                cv2.imshow("Tamagotchi Vision + Depth", combined)
                if cv2.waitKey(1) & 0xFF == ord("q"):
                    break
    finally:
        if depth_worker:
            depth_worker.stop()
        camera.release()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()

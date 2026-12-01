
import cv2
import mediapipe as mp
import torch
import numpy as np
import time
import sys
from pathlib import Path

# -----------------------------------
# Configuration
# -----------------------------------

BASE_DIR = Path(__file__).parent
MODEL_DIR = BASE_DIR / "models"

FACE_MODEL = MODEL_DIR / "face_landmarker.task"
HAND_MODEL = MODEL_DIR / "gesture_recognizer.task"
DEPTH_MODEL = MODEL_DIR / "depth_anything_v2_vits.pth"

# Import Depth Anything V2 from its repository
DEPTH_REPO = BASE_DIR / "Depth-Anything-V2"
sys.path.insert(0, str(DEPTH_REPO))

from depth_anything_v2.dpt import DepthAnythingV2
from face_memory import FaceMemory

GESTURE_THRESHOLD = 0.50
SMILE_THRESHOLD = 0.50
ANGRY_BROW_THRESHOLD = 0.45

FRAME_WIDTH = 640
FRAME_HEIGHT = 480

DEPTH_INPUT_SIZE = 224
DEPTH_EVERY_N_FRAMES = 10

DEVICE = "cuda" if torch.cuda.is_available() else "cpu"


# -----------------------------------
# Initialize MediaPipe models
# -----------------------------------

face_options = mp.tasks.vision.FaceLandmarkerOptions(
    base_options=mp.tasks.BaseOptions(
        model_asset_path=str(FACE_MODEL)
    ),
    running_mode=mp.tasks.vision.RunningMode.VIDEO,
    output_face_blendshapes=True,
    num_faces=1
)

hand_options = mp.tasks.vision.GestureRecognizerOptions(
    base_options=mp.tasks.BaseOptions(
        model_asset_path=str(HAND_MODEL)
    ),
    running_mode=mp.tasks.vision.RunningMode.VIDEO,
    num_hands=1
)


# -----------------------------------
# Initialize Depth Anything V2
# -----------------------------------

def load_depth_model():
    print(f"Loading Depth Anything V2 Small on {DEVICE}...")

    model = DepthAnythingV2(
        encoder="vits",
        features=64,
        out_channels=[48, 96, 192, 384]
    )

    weights = torch.load(
        DEPTH_MODEL,
        map_location="cpu",
        weights_only=True
    )

    model.load_state_dict(weights)

    model = model.to(DEVICE).eval()

    print("Depth model loaded successfully.")
    return model


# -----------------------------------
# Depth map visualization
# -----------------------------------

def visualize_depth(depth):
    # Normalize relative depth into the range [0, 1]
    min_depth = np.min(depth)
    max_depth = np.max(depth)

    normalized = (
        (depth - min_depth) /
        (max_depth - min_depth + 1e-6)
    )

    # Convert to 8-bit grayscale
    normalized = (normalized * 255).astype(np.uint8)

    # Convert grayscale into a color heatmap
    colored = cv2.applyColorMap(
        normalized,
        cv2.COLORMAP_TURBO
    )

    return colored


def sample_hand_depth(depth, palm_position, radius=12):
    height, width = depth.shape

    # Convert normalized coordinates to pixels
    x = int(np.clip(palm_position[0] * width, 0, width - 1))
    y = int(np.clip(palm_position[1] * height, 0, height - 1))

    # Define a small square around the palm
    x_min = max(0, x - radius)
    x_max = min(width, x + radius + 1)

    y_min = max(0, y - radius)
    y_max = min(height, y + radius + 1)

    # Extract predicted depth values near the palm
    region = depth[y_min:y_max, x_min:x_max]

    # Ignore invalid numerical values
    valid_region = region[np.isfinite(region)]
    valid_scene = depth[np.isfinite(depth)]

    if valid_region.size == 0 or valid_scene.size == 0:
        return x, y, None, None

    # Median is more resistant to outlier pixels
    hand_depth = float(np.median(valid_region))

    # Rank palm depth relative to the current frame
    near_rank = 100.0 * np.mean(valid_scene <= hand_depth)

    return x, y, hand_depth, near_rank



# -----------------------------------
# Facial expression detection
# -----------------------------------

def detect_expression(result):
    if not result.face_blendshapes:
        return "No face detected"

    blendshapes = {
        category.category_name: category.score
        for category in result.face_blendshapes[0]
    }

    smile = (
        blendshapes.get("mouthSmileLeft", 0) +
        blendshapes.get("mouthSmileRight", 0)
    ) / 2

    brow_down = (
        blendshapes.get("browDownLeft", 0) +
        blendshapes.get("browDownRight", 0)
    ) / 2

    mouth_open = blendshapes.get("jawOpen", 0)
    eyebrows = blendshapes.get("browInnerUp", 0)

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

    hand = result.hand_landmarks[0]

    # Landmark 9: base of middle finger
    palm = hand[9]

    height, width = frame.shape[:2]

    x = int(palm.x * width)
    y = int(palm.y * height)

    # Draw a circle at the tracked position
    cv2.circle(frame, (x, y), 8, (0, 255, 0), -1)

    gesture_name = "Unknown"
    confidence = 0.0

    if result.gestures and result.gestures[0]:
        gesture = result.gestures[0][0]
        gesture_name = gesture.category_name
        confidence = gesture.score

    # Only track a confidently recognized open palm
    if (
        gesture_name != "Open_Palm"
        or confidence < GESTURE_THRESHOLD
    ):
        return f"{gesture_name}: {confidence:.2f}", "NONE", None

    if palm.x < 0.4:
        direction = "LEFT"
    elif palm.x > 0.6:
        direction = "RIGHT"
    else:
        direction = "CENTER"

    # NEW: Return normalized palm coordinates
    palm_position = (palm.x, palm.y)

    return f"{gesture_name}: {confidence:.2f}", direction, palm_position



# -----------------------------------
# Main camera loop
# -----------------------------------

def main():
    # Load depth model once
    depth_model = load_depth_model()

    # OpenCV face detection + recognition (memorizes every face it sees)
    face_memory = FaceMemory()

    camera = cv2.VideoCapture(0)
    camera.set(cv2.CAP_PROP_FRAME_WIDTH, FRAME_WIDTH)
    camera.set(cv2.CAP_PROP_FRAME_HEIGHT, FRAME_HEIGHT)

    if not camera.isOpened():
        raise RuntimeError("Could not open webcam")

    start = time.monotonic()
    last_timestamp = -1

    frame_count = 0
    depth_visualization = None

    try:
        with (
            mp.tasks.vision.FaceLandmarker.create_from_options(
                face_options
            ) as face_recognizer,
            mp.tasks.vision.GestureRecognizer.create_from_options(
                hand_options
            ) as hand_recognizer
        ):
            while True:
                loop_start = time.monotonic()

                success, frame = camera.read()

                if not success:
                    break

                # Mirror the webcam
                frame = cv2.flip(frame, 1)
                # Keep an unannotated copy for depth inference

                raw_frame = frame.copy()

                # -----------------------------------
                # Run Depth Anything V2
                # -----------------------------------

                # Only update depth every N frames

                # -----------------------------------
                # MediaPipe processing
                # -----------------------------------

                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)

                image = mp.Image(
                    image_format=mp.ImageFormat.SRGB,
                    data=rgb
                )

                timestamp = max(
                    last_timestamp + 1,
                    int((time.monotonic() - start) * 1000)
                )
                last_timestamp = timestamp

                face_result = face_recognizer.detect_for_video(
                    image, timestamp
                )

                hand_result = hand_recognizer.recognize_for_video(
                    image, timestamp
                )

                expression = detect_expression(face_result)

                gesture, direction, palm_position = detect_hand(
                    hand_result, frame
                )

                # -----------------------------------
                # OpenCV face detection + memory
                # -----------------------------------

                # Use the unannotated frame so drawings don't affect it
                face_results = face_memory.process(raw_frame)
                face_memory.draw(frame, face_results)


                # -----------------------------------
                # Depth-aware hand tracking
                # -----------------------------------

                depth_updated = (
                    frame_count % DEPTH_EVERY_N_FRAMES == 0
                    or depth_visualization is None
                )

                if depth_updated:

                    # Calculate depth from the unannotated frame
                    depth = depth_model.infer_image(
                        raw_frame,
                        input_size=DEPTH_INPUT_SIZE
                    )

                    depth_visualization = visualize_depth(depth)

                    if palm_position is not None:

                        # Sample relative depth around the palm
                        x, y, hand_depth, near_rank = sample_hand_depth(
                            depth,
                            palm_position
                        )

                        # Mark the palm on the depth map
                        cv2.circle(
                            depth_visualization,
                            (x, y),
                            8,
                            (255, 255, 255),
                            -1
                        )

                        if hand_depth is not None:

                            cv2.putText(
                                depth_visualization,
                                f"Palm depth score: {hand_depth:.2f}",
                                (20, 80),
                                cv2.FONT_HERSHEY_SIMPLEX,
                                0.65,
                                (255, 255, 255),
                                2
                            )

                            cv2.putText(
                                depth_visualization,
                                f"Nearness rank: {near_rank:.1f}/100",
                                (20, 115),
                                cv2.FONT_HERSHEY_SIMPLEX,
                                0.65,
                                (255, 255, 255),
                                2
                            )

                            print(
                                f"Palm: ({x}, {y}) | "
                                f"Depth score: {hand_depth:.2f} | "
                                f"Nearness rank: {near_rank:.1f}"
                            )

                    else:
                        cv2.putText(
                            depth_visualization,
                            "No confident open palm",
                            (20, 80),
                            cv2.FONT_HERSHEY_SIMPLEX,
                            0.65,
                            (255, 255, 255),
                            2
                        )

                frame_count += 1


                # -----------------------------------
                # Draw tracking boundaries
                # -----------------------------------

                height, width = frame.shape[:2]

                left_boundary = int(width * 0.4)
                right_boundary = int(width * 0.6)

                cv2.line(
                    frame,
                    (left_boundary, 0),
                    (left_boundary, height),
                    (255, 255, 0), 1
                )

                cv2.line(
                    frame,
                    (right_boundary, 0),
                    (right_boundary, height),
                    (255, 255, 0), 1
                )

                # -----------------------------------
                # Display detection results
                # -----------------------------------

                cv2.putText(
                    frame,
                    f"Face: {expression}",
                    (20, 40),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.7, (0, 255, 0), 2
                )

                cv2.putText(
                    frame,
                    f"Hand: {gesture}",
                    (20, 75),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.7, (0, 255, 0), 2
                )

                cv2.putText(
                    frame,
                    f"Direction: {direction}",
                    (20, 110),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.7, (0, 255, 255), 2
                )

                cv2.putText(
                    frame,
                    f"Faces: {len(face_results)} in view, "
                    f"{len(face_memory.people)} memorized",
                    (20, 145),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.7, (255, 128, 0), 2
                )

                # -----------------------------------
                # Display depth visualization
                # -----------------------------------

                depth_view = depth_visualization.copy()

                cv2.putText(
                    depth_view,
                    "Relative Depth (NOT meters)",
                    (20, 40),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.6, (255, 255, 255), 2
                )

                # Calculate approximate loop FPS
                elapsed = time.monotonic() - loop_start
                fps = 1.0 / max(elapsed, 1e-6)

                cv2.putText(
                    frame,
                    f"FPS: {fps:.1f}",
                    (20, height - 20),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.6, (255, 255, 255), 2
                )

                # Combine webcam and depth map
                combined = cv2.hconcat([
                    frame,
                    depth_view
                ])

                cv2.imshow(
                    "Tamagotchi Vision + Depth",
                    combined
                )

                if cv2.waitKey(1) & 0xFF == ord("q"):
                    break

    finally:
        face_memory.save(force=True)
        camera.release()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()

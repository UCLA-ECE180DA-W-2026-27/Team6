import cv2
import mediapipe as mp
import time
from pathlib import Path

MODEL = Path(__file__).parent / "models" / "gesture_recognizer.task"

options = mp.tasks.vision.GestureRecognizerOptions(
    base_options=mp.tasks.BaseOptions(model_asset_path=str(MODEL)),
    running_mode=mp.tasks.vision.RunningMode.VIDEO,
    num_hands=1
)

camera = cv2.VideoCapture(0)
camera.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
camera.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)

if not camera.isOpened():
    raise RuntimeError("Could not open webcam")

start = time.monotonic()
last_timestamp = -1

try:
    with mp.tasks.vision.GestureRecognizer.create_from_options(options) as recognizer:
        while True:
            success, frame = camera.read()
            if not success:
                break

            frame = cv2.flip(frame, 1)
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

            result = recognizer.recognize_for_video(image, timestamp)

            label = "No hand detected"

            if result.gestures and result.gestures[0]:
                gesture = result.gestures[0][0]
                label = f"{gesture.category_name}: {gesture.score:.2f}"

            cv2.putText(
                frame, label, (20, 40),
                cv2.FONT_HERSHEY_SIMPLEX, 0.8,
                (0, 255, 0), 2
            )

            cv2.imshow("Hand Detection", frame)

            if cv2.waitKey(1) & 0xFF == ord("q"):
                break
finally:
    camera.release()
    cv2.destroyAllWindows()

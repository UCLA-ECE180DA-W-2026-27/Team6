
import cv2
import mediapipe as mp
import time
from pathlib import Path

MODEL = Path(__file__).parent / "models" / "face_landmarker.task"

options = mp.tasks.vision.FaceLandmarkerOptions(
    base_options=mp.tasks.BaseOptions(
        model_asset_path=str(MODEL)
    ),
    running_mode=mp.tasks.vision.RunningMode.VIDEO,
    output_face_blendshapes=True,
    num_faces=1
)

camera = cv2.VideoCapture(0)
camera.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
camera.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)

if not camera.isOpened():
    raise RuntimeError("Could not open webcam")

start = time.monotonic()
last_timestamp = -1

try:
    with mp.tasks.vision.FaceLandmarker.create_from_options(options) as recognizer:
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

            result = recognizer.detect_for_video(image, timestamp)

            label = "No face detected"

            if result.face_blendshapes:
                blendshapes = {
                    category.category_name: category.score
                    for category in result.face_blendshapes[0]
                }

                brow_down = (
                    blendshapes.get("browDownLeft", 0) +
                    blendshapes.get("browDownRight", 0)
                ) / 2

                mouth_press = (
                    blendshapes.get("mouthPressLeft", 0) +
                    blendshapes.get("mouthPressRight", 0)
                ) / 2

                mouth_frown = (
                    blendshapes.get("mouthFrownLeft", 0) +
                    blendshapes.get("mouthFrownRight", 0)
                ) / 2

                smile = (
                    blendshapes.get("mouthSmileLeft", 0) +
                    blendshapes.get("mouthSmileRight", 0)
                ) / 2

                mouth_open = blendshapes.get("jawOpen", 0)
                eyebrows = blendshapes.get("browInnerUp", 0)

                label = "Neutral"

                if smile > 0.5:
                    label = "Smiling"
                elif brow_down > 0.45 :
                # and (
                #     mouth_press > 0.25 or mouth_frown > 0.25
                # ):
                    label = "Angry Expression"
                elif mouth_open > 0.5:
                    label = "Mouth Open"
                elif eyebrows > 0.5:
                    label = "Eyebrows Raised"

                # Show scores for debugging
                cv2.putText(
                    frame,
                    f"Smile: {smile:.2f}",
                    (20, 80),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.6, (255, 255, 255), 2
                )

                cv2.putText(
                    frame,
                    f"Mouth: {mouth_open:.2f}",
                    (20, 110),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.6, (255, 255, 255), 2
                )

                cv2.putText(
                    frame,
                    f"Eyebrows: {eyebrows:.2f}",
                    (20, 140),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.6, (255, 255, 255), 2
                )

                cv2.putText(
                    frame,
                    f"Brow Down: {brow_down:.2f}",
                    (20, 170),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.6, (255, 255, 255), 2
                )

                cv2.putText(
                    frame,
                    f"Mouth Press: {mouth_press:.2f}",
                    (20, 200),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.6, (255, 255, 255), 2
                )

                cv2.putText(
                    frame,
                    f"Mouth Frown: {mouth_frown:.2f}",
                    (20, 230),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.6, (255, 255, 255), 2
                )

            cv2.putText(
                frame, label, (20, 40),
                cv2.FONT_HERSHEY_SIMPLEX, 0.8,
                (0, 255, 0), 2
            )

            cv2.imshow("Face Detection", frame)

            if cv2.waitKey(1) & 0xFF == ord("q"):
                break
finally:
    camera.release()
    cv2.destroyAllWindows()

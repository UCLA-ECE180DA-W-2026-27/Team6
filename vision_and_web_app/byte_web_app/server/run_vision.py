"""Run the Byte API with the real camera (tamagotchi-vision).

Run it with tamagotchi-vision's Python, which has OpenCV and MediaPipe
(install the server's requirements into it once, see the README):

    ..\\..\\tamagotchi-vision\\.venv\\Scripts\\python run_vision.py
    ... run_vision.py --camera 1 --port 8080

People, expressions, relationships and mood come from the camera. Fullness,
energy and battery are fixed placeholders. Don't run vision.py at the same
time: both use the webcam and both write face_memory/faces.json.
"""

import argparse
import os
import sys
from pathlib import Path

import uvicorn

DEFAULT_VISION_DIR = Path(__file__).resolve().parents[2] / "tamagotchi-vision"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--camera", type=int, default=0, help="webcam index")
    parser.add_argument(
        "--vision-dir",
        type=Path,
        default=Path(os.environ.get("BYTE_VISION_DIR", DEFAULT_VISION_DIR)),
        help="the tamagotchi-vision folder (or set BYTE_VISION_DIR)",
    )
    parser.add_argument(
        "--no-mirror",
        action="store_true",
        help="don't flip the image (LEFT/RIGHT from the camera's view, not the person's)",
    )
    args = parser.parse_args()

    vision_dir = args.vision_dir.resolve()
    if not (vision_dir / "camera_module.py").exists():
        sys.exit(f"camera_module.py not found in {vision_dir} (use --vision-dir)")
    sys.path.insert(0, str(vision_dir))

    try:
        from camera_module import CameraModule
    except ImportError as exc:
        sys.exit(
            f"Couldn't load the camera module ({exc}).\n"
            "Run this with tamagotchi-vision's Python: "
            "..\\..\\tamagotchi-vision\\.venv\\Scripts\\python run_vision.py"
        )

    from byte_server.app import create_app
    from byte_server.vision_robot import VisionRobot

    camera = CameraModule(camera_index=args.camera, mirror=not args.no_mirror)
    robot = VisionRobot(
        camera,
        relationships_path=vision_dir / "face_memory" / "relationships.json",
    )
    uvicorn.run(create_app(robot), host=args.host, port=args.port)


if __name__ == "__main__":
    main()

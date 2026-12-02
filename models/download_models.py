#!/usr/bin/env python3
"""Downloads the vision models Byte needs into this folder (~50 MB). Works on Windows, macOS and Linux.

    python models/download_models.py

Same files as download_models.sh. Files that are already here are skipped.
"""
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
MODELS = {
    "face_detection_yunet_2023mar.onnx":
        "https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx",
    "face_recognition_sface_2021dec.onnx":
        "https://github.com/opencv/opencv_zoo/raw/main/models/face_recognition_sface/face_recognition_sface_2021dec.onnx",
    "face_landmarker.task":
        "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task",
    "gesture_recognizer.task":
        "https://storage.googleapis.com/mediapipe-models/gesture_recognizer/gesture_recognizer/float16/1/gesture_recognizer.task",
    # only needed for extras/robot_map.py (general object mapping):
    # "efficientdet_lite0.tflite":
    #     "https://storage.googleapis.com/mediapipe-models/object_detector/efficientdet_lite0/int8/1/efficientdet_lite0.tflite",
}


def get(name, url):
    dest = HERE / name
    if dest.exists() and dest.stat().st_size > 0:
        print(f"have {name}")
        return
    print(f"downloading {name} ...", flush=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    with urllib.request.urlopen(url, timeout=60) as r, open(tmp, "wb") as f:
        while True:
            chunk = r.read(1 << 16)
            if not chunk:
                break
            f.write(chunk)
    tmp.replace(dest)
    print(f"  {dest.stat().st_size / 1e6:.1f} MB")


def main():
    failed = []
    for name, url in MODELS.items():
        try:
            get(name, url)
        except Exception as e:
            print(f"  FAILED {name}: {e}")
            failed.append(name)
    if failed:
        sys.exit(f"Couldn't download: {', '.join(failed)}")
    print("All models ready in", HERE)


if __name__ == "__main__":
    main()

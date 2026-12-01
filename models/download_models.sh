#!/usr/bin/env bash
# Downloads the vision models Byte needs into this folder (~50 MB). Run once:  bash models/download_models.sh
set -e
cd "$(dirname "$0")"
get() { [ -s "$1" ] && echo "have $1" || { echo "downloading $1"; wget -q --show-progress -O "$1" "$2"; }; }
get face_detection_yunet_2023mar.onnx  https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx
get face_recognition_sface_2021dec.onnx https://github.com/opencv/opencv_zoo/raw/main/models/face_recognition_sface/face_recognition_sface_2021dec.onnx
get face_landmarker.task    https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task
get gesture_recognizer.task https://storage.googleapis.com/mediapipe-models/gesture_recognizer/gesture_recognizer/float16/1/gesture_recognizer.task
# only needed for extras/robot_map.py (general object mapping):
# get efficientdet_lite0.tflite https://storage.googleapis.com/mediapipe-models/object_detector/efficientdet_lite0/int8/1/efficientdet_lite0.tflite
ls -lh

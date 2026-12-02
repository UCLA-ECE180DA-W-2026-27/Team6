"""
Byte's camera: Picamera2 (Arducam OV5647) on the Pi, USB webcam anywhere else.

read() returns (ok, frame) with frame = 640x480 BGR uint8 (Picamera2's "RGB888" is BGR in memory,
which is what OpenCV expects). cv2 is imported only for the USB-webcam fallback, so the Pi body
server (body_server.py) can use this class without OpenCV installed.
"""
import time

import geometry as geo


class Camera:
    def __init__(self):
        self.picam = self.cap = None
        try:
            from picamera2 import Picamera2
            self.picam = Picamera2()
            main = {"format": "RGB888", "size": (geo.FRAME_W, geo.FRAME_H)}
            try:
                self.picam.configure(self.picam.create_preview_configuration(main=main, raw={"size": (1296, 972)}))
            except Exception:
                self.picam.configure(self.picam.create_preview_configuration(main=main))
            self.picam.start()
            time.sleep(1.0)
            print("Camera: Picamera2")
        except Exception as e:
            print(f"Picamera2 unavailable ({e}); trying USB webcam")
            if self.picam is not None:
                try:
                    self.picam.close()
                except Exception:
                    pass
            self.picam = None
            import cv2
            self.cap = cv2.VideoCapture(0)
            self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, geo.FRAME_W)
            self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, geo.FRAME_H)
            if not self.cap.isOpened():
                raise RuntimeError("no camera found")

    def read(self):
        if self.picam is not None:
            return True, self.picam.capture_array()
        import cv2
        ok, f = self.cap.read()
        if ok and f.shape[:2] != (geo.FRAME_H, geo.FRAME_W):
            f = cv2.resize(f, (geo.FRAME_W, geo.FRAME_H))
        return ok, f

    def release(self):
        if self.picam is not None:
            self.picam.stop(); self.picam.close()
        if self.cap is not None:
            self.cap.release()

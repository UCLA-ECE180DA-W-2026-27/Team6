#!/usr/bin/env python3
"""
Byte's animated eyes on the 320x480 SPI display (Pi port of Display.c).

Wiring (Pi pins): 3.3V 17, 5V 4, GND 20, LCD_RS/DC 18 (GPIO24), LCD_SI 19 (MOSI), RST 22 (GPIO25),
                  LCD_SCK 23 (SCLK), LCD_CS 24 (CE0)      ->  needs SPI on: sudo raspi-config -> SPI

  python3 eyes.py --probe     find which protocol your display speaks (watch the screen)
  python3 eyes.py             idle animation (blinks, looks around)
  python3 eyes.py --moods     cycle through all moods

Same look as Display.c: lilac eyes, dark purple pupils, white highlight, rotated 90 deg, stacked.
"""
import math
import random
import sys
import threading
import time

import numpy as np

# ---------------- display settings ----------------
DISPLAY_MODE = "16bit"     # "8bit565" (your Pico code) | "16bit" (ILI9486 / Waveshare 3.5" RPi LCD) | "8bit666" (ILI9488)
SPI_HZ = 16_000_000        # drop to 8_000_000 if you see garbage
MADCTL = 0x00              # orientation byte (Display.c used 0x00)
DC_PIN, RST_PIN = 24, 25
SPI_BUS, SPI_DEV = 0, 0    # SPI0, CE0 (pin 24)

W, H = 320, 480            # screen width x height (portrait, like Display.c)

# ---------------- look (from Display.c) ----------------
COLOR_BG = 0x0000
COLOR_EYE_MAIN = 0xF51E    # lilac
COLOR_PUPIL = 0x8816       # dark purple
COLOR_WHITE = 0xFFFF

EYE_W, EYE_H = 200, 150
EYE_X = W // 2 - EYE_W // 2               # 60
EYES = [  # (box y, pupil base, highlight)  - exact positions from Display.c
    {"y": 120 - EYE_H // 2, "pupil": (150, 50), "hl": (60, 90), "inner_at_high_v": True},
    {"y": 360 - EYE_H // 2, "pupil": (150, 90), "hl": (60, 60), "inner_at_high_v": False},
]
FACE_UP_IS_LEFT = True     # the face's "up" is toward x = 0 on the screen (flip if moods look upside down)

MOODS = ["neutral", "happy", "excited", "sad", "angry", "scared", "curious", "sleepy"]
SOUND_TO_MOOD = {"happy_bark": "happy", "excited_bark": "excited", "sad_whine": "sad",
                 "angry_growl": "angry", "scared_whimper": "scared", "curious_huff": "curious",
                 "sleepy_yawn": "sleepy"}


# ---------------- low level: three ways these controllers talk SPI ----------------
class Panel:
    def __init__(self, mode=None, hz=None):
        import spidev
        from gpiozero import DigitalOutputDevice
        self.mode = mode or DISPLAY_MODE
        self.spi = spidev.SpiDev()
        self.spi.open(SPI_BUS, SPI_DEV)
        self.spi.max_speed_hz = hz or SPI_HZ
        self.spi.mode = 0
        self.dc = DigitalOutputDevice(DC_PIN)
        self.rst = DigitalOutputDevice(RST_PIN, initial_value=True)
        self.init()

    def _w(self, data):
        self.spi.writebytes2(data)

    def cmd(self, c, *params):
        self.dc.off()
        self._w(bytes([0x00, c]) if self.mode == "16bit" else bytes([c]))
        if params:
            self.dc.on()
            if self.mode == "16bit":
                self._w(bytes(b for p in params for b in (0x00, p)))
            else:
                self._w(bytes(params))

    def init(self):
        self.rst.on(); time.sleep(0.01)
        self.rst.off(); time.sleep(0.02)
        self.rst.on(); time.sleep(0.12)
        if self.mode == "16bit":           # ILI9486 (fbtft "waveshare35a"-style init)
            self.cmd(0xB0, 0x00)
            self.cmd(0x11); time.sleep(0.25)
            self.cmd(0x3A, 0x55)
            self.cmd(0xC2, 0x44)
            self.cmd(0xC5, 0x00, 0x00, 0x00, 0x00)
            self.cmd(0xE0, 0x0F, 0x1F, 0x1C, 0x0C, 0x0F, 0x08, 0x48, 0x98, 0x37, 0x0A, 0x13, 0x04, 0x11, 0x0D, 0x00)
            self.cmd(0xE1, 0x0F, 0x32, 0x2E, 0x0B, 0x0D, 0x05, 0x47, 0x75, 0x37, 0x06, 0x10, 0x03, 0x24, 0x20, 0x00)
            self.cmd(0xE2, 0x0F, 0x32, 0x2E, 0x0B, 0x0D, 0x05, 0x47, 0x75, 0x37, 0x06, 0x10, 0x03, 0x24, 0x20, 0x00)
            self.cmd(0x36, MADCTL)
            self.cmd(0x11); time.sleep(0.12)
            self.cmd(0x29); time.sleep(0.02)
        else:                              # exactly Display.c's lcd_init (0x3A = 0x55 or 0x66)
            self.cmd(0x01); time.sleep(0.15)
            self.cmd(0x11); time.sleep(0.12)
            self.cmd(0x36, MADCTL)
            self.cmd(0x3A, 0x66 if self.mode == "8bit666" else 0x55)
            self.cmd(0x29); time.sleep(0.01)

    def blit(self, x, y, img):
        """img: (h, w) uint16 RGB565 array, drawn with its top-left at (x, y)."""
        h, w = img.shape
        self.cmd(0x2A, x >> 8, x & 0xFF, (x + w - 1) >> 8, (x + w - 1) & 0xFF)
        self.cmd(0x2B, y >> 8, y & 0xFF, (y + h - 1) >> 8, (y + h - 1) & 0xFF)
        self.cmd(0x2C)
        self.dc.on()
        self._w(to_bytes(img, self.mode))

    def fill(self, color):
        self.blit(0, 0, np.full((H, W), color, np.uint16))

    def close(self):
        self.spi.close()
        self.dc.close()
        self.rst.close()


def to_bytes(img, mode):
    if mode == "8bit666":                  # 3 bytes per pixel, 6 bits each in the top bits
        r = ((img >> 11) & 0x1F).astype(np.uint8) << 3
        g = ((img >> 5) & 0x3F).astype(np.uint8) << 2
        b = (img & 0x1F).astype(np.uint8) << 3
        return np.dstack([r, g, b]).tobytes()
    return img.astype(">u2").tobytes()     # RGB565, high byte first


# ---------------- drawing (numpy, same shapes as Display.c) ----------------
def round_rect_mask(w, h, r):
    yy, xx = np.mgrid[0:h, 0:w]
    r = min(r, w // 2, h // 2)
    cx = np.clip(xx, r, w - 1 - r)
    cy = np.clip(yy, r, h - 1 - r)
    return (xx - cx) ** 2 + (yy - cy) ** 2 <= r * r


def circle_mask(w, h, cx, cy, r):
    yy, xx = np.mgrid[0:h, 0:w]
    return (xx - cx) ** 2 + (yy - cy) ** 2 <= r * r


BASE_MASK = round_rect_mask(EYE_W, EYE_H, 80)


def render_eye(i, mood="neutral", look=(0.0, 0.0), blink=0.0):
    """One eye box (EYE_H rows x EYE_W cols) in screen coordinates.
    look = (along face-horizontal, along face-vertical) in -1..1;  blink 0 = open, 1 = closed."""
    e = EYES[i]
    img = np.full((EYE_H, EYE_W), COLOR_BG, np.uint16)
    if blink >= 1.0:                       # Display.c's closed eye: a lid line across the middle
        bar = np.zeros_like(BASE_MASK)
        x0 = EYE_W // 2 - 5
        bar[:, x0:x0 + 10] = round_rect_mask(10, EYE_H, 5)
        img[bar] = COLOR_EYE_MAIN
        return img
    img[BASE_MASK] = COLOR_EYE_MAIN
    pr = {"excited": 40, "scared": 18, "curious": 34}.get(mood, 30)
    px = e["pupil"][0] + look[1] * 25 * (-1 if FACE_UP_IS_LEFT else 1)
    py = e["pupil"][1] + look[0] * 30
    img[circle_mask(EYE_W, EYE_H, px, py, pr) & BASE_MASK] = COLOR_PUPIL
    hr = 48 if mood == "excited" else 40
    img[circle_mask(EYE_W, EYE_H, *e["hl"], hr) & BASE_MASK] = COLOR_WHITE
    if mood == "excited":                  # extra sparkle
        img[circle_mask(EYE_W, EYE_H, e["hl"][0] + 70, e["hl"][1] - 25 * (1 if i == 0 else -1), 14) & BASE_MASK] = COLOR_WHITE

    # face coordinates: u = 0 top .. 1 bottom of the eye, v = 0 outer .. 1 inner corner
    yy, xx = np.mgrid[0:EYE_H, 0:EYE_W]
    u = xx / (EYE_W - 1)
    if not FACE_UP_IS_LEFT:
        u = 1 - u
    v = yy / (EYE_H - 1)
    if not e["inner_at_high_v"]:
        v = 1 - v
    lid = np.zeros_like(BASE_MASK)
    if mood == "happy":                    # ^ ^  (bottom of the eye covered by an arch)
        lid = u > 0.42 + 0.28 * (1 - (2 * v - 1) ** 2)
    elif mood == "sad":                    # outer corners droop
        lid = u < 0.10 + 0.40 * (1 - v)
    elif mood == "angry":                  # inner corners pulled down
        lid = u < 0.10 + 0.45 * v
    elif mood == "sleepy":
        lid = u < 0.50
    elif mood == "curious" and i == 1:     # one eyebrow down = quizzical
        lid = u < 0.30
    if blink > 0:                          # closing: lid sweeps down from the top
        lid = lid | (u < blink * 0.55)
    img[lid] = COLOR_BG
    edge = lid & ~np.roll(lid, -1 if FACE_UP_IS_LEFT else 1, axis=1) & BASE_MASK
    if mood in ("sleepy", "sad", "angry") or blink > 0:
        img[np.roll(edge, 1, axis=1) | edge] = COLOR_EYE_MAIN   # thin lid line
    return img


def render_screen(mood="neutral", look=(0.0, 0.0), blink=0.0):
    scr = np.full((H, W), COLOR_BG, np.uint16)
    for i, e in enumerate(EYES):
        scr[e["y"]:e["y"] + EYE_H, EYE_X:EYE_X + EYE_W] = render_eye(i, mood, look, blink)
    return scr


# ---------------- animation thread ----------------
class Eyes(threading.Thread):
    """Runs the idle animation; set_mood() changes the expression (returns to neutral after a while)."""
    FPS = 12

    def __init__(self, panel):
        super().__init__(daemon=True)
        self.p = panel
        self.mood, self.mood_until = "neutral", 0.0
        self.running = True
        self.last = [None, None]

    def current(self):
        return self.mood if time.monotonic() < self.mood_until else "neutral"

    def set_mood(self, mood, hold_s=8.0):
        if mood in MOODS:
            self.mood, self.mood_until = mood, time.monotonic() + hold_s

    def mood_from_sound(self, sound):
        if sound in SOUND_TO_MOOD:
            self.set_mood(SOUND_TO_MOOD[sound])

    def _draw(self, mood, look, blink):
        for i, e in enumerate(EYES):
            img = render_eye(i, mood, look, blink)
            if self.last[i] is None or not np.array_equal(img, self.last[i]):   # only send what changed
                self.p.blit(EYE_X, e["y"], img)
                self.last[i] = img

    def run(self):
        self.p.fill(COLOR_BG)
        look, target = np.zeros(2), np.zeros(2)
        next_look = time.monotonic() + 1.5
        next_blink = time.monotonic() + random.uniform(3, 6)
        while self.running:
            t = time.monotonic()
            mood = self.mood if t < self.mood_until else "neutral"
            if t > next_look:                                  # glance somewhere new
                target = np.array([random.uniform(-1, 1), random.uniform(-0.6, 0.6)])
                if random.random() < 0.3:
                    target[:] = 0
                next_look = t + random.uniform(1.2, 3.5)
            look += (target - look) * 0.35
            if abs(look - target).max() < 0.05:
                look = target.copy()
            blink = 0.0
            if t > next_blink:                                 # blink: close, hold, open
                for b in (0.5, 1.0, 1.0, 0.5):
                    self._draw(mood, look, b)
                    time.sleep(0.04)
                next_blink = t + random.uniform(2.5, 6.0)
                if random.random() < 0.2:
                    next_blink = t + 0.35                      # sometimes a double blink
            self._draw(mood, look, blink)
            time.sleep(1.0 / self.FPS)

    def stop(self):
        self.running = False


def start_eyes():
    """For robodog/gui: returns an Eyes thread or None if the display isn't available."""
    try:
        e = Eyes(Panel())
        e.start()
        print(f"[eyes] display running ({DISPLAY_MODE})")
        return e
    except Exception as ex:
        print(f"[eyes] off ({ex})")
        return None


# ---------------- command line ----------------
def probe():
    print("Watch the screen. For each mode it shows RED, GREEN, BLUE, then a white square in one corner.")
    for mode in ("8bit565", "16bit", "8bit666"):
        print(f"\n--- trying mode '{mode}' ---")
        try:
            p = Panel(mode, hz=8_000_000)
        except Exception as e:
            print(f"  could not open the display: {e}")
            return
        for name, c in (("RED", 0xF800), ("GREEN", 0x07E0), ("BLUE", 0x001F)):
            print(f"  {name}")
            p.fill(c)
            time.sleep(1.0)
        p.fill(COLOR_BG)
        p.blit(0, 0, np.full((60, 60), COLOR_WHITE, np.uint16))
        print("  white square = top-left corner (x=0, y=0)")
        time.sleep(2.0)
        p.close()
    print("\nWhich mode showed clean red, green and blue? Set DISPLAY_MODE at the top of eyes.py to it.")


if __name__ == "__main__":
    if "--probe" in sys.argv:
        probe()
        sys.exit()
    eyes = Eyes(Panel())
    eyes.start()
    try:
        if "--moods" in sys.argv:
            while True:
                for m in MOODS:
                    print(m)
                    eyes.set_mood(m, 3.0)
                    time.sleep(3.0)
        else:
            print("Idle animation running. Ctrl+C to stop.")
            while True:
                time.sleep(1)
    except KeyboardInterrupt:
        eyes.stop()

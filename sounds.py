"""
Byte's voice: emotional dog sounds.

The brain picks one name from SOUNDS; play(name) plays sounds/<name>.wav without blocking.
The WAVs are synthesized the first time. Want real dog sounds? Drop your own
sounds/<name>.wav (any sample rate, mono or stereo) in place and they're used instead.
"""
import shutil
import subprocess
import threading
import time
import wave
from pathlib import Path

import numpy as np

SOUNDS = ["happy_bark", "excited_bark", "sad_whine", "angry_growl",
          "scared_whimper", "curious_huff", "sleepy_yawn", "none"]
SR = 22050
VOLUME = 0.8                 # 0..1
SOUND_DIR = Path(__file__).parent / "sounds"
# target loudness (RMS): sad/sleepy/scared sounds are softer than barks
LOUDNESS = {"happy_bark": 0.20, "excited_bark": 0.22, "angry_growl": 0.20, "curious_huff": 0.17,
            "sad_whine": 0.11, "scared_whimper": 0.10, "sleepy_yawn": 0.10}


# ---------------- synthesis ----------------
def _t(d):
    return np.arange(int(d * SR)) / SR


def _harm(f, n=8, tilt=0.9):
    """Harmonic-rich tone following frequency track f (Hz, per sample)."""
    ph = 2 * np.pi * np.cumsum(f) / SR
    return sum(np.sin(k * ph) / k ** tilt for k in range(1, n + 1))


def _noise(n, rng, smooth=3):
    x = rng.normal(0, 1, n)
    return np.convolve(x, np.ones(smooth) / smooth, mode="same")


def _env(n, attack=0.008, decay=6.0):
    t = np.arange(n) / SR
    return np.minimum(1, t / attack) * np.exp(-decay * t)


def _bark(d, f0, f1, rng, noise=0.35, tilt=0.8, decay=9.0):
    t = _t(d)
    f = f0 + (f1 - f0) * (t / d) ** 0.6
    s = _harm(f, 10, tilt) + noise * _noise(len(t), rng) * 3
    return s * _env(len(t), 0.006, decay)


def _gap(d):
    return np.zeros(int(d * SR))


def synth(name, seed=0):
    rng = np.random.default_rng(seed)
    if name == "happy_bark":
        s = np.concatenate([_bark(0.13, 820, 600, rng), _gap(0.09), _bark(0.15, 860, 620, rng)])
    elif name == "excited_bark":
        parts = []
        for i in range(3):
            parts += [_bark(0.10, 980 + 40 * i, 720, rng, noise=0.3, decay=12), _gap(0.06)]
        s = np.concatenate(parts) * 1.1
    elif name == "sad_whine":
        t = _t(1.1)
        f = 900 - 220 * t + 120 * t ** 2 + 25 * np.sin(2 * np.pi * 6 * t)
        s = _harm(f, 4, 1.5) * np.minimum(1, t / 0.15) * np.minimum(1, (t[-1] - t) / 0.3) * 0.55
    elif name == "angry_growl":
        t = _t(1.0)
        f = 95 + 8 * np.sin(2 * np.pi * 3 * t)
        rough = 0.6 + 0.4 * np.sign(np.sin(2 * np.pi * 28 * t + rng.uniform(0, 6)))
        g = (_harm(f, 14, 0.6) + 0.8 * _noise(len(t), rng, 5) * 3) * rough
        g *= np.minimum(1, t / 0.08) * np.minimum(1, (t[-1] - t) / 0.1) * 0.7
        s = np.concatenate([g, _bark(0.18, 330, 230, rng, noise=0.5, tilt=0.6, decay=7)])
    elif name == "scared_whimper":
        parts = []
        for i in range(3):
            t = _t(0.22)
            f = 1250 - 400 * (t / 0.22) - 40 * i
            parts += [_harm(f, 3, 1.6) * np.sin(np.pi * t / 0.22) ** 1.5 * 0.45, _gap(0.12)]
        s = np.concatenate(parts)
    elif name == "curious_huff":
        t = _t(0.24)
        f = 430 + 260 * (t / 0.24) ** 2                     # pitch goes UP at the end, like "rruff?"
        s = (_harm(f, 9, 0.8) + 0.6 * _noise(len(t), rng) * 3) * _env(len(t), 0.01, 4.0)
    elif name == "sleepy_yawn":
        t = _t(1.3)
        f = 520 - 290 * (t / 1.3)
        s = (_harm(f, 5, 1.3) + 0.5 * _noise(len(t), rng, 9) * 3) * np.sin(np.pi * t / 1.3) * 0.5
    else:
        return np.zeros(1)
    s = s / (np.sqrt(np.mean(s ** 2)) + 1e-9) * LOUDNESS.get(name, 0.18)   # even out loudness
    peak = np.max(np.abs(s))
    if peak > 0.95:
        s *= 0.95 / peak
    return s.astype(np.float32)


def write_wav(path, data, sr=SR):
    pcm = (np.clip(data, -1, 1) * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr)
        w.writeframes(pcm.tobytes())


def read_wav(path):
    with wave.open(str(path), "rb") as w:
        sr, ch, sw, n = w.getframerate(), w.getnchannels(), w.getsampwidth(), w.getnframes()
        raw = w.readframes(n)
    dt = {1: np.uint8, 2: np.int16, 4: np.int32}[sw]
    x = np.frombuffer(raw, dt).astype(np.float32)
    x = (x - 128) / 128 if sw == 1 else x / float(np.iinfo(dt).max)
    if ch > 1:
        x = x.reshape(-1, ch).mean(axis=1)
    return x, sr


def ensure_sounds(folder=SOUND_DIR):
    folder.mkdir(exist_ok=True)
    for i, name in enumerate(SOUNDS):
        if name != "none" and not (folder / f"{name}.wav").exists():
            write_wav(folder / f"{name}.wav", synth(name, seed=i))


# ---------------- playback ----------------
def _find_speaker(sd):
    try:
        for idx, dev in enumerate(sd.query_devices()):
            name = dev["name"].lower()
            if ("seeed" in name or "wm8960" in name) and dev["max_output_channels"] >= 1:
                return idx
    except Exception:
        pass
    return None                   # system default output


class SoundPlayer:
    """Non-blocking. busy_until lets the microphone ignore Byte's own barks."""

    def __init__(self, folder=SOUND_DIR):
        ensure_sounds(folder)
        self.clips = {}
        for name in SOUNDS:
            p = folder / f"{name}.wav"
            if p.exists():
                self.clips[name] = (p,) + read_wav(p)
        self.busy_until = 0.0
        self.lock = threading.Lock()
        self.sd = None
        self.dev = None
        try:
            import sounddevice as sd
            self.sd = sd
            self.dev = _find_speaker(sd)
        except Exception as e:
            print(f"[sound] sounddevice unavailable ({e}); trying aplay")
        self.aplay = shutil.which("aplay")
        if self.sd is None and self.aplay is None:
            print("[sound] no audio output found: sounds will only be printed")

    def play(self, name):
        if name not in self.clips:
            return
        path, data, sr = self.clips[name]
        dur = len(data) / sr
        with self.lock:
            self.busy_until = time.monotonic() + dur + 0.5
        try:
            if self.sd is not None:
                self.sd.play(data * VOLUME, sr, device=self.dev)
                return
        except Exception as e:
            print(f"[sound] playback failed ({e})")
            self.sd = None
        if self.aplay:
            subprocess.Popen([self.aplay, "-q", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def is_busy(self):
        return time.monotonic() < self.busy_until


if __name__ == "__main__":
    # python3 sounds.py  -> plays every sound once so you can hear them
    p = SoundPlayer()
    for n in SOUNDS[:-1]:
        print(n)
        p.play(n)
        time.sleep(len(p.clips[n][1]) / p.clips[n][2] + 0.6)

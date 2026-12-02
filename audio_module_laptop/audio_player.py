"""
Laptop version of audio_module/audio_player.py: the same 3 clips and play functions,
on the laptop's speaker instead of the ReSpeaker. Playback itself is the team's play_audio().

LaptopPlayer gives Byte the same interface as sounds.SoundPlayer (play, is_busy).
"""
import os
import sys
import threading
import time
import wave
import zipfile
from pathlib import Path

import sounddevice as sd

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))            # so "python audio_module_laptop/x.py" works

from audio_module import audio_player as team  # noqa: E402

NEUTRAL_BARK = team.NEUTRAL_BARK
HAPPY_BARK = team.HAPPY_BARK
SAD_WHIMPER = team.SAD_WHIMPER
CLIPS = (NEUTRAL_BARK, HAPPY_BARK, SAD_WHIMPER)
ARCHIVE = team.AUDIO_DIR / "audio_assets.zip"

# Byte's brain sounds -> the team's clips
CLIP_FOR_SOUND = {
    "happy_bark": HAPPY_BARK, "excited_bark": HAPPY_BARK,
    "sad_whine": SAD_WHIMPER, "scared_whimper": SAD_WHIMPER, "sleepy_yawn": SAD_WHIMPER,
    "angry_growl": NEUTRAL_BARK, "curious_huff": NEUTRAL_BARK,
}
MUTE_TAIL_S = 1.5      # the mic checks "is Byte barking?" only after silence + transcription


def ensure_clips(clips=CLIPS, archive=ARCHIVE):
    """Unzip any missing clip (like 'make', which Windows doesn't have). Never overwrites."""
    missing = [Path(c) for c in clips if not Path(c).exists()]
    if missing:
        with zipfile.ZipFile(archive) as z:
            for clip in missing:
                z.extract(clip.name, clip.parent)


def find_laptop_output():
    """BYTE_SPEAKER (a device number) if set, else the system default output."""
    choice = os.environ.get("BYTE_SPEAKER")
    idx = int(choice) if choice else sd.default.device[1]
    if idx is None or idx < 0 or sd.query_devices(idx)["max_output_channels"] < 1:
        raise RuntimeError("No speaker found. Set BYTE_SPEAKER to a number from: python -m sounddevice")
    return idx


def play_audio(filepath, device_id=None) -> int:
    """Play one PCM WAV file synchronously; return 0 after playback completes."""
    if device_id is None:
        device_id = find_laptop_output()
    return team.play_audio(filepath, device_id=device_id)


def play_wav(filepath, device_id=None) -> int:
    """Backward-compatible alias for :func:`play_audio`."""
    return play_audio(filepath, device_id=device_id)


def play_bark(filepath, device_id=None) -> int:
    """Play one dog-bark WAV clip."""
    return play_audio(filepath, device_id=device_id)


class LaptopPlayer:
    """Non-blocking. A sound asked for while another is playing is dropped."""

    def __init__(self, device_id=None):
        ensure_clips()
        self.dev = find_laptop_output() if device_id is None else device_id
        self.busy_until = 0.0
        self.lock = threading.Lock()
        self.thread = None

    def play(self, name):
        clip = CLIP_FOR_SOUND.get(name)
        if clip is None:
            return
        with self.lock:
            if self.thread is not None and self.thread.is_alive():
                return
            self.thread = threading.Thread(target=self._play, args=(clip,), daemon=True)
            try:
                with wave.open(str(clip), "rb") as w:
                    dur = w.getnframes() / w.getframerate()
            except Exception as e:
                print(f"[sound] can't read {clip.name} ({e})")
                return
            self.busy_until = time.monotonic() + dur + MUTE_TAIL_S
            self.thread.start()

    def _play(self, clip):
        try:
            play_audio(clip, device_id=self.dev)
        except Exception as e:
            print(f"[sound] playback failed ({e})")

    def is_busy(self):
        return time.monotonic() < self.busy_until


def main():
    ensure_clips()
    dev_id = find_laptop_output()
    for clip in CLIPS:
        print(f"Playing '{clip.name}' on laptop speaker (device #{dev_id})...")
        play_audio(clip, device_id=dev_id)
    print("All audio clips played.")


if __name__ == "__main__":
    main()

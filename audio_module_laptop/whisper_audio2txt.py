"""
Laptop version of audio_module/whisper_audio2txt.py. Speech-to-text is the team's
transcribe_sentences() (same Silero VAD model and Whisper settings); only the mic differs.
"""
import os
import sys
from pathlib import Path

import sounddevice as sd

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from audio_module.whisper_audio2txt import transcribe_sentences  # noqa: E402,F401


def find_laptop_mic():
    """BYTE_MIC (a device number) if set, else the system default input."""
    choice = os.environ.get("BYTE_MIC")
    idx = int(choice) if choice else sd.default.device[0]
    if idx is None or idx < 0 or sd.query_devices(idx)["max_input_channels"] < 1:
        raise RuntimeError("No microphone found. Set BYTE_MIC to a number from: python -m sounddevice")
    return idx


def main():
    device_id = find_laptop_mic()
    print(f"Listening on laptop mic (device #{device_id})...")
    try:
        for sentence in transcribe_sentences(device=device_id, channels=1):
            print(f"> {sentence}")
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()

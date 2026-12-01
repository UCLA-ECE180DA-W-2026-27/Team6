import os
import wave
from pathlib import Path

import numpy as np
import sounddevice as sd


AUDIO_DIR = Path(__file__).resolve().parent
NEUTRAL_BARK = AUDIO_DIR / "277058__kwahmah_02__single-dog-bark.wav"
HAPPY_BARK = AUDIO_DIR / "mixkit-happy-puppy-barks-741-cut.wav"
SAD_WHIMPER = AUDIO_DIR / "mixkit-dog-whimper-sad-466-cut.wav"


def find_respeaker_output():
    for idx, dev in enumerate(sd.query_devices()):
        name = dev["name"].lower()
        if ("seeed" in name or "wm8960" in name) and dev["max_output_channels"] >= 2:
            return idx
    raise RuntimeError("ReSpeaker output not found. Check 'aplay -l'.")


def play_audio(filepath, device_id=None) -> int:
    """Play one PCM WAV file synchronously; return 0 after playback completes."""
    if device_id is None:
        device_id = find_respeaker_output()

    with wave.open(os.fspath(filepath), "rb") as wf:
        sample_rate = wf.getframerate()
        channels = wf.getnchannels()
        sample_width = wf.getsampwidth()
        compression = wf.getcomptype()
        frames = wf.readframes(wf.getnframes())

    if compression != "NONE":
        raise ValueError(f"Unsupported WAV compression: {compression}")
    if channels not in (1, 2):
        raise ValueError(f"Expected mono or stereo WAV, got {channels} channels")

    if sample_width == 1:
        audio = np.frombuffer(frames, dtype=np.uint8)
    elif sample_width == 2:
        audio = np.frombuffer(frames, dtype=np.int16)
    elif sample_width == 3:
        samples = np.frombuffer(frames, dtype=np.uint8).reshape(-1, 3).astype(np.int32)
        audio = samples[:, 0] | (samples[:, 1] << 8) | (samples[:, 2] << 16)
        audio = ((audio ^ 0x800000) - 0x800000) << 8
    elif sample_width == 4:
        audio = np.frombuffer(frames, dtype=np.int32)
    else:
        raise ValueError(f"Unsupported WAV sample width: {sample_width} bytes")

    if channels == 1:
        audio = np.column_stack((audio, audio))
    else:
        audio = audio.reshape(-1, channels)

    sd.play(audio, samplerate=sample_rate, device=device_id)
    sd.wait()
    return 0


def play_wav(filepath, device_id=None) -> int:
    """Backward-compatible alias for :func:`play_audio`."""
    return play_audio(filepath, device_id=device_id)


def play_bark(filepath, device_id=None) -> int:
    """Play one dog-bark WAV clip."""
    return play_audio(filepath, device_id=device_id)


if __name__ == "__main__":
    dev_id = find_respeaker_output()
    for clip in (NEUTRAL_BARK, HAPPY_BARK, SAD_WHIMPER):
        print(f"Playing '{clip.name}' on ReSpeaker (device #{dev_id})...")
        play_audio(clip, device_id=dev_id)
    print("All audio clips played.")
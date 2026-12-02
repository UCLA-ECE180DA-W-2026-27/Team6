import os, sys, tempfile, threading, time, types
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# fake sounddevice: devices 0 = mic, 1 = speaker, 2 = other speaker
sd = types.ModuleType("sounddevice")
DEVS = [{"name": "mic", "max_input_channels": 1, "max_output_channels": 0},
        {"name": "spk", "max_input_channels": 0, "max_output_channels": 2},
        {"name": "spk2", "max_input_channels": 0, "max_output_channels": 2}]
sd.query_devices = lambda i=None: DEVS if i is None else DEVS[i]
sd.default = types.SimpleNamespace(device=[0, 1])
played, gate = [], threading.Event()
sd.play = lambda audio, samplerate, device: played.append((len(audio) / samplerate, device))
sd.wait = lambda: gate.wait(5)
sys.modules["sounddevice"] = sd
stt = types.ModuleType("audio_module.whisper_audio2txt")     # no models needed
stt.transcribe_sentences = lambda **k: iter(())
sys.modules["audio_module.whisper_audio2txt"] = stt

from audio_module_laptop import audio_player as AP
from audio_module_laptop import whisper_audio2txt as W

# unzip into a temp dir, without overwriting
tmp = Path(tempfile.mkdtemp(prefix="byte_test_"))
clips = [tmp / c.name for c in AP.CLIPS]
clips[0].write_bytes(b"keep")
AP.ensure_clips(clips)
assert all(c.exists() for c in clips) and clips[0].read_bytes() == b"keep"

# device choice
os.environ.pop("BYTE_MIC", None); os.environ.pop("BYTE_SPEAKER", None)
assert W.find_laptop_mic() == 0 and AP.find_laptop_output() == 1
os.environ["BYTE_SPEAKER"] = "2"
assert AP.find_laptop_output() == 2
os.environ["BYTE_MIC"] = "1"                                  # a speaker is not a mic
try:
    W.find_laptop_mic(); raise AssertionError("accepted a speaker as the mic")
except RuntimeError:
    pass
del os.environ["BYTE_MIC"], os.environ["BYTE_SPEAKER"]

# every brain sound has a clip
import sounds
assert set(AP.CLIP_FOR_SOUND) == set(sounds.SOUNDS) - {"none"}

# play: non-blocking, drops overlaps, busy for clip + tail
p = AP.LaptopPlayer()
p.play("none"); p.play("nonsense")
assert not played and not p.is_busy()
for name in AP.CLIP_FOR_SOUND:                                # each real clip decodes and plays
    gate.clear()
    t = time.monotonic()
    p.play(name)
    assert time.monotonic() - t < 1.0 and p.is_busy()
    n = len(played)
    p.play("happy_bark")                                      # overlapping: dropped
    gate.set(); p.thread.join(5)
    assert len(played) in (n, n + 1)
    assert p.busy_until - t > AP.MUTE_TAIL_S
assert len(played) == len(AP.CLIP_FOR_SOUND) and all(d == 1 for _, d in played)


def broken(*a, **k):
    raise OSError("speaker unplugged")


sd.play = broken
p.play("sad_whine"); p.thread.join(5)                         # prints, doesn't raise
print("ALL PASSED")

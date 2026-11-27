# Team6 audio module

The audio module listens for speech through a Seeed ReSpeaker-compatible input,
uses Silero VAD to detect utterances, and transcribes them with Faster-Whisper.

## Setup

Use Python and install the Python dependencies:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

On Raspberry Pi/Linux, `sounddevice` also requires the PortAudio system library
and a working audio input device. The script currently expects a ReSpeaker
device with at least two input channels.

## Run

From the repository root:

```bash
python audio_module/whisper_audio2txt.py
```

The Silero VAD model is loaded from beside the script, regardless of the current
working directory. Faster-Whisper downloads its selected speech model the first
time it runs.

Before redistributing the checked-in `silero_vad.onnx` model, verify its source
and redistribution license and retain any required attribution.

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

## Use from another Python program

Import `transcribe_sentences()` to receive each non-empty, silence-delimited
utterance as a string. It listens on the system's default input device by
default; pass `device` and `channels` to select a specific microphone.

```python
from audio_module.whisper_audio2txt import transcribe_sentences

for sentence in transcribe_sentences():
    handle_transcription(sentence)
```

The generator keeps listening until it is closed or interrupted. With a finite
`listen_duration`, it waits for active speech to end (VAD silence) after the
window, up to `max_speech_extension` seconds, which defaults to 10. It then
transcribes any buffered speech and returns. Other optional arguments are
`model_size`, `vad_onnx_path`, `silence_duration`, `pre_speech_pad`,
`initial_prompt`, and `hotwords`.

Run the included example main program from the repository root to listen in
repeating three-second windows, wait for active speech to finish (up to 10
extra seconds), then print each batch of transcriptions:

```bash
python3 audio_module/dummy_main.py
```

Before redistributing the checked-in `silero_vad.onnx` model, verify its source
and redistribution license and retain any required attribution.

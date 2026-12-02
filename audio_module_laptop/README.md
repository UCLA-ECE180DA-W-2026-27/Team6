# Laptop audio (temporary)

Uses the laptop's microphone and speaker while Byte has no audio hardware. It mirrors
`../audio_module` and reuses its speech-to-text, playback code, VAD model and 3 WAV clips,
so **keep that folder**.

## Setup (Windows, in the laptop venv, from the repo folder)

```bat
pip install -r audio_module_laptop\requirements.txt
```

The WAV clips are unzipped from `audio_module\audio_assets.zip` automatically (no `make` needed).
Faster-Whisper downloads its speech model the first time, so do that once with internet access.
Windows must allow microphone access: Settings -> Privacy & security -> Microphone ->
"Let desktop apps access your microphone".

## Run

```bat
python audio_module_laptop\audio_player.py          :: play the 3 clips
python audio_module_laptop\audio_player_tester.py   :: choose a clip
python audio_module_laptop\whisper_audio2txt.py     :: print what it hears
python audio_module_laptop\audio_test_main.py       :: 3 s listening windows
python gui.py --body rp4-langone.local --laptop-audio
```

`--laptop-audio` (or `set BYTE_LAPTOP_AUDIO=1`) turns on the mic and speaker in the dashboard.
Without it Byte behaves as before.

The system default devices are used. To pick others, list them with `python -m sounddevice`
and set `BYTE_MIC` / `BYTE_SPEAKER` to the device number.

## Byte's sounds

| Brain sound | Clip |
|---|---|
| happy_bark, excited_bark | happy puppy barks |
| sad_whine, scared_whimper, sleepy_yawn | sad whimper |
| angry_growl, curious_huff | single bark |

The mic ignores speech while a clip plays and for 1.5 s after. Headphones help if Byte still hears itself.

## Removing it later

Delete this folder and `tests/test_audio_laptop.py`, and remove the `--laptop-audio` lines in `gui.py`.

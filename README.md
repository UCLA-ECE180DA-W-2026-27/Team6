# Byte — local-AI robot dog (Team 6)

Byte is a low-cost robot pet that runs **entirely on a Raspberry Pi 5**: no cloud.
It recognizes people by face, reads their mood and hand gestures, hears what they say,
remembers each person (relationship score + an AI-written character profile), knows where
they are in the room, and reacts with an action, a thought, a bark, and a navigation target.

```
 camera ── faces, identity, mood, gestures, distance ──┐
 microphone ── "sit", "good boy", free talk ───────────┼──► dog_brain (Python rules + local LLM)
 BerryIMU ── where Byte is (3D pose) ──────────────────┘          │
                                                                   ├─► ACTION  (sit, spin, follow, ...)
                                                                   ├─► VOICE   (happy bark, sad whine, ...)
                                                                   ├─► NAV     ("go to Varish, 1.8 m, 20° left")
                                                                   └─► profile updates per person
```

Design rule: **Python owns decisions** (relationships, obedience, which actions are allowed);
the LLM only writes Byte's thoughts and picks from allow-listed actions and sounds, and every
choice is validated before it is used.

---

## Hardware

| Part | Notes |
|---|---|
| Raspberry Pi 5 (8 GB) | runs everything |
| Arducam 5 MP OV5647 | CSI ribbon camera (Picamera2) |
| BerryIMUv3 | LSM6DSL accel/gyro `0x6A`, LIS3MDL mag `0x1C`, BMP388 baro `0x77` (I²C) |
| Keyestudio ReSpeaker 2-Mic Pi HAT | WM8960 codec `0x1A` (I²C), I²S audio, speaker out |
| Dual H-bridge motor driver | AIN1/AIN2 (right motor A), BIN1/BIN2 (left motor B) |
| Tank drivetrain | 2 motors |

### Wiring

The ReSpeaker HAT covers the 40-pin header — use a **GPIO 1-to-2 splitter** or a **stacking
header** to reach the other pins (or the HAT's Grove I²C port for the IMU).

**Motor driver → Pi**

| Driver pin | Pi physical pin | GPIO | |
|---|---|---|---|
| AIN1 | 29 | GPIO5 | right motor (A) |
| AIN2 | 31 | GPIO6 | right motor (A) |
| BIN1 | 16 | GPIO23 | left motor (B) |
| BIN2 | 18 | GPIO24 | left motor (B) |
| GND | 14 | GND | **must also connect to motor battery −** |
| Vcc | — | — | single supply pin → motor battery +; if it has a separate logic VCC → pin 17 (3.3 V) |

Logic: `IN1=0 IN2=0` stop · `IN1=1 IN2=0` forward · `IN1=0 IN2=1` backward. Never power motors from the Pi's 5 V.

**BerryIMUv3 → Pi**: VCC → pin 1 (3.3 V), SDA → pin 3, SCL → pin 5, GND → pin 9.

**ReSpeaker HAT** uses: GPIO2/3 (I²C), GPIO17 (button), GPIO10/11 (LEDs, SPI0),
GPIO18/19/20/21 (I²S), GPIO12/13 (Grove port). Reserved for future SPI screens: GPIO7, 8, 9, 25.

---

## Setup (once)

```bash
# 1. System packages
sudo apt update
sudo apt install -y python3-picamera2 python3-tk python3-pil.imagetk libportaudio2 i2c-tools
sudo raspi-config        # Interface Options → I2C → Yes (and reboot)

# 2. Python environment (system site packages so Picamera2 is visible)
python3 -m venv --system-site-packages ~/dogenv
source ~/dogenv/bin/activate
pip install -r requirements.txt

# 3. Vision models (~50 MB)
bash models/download_models.sh

# 4. Local LLM (Ollama must be installed and running)
ollama pull qwen2.5:0.5b
ollama create robodog -f Modelfile
```

Check the hardware:

```bash
rpicam-hello --list-cameras      # -> ov5647
i2cdetect -y 1                   # -> 1c 6a 77 (IMU), 1a/UU (HAT codec, once its driver is installed)
arecord -l                       # -> seeed / wm8960 (ReSpeaker)
python3 sounds.py                # plays all 7 dog sounds
python3 voice.py --list          # lists audio devices and which mic Byte will use
python3 imu_check.py             # IMU position should stay ~0 while it sits still
```

## Run

```bash
source ~/dogenv/bin/activate
python3 gui.py          # presentation dashboard: camera, 3D map, Byte's mind, people (F11 fullscreen)
python3 robodog.py      # same system, plain OpenCV window + terminal
python3 dog_brain.py    # brain only, type events by hand (no hardware)
```

Keep Byte still for ~2 s at startup while the IMU calibrates.

**Things to type** (dashboard box or terminal):
`name person_1 varish` · `status` · `who` · `alex says sit` · `alex is happy` · `quiet` / `loud` · `help`

**Things to do in front of the camera:** smile, frown, look angry, open your mouth (excited),
close your eyes (tired); thumbs up/down, open palm (= "sit"), point up (= "come"), fist, peace, "I love you" sign.

**Things to say:** "Hey Byte, sit!", "roll over", "come here", "good boy!", "bad dog", or anything else.

---

## Files

| File | What it does |
|---|---|
| `gui.py` | One-window dashboard for demos |
| `robodog.py` | Main program: wires camera, IMU, mic, speaker and brain together; event queue |
| `dog_brain.py` | Byte's brain: people, relationships, obedience, moods, LLM thoughts, sound choice, NAV, profiles |
| `Modelfile` | Ollama personality for Byte (`ollama create robodog -f Modelfile`) |
| `perception.py` | Faces (YuNet), identity (SFace + `face_db.json`), expressions + gestures (MediaPipe), location, debounced events |
| `voice.py` | Wraps `audio_module` in a thread, picks the mic, ignores Byte's own barks |
| `audio_module/` | Team audio module: Silero VAD + Faster-Whisper (`transcribe_sentences()`) |
| `sounds.py`, `sounds/` | Byte's sounds (synthesized; drop in your own `sounds/<name>.wav` to replace) |
| `imu_pose.py`, `berryimu.py` | BerryIMU driver + orientation/position tracker (Mahony filter, zero-velocity updates) |
| `geometry.py` | Camera model (OV5647 FOV), pixel + distance → 3D position |
| `map_view.py` | 3D map rendering |
| `imu_check.py` | IMU-only test |
| `models/download_models.sh` | Downloads the vision models |
| `extras/` | Earlier standalone tools: BerryIMU readers (I²C/SPI), the first vision+depth demo, general object mapper |

## Tuning

| Setting | File | Default | Change if… |
|---|---|---|---|
| `MATCH_THR` | perception.py | 0.363 | same person gets new IDs → lower (0.30); two people merged → raise (0.45) |
| `FACE_W_M` | perception.py | 0.16 | distances wrong: stand at 1.0 m, read D, set `0.16 / D` |
| `frown > 0.35` | perception.py `expression()` | 0.35 | frowns not detected → lower |
| `MOOD_COOLDOWN_S` | perception.py | 8 s | Byte reacts to moods too often / not enough |
| `HFOV_DEG`, `VFOV_DEG` | geometry.py | 53.5°, 41.4° | your OV5647 has a wide/fisheye lens |
| `VOICE_MODEL` | voice.py | tiny.en | want better speech accuracy → base.en (slower) |
| `MIC_DEVICE` | voice.py | auto | force a mic (number from `python3 voice.py --list`) |
| `USE_IMU / USE_VOICE / USE_SOUND` | robodog.py | True | turn a subsystem off |
| `GROUND_ROBOT` | robodog.py | False | True once Byte drives on the floor (keeps the map flat) |
| `PROFILE_EVERY` | dog_brain.py | 4 | how often the AI rewrites a person's profile |

## Privacy

`face_db.json` (face fingerprints) and `dog_memory.json` (people's names, moods, relationship
scores, profiles) stay on the robot and are **git-ignored on purpose** — don't commit them.
Delete `face_db.json` to make Byte forget everyone's face; type `reset` to wipe its memory.

## Status

- ✅ Brain, perception, 3D mapping, dashboard, voice in / sound out — integrated and tested in simulation;
  camera + IMU + brain + dashboard confirmed on the Pi.
- ⚠️ ReSpeaker mic/speaker on the Pi 5 not verified yet (driver).
- ⏳ Drivetrain: wiring defined above; `NAV:` targets are printed but not yet driven.
- IMU-only position drifts over time (~15 % short on real moves); wheel encoders would fix it.

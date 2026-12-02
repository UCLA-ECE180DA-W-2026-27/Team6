# Byte — local-AI robot dog (Team 6)

> Working on this with Claude Code? Start with `CLAUDE.md` (full context) and `tests/README.md`.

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
| 320×480 SPI display | Byte's animated eyes (SPI0 CE0, DC GPIO24, RST GPIO25) |
| Tank drivetrain | 2 motors |

### Wiring (every Pi pin)

Everything is wired with jumper wires (the ReSpeaker HAT is **not** stacked on the header).
Shared lines go through a mini breadboard: **3V3 row** (from pin 17), **SDA row** (pin 3), **SCL row** (pin 5).

| Pi pin | Function | Connected to |
|---|---|---|
| 1 | 3.3V | HAT pin 1 (3.3V) |
| 2 | 5V | HAT pin 2 (5V) |
| 3 | GPIO2 SDA | SDA row → HAT pin 3, IMU SDA |
| 4 | 5V | Display 5V (backlight) |
| 5 | GPIO3 SCL | SCL row → HAT pin 5, IMU SCL |
| 6 | GND | HAT pin 6 |
| 9 | GND | IMU GND |
| 11 | GPIO17 | HAT pin 11 (button, optional) |
| 12 | GPIO18 | HAT pin 12 (I²S bit clock) |
| 14 | GND | Motor driver GND **+ motor battery −** |
| 15 | GPIO22 | Motor driver BIN1 (left motor) |
| 16 | GPIO23 | Motor driver BIN2 (left motor) |
| 17 | 3.3V | 3V3 row → IMU VCC, display 3.3V (logic) |
| 18 | GPIO24 | Display LCD_RS (data/command) |
| 19 | GPIO10 SPI0 MOSI | Display LCD_SI |
| 20 | GND | Display GND |
| 22 | GPIO25 | Display RST |
| 23 | GPIO11 SPI0 SCLK | Display LCD_SCK |
| 24 | GPIO8 SPI0 CE0 | Display LCD_CS |
| 29 | GPIO5 | Motor driver AIN1 (right motor) |
| 31 | GPIO6 | Motor driver AIN2 (right motor) |
| 35 | GPIO19 | HAT pin 35 (I²S LR clock) |
| 38 | GPIO20 | HAT pin 38 (I²S mic data in) |
| 39 | GND | HAT pin 39 |
| 40 | GPIO21 | HAT pin 40 (I²S speaker data out) |

Not on the Pi: motor driver Vcc → motor battery +. HAT pins 19/23 (LEDs) are left unconnected so the
display has SPI0 to itself. Free: 7, 8, 10, 13, 21, 26, 32, 33, 36, 37.

Motor logic: `IN1=0 IN2=0` stop · `IN1=1 IN2=0` forward · `IN1=0 IN2=1` backward. Never power motors from the Pi.

---

## Setup (once)

```bash
# 1. System packages
sudo apt update
sudo apt install -y python3-picamera2 python3-tk python3-pil.imagetk libportaudio2 i2c-tools \
                    python3-gpiozero python3-lgpio python3-spidev
sudo raspi-config        # Interface Options → I2C → Yes, SPI → Yes (and reboot)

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

**ReSpeaker HAT driver.** Look at the codec chip on your HAT. The Keyestudio / V1 boards use a **WM8960**;
the Seeed **V2.0** board uses a TLV320AIC3104 and needs Seeed's `respeaker-2mic-v2_0` overlay instead.
For WM8960 boards, the [HinTak/seeed-voicecard](https://github.com/HinTak/seeed-voicecard) fork targets
current Raspberry Pi OS kernels (check the README for the branch matching `uname -r`):

```bash
git clone https://github.com/HinTak/seeed-voicecard
cd seeed-voicecard
sudo ./install.sh
sudo reboot
arecord -l        # expect a seeed / wm8960 card
```

Pi 5 support for these HATs is spotty. If the mic doesn't show up, Byte still runs; the dashboard's
"Pretend I said" buttons stand in for the microphone.

Check the hardware:

```bash
rpicam-hello --list-cameras      # -> ov5647
i2cdetect -y 1                   # -> 1c 6a 77 (IMU), 1a/UU (HAT codec, once its driver is installed)
arecord -l                       # -> seeed / wm8960 (ReSpeaker)
python3 sounds.py                # plays all 7 dog sounds
python3 voice.py --list          # lists audio devices and which mic Byte will use
python3 imu_check.py             # IMU position should stay ~0 while it sits still
python3 drive.py                 # motor test - TRACKS OFF THE GROUND: forward, back, spins, each track
python3 eyes.py --probe          # finds the display's SPI protocol (set DISPLAY_MODE in eyes.py)
python3 eyes.py                  # idle eye animation (--moods cycles all expressions)
```

## Run

```bash
source ~/dogenv/bin/activate
python3 gui.py          # presentation dashboard: camera, 3D map, Byte's mind, people (F11 fullscreen)
python3 robodog.py      # same system, plain OpenCV window + terminal
python3 dog_brain.py    # brain only, type events by hand (no hardware)
```

**Pi 4 + laptop (Pi = body, laptop = brain).** The Pi 4 is too slow for everything, so the laptop runs vision,
the LLM, navigation and the dashboard, and the Pi streams camera + IMU and drives the motors/eyes:

```bash
python3 body_server.py                       # on the Pi (motors start disabled)
python gui.py --body rp4-langone.local       # on the laptop (or set BYTE_BODY=rp4-langone.local)
python remote_body.py rp4-langone.local      # link check: fps, latency, pose, Pi temperature
```

If the laptop disconnects or the Wi-Fi drops for 1 s, the Pi turns the motors off. Full setup (wiring
checklist, Windows install, hotspot): [docs/PI4_LAPTOP_SETUP.md](docs/PI4_LAPTOP_SETUP.md).

Keep Byte still for ~2 s at startup while the IMU calibrates.

**Driving.** Motors start **disabled**. Enable them with the dashboard's **Motors** button (or type `drive on`).
Then Byte drives on his own: follow / sniff / nuzzle steer toward the person using the camera's live bearing
(he turns toward where he last saw you if you leave the view), spin uses the IMU gyro, back_away reverses,
jump / play_bow / wag_tail wiggle, sit / lie_down stop.
**STOP:** space bar or the red STOP button (or type `stop`). Arrow keys drive by hand.
Tracks run at 100% power (or are stopped); turning in place uses short full-power pulses.
A watchdog stops the motors if commands stop arriving for 0.4 s.

**Things to type** (dashboard box or terminal):
`name person_1 varish` · `status` · `who` · `alex says sit` · `alex is happy` · `quiet` / `loud` ·
`drive on` / `drive off` · `stop` · `go to varish` · `go spin` · `go explore` · `go back` · `help`

**Things to do in front of the camera:** smile, frown, look angry, open your mouth (excited),
close your eyes (tired); thumbs up/down, open palm (= "sit"), point up (= "come"), fist, peace, "I love you" sign.

**Things to say:** "Hey Byte, sit!", "roll over", "come here", "good boy!", "bad dog", or anything else.

---

## Files

| File | What it does |
|---|---|
| `gui.py` | One-window dashboard for demos |
| `drive.py` | Tank-drive motor driver (PWM on AIN/BIN pins, enable switch, watchdog); `python3 drive.py` = motor test |
| `eyes.py` | Animated eyes (Pi port of `extras/Display_pico.c`): idle blinks and glances, 8 moods driven by Byte's sounds |
| `navigator.py` | Turns Byte's actions into motion: approach/follow a person, search, spins, wiggles, back away |
| `robodog.py` | Main program: wires camera, IMU, mic, speaker and brain together; event queue |
| `body_server.py` | Pi 4 body: streams camera + IMU to the laptop, runs motors/eyes/speaker on command, stops on link loss |
| `remote_body.py` | Laptop side of the link: the Pi's hardware as drop-in objects; `python remote_body.py <pi>` checks the link |
| `link.py`, `camera.py` | Wire protocol (TCP 8765); camera (Picamera2 or USB webcam) |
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
| `models/download_models.sh`, `.py` | Downloads the vision models (`.py` also works on Windows) |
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
| `USE_IMU / USE_DRIVE / USE_EYES` | robodog.py | True | turn a subsystem off |
| `USE_VOICE / USE_SOUND` | robodog.py | False | set True once the ReSpeaker HAT mic/speaker work |
| `DISPLAY_MODE` | eyes.py | 16bit (ILI9486) | screen stays white / shows garbage → run `python3 eyes.py --probe` |
| `FACE_UP_IS_LEFT` | eyes.py | True | mood faces look upside down on the robot |
| `GROUND_ROBOT` | robodog.py | True | Byte drives on the floor (keeps the map flat); False for hand-held testing |
| `PROFILE_EVERY` | dog_brain.py | 4 | how often the AI rewrites a person's profile |
| `INVERT_LEFT / INVERT_RIGHT` | drive.py | False | a track runs backwards on "forward" |
| `FULL_POWER` | drive.py | True | tracks are only ever 100% forward, 100% backward or stopped; False = variable speed (`MAX_SPEED`, `MIN_SPEED`) |
| `STOP_DIST` | navigator.py | 0.45–0.9 m | how close Byte gets to people |
| `STEER_DEG` | navigator.py | 8° | how far off-center a person can be before Byte pivots toward them while driving |
| `FACE_FIRST_DEG` | navigator.py | 25° | further off-center than this → turn in place first |
| `TURN_PULSE` | navigator.py | (2, 3) | turning in place overshoots → fewer ON ticks / more OFF ticks |
| `SPIN_S_PER_TURN` | navigator.py | 1.5 s | time for one full spin (only used without the IMU) |

## Privacy

`face_db.json` (face fingerprints) and `dog_memory.json` (people's names, moods, relationship
scores, profiles) stay on the robot and are **git-ignored on purpose** — don't commit them.
Delete `face_db.json` to make Byte forget everyone's face; type `reset` to wipe its memory.

## Status

- ✅ Brain, perception, 3D mapping, dashboard, voice in / sound out — integrated and tested in simulation;
  camera + IMU + brain + dashboard confirmed on the Pi.
- ⚠️ ReSpeaker mic/speaker: not working on the Pi 5 yet, so voice and sound are off by default (`USE_VOICE`, `USE_SOUND`).
  The dashboard's "Pretend I said" buttons stand in for the mic.
- ✅ Confirmed on the robot: camera face detection, IMU, eyes display, drivetrain.
- ✅ Drivetrain: actions drive the tracks (closed-loop approach/follow tested in simulation); tune on the real robot.
- ✅ Animated eyes: ported from the Pico; run `python3 eyes.py --probe` once to pick the display protocol.
- IMU-only position drifts over time (~15 % short on real moves); wheel encoders would fix it.

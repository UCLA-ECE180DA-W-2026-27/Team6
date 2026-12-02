# CLAUDE.md — Byte, the local-AI robot dog (UCLA ECE 180DA, Team 6)

Read this first. It is the full context from the build conversation (Nov 4 – Dec 1, 2026).
The owner is Varish ("Vee"), UCLA EE junior; he owns the Research section of the capstone and
did most of the integration. He prefers pin-by-pin connection tables over schematics.

## 1. What Byte is
A low-cost robot pet ("get first-time pet owners ready") on tank treads. Pitch: affordable,
fully local LLM, moddable behavior, (planned) wireless app. Byte:
- recognizes people by face and remembers them across runs (`face_db.json`)
- reads mood (smile/frown/angry/mouth open/eyes closed) and hand gestures
- knows where people are (face size → distance; IMU → Byte's own pose; 3D map)
- has a personality: Python rules + a local LLM (Ollama) that writes thoughts and picks
  actions/sounds from allow-lists
- drives to people, shows animated eyes on an SPI screen, (planned) barks and listens

## 2. Design rules (keep these)
- **Python owns decisions.** Relationships, obedience, which actions/sounds are allowed,
  speech parsing (command / praise / scold / talk). The LLM only writes the thought, the
  "does" sentence, profiles, and picks from enums; every choice is validated
  (`ALLOWED_SOUNDS` per action in dog_brain.py).
- **Fault tolerant subsystems.** Any of camera / IMU / mic / speaker / eyes / motors can be
  missing and Byte still runs (each prints "[x] off (...)").
- **Motor safety.** Motors start DISABLED; enable via dashboard button or `drive on`.
  0.4 s watchdog stops motors if commands stop. STOP = space bar / red button / `stop`.
  Never let anything run the motors at startup.
- **Privacy.** `face_db.json` (face fingerprints) and `dog_memory.json` (people, moods,
  profiles) are git-ignored. Tests must never touch the real files (they use a temp dir).
- **Copy tests' approach:** everything is testable without hardware via fakes (see tests/).

## 3. Hardware
| Part | Notes |
|---|---|
| Raspberry Pi 5 8 GB | **FRIED on Dec 1** (solid red LED, no boot even with bootloader-recovery SD) |
| Raspberry Pi 4 2 GB | **New main board** (not yet set up). Needs 64-bit Pi OS, heatsink+fan, 15-pin camera cable |
| Arducam OV5647 | CSI ribbon, Picamera2. FOV ~53.5° x 41.4° |
| BerryIMUv3 | LSM6DSL 0x6A, LIS3MDL 0x1C (mag, unused), BMP388 0x77, I2C bus 1 |
| Keyestudio ReSpeaker 2-Mic HAT | WM8960 0x1A. **Never worked**: chip never ACKed on I2C (`i2cset -y 1 0x1a 0x1e 0x00` → Write failed) even with correct power. Pi 5 support is poor; Pi 4 + HinTak/seeed-voicecard should be better |
| 320x480 SPI LCD | ILI9486-type, **"16bit" protocol** (every byte sent as 16-bit; found with `eyes.py --probe`). Waveshare-3.5"-style pinout |
| Dual H-bridge driver | AIN1/AIN2 = right motor (A), BIN1/BIN2 = left motor (B). IN1=1,IN2=0 fwd; 0,1 back; 0,0 stop |
| Motors | Weak below full PWM → `FULL_POWER = True` (tracks only ±100% or stop) |
| Power | Pi on 5V 3A USB-C. Motor battery separate; only GND shared |

## 4. Wiring (jumper wires; HAT is NOT stacked). Breadboard rows: 3V3 (pin 17), SDA (pin 3), SCL (pin 5)
| Pi pin | Function | Connected to |
|---|---|---|
| 1 | 3.3V | HAT pin 1 |
| 2 | 5V | HAT pin 2 |
| 3 | GPIO2 SDA | SDA row → HAT pin 3, IMU SDA |
| 4 | 5V | Display 5V (backlight) |
| 5 | GPIO3 SCL | SCL row → HAT pin 5, IMU SCL |
| 6 | GND | HAT pin 6 |
| 9 | GND | IMU GND |
| 11 | GPIO17 | HAT button (optional) |
| 12 | GPIO18 | HAT I2S BCLK |
| 14 | GND | Motor driver GND + motor battery − |
| 15 | GPIO22 | BIN1 (left) |
| 16 | GPIO23 | BIN2 (left) |
| 17 | 3.3V | 3V3 row → IMU VCC, display 3.3V |
| 18 | GPIO24 | Display LCD_RS (D/C) |
| 19 | GPIO10 MOSI | Display LCD_SI |
| 20 | GND | Display GND |
| 22 | GPIO25 | Display RST |
| 23 | GPIO11 SCLK | Display LCD_SCK |
| 24 | GPIO8 CE0 | Display LCD_CS |
| 29 | GPIO5 | AIN1 (right) — **recommended move to pin 36 / GPIO16** |
| 31 | GPIO6 | AIN2 (right) — **recommended move to pin 37 / GPIO26** |
| 35 | GPIO19 | HAT I2S LRCLK |
| 38 | GPIO20 | HAT I2S DIN (mic) |
| 39 | GND | HAT GND |
| 40 | GPIO21 | HAT I2S DOUT (speaker) |
Motor driver Vcc → motor battery + (never a Pi pin). HAT pins 19/23 (LEDs) left unconnected.
Why move AIN1/AIN2: GPIO0–8 have pull-ups at boot on Pi 4/5 → right motor can run while
booting. If moved, update `PIN_A` in drive.py to `(16, 26)`.
HAT wiring trap: wiring a HAT's socket from underneath mirrors the pins; count from the
square pin-1 pad. A mirrored pin killed the whole I2C bus once.

## 5. Software map
| File | Role |
|---|---|
| `gui.py` | Tk dashboard (main entry for demos): camera, 3D map (drag), Byte's mind (thought/ACTION/VOICE/NAV), people cards with relationship bars + AI profiles, status pills (IMU CAM EYES MIC SOUND AI DRIVE), command box, "Pretend I said" buttons, Motors toggle, STOP, arrow keys = manual drive. Captures stdout into the log via a Tee. Backend thread boots subsystems; vision loop in a thread |
| `robodog.py` | Wiring + config flags (`USE_IMU/USE_DRIVE/USE_EYES=True`, `USE_VOICE/USE_SOUND=False`, `GROUND_ROBOT=True`), `EventBus` (coalesces mood/gesture/location per person, drops stale), `brain_worker`, `handle_line` (shared typed commands), `current_speaker`, `ROBOT` dict, plain OpenCV-window mode |
| `dog_brain.py` | Original team brain extended: people/rel/obedience, LLM thoughts via Ollama HTTP (`URL` = env `OLLAMA_URL` or `http://localhost:11434/api/chat`, models `robodog` + `qwen2.5:0.5b`), JSON-schema replies, `SOUNDS` + `ALLOWED_SOUNDS`, NAV lines, `on_action`/`on_sound` hooks, `parse_speech`, praise/scold, AI character profiles (`update_profile`, every `PROFILE_EVERY=4`), `rename`, location in prompts, transient "someone" speaker. Still runs standalone (typed events) |
| `Modelfile` | Ollama personality for Byte (`ollama create robodog -f Modelfile`) |
| `perception.py` | YuNet (`cv2.FaceDetectorYN`) + SFace (`cv2.FaceRecognizerSF`, cosine `MATCH_THR=0.363`, voting `ID_VOTES=3`, enroll after `ENROLL_FRAMES=10`) + MediaPipe face landmarker (blendshapes → happy/sad/angry/excited/tired/neutral) + gesture recognizer (thumbs up/down, open palm, fist, point, peace, love); distance from face width (`FACE_W_M=0.16`); emits debounced events new_person/mood/gesture/location/leave with `where` {x,y,z,dist,bearing,desc} |
| `navigator.py` | Action → motion generators at 20 Hz: approach/follow (live camera bearing; pivot by stopping inner track when \|b\|>`STEER_DEG`; pulsed full-power turn-in-place when \|b\|>`FACE_FIRST_DEG`; search toward last bearing for `SEARCH_S`), spin via IMU yaw, back_away, wiggles, explore, stop; manual override |
| `drive.py` | gpiozero PWMOutputDevice on 4 pins; `FULL_POWER` (±1/0 with `DEADBAND`), enable flag, watchdog, INVERT flags. `python3 drive.py` = motor test |
| `eyes.py` | Pi port of `extras/Display_pico.c` (same colors/geometry, rotated 90°, 2 stacked eyes): spidev + gpiozero, modes `8bit565` / `16bit` / `8bit666`, `--probe`, idle blinks + glances, 8 moods via lid masks; `SOUND_TO_MOOD`; only re-sends changed eyes (~0.5 MB/s) |
| `imu_pose.py`, `berryimu.py` | Mahony orientation; position by integration with ZUPT using **low-passed** accel/gyro stillness test, leak learning while still, deadband, coast decay, runaway guard (`MAX_MOVE_S`), calibration that rejects movement |
| `geometry.py` | Camera intrinsics from FOV, pixel+range → body → world |
| `map_view.py` | matplotlib 3D map (Agg) for robodog.py; gui.py draws its own TkAgg map |
| `voice.py` | Thread around team `audio_module.transcribe_sentences` (unchanged); `pick_mic()` (ReSpeaker → USB → default), quiet retries, ignores own barks |
| `sounds.py` | 7 synthesized dog sounds (drop real WAVs in `sounds/` to override), non-blocking player, `busy_until` mute window |
| `audio_module/` | Team's speech-to-text (Silero VAD + Faster-Whisper), plus teammates' `audio_player.py` + `audio_assets.zip` (`make` unzips the .wav files) |
| `extras/` | berryimu_v3.py (I2C reader), berryimu_v3_spi.py, tamagotchi_vision_pi.py (first vision+depth demo), robot_map.py + object_map.py (general object mapper), Display_pico.c |
| `body_server.py` | **Pi = body.** Serves camera JPEGs + IMU pose + telemetry over TCP 8765; takes drive/enable/stop/mood/sound/imu_reset. Motors disabled on disconnect or 1 s silence; optional `BYTE_TOKEN`. No cv2 needed |
| `remote_body.py` | **Laptop = brain.** `BodyClient(host)` with proxies `.camera/.tracker/.drive/.eyes/.player` matching the local classes (drive's enabled/left/right mirror Pi telemetry); auto-reconnect; CLI link check + `--drive-test` |
| `link.py` | Wire protocol: `!II` (JSON len, payload len) + JSON header + JPEG payload; `PORT=8765`, `LINK_TIMEOUT_S=1.0` |
| `camera.py` | `Camera` (Picamera2, USB-webcam fallback; cv2 imported lazily). `robodog.Camera` still works |
| `tests/` | Simulations with fakes — see tests/README.md. `test_remote_body.py` = body/brain link |

## 6. Install & run (Pi)
```bash
sudo apt install -y python3-picamera2 python3-tk python3-pil.imagetk libportaudio2 i2c-tools \
  python3-gpiozero python3-lgpio python3-spidev
sudo raspi-config   # enable I2C + SPI, reboot
python3 -m venv --system-site-packages ~/dogenv && source ~/dogenv/bin/activate
pip install -r requirements.txt
bash models/download_models.sh
ollama pull qwen2.5:0.5b && ollama create robodog -f Modelfile
python3 gui.py
```
Repo: https://github.com/UCLA-ECE180DA-W-2026-27/Team6.git (working copy was `~/Team6`,
older copy `~/robodog` holds models/ face_db.json dog_memory.json). venv `~/dogenv`.
Per-subsystem checks: `i2cdetect -y 1`, `python3 imu_check.py`, `rpicam-hello -t 5000`,
`python3 eyes.py [--moods|--probe]`, `python3 drive.py` (tracks off ground),
`pinctrl set 5 op dh` / `op dl`, `ollama run robodog "..."`, `python3 dog_brain.py`,
`python3 voice.py --list`, `python3 sounds.py`.

## 7. History of problems (so you don't repeat them)
- IMU position ran away (~100 m): fixed (see imu_pose.py). Calibrate on a table.
- `PIL.ImageTk` missing → `sudo apt install python3-pil.imagetk`.
- Mic "Error querying device -1" = no input device (HAT driver/wiring).
- Empty I2C bus: IMU was wired to the HAT but HAT not to the Pi.
- Motors weak at 60 % → FULL_POWER mode.
- Process stopped mid-drive left pins high → stop with Ctrl+C (not Ctrl+Z); emergency:
  unplug motor battery, `pinctrl set 5/6/22/23 op dl`, `pkill -f gui.py`.
- Display white: Pico C code doesn't run on Pi → eyes.py; protocol "16bit".
- **Pi 5 died** right after running motors at full power with all wiring attached; cause
  unknown (suspects: motor power/ground path into the Pi, 5V on a wrong pin via mirrored HAT
  wiring, short on 3V3/5V). None of the commands run could corrupt the bootloader; it stayed
  red-only even without SD and with the recovery card. **Review wiring (photo) before
  powering the Pi 4 with everything attached.** Keep motor battery unplugged until booted.

## 8. Current status
- Confirmed working on the Pi 5 before it died: camera face detection + identity + moods +
  gestures, IMU, eyes display (16bit), drivetrain (both tracks after debugging), dashboard,
  brain with Ollama.
- Not working: ReSpeaker mic/speaker (voice/sound off by default; "Pretend I said" buttons).
- Magnetometer 0x1C dropped off after rewiring (unused).

## 9. Pi 4 (2 GB) + laptop offload — IMPLEMENTED (branch `pi4-laptop-offload`), not yet tried on hardware
Setup guide: `docs/PI4_LAPTOP_SETUP.md`. Laptop = Windows. Pi: `python3 body_server.py`
(or `pi/byte-body.service`). Laptop: `python gui.py --body rp4-langone.local` (or `BYTE_BODY=...`,
`host:port` allowed). One `--body`/`BYTE_BODY` switch: unset = everything local as before.
Built as proxies with the same interfaces as the hardware classes, so Navigator/Perception/brain/gui
are unchanged apart from boot wiring, a BODY status pill, and waiting (not quitting) through link drops.
Link-loss safety: Pi disables motors on disconnect or `LINK_TIMEOUT_S` (1 s) silence; laptop pings 5 Hz;
re-enable is manual. Verified in `tests/test_remote_body.py` (also gui.Backend over the link when
laptop deps exist). Tests now force `sys.modules["gpiozero"] = None` so they never toggle real pins on the Pi.
Follow-ups: laptop mic with voice.py (HAT dead); measure real Wi-Fi FPS/latency; move AIN1/AIN2.

Original notes:
Pi 4 alone would be ~2–3x slower (LLM thoughts 15–30+ s, vision ~4–8 FPS, 2 GB RAM tight).
Agreed direction: **Pi 4 = body, laptop = brain**:
- Pi runs a small "body server": camera capture (JPEG frames ~15 FPS, 640x480), IMU pose,
  motors (drive.py, keep the watchdog — network loss must stop the robot), eyes display,
  mic/speaker if the HAT works.
- Laptop runs perception.py, Ollama + dog_brain.py, navigator.py logic, and gui.py
  (presenting on the laptop screen).
- Transport: same Wi-Fi or laptop hotspot (venue Wi-Fi unreliable). Options: TCP with
  length-prefixed JSON + JPEG, or ZeroMQ. ~1–2 MB/s video, 20 Hz drive commands, ~50–150 ms
  extra latency is OK.
- Easiest first step: point dog_brain `URL` at the laptop's Ollama (`OLLAMA_HOST=0.0.0.0`
  on the laptop).
- Open questions to ask Varish: laptop OS (Windows/Mac/Linux)? NVIDIA GPU? Dashboard on the
  laptop (recommended)?
- Also planned for the Pi 4: move AIN1/AIN2 to GPIO16/26, swap file, 64-bit OS, cooling,
  15-pin camera cable, try HinTak/seeed-voicecard for the HAT.

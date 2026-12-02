# Byte on a Pi 4 + laptop: Pi = body, laptop = brain

The Pi 4 (2 GB) is too slow to run everything (LLM thoughts 15–30 s, vision 4–8 FPS), so the work is split:

| Pi 4 = **body** (`body_server.py`) | Laptop = **brain** (`gui.py --body <pi>`) |
|---|---|
| camera (JPEG frames, ~15 FPS, 640×480) | perception (faces, identity, moods, gestures) |
| IMU pose (BerryIMU) | Ollama + `dog_brain.py` |
| motors (`drive.py`, watchdog) | `navigator.py` (sends 20 Hz track commands) |
| eye display | the dashboard |
| speaker (optional, `--sound`) | |

They talk over one TCP connection on port **8765** (`link.py`). The laptop connects to the Pi, so
Windows needs no firewall rule for incoming connections.

**Safety, in short:** the dashboard **enables the motors as soon as it connects**. If the laptop closes, crashes, or goes silent for
1 s (Wi-Fi drop), the Pi **disables the motors**. The dashboard re-enables them when it reconnects. The
0.4 s drive watchdog still applies on top of that.

Running everything on the Pi still works: `python3 gui.py` without `--body`.

---

## 1. Pi 4: check the wiring BEFORE powering it

The Pi 5 died right after full-power motor tests with everything attached (cause unknown). Before you
power the Pi 4:

- [ ] **Motor battery unplugged.** Plug it in only after the Pi has booted and `body_server.py` is running
      (motors go live as soon as the laptop connects).
- [ ] Motor driver **Vcc → motor battery +** only. Never a Pi pin. Only **GND** is shared (Pi pin 14 ↔ driver GND ↔ battery −).
- [ ] No 5 V on a 3.3 V/GPIO pin. Count pins from the **square pin-1 pad**.
- [ ] Pin 1 (3.3 V) feeds only the IMU, pin 17 (3.3 V) only the display logic, pin 4 (5 V) only the display backlight.
- [ ] Use a meter on the 3V3 and 5V rows to check for shorts to GND before you connect the Pi.
- [ ] Pi powered by a 5 V 3 A USB-C supply. Fit the heatsink and fan.
- [ ] 15-pin camera cable (the Pi 4 uses the wide connector, not the Pi 5's 22-pin one).

The full pin table is in the README ("Wiring") and `CLAUDE.md` §4. The right motor is on **GPIO16/26**
(pins 36/37), not GPIO5/6 as on the Pi 5: GPIO0–8 are pulled high at boot and could spin the track.

## 2. Pi 4: software

64-bit Raspberry Pi OS (Bookworm or newer). Then:

```bash
sudo apt update
sudo apt install -y python3-picamera2 python3-simplejpeg python3-numpy python3-gpiozero \
                    python3-lgpio python3-spidev python3-smbus2 i2c-tools git
sudo raspi-config        # Interface Options -> I2C -> Yes, SPI -> Yes; reboot
git clone https://github.com/UCLA-ECE180DA-W-2026-27/Team6.git ~/Team6
```

The Pi doesn't need OpenCV, MediaPipe, Ollama or the vision models.

Check each part (motor battery still unplugged):

```bash
rpicam-hello --list-cameras          # -> ov5647
i2cdetect -y 1                       # -> 6a 77 (IMU)
python3 imu_check.py                 # position stays ~0 while still
python3 eyes.py                      # eye animation on the display
python3 tests/test_remote_body.py    # link test with fake hardware: ALL PASSED
```

Start the body server:

```bash
cd ~/Team6
python3 body_server.py               # add --sound once a speaker works, --fps 10 if Wi-Fi is slow
```

You should see `[body] listening on 0.0.0.0:8765 (camera on, IMU on, drive on, eyes on ...) - motors DISABLED`.
Keep Byte still for ~2 s while the IMU calibrates. From the Pi itself, `python3 remote_body.py localhost`
should print about 15 fps.

**Start on boot (optional).** Edit `User=` and the paths in `pi/byte-body.service` if your username or
repo folder are different, then:

```bash
sudo cp pi/byte-body.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now byte-body
journalctl -u byte-body -f           # logs
```

**Shared secret (optional):** set the same `BYTE_TOKEN` on both machines. On the Pi, use
`export BYTE_TOKEN=...` before `body_server.py`, or put `BYTE_TOKEN=...` in `/etc/default/byte-body` for the
service. On Windows: `set BYTE_TOKEN=...`. If the Pi has a token set, a laptop without the same token is refused.

## 3. Windows laptop

1. **Python 3.11 or 3.12** from python.org (MediaPipe has no wheels for every newer Python yet). Tick
   "Add python.exe to PATH". Tk is included.
2. **Ollama** for Windows from ollama.com. It runs in the background on `localhost:11434`.
3. In a terminal (PowerShell or cmd), from the repo folder:

```bat
py -3.12 -m venv .venv
.venv\Scripts\activate
pip install -r requirements-laptop.txt
python models\download_models.py
ollama pull qwen2.5:0.5b
ollama create robodog -f Modelfile
```

4. Check the link, then start the dashboard:

```bat
python remote_body.py rp4-langone.local
python gui.py --body rp4-langone.local
```

`remote_body.py` prints frame rate, round-trip time, pose, motor state and Pi temperature once a second.
If `rp4-langone.local` doesn't resolve, use the Pi's IP address (`hostname -I` on the Pi). You can also set
`BYTE_BODY=rp4-langone.local` instead of passing `--body`; `robodog.py` reads the same variable.

Your `face_db.json` and `dog_memory.json` now live on the **laptop** (in the repo folder). To keep the
people Byte already knows, copy them over from the old Pi setup.

### Laptop audio (temporary)

To use the laptop's mic and speaker for Byte (details in `audio_module_laptop/README.md`):

```bat
pip install -r audio_module_laptop\requirements.txt
python gui.py --body rp4-langone.local --laptop-audio
```

## 4. Network

Both machines must be on the same network. The robot will see roughly 0.6 MB/s of video plus small commands.

- **Laptop hotspot (recommended for demos, venue Wi-Fi is unreliable):** Windows Settings → Network &
  Internet → Mobile hotspot → On (choose 2.4 GHz if the Pi can't see it). On the Pi:

  ```bash
  sudo nmcli dev wifi connect "<hotspot name>" password "<password>"
  sudo nmcli connection modify "<hotspot name>" connection.autoconnect yes connection.autoconnect-priority 10
  ```

  Windows lists the Pi and its IP under "Devices connected".
- **Shared Wi-Fi:** works too if the network lets devices reach each other (many campus/guest networks block this).

## 5. End-to-end check (tracks OFF the ground)

1. Dashboard: camera feed with face boxes and names; the **BODY** pill is green with the Pi temperature;
   the AI thoughts come from the laptop's Ollama. The eyes on the Pi change with Byte's moods.
2. The **Motors** button should already read ON. Type `go spin`, try the arrow keys, then **Pretend I said: Come here**. The brain
   picks follow and the tracks drive.
3. Close the dashboard or turn off Wi-Fi: the tracks stop at once, and the Pi logs
   `laptop ... gone - motors DISABLED`. The **BODY** pill turns red (`LINK LOST`) and the dashboard keeps
   reconnecting. After it reconnects, the motors are enabled again automatically.

Motor test over the network: `python remote_body.py rp4-langone.local --drive-test`.

## 6. Troubleshooting

| Symptom | Fix |
|---|---|
| `can't reach ...:8765 (ConnectionRefusedError)` | `body_server.py` isn't running on the Pi |
| `... (TimeoutError / gaierror)` | Not on the same network, or the hostname doesn't resolve: use the IP |
| `refused: bad token` | `BYTE_TOKEN` differs between Pi and laptop |
| Low FPS / laggy video | `python3 body_server.py --fps 10 --quality 60`; move closer to the hotspot; use 5 GHz if both support it |
| `THROTTLED` in the BODY pill | Pi undervoltage or overheating: better 5 V supply, heatsink and fan |
| Motors don't move | Motors pill must say ON. Check the motor battery; run `python3 drive.py` on the Pi (tracks off ground) |
| Stuck pins after a crash | Unplug the motor battery; `pinctrl set 5 op dl` (and 6, 22, 23) |

Fallback if the laptop has to stay minimal: run everything on the Pi except the LLM. On the laptop, set
`OLLAMA_HOST=0.0.0.0` and restart Ollama. Then on the Pi run
`OLLAMA_URL=http://<laptop-ip>:11434/api/chat python3 gui.py`. This mode needs an inbound firewall rule for
port 11434 on Windows.

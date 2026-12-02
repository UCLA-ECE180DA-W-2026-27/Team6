# Tests (no robot needed)

All of these run on a laptop or the Pi with simulated hardware. They never touch the real
`face_db.json` / `dog_memory.json` (they use a temp folder).

| Test | What it checks | Run |
|---|---|---|
| `sim_drive.py` | Closed-loop driving on a simulated tank: follow/sniff stop distance, IMU spin, following a walking person, back away, motors-disabled, watchdog | `python3 tests/sim_drive.py` |
| `sim2.py` | Search behavior: person out of view / disappears | `python3 tests/sim2.py` |
| `sim_pose.py` | IMU pose on an ideal path (1 m, turn 90°, 1 m, up 0.5 m) | `python3 tests/sim_pose.py` |
| `sim_hand.py` | IMU pose with simulated hand tremor + gyro drift (still / real moves / harsh waving) | `python3 tests/sim_hand.py` |
| `grid.py`, `iso.py` | Parameter sweeps used to tune imu_pose.py | `python3 tests/grid.py` |
| `test_perc.py` | Face identity, enrollment, re-recognition, mood, gesture, location, leave (fake YuNet/SFace/MediaPipe in `fakes.py`) | `cd tests && python3 test_perc.py` |
| `test_full.py` | robodog.py main loop + brain + fake Ollama server + rename | `python3 tests/test_full.py` |
| `test_voice.py` | Speech → command/praise/scold/talk, sound choice validation, mute while barking | `python3 tests/test_voice.py` |
| `test_gui.py` / `test_gui_full.py` | Real gui.py under a virtual display with fake camera/IMU/mic/Ollama (+ fake GPIO/SPI so drive + eyes run); saves screenshots `tests/gui_*.png` | `xvfb-run -s "-screen 0 1600x950x24" python3 tests/test_gui_full.py` |
| `test_remote_body.py` | Pi body server ↔ laptop client: frames/pose, drive + enable, watchdog, link loss → motors disabled, reconnect, token, Navigator over the link, gui Backend with `--body` (skipped without cv2) | `python3 tests/test_remote_body.py` |
| `test_audio_laptop.py` | Laptop mic/speaker (fake sounddevice): clip unzip, device choice, sound → clip, non-blocking play, mute window | `python3 tests/test_audio_laptop.py` |
| `drag_test.py` | 3D map drag-rotate survives refresh | `xvfb-run python3 tests/drag_test.py` |

Needs: numpy, opencv-python(-headless), matplotlib, pillow, tkinter (GUI tests), xvfb
(Linux, for GUI tests). The fake Ollama server binds 127.0.0.1:11434, so stop a real
Ollama first or it will fail to bind.

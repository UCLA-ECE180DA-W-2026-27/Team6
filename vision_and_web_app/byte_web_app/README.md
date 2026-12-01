# Byte web app

The companion app for Byte the robot pet. It shows Byte's live stats, sends
commands, and lists the people Byte knows.

```
web/      React + TypeScript app (Vite)
server/   Python FastAPI server: REST + WebSocket, plus a mock robot
API.md    The API contract between the two
```

Everything runs on the local network. Nothing goes through the cloud.

## Run it on your laptop (mock robot)

You need Python 3.11+ and Node 20+.

**1. Server** (simulated Byte on port 8000):

Windows PowerShell (run each line separately; PowerShell 5 doesn't support `&&`):

```powershell
cd server
python -m venv .venv                          # first time only
.venv\Scripts\python -m pip install -r requirements.txt   # first time only
.venv\Scripts\python run_mock.py
```

macOS / Linux / Pi:

```bash
cd server
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt   # first time only
.venv/bin/python run_mock.py
```

**2. App with live reload** (in a second terminal):

```bash
cd web
npm install
npm run dev
```

Open http://localhost:5173. Vite forwards `/api` and `/ws` to the server on
port 8000. To use another server, run `$env:BYTE_SERVER="http://<address>:8000"` (PowerShell) before `npm run dev`.

**On your phone:** join the same Wi-Fi and open `http://<laptop-ip>:5173`.
Run `ipconfig` on Windows to find the laptop's IP address. Windows Firewall may ask to allow Node and Python.

## Run it with the real camera (tamagotchi-vision)

`run_vision.py` swaps the mock for `VisionRobot`
([server/byte_server/vision_robot.py](server/byte_server/vision_robot.py)),
which reads the camera module in `../tamagotchi-vision/camera_module.py`. Run it
with tamagotchi-vision's Python, which has OpenCV and MediaPipe:

```powershell
cd server
..\..\tamagotchi-vision\.venv\Scripts\python -m pip install -r requirements.txt   # first time only
..\..\tamagotchi-vision\.venv\Scripts\python run_vision.py        # --camera 1 for another webcam
```

The web app is unchanged; start it as above.

| From the camera | Placeholder |
|---|---|
| People: everyone in `face_memory/faces.json`, present when seen, with their expression | Fullness, energy, battery (fixed at 100) |
| Relationship: smiles raise it, angry faces lower it, +1 per visit; saved to `face_memory/relationships.json` | Commands run on timers; "Follow hand" only reports where the palm is |
| Mood and thoughts: follow who is there and how they look | |
| Renaming in the People tab renames the face in `faces.json` | |

Relationship and mood come from `StandInBrain`, a stand-in for the top-level
state machine. New faces start at 35 ("wary"). Don't run `vision.py` at the
same time: both use the webcam and both write `faces.json`.

## One-address mode (how it'll run on the Pi)

```powershell
cd web
npm run build                       # creates web/dist
cd ..\server
.venv\Scripts\python run_mock.py    # Pi: .venv/bin/python run_mock.py (or run_vision.py)
```

The server now serves the app too, at http://localhost:8000. The robot works
the same way: phones open `http://<pi-address>:8000`.

## Tests

```powershell
cd server
.venv\Scripts\python -m pip install pytest httpx   # first time only
.venv\Scripts\python -m pytest tests
cd ..\web
npm run build                                      # type-checks the app
```

## Connecting the real robot

The web server only talks to a `RobotBackend`
([server/byte_server/robot.py](server/byte_server/robot.py)). `MockRobot` is
one implementation. The Pi needs another one that wraps the state machine:

```python
class PiRobot(RobotBackend):
    def status(self) -> ByteStatus: ...                 # read from the state machine
    async def send_command(self, req) -> CommandResult: ...  # hand to ACTION state
    def rename_person(self, person_id, name) -> bool: ...    # update the face database
```

When something changes, call `self.push_status()`, `self.push_command(result)`
or `self.push_event(event)`. If the state machine runs in a different thread
than the server, use `self.hub.publish_threadsafe(StatusMessage(data=...))`
instead. Then start the server with `create_app(PiRobot())`. The web app needs no
changes. The mock in
[server/byte_server/mock_robot.py](server/byte_server/mock_robot.py) is a
working example of all of this.

## Changing the look

The app is styled like a Windows 98 program: a beveled window on a teal
desktop, tabs, group boxes, block progress bars, a status bar, and a taskbar
with a working Start menu. All of it is hand-written CSS, with no UI library.
Colors and the bevel recipes are CSS variables in
[web/src/theme.css](web/src/theme.css). The pixel icons are drawn character
by character in [web/src/components/win98.tsx](web/src/components/win98.tsx).

### The ASCII dog

The dog in the "Live view" is drawn live, not from a video:
[web/src/ascii/dog.ts](web/src/ascii/dog.ts) poses a 2D skeleton each frame
and shades it into characters. It always faces the same way and stays in
place. When it walks, the ground scrolls under it. What it does follows Byte's
state ([web/src/ascii/mode.ts](web/src/ascii/mode.ts)):

| Byte | Dog |
|---|---|
| excited | happy trot, big tail wag |
| happy | easy trot |
| calm | stands, breathes, blinks, looks around |
| sad | slow walk, head low |
| upset | stands and growls |
| sleepy, or the app can't connect | sleeps, with z's |
| command running | sits, lies down, barks, wags, runs, or (for Spin) turns once around |

Open "Animation Lab" from the Start menu (or the app at `#lab`) to see every
animation at once.

## Not built yet

- Uploading and editing behavior files (mods)
- Live camera view
- Fetch, which is disabled until ball tracking works

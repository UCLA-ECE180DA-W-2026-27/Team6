# Byte demo

A demo-only version of Byte that runs one fixed routine on the normal dashboard. The main program is
unchanged: `demo_logic.py` patches it at runtime. Feedback from the demo goes into the main program later.

## One command

```powershell
.\.venv\Scripts\python.exe demo\demo.py --body rp4-langone.local
```

This opens the normal dashboard and a **checklist window** (F2 brings it back):

1. **Start-up checks** run by themselves: Pi link, camera, face + gesture models, IMU, eye display,
   drivetrain, laptop mic, laptop speaker, and the real AI. The AI check also loads the model, so the first
   reaction is quick. Anything red still lets the demo run, but fix it first if you can.
2. **Routine:** each step gets a tick, with what Byte chose, as soon as Byte does it.

## The routine

| You do | Python does at once | The real AI picks (then Python checks it) |
|---|---|---|
| Stand in front of the camera | "Person 1" box + card + dot on the 3D map | curious huff / happy / excited bark; eyes match |
| Say **"Byte, spin!"** | Spins counter-clockwise, right track only: **10 s on, 3 s pause**, repeating until stopped (5 min limit) | excited or happy bark; eyes match |
| Show an **open palm** next to your face | Stops at once | silence, happy bark or curious huff |
| **Thumbs up** | – | happy or excited bark; eyes match |
| **Thumbs down** | – | sad whine or scared whimper; eyes sad |
| Click **Eye show** (or type `eyes`) | All 8 moods, 2 s each | – |

The real local AI (Ollama `robodog`) reacts to each step: it picks the sound, which sets the eye mood,
and writes the thought shown in "Byte's mind". Its answer can only offer sounds that fit the step. If it
still picks one that doesn't fit, Python corrects it and the log says
`[demo] AI picked ..., which doesn't fit ...`. Driving never waits for the AI. Byte always obeys, and
anything outside the routine is ignored.

**3D map:** the same map as the main program. Byte's pose comes from the Pi's IMU, and people appear
where the camera places them. The demo adds Byte's **camera field of view** (yellow wedge), so you can see
the view sweep round during the spin. If the IMU check is red, the map stays put.

## Before the demo (in this order)

1. **Pi:** motor battery **unplugged**. Boot, then `cd ~/Team6 && python3 body_server.py`.
2. **Laptop:** start Ollama, then run the one command above.
3. Keep Byte still while the IMU calibrates. Plug in the motor battery just before the spin. Motors are
   already enabled once the laptop connects, so keep clear of the tracks.

## Rehearsing each part separately (optional)

```powershell
.\.venv\Scripts\python.exe demo\test_input.py --live --body rp4-langone.local    # inputs -> decisions, no actions
.\.venv\Scripts\python.exe demo\test_action.py --live --body rp4-langone.local   # eyes, sounds, 3 s spin (tracks OFF the ground)
.\.venv\Scripts\python.exe demo\test_demo.py --real-ai                           # whole routine, fake hardware, YOUR real AI
```

Without `--live` or `--real-ai`, they use fakes and print `ALL PASSED`.

## Tips and backups

- **Open palm:** a gesture only counts next to a face the camera recognises. While Byte spins it sees
  you only briefly on each turn, so hold the palm up beside your face as the camera comes round.
- **If the palm is missed:** say "stop", press the **space bar**, or click **STOP**.
- **If speech is misheard:** use the **Backup** buttons in the bottom row (spin, stop, the three
  gestures, eye show). The gesture buttons apply to the person in view.
- **If reactions are slow:** sound and eyes wait for the AI, about 1–3 s on a laptop. Driving and
  stopping don't wait.
- **If Byte hears its own bark:** the mic ignores speech while a sound plays and for 1.5 s after.
  Wait a moment before speaking.
- **Settings:** spin power, safety limit, gesture hold time and eye-show speed are at the top of
  `demo_logic.py`. Which sounds the AI may pick for each step is in `STEPS` there.

## Files

| File | What it is |
|---|---|
| `demo.py` | The one command: dashboard + checklist window + demo routine |
| `checklist.py` | Start-up checks and the routine checklist |
| `demo_logic.py` | Decisions, right-track spin, the AI's picks and their checks, eye show; patches the main program at runtime |
| `test_input.py` | Step 1: inputs → decisions (`--live`: real camera + mic, no actions) |
| `test_action.py` | Step 2: each action alone (`--live`: real eyes, speaker, motors) |
| `test_demo.py` | Step 3: the full routine over a real Pi link with fake hardware (`--real-ai`: your Ollama) |

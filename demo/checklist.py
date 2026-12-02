"""
Start-up checks + routine checklist for the demo, in a small window beside the dashboard.

Checks use the dashboard's own Backend (the same Pi link, camera, IMU, mic, speaker and AI the demo uses),
so they test exactly what the audience will see. Failing checks are shown in red but don't stop the demo:
Byte runs with whatever works.
"""
import json
import threading
import time
import urllib.request

import dog_brain as brain
import demo_logic as DL

OK, WARN, FAIL, WAIT = "ok", "warn", "fail", "wait"

CHECKS = [("body", "Pi link"), ("cam", "Camera"), ("vision", "Face + gesture models"), ("imu", "IMU (3D map)"),
          ("eyes", "Eye display"), ("drive", "Drivetrain"), ("mic", "Laptop mic"), ("speaker", "Laptop speaker"),
          ("ai", "Local AI (Ollama)")]
ROUTINE = [("greet", "Stand in view: Byte recognises you"),
           ("spin", "Say \"Byte, spin!\""),
           ("stop", "Show an open palm: Byte stops"),
           ("happy", "Thumbs up"),
           ("sad", "Thumbs down")]


def _wait(cond, timeout, step=0.25):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            if cond():
                return True
        except Exception:
            pass
        time.sleep(step)
    try:
        return bool(cond())
    except Exception:
        return False


def check_ai(set_):
    """Is the real model there, and does it answer? Also loads it into memory, so the first thought is fast."""
    base = brain.URL.rsplit("/api/", 1)[0]
    try:
        with urllib.request.urlopen(base + "/api/tags", timeout=5) as r:
            names = [m.get("name", "") for m in json.loads(r.read()).get("models", [])]
    except Exception as e:
        set_("ai", FAIL, f"Ollama not reachable at {base} ({e.__class__.__name__}) - start Ollama")
        return
    if not any(n.split(":")[0] == brain.DOG_MODEL for n in names):
        set_("ai", FAIL, f"model '{brain.DOG_MODEL}' missing - run: ollama create {brain.DOG_MODEL} -f Modelfile")
        return
    set_("ai", WAIT, f"'{brain.DOG_MODEL}' found, warming it up...")
    t = time.monotonic()
    r = brain.llm(brain.DOG_MODEL, [{"role": "user", "content": "You are a robot dog. Say hi in 3 words."}], n=12)
    dt = time.monotonic() - t
    if r is None:
        set_("ai", FAIL, f"'{brain.DOG_MODEL}' didn't answer")
    else:
        set_("ai", OK if dt < 8 else WARN, f"'{brain.DOG_MODEL}' answered in {dt:.1f} s: \"{str(r)[:40]}\"")


def run_checks(be, set_, remote):
    """set_(key, status, detail). Runs in a background thread."""
    for k, _ in CHECKS:
        set_(k, WAIT, "checking...")
    threading.Thread(target=check_ai, args=(set_,), daemon=True).start()

    if remote:
        if _wait(lambda: be.body is not None and be.body.connected, 20):
            c = be.body.caps
            set_("body", OK, f"connected to {be.body.host}  (Pi has: "
                             + ", ".join(k for k in ("camera", "imu", "drive", "eyes") if c.get(k)) + ")")
        else:
            err = be.body.error if be.body else "not started"
            set_("body", FAIL, f"can't reach the Pi ({err}) - is body_server.py running?")
    else:
        set_("body", WARN, "no --body: using this computer's hardware")

    if _wait(lambda: be.cam_ok and be.fps > 2, 30):
        set_("cam", OK, f"{be.fps:.0f} FPS")
    else:
        set_("cam", FAIL, f"no frames ({be.cam_status})")

    if _wait(lambda: be.perc is not None, 30):
        if be.perc.mp is not None:
            set_("vision", OK, "faces + MediaPipe gestures loaded")
        else:
            set_("vision", FAIL, "MediaPipe off: faces only, NO gestures (palm/thumbs won't work)")
    else:
        set_("vision", FAIL, "models didn't load (run models/download_models.py)")

    if be.tracker is None:
        set_("imu", FAIL, "no IMU: the map won't move with Byte")
    elif _wait(lambda: be.tracker.ready and not be.tracker.status, 20):
        set_("imu", OK, "pose live: map shows Byte + people in the room")
    else:
        set_("imu", WARN, "still calibrating - keep Byte still")

    if be.eyes is None:
        set_("eyes", FAIL, "no eye display")
    else:
        be.eyes.set_mood("happy", 1.5)
        set_("eyes", OK, "display on (blinked happy)")

    if be.nav is None:
        set_("drive", FAIL, "no drivetrain")
    else:
        set_("drive", WARN if not be.drive.enabled else OK,
             "motors OFF - click 'Motors' before the spin" if not be.drive.enabled else "motors ON")

    if be.player is None:
        set_("speaker", FAIL, "no speaker (pip install -r audio_module_laptop\\requirements.txt)")
    else:
        try:
            import sounddevice as sd
            set_("speaker", OK, sd.query_devices(be.player.dev)["name"])
        except Exception:
            set_("speaker", OK, "on")

    if be.listener is None:
        set_("mic", FAIL, "no microphone listener")
    elif _wait(lambda: be.listener.ok or be.listener.state in ("off", "no mic", "error"), 90):
        st = be.listener.state
        set_("mic", OK if be.listener.ok else FAIL,
             "listening (speech model loaded)" if be.listener.ok else f"mic {st} - see the log")
    else:
        set_("mic", WARN, "speech model still loading...")


class ChecklistWindow:
    COLORS = {OK: "#3ddc84", WARN: "#f4c542", FAIL: "#ff5a5f", WAIT: "#8a93a3"}
    ICONS = {OK: "✔", WARN: "!", FAIL: "✘", WAIT: "…"}

    def __init__(self, root, be, remote):
        import tkinter as tk
        self.tk = tk
        self.state = {}            # key -> (status, detail), written by any thread
        self.lock = threading.Lock()
        w = self.win = tk.Toplevel(root)
        w.title("Byte demo - checklist")
        w.configure(bg="#0f1218")
        w.attributes("-topmost", True)
        sw = root.winfo_screenwidth()
        w.geometry(f"560x560+{max(0, sw - 580)}+60")
        w.protocol("WM_DELETE_WINDOW", w.withdraw)
        root.bind("<F2>", lambda e: (w.deiconify(), w.lift()))
        self.rows = {}
        self._section("START-UP CHECKS")
        for k, name in CHECKS:
            self._row(k, name)
        self._section("ROUTINE  (do these in order)")
        for k, name in ROUTINE:
            self._row(k, name)
            self.state[k] = (WAIT, "")
        tk.Label(w, text="F2 brings this window back.  Backups: say \"stop\", space bar, STOP button.",
                 bg="#0f1218", fg="#8a93a3", font=("DejaVu Sans", 9)).pack(anchor="w", padx=10, pady=(8, 6))
        DL.LISTENERS.append(lambda kind, detail: self.set(kind, OK, detail))
        threading.Thread(target=run_checks, args=(be, self.set, remote), daemon=True).start()
        self._tick()

    def _section(self, text):
        self.tk.Label(self.win, text=text, bg="#0f1218", fg="#ff5a5f",
                      font=("DejaVu Sans", 11, "bold")).pack(anchor="w", padx=10, pady=(10, 2))

    def _row(self, key, name):
        tk = self.tk
        f = tk.Frame(self.win, bg="#181d26")
        f.pack(fill="x", padx=10, pady=1)
        icon = tk.Label(f, text="…", width=2, bg="#181d26", fg=self.COLORS[WAIT], font=("DejaVu Sans", 12, "bold"))
        icon.pack(side="left", padx=(6, 4))
        tk.Label(f, text=name, bg="#181d26", fg="#e8eaed", font=("DejaVu Sans", 10, "bold"), width=24,
                 anchor="w").pack(side="left")
        detail = tk.Label(f, text="", bg="#181d26", fg="#8a93a3", font=("DejaVu Sans", 9), anchor="w",
                          wraplength=280, justify="left")
        detail.pack(side="left", fill="x", expand=True)
        self.rows[key] = (icon, detail)

    def set(self, key, status, detail=""):
        with self.lock:
            self.state[key] = (status, detail)
        if key in dict(CHECKS):
            print(f"[check] {dict(CHECKS)[key]}: {status.upper()}  {detail}")

    def _tick(self):
        with self.lock:
            items = list(self.state.items())
        for k, (status, detail) in items:
            if k not in self.rows:
                continue
            icon, lbl = self.rows[k]
            icon.configure(text=self.ICONS[status], fg=self.COLORS[status])
            lbl.configure(text=detail)
        self.win.after(250, self._tick)

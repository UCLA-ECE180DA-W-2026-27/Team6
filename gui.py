#!/usr/bin/env python3
"""
Byte - presentation dashboard. Everything in one window:

  +-------------------------------+------------------------------+
  | status: IMU  CAM  MIC  SOUND  AI                             |
  +-------------------------------+------------------------------+
  | live camera (faces, names,    | 3D map (drag to rotate)      |
  | moods, gestures)              | red dot = Byte, circles = people
  +-------------------------------+------------------------------+
  | Byte's mind: thought, action, | Byte's stats + people        |
  | sound, where he'd drive       | (relationship, mood, profile)|
  | event log                     |                              |
  +-------------------------------+------------------------------+
  | [type a command .......] Send | demo buttons                 |
  +--------------------------------------------------------------+

Run:  python3 gui.py                        everything on this machine (the Pi)
      python gui.py --body rp4-langone.local  laptop brain: camera/IMU/motors/eyes on the Pi (body_server.py)
      (F11 = fullscreen, Esc = leave fullscreen)
"""
import argparse
import os
import queue
import re
import sys
import threading
import time
import tkinter as tk
from tkinter import simpledialog

import cv2
import numpy as np
from PIL import Image, ImageTk
try:
    from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
    from matplotlib.figure import Figure
    MPL_ERROR = None
except Exception as _e:        # e.g. a Windows app-control policy blocks matplotlib's DLLs: run without the 3D map
    MPL_ERROR = str(_e)

import dog_brain as brain
import geometry as geo
import robodog as RD

# ---------------- look ----------------
BG, PANEL, PANEL2 = "#0f1218", "#181d26", "#202734"
FG, DIM = "#e8eaed", "#8a93a3"
RED, GREEN, YELLOW, BLUE, ORANGE, PURPLE, TEAL = ("#ff5a5f", "#3ddc84", "#f4c542", "#5aa9ff",
                                                   "#ff9f43", "#c08bff", "#36cfc9")
F = "DejaVu Sans"
FONT = (F, 12)
SMALL = (F, 10)
BIG = (F, 20, "bold")

# ---------------- capture print() into the GUI ----------------
LOGQ = queue.Queue()


class Tee:
    def __init__(self, orig):
        self.orig = orig

    def write(self, s):
        try:
            self.orig.write(s)
        except Exception:
            pass
        LOGQ.put(s)
        return len(s)

    def flush(self):
        try:
            self.orig.flush()
        except Exception:
            pass


sys.stdout = Tee(sys.__stdout__)
brain.PROMPT = ""


# ---------------- everything that isn't the GUI ----------------
class Backend:
    def __init__(self, laptop_audio=False):
        self.laptop_audio = laptop_audio       # use this laptop's mic + speaker (audio_module_laptop)
        self.bus = RD.EventBus()
        self.tracker = self.imu = self.perc = self.player = self.listener = None
        self.drive = self.nav = None
        self.eyes = None
        self.body = None                       # remote_body.BodyClient when the hardware is on the Pi
        self.cam_status, self.cam_ok = "starting...", False
        self.frame = None
        self.frame_lock = threading.Lock()
        self.fps = 0.0
        self.heard, self.heard_t = "", 0.0
        self.running = True
        threading.Thread(target=self._boot, daemon=True).start()

    def pose(self):
        if self.tracker and self.tracker.ready:
            return self.tracker.get()
        return np.zeros(3), np.eye(3), True

    def _on_speech(self, text):
        self.heard, self.heard_t = text, time.monotonic()
        speaker = RD.current_speaker(self.perc) if self.perc else "someone"
        self.bus.put({"event": "_speech", "value": text, "person": speaker})

    def say(self, text):
        """Demo buttons: act as if the microphone heard this."""
        self._on_speech(text)

    def _boot(self):
        brain.S["here"] = []
        threading.Thread(target=RD.brain_worker, args=(self.bus,), daemon=True).start()
        threading.Thread(target=brain.idle_loop, daemon=True).start()

        camera = None
        if RD.BODY_HOST:
            self.cam_status = f"connecting to {RD.BODY_HOST}..."
            self.body = RD.connect_body(RD.BODY_HOST)
            camera, self.tracker, self.drive, self.eyes, self.player = RD.body_parts(self.body)
            if self.drive is not None:
                self.drive.enable(True)        # motors ON by default (explicit request); the Pi still cuts them on link loss
            if self.player:
                brain.on_sound = self.player.play
        elif RD.USE_SOUND:
            try:
                from sounds import SoundPlayer
                self.player = SoundPlayer()
                brain.on_sound = self.player.play
            except Exception as e:
                print(f"[sound] off ({e})")
        if self.laptop_audio:                  # laptop speaker replaces any local/Pi player
            try:
                from audio_module_laptop.audio_player import LaptopPlayer
                self.player = LaptopPlayer()
                brain.on_sound = self.player.play
            except Exception as e:
                print(f"[sound] off ({e})")
        if RD.USE_EYES and not self.body:
            from eyes import start_eyes
            self.eyes = start_eyes()
        if self.eyes:
            play = brain.on_sound
            def on_sound(sound, play=play, eyes=self.eyes):
                eyes.mood_from_sound(sound)
                if play:
                    play(sound)
            brain.on_sound = on_sound
        if RD.USE_VOICE or self.laptop_audio:
            try:
                import voice
                from voice import VoiceListener
                if self.laptop_audio:          # system default mic, not pick_mic()'s USB-first choice
                    from audio_module_laptop.whisper_audio2txt import find_laptop_mic
                    voice.MIC_DEVICE = find_laptop_mic()
                self.listener = VoiceListener(self._on_speech,
                                              is_muted=self.player.is_busy if self.player else (lambda: False))
                self.listener.start()
            except Exception as e:
                print(f"[voice] off ({e})")
        if RD.USE_IMU and not self.body:
            try:
                from berryimu import BerryIMU
                from imu_pose import PoseTracker
                self.imu = BerryIMU(use_baro=not RD.GROUND_ROBOT)
                self.tracker = PoseTracker(self.imu, ground_robot=RD.GROUND_ROBOT)
                self.tracker.start()
            except Exception as e:
                print(f"IMU off ({e})")
                self.tracker = None

        use_drive = (self.drive is not None) if self.body else RD.USE_DRIVE
        if use_drive:
            try:
                from navigator import Navigator
                if not self.body:
                    from drive import Drive
                    self.drive = Drive()
                self.nav = Navigator(self.drive, lambda: self.perc, self.tracker)
                RD.ROBOT.update(nav=self.nav, drive=self.drive)
                brain.on_action = self.nav.do
            except Exception as e:
                print(f"[drive] off ({e})")

        try:
            self.cam_status = "loading models..."
            self.perc = RD.Perception(RD.MODELS, RD.FACE_DB)
            self.cam_status = "opening camera..."
            if camera is None:
                camera = RD.Camera()
        except Exception as e:
            self.cam_status = f"error: {e}"
            print(f"[camera] off ({e})")
            return
        self.cam_ok = True
        prev = time.monotonic()
        try:
            while self.running:
                ok, frame = camera.read()
                if not ok:
                    if self.body:                  # link down: keep waiting (the Pi has stopped the motors)
                        self.cam_ok, self.cam_status = False, "waiting for the Pi..."
                        continue
                    self.cam_status = "camera stopped"
                    break
                self.cam_ok = True
                now = time.monotonic()
                pos, R, _ = self.pose()
                events, frame = self.perc.process(frame, now, pos, R)
                for ev in events:
                    self.bus.put(ev)
                self.fps = 0.9 * self.fps + 0.1 / max(now - prev, 1e-6)
                prev = now
                with self.frame_lock:
                    self.frame = frame
        finally:
            camera.release()

    def stop(self):
        self.running = False
        if self.listener:
            self.listener.stop()
        if self.tracker:
            self.tracker.stop()
        if self.drive:
            self.drive.close()                 # remote: tells the Pi to disable the motors
        if self.eyes:
            self.eyes.stop()
        if self.body:
            self.body.close()
        with brain.lock:
            brain.save()


# ---------------- small widgets ----------------
def panel(parent, title):
    f = tk.Frame(parent, bg=PANEL, highlightthickness=1, highlightbackground="#2a3140")
    tk.Label(f, text=title, bg=PANEL, fg=DIM, font=(F, 10, "bold"), anchor="w").pack(fill="x", padx=10, pady=(6, 0))
    return f


def bar(value, width=14):
    n = int(round(max(0, min(100, value)) / 100 * width))
    return "█" * n + "░" * (width - n)


def rel_color(rel):
    return GREEN if rel >= 75 else BLUE if rel >= 50 else YELLOW if rel >= 25 else RED


# ---------------- the window ----------------
class Dashboard:
    def __init__(self, root, be):
        self.root, self.be = root, be
        root.title("Byte - robot dog")
        root.configure(bg=BG)
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        root.geometry(f"{sw}x{sh}+0+0")          # fill the screen, never bigger than it
        try:
            root.attributes("-zoomed", True)
        except tk.TclError:
            pass
        root.bind("<F11>", lambda e: root.attributes("-fullscreen", not root.attributes("-fullscreen")))
        root.bind("<Escape>", lambda e: root.attributes("-fullscreen", False))
        root.protocol("WM_DELETE_WINDOW", self.quit)
        # driving by hand: arrow keys (hold); space = STOP. Ignored while typing in the box.
        for key, lr in (("Up", (1, 1)), ("Down", (-1, -1)), ("Left", (-0.8, 0.8)), ("Right", (0.8, -0.8))):
            root.bind(f"<KeyPress-{key}>", lambda e, lr=lr: self.manual(lr))
        root.bind("<space>", lambda e: None if self.root.focus_get() is self.entry else self.estop())
        root.columnconfigure(0, weight=1, uniform="c")
        root.columnconfigure(1, weight=1, uniform="c")
        root.rowconfigure(1, weight=5)
        root.rowconfigure(2, weight=4)

        self._header()
        self._camera()
        self._map()
        self._mind_and_log()
        self._people()
        self._command_bar()

        self.logbuf = ""
        self.people_sig = None
        self.dragging = False
        self.last_map = 0.0
        self._tick_frame()
        self._tick_log()
        self._tick_status()
        self._tick_people()
        self._tick_map()

    # ----- layout -----
    def _header(self):
        h = tk.Frame(self.root, bg=BG)
        h.grid(row=0, column=0, columnspan=2, sticky="ew", padx=10, pady=(8, 4))
        tk.Label(h, text="BYTE", bg=BG, fg=RED, font=(F, 22, "bold")).pack(side="left")
        tk.Label(h, text="  local-AI robot dog", bg=BG, fg=DIM, font=(F, 13)).pack(side="left")
        self.pills = {}
        for k in ("drive", "ai", "sound", "mic", "eyes", "cam", "imu", "body"):
            l = tk.Label(h, text=k.upper(), bg=PANEL2, fg=DIM, font=(F, 10, "bold"), padx=10, pady=4)
            l.pack(side="right", padx=4)
            self.pills[k] = l

    def _camera(self):
        p = panel(self.root, "CAMERA  -  faces, names, moods, gestures")
        p.grid(row=1, column=0, sticky="nsew", padx=(10, 5), pady=5)
        self.cam_box = tk.Frame(p, bg="black")
        self.cam_box.pack(fill="both", expand=True, padx=8, pady=8)
        self.cam_box.pack_propagate(False)
        self.cam_label = tk.Label(self.cam_box, bg="black", fg=DIM, font=FONT, text="starting camera...")
        self.cam_label.pack(fill="both", expand=True)

    def _map(self):
        p = panel(self.root, "3D MAP  -  red = Byte, circles = people   (drag to rotate)")
        p.grid(row=1, column=1, sticky="nsew", padx=(5, 10), pady=5)
        if MPL_ERROR:
            self.canvas = None
            tk.Label(p, text=f"3D map off - matplotlib couldn't load:\n{MPL_ERROR}", bg=PANEL, fg=DIM,
                     font=SMALL, wraplength=500, justify="center").pack(fill="both", expand=True, padx=8, pady=8)
            print(f"[map] off (matplotlib: {MPL_ERROR})")
            return
        self.fig = Figure(figsize=(3, 2), dpi=80, facecolor=PANEL)
        self.ax = self.fig.add_subplot(projection="3d")
        self.fig.subplots_adjust(left=0, right=1, bottom=0, top=1)
        self.ax.view_init(25, -60)
        self.canvas = FigureCanvasTkAgg(self.fig, master=p)
        w = self.canvas.get_tk_widget()
        w.configure(bg=PANEL, highlightthickness=0)
        w.pack(fill="both", expand=True, padx=8, pady=8)
        self.canvas.mpl_connect("button_press_event", lambda e: setattr(self, "dragging", True))
        self.canvas.mpl_connect("button_release_event", lambda e: setattr(self, "dragging", False))

    def _mind_and_log(self):
        p = panel(self.root, "BYTE'S MIND  -  local LLM")
        p.grid(row=2, column=0, sticky="nsew", padx=(10, 5), pady=5)
        self.ev_label = tk.Label(p, text="waiting for something to happen...", bg=PANEL, fg=TEAL,
                                 font=(F, 11), anchor="w", justify="left")
        self.ev_label.pack(fill="x", padx=12, pady=(4, 0))
        bubble = tk.Frame(p, bg=PANEL2)
        bubble.pack(fill="x", padx=10, pady=6)
        self.thought = tk.Label(bubble, text="...", bg=PANEL2, fg=FG, font=(F, 15, "italic"),
                                anchor="w", justify="left", wraplength=600)
        self.thought.pack(fill="x", padx=12, pady=10)
        row = tk.Frame(p, bg=PANEL)
        row.pack(fill="x", padx=12)
        self.action = tk.Label(row, text="ACTION: -", bg=PANEL, fg=RED, font=BIG, anchor="w")
        self.action.pack(side="left")
        self.voice = tk.Label(row, text="", bg=PANEL, fg=ORANGE, font=(F, 14, "bold"), anchor="w")
        self.voice.pack(side="left", padx=20)
        self.thinking = tk.Label(row, text="", bg=PANEL, fg=PURPLE, font=(F, 11, "italic"))
        self.thinking.pack(side="right")
        self.nav = tk.Label(p, text="", bg=PANEL, fg=BLUE, font=(F, 12, "bold"), anchor="w")
        self.nav.pack(fill="x", padx=12, pady=(2, 4))
        self.log = tk.Text(p, bg="#10141b", fg=FG, font=(F, 10), height=3, width=10, wrap="word",
                           relief="flat", padx=8, pady=6, state="disabled")
        self.log.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        for tag, col in (("cam", GREEN), ("voice", TEAL), ("think", PURPLE), ("act", RED), ("snd", ORANGE),
                         ("nav", BLUE), ("err", "#ff6b6b"), ("prof", YELLOW), ("dim", DIM)):
            self.log.tag_configure(tag, foreground=col)
        p.bind("<Configure>", lambda e: self.thought.configure(wraplength=max(200, e.width - 60)))

    def _people(self):
        p = panel(self.root, "BYTE & THE PEOPLE HE KNOWS")
        p.grid(row=2, column=1, sticky="nsew", padx=(5, 10), pady=5)
        self.ppl = tk.Text(p, bg=PANEL, fg=FG, font=FONT, wrap="word", relief="flat", padx=10, pady=6,
                           width=10, height=3,
                           state="disabled", cursor="arrow")
        self.ppl.pack(fill="both", expand=True, padx=4, pady=4)
        t = self.ppl
        t.tag_configure("h", font=(F, 14, "bold"))
        t.tag_configure("dim", foreground=DIM, font=SMALL)
        t.tag_configure("prof", foreground=YELLOW, font=(F, 11, "italic"), lmargin1=22, lmargin2=22)
        t.tag_configure("info", foreground=DIM, font=(F, 11), lmargin1=22, lmargin2=22)
        t.tag_configure("bar", font=("DejaVu Sans Mono", 11))
        for name, col in (("g", GREEN), ("b", BLUE), ("y", YELLOW), ("r", RED), ("o", ORANGE), ("p", PURPLE)):
            t.tag_configure(name, foreground=col)

    def _command_bar(self):
        c = tk.Frame(self.root, bg=BG)
        c.grid(row=3, column=0, columnspan=2, sticky="ew", padx=10, pady=(2, 8))
        top = tk.Frame(c, bg=BG)
        top.pack(fill="x")
        tk.Label(top, text="Talk to Byte:", bg=BG, fg=DIM, font=FONT).pack(side="left", padx=(0, 6))
        self.entry = tk.Entry(top, bg=PANEL2, fg=FG, insertbackground=FG, font=(F, 13), relief="flat", width=10)
        self.entry.pack(side="left", fill="x", expand=True, ipady=6)
        self.entry.bind("<Return>", lambda e: self.send())
        self._btn(top, "Send", self.send, RED).pack(side="left", padx=(6, 0))
        tk.Label(top, text="  e.g. alex says sit  |  name person_1 alex  |  status  |  who",
                 bg=BG, fg=DIM, font=SMALL).pack(side="left", padx=8)
        row = tk.Frame(c, bg=BG)
        row.pack(fill="x", pady=(6, 0))
        tk.Label(row, text="Pretend I said:", bg=BG, fg=DIM, font=SMALL).pack(side="left", padx=(0, 4))
        for lbl, text in [("Sit!", "Hey Byte, sit!"), ("Good boy!", "Good boy!"), ("Bad dog", "Bad dog"),
                          ("Roll over", "Roll over!"), ("Come here", "Come here, Byte!")]:
            self._btn(row, lbl, lambda t=text: self.be.say(t), TEAL).pack(side="left", padx=2)
        self._btn(row, "Re-zero IMU", self.reset_imu, PANEL2).pack(side="right", padx=2)
        self._btn(row, "STOP  (space)", self.estop, RED).pack(side="right", padx=(2, 10))
        self.motor_btn = self._btn(row, "Motors: OFF", self.toggle_motors, PANEL2)
        self.motor_btn.pack(side="right", padx=2)
        self.narr_btn = self._btn(row, "AI voice: ON", self.toggle_narration, PANEL2)
        self.narr_btn.pack(side="right", padx=2)
        self._btn(row, "Status", lambda: self.run("status"), PANEL2).pack(side="right", padx=2)
        self._btn(row, "Name someone", self.name_someone, BLUE).pack(side="right", padx=2)

    def _btn(self, parent, text, cmd, color):
        return tk.Button(parent, text=text, command=cmd, bg=color, fg="white" if color != PANEL2 else FG,
                         activebackground=color, activeforeground="white", relief="flat",
                         font=(F, 11, "bold"), padx=10, pady=5, cursor="hand2")

    # ----- actions -----
    def run(self, line):
        threading.Thread(target=self._run, args=(line,), daemon=True).start()   # never block the GUI

    def _run(self, line):
        if not RD.handle_line(line, self.be.bus, self.be.perc):
            self.root.after(0, self.quit)

    def send(self):
        line = self.entry.get().strip()
        if line:
            print(f"YOU: {line}")
            self.entry.delete(0, "end")
            self.run(line)

    def name_someone(self):
        ids = []
        try:
            perc_people = list(self.be.perc.people.values()) if self.be.perc else []
            ids = [st.name for st in perc_people if st.present and st.name.startswith("person_")]
        except Exception:
            pass
        old = simpledialog.askstring("Name someone", "Camera ID (like person_1):",
                                     initialvalue=ids[0] if ids else "person_1", parent=self.root)
        if not old:
            return
        new = simpledialog.askstring("Name someone", f"What's {old}'s name?", parent=self.root)
        if new:
            new = re.sub(r"\W+", "_", new.strip().lower()).strip("_")
            if new:
                self.run(f"name {old.strip().lower()} {new}")

    def toggle_narration(self):
        self.run("quiet" if brain.narrate else "loud")

    def manual(self, lr):
        if self.root.focus_get() is self.entry or not self.be.nav:
            return
        if not self.be.drive.enabled:
            print("  (motors not enabled yet - check the BODY link)")
            return
        self.be.nav.drive_manual(*lr)

    def estop(self):
        if self.be.nav:
            self.be.nav.cancel()
        print("STOP")

    def toggle_motors(self):
        # Motors are enabled at all times now; STOP / space bar stop movement instead.
        if self.be.drive:
            print("  (motors are always enabled - use STOP to stop Byte)")
        else:
            print("  (no drivetrain)")

    def reset_imu(self):
        if self.be.tracker:
            print("Reset: set Byte down and don't touch it")
            self.be.tracker.reset()
        else:
            print("  (IMU is off)")

    def quit(self):
        self.be.stop()
        self.root.after(300, self.root.destroy)

    # ----- periodic updates -----
    def _tick_frame(self):
        with self.be.frame_lock:
            frame = self.be.frame
        if frame is not None:
            bw, bh = self.cam_box.winfo_width(), self.cam_box.winfo_height()
            if bw > 20 and bh > 20:
                h, w = frame.shape[:2]
                s = min(bw / w, bh / h)
                img = cv2.resize(frame, (max(1, int(w * s)), max(1, int(h * s))))
                cv2.putText(img, f"{self.be.fps:.0f} FPS", (8, img.shape[0] - 10),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.5, (200, 200, 200), 1)
                self._photo = ImageTk.PhotoImage(Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB)))
                self.cam_label.configure(image=self._photo, text="")
        else:
            self.cam_label.configure(text=f"camera: {self.be.cam_status}")
        self.root.after(40, self._tick_frame)

    def _log_line(self, line):
        s = line.strip()
        if not s or s == ">":
            return
        s = re.sub(r"^(> )+", "", s)             # stray terminal prompts
        if not s:
            return
        name = brain.D["name"]
        tag = "dim"
        m = re.match(rf'^{re.escape(name)} thinks: "(.*)"$', s)
        if m:
            self.thought.configure(text=f"“{m.group(1)}”")
            tag = "think"
        elif s.startswith("ACTION:"):
            self.action.configure(text=s.split("(->")[0].strip().replace("_", " "))
            self.voice.configure(text="")
            self.nav.configure(text="")
            tag = "act"
        elif s.startswith("VOICE:"):
            self.voice.configure(text="♪ " + s[6:].strip())
            tag = "snd"
        elif s.startswith("NAV:"):
            self.nav.configure(text="→ " + s[4:].strip())
            tag = "nav"
        elif s.startswith("[camera]"):
            self.ev_label.configure(text="saw: " + s[8:].strip(), fg=GREEN)
            tag = "cam"
        elif s.startswith("[voice] (ignored"):
            tag = "dim"                             # Byte's own bark reaching the mic
        elif s.startswith("[voice]"):
            self.ev_label.configure(text="heard: " + s[7:].strip(), fg=TEAL)
            tag = "voice"
        elif s.startswith("YOU:"):
            self.ev_label.configure(text="you typed: " + s[4:].strip(), fg=FG)
            tag = None
        elif s.startswith("[drive]"):
            tag = "nav"
        elif s.startswith("[profile updated]"):
            tag = "prof"
        elif "error" in s.lower() or s.startswith("IMU off") or "off (" in s:
            tag = "err"
        elif s.startswith(("Obeys", "Refuses", "Praised", "Scolded", "Registered", "Recognized")):
            tag = None
        self.log.configure(state="normal")
        self.log.insert("end", s + "\n", tag or ())
        if int(self.log.index("end-1c").split(".")[0]) > 600:
            self.log.delete("1.0", "100.0")
        self.log.see("end")
        self.log.configure(state="disabled")

    def _tick_log(self):
        try:
            while True:
                self.logbuf += LOGQ.get_nowait()
        except queue.Empty:
            pass
        if "\n" in self.logbuf:
            *lines, self.logbuf = self.logbuf.split("\n")
            for line in lines:
                self._log_line(line)
        self.root.after(100, self._tick_log)

    def _pill(self, k, text, color):
        self.pills[k].configure(text=text, fg="#0f1218" if color != PANEL2 else DIM, bg=color)

    def _tick_status(self):
        be = self.be
        b = be.body
        if b is not None and b.connected and be.drive is not None and not be.drive.enabled:
            be.drive.enable(True)   # motors stay ENABLED at all times (explicit request); the Pi's 0.4 s watchdog still stops movement if commands stop
        if b is None:
            self._pill("body", "BODY local", PANEL2)
        elif not b.connected:
            self._pill("body", "BODY LINK LOST", RED)
        else:
            temp = f" {b.pi_temp:.0f}°C" if b.pi_temp is not None else ""
            hot = (b.pi_temp or 0) >= 75 or bool(b.throttled)
            self._pill("body", f"BODY ok{temp}" + (" THROTTLED" if b.throttled else ""), YELLOW if hot else GREEN)
        if be.tracker is None:
            self._pill("imu", "IMU off", PANEL2)
        elif be.tracker.status or not be.tracker.ready:
            self._pill("imu", "IMU calibrating - don't touch", YELLOW)
        else:
            _, _, still = be.pose()
            self._pill("imu", f"IMU {'still' if still else 'moving'}", GREEN)
        if be.cam_ok:
            self._pill("cam", f"CAM {be.fps:.0f} fps", GREEN if be.fps >= 5 else YELLOW)
        else:
            self._pill("cam", "CAM " + be.cam_status[:30], RED if be.cam_status.startswith("error") else YELLOW)
        if be.eyes is None:
            self._pill("eyes", "EYES off", PANEL2)
        else:
            self._pill("eyes", f"EYES {be.eyes.current()}", PURPLE)
        if be.listener is None:
            self._pill("mic", "MIC off", PANEL2)
        elif time.monotonic() - be.heard_t < 4:
            self._pill("mic", f"MIC heard \"{be.heard[:24]}\"", TEAL)
        elif be.listener.state in ("no mic", "off"):
            self._pill("mic", f"MIC {be.listener.state}", RED)
        elif be.listener.state == "error":
            self._pill("mic", "MIC error (retrying)", RED)
        else:
            self._pill("mic", "MIC listening" if be.listener.ok else "MIC starting", GREEN if be.listener.ok else YELLOW)
        if be.player is None:
            self._pill("sound", "SOUND off", PANEL2)
        else:
            self._pill("sound", "SOUND barking" if be.player.is_busy() else "SOUND on",
                       ORANGE if be.player.is_busy() else GREEN)
        self._pill("ai", "AI on" if brain.narrate else "AI voice off", PURPLE if brain.narrate else PANEL2)
        d, n = be.drive, be.nav
        if d is None:
            self._pill("drive", "DRIVE off", PANEL2)
            self.motor_btn.configure(text="Motors: n/a", bg=PANEL2)
        else:
            task = n.status() if n else "idle"
            sim = " (sim)" if d.sim else ""
            if not d.enabled:
                self._pill("drive", f"MOTORS OFF{sim}" + ("" if task == "idle" else f" - would: {task[:28]}"), PANEL2)
            else:
                self._pill("drive", f"DRIVE{sim}: {task[:32]}", ORANGE if d.moving() else GREEN)
            self.motor_btn.configure(text=f"Motors: {'ON' if d.enabled else 'OFF'}",
                                     bg=ORANGE if d.enabled else PANEL2, activebackground=ORANGE if d.enabled else PANEL2)
        self.narr_btn.configure(text=f"AI voice: {'ON' if brain.narrate else 'OFF'}")
        self.thinking.configure(text="thinking..." if brain.lock.locked() else "")
        self.root.after(400, self._tick_status)

    def _tick_people(self):
        try:
            D = brain.D
            people = list(brain.S["people"].items())
            here = set(brain.S["here"])
            sig = repr((round(D["energy"]), round(D["happy"]),
                        [(k, round(p["rel"]), p["mood"], p.get("profile"), (p.get("where") or {}).get("desc"),
                          k in here) for k, p in people]))
        except Exception:
            self.root.after(700, self._tick_people)
            return
        if sig != self.people_sig:
            self.people_sig = sig
            t = self.ppl
            t.configure(state="normal")
            t.delete("1.0", "end")
            t.insert("end", f"{D['name']}  ", "h")
            t.insert("end", f"feels {brain.mood_word()}\n", "dim")
            t.insert("end", "energy     ", "dim"); t.insert("end", bar(D["energy"]), ("bar", "o"))
            t.insert("end", f" {D['energy']:.0f}\n", "dim")
            t.insert("end", "happiness  ", "dim"); t.insert("end", bar(D["happy"]), ("bar", "p"))
            t.insert("end", f" {D['happy']:.0f}\n\n", "dim")
            if not people:
                t.insert("end", "Nobody yet - step in front of the camera!\n", "dim")
            people.sort(key=lambda kp: (kp[0] not in here, -kp[1]["rel"]))
            for k, p in people:
                col = {GREEN: "g", BLUE: "b", YELLOW: "y", RED: "r"}[rel_color(p["rel"])]
                t.insert("end", "● " if k in here else "○ ", "g" if k in here else "dim")
                t.insert("end", p["name"] + "  ", "h")
                t.insert("end", f"{brain.label(p['rel'])}\n", col)
                t.insert("end", "    ")
                t.insert("end", bar(p["rel"]), ("bar", col))
                t.insert("end", f" {p['rel']:.0f}/100\n", "dim")
                info = f"mood: {p['mood']}"
                if p.get("gesture"):
                    info += f"  ·  last gesture: {p['gesture'].replace('_', ' ')}"
                if p.get("where") and k in here:
                    info += f"  ·  {p['where']['desc']}"
                t.insert("end", info + "\n", "info")
                if p.get("profile"):
                    t.insert("end", f"“{p['profile']}”\n", "prof")
                t.insert("end", "\n")
            t.configure(state="disabled")
        self.root.after(700, self._tick_people)

    def _tick_map(self):
        if self.canvas is None:
            return
        now = time.monotonic()
        if not self.dragging and now - self.last_map > 0.9:
            self.last_map = now
            try:
                self._draw_map(now)
            except Exception as e:
                print(f"[map] {e}")
        self.root.after(150, self._tick_map)

    def _draw_map(self, now):
        from map_view import label_color
        ax = self.ax
        elev, azim = ax.elev, ax.azim
        ax.cla()
        ax.set_facecolor(PANEL)
        for a in (ax.xaxis, ax.yaxis, ax.zaxis):
            a.set_pane_color((0.13, 0.16, 0.21, 1.0))
            a.label.set_color(DIM)
        ax.tick_params(colors=DIM, labelsize=8)
        pos, R, _ = self.be.pose()
        trail = self.be.tracker.get_trail() if self.be.tracker else np.zeros((0, 3))
        objs = []
        if self.be.perc:
            try:
                objs = self.be.perc.map_objects(now)
            except Exception:
                objs = []
        pts = [pos, np.zeros(3)]
        if len(trail) > 1:
            ax.plot(trail[:, 0], trail[:, 1], trail[:, 2], color="#6b7385", lw=1)
            pts.append(trail)
        ax.scatter(0, 0, 0, color=DIM, marker="x", s=30)
        for o in objs:
            p = o["pos"]
            c = label_color(o["name"])
            faded = o["age"] > 2.0
            ax.scatter(*p, s=140, marker="o", depthshade=False, facecolors="none" if faded else [c],
                       edgecolors=[c], linewidths=2)
            txt = o["name"].title() + (f" ({o['age']:.0f}s ago)" if faded else "")
            ax.text(p[0], p[1], p[2] + 0.12, txt, color=c, fontsize=10, fontweight="bold")
            pts.append(p)
        allp = np.vstack([np.atleast_2d(q) for q in pts])
        lo, hi = allp.min(axis=0), allp.max(axis=0)
        mid = (lo + hi) / 2
        half = max((hi - lo).max() / 2 * 1.2, 1.0)
        ax.set_xlim(mid[0] - half, mid[0] + half)
        ax.set_ylim(mid[1] - half, mid[1] + half)
        ax.set_zlim(mid[2] - half, mid[2] + half)
        ax.set_box_aspect((1, 1, 1))
        ax.scatter(*pos, color=RED, s=160, depthshade=False)
        ax.quiver(*pos, *(R[:, 0] * 0.3 * half), color=RED, lw=2.5)
        ax.text(pos[0], pos[1], pos[2] - 0.2 * half, "Byte", color=RED, fontsize=10, fontweight="bold")
        ax.set_xlabel("X forward (m)", fontsize=8)
        ax.set_ylabel("Y left (m)", fontsize=8)
        ax.set_zlabel("Z up (m)", fontsize=8)
        ax.view_init(elev, azim)
        self.canvas.draw_idle()


def main():
    ap = argparse.ArgumentParser(description="Byte dashboard")
    ap.add_argument("--body", default=RD.BODY_HOST, metavar="HOST",
                    help="Pi running body_server.py (or set BYTE_BODY); omit to use this machine's hardware")
    ap.add_argument("--laptop-audio", action="store_true",
                    default=os.environ.get("BYTE_LAPTOP_AUDIO") == "1",
                    help="use this laptop's mic and speaker (or set BYTE_LAPTOP_AUDIO=1)")
    args, _ = ap.parse_known_args()
    RD.BODY_HOST = args.body
    root = tk.Tk()
    be = Backend(laptop_audio=args.laptop_audio)
    Dashboard(root, be)
    def terminal():                      # typing in the terminal still works too
        while True:
            try:
                line = input()
            except (EOFError, KeyboardInterrupt):
                return
            if not RD.handle_line(line, be.bus, be.perc):   # be.perc looked up now, not at startup
                root.after(0, root.destroy)
                return
    threading.Thread(target=terminal, daemon=True).start()
    print("Byte dashboard started. Type commands in the box at the bottom (or here in the terminal).")
    root.mainloop()


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""
Byte demo - one command: start-up checks, then the live demo on the dashboard.

Laptop (Pi running body_server.py):   python demo\\demo.py --body rp4-langone.local
Everything on one machine:            python3 demo/demo.py

The dashboard is the normal one (camera with names, 3D map from the real IMU pose with people placed
where the camera sees them, Byte's mind from the real local AI). A checklist window shows the start-up
checks and ticks off each routine step as Byte does it. See README.md.
"""
import argparse
import os
import sys
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

import demo_logic as DL           # noqa: E402  (imports dog_brain + navigator, nothing GUI)


def demo_buttons(dash, be):
    """Swap the 'Pretend I said' buttons for the demo's backups."""
    import gui
    row = dash.motor_btn.master
    for w in list(row.winfo_children()):
        try:
            if w.cget("bg") == gui.TEAL or w.cget("text") == "Pretend I said:":
                w.destroy()
        except Exception:
            pass
    first = row.winfo_children()[0] if row.winfo_children() else None

    def gesture(g):
        import robodog as RD
        who = RD.current_speaker(be.perc) if be.perc else "someone"
        if who == "someone":
            print("[demo] nobody in view for that gesture")
            return
        be.bus.put({"event": "gesture", "person": who, "value": g})

    items = [("Backup:", None, None),
             ("Say \"Byte, spin!\"", lambda: be.say("Byte, spin!"), gui.TEAL),
             ("Say \"Stop\"", lambda: be.say("Stop"), gui.TEAL),
             ("Open palm", lambda: gesture("open_palm"), gui.BLUE),
             ("Thumbs up", lambda: gesture("thumbs_up"), gui.GREEN),
             ("Thumbs down", lambda: gesture("thumbs_down"), gui.PURPLE),
             ("Eye show", lambda: be.bus.put({"event": "_text", "value": "eyes"}), gui.ORANGE)]
    for text, cmd, color in items:
        if cmd is None:
            w = gui.tk.Label(row, text=text, bg=gui.BG, fg=gui.DIM, font=gui.SMALL)
        else:
            w = dash._btn(row, text, cmd, color)
        w.pack(side="left", padx=2, before=first) if first else w.pack(side="left", padx=2)


def demo_dashboard_class():
    """The normal dashboard, plus the camera's field of view drawn on the 3D map."""
    import math
    import numpy as np
    import geometry as geo
    import gui

    class DemoDashboard(gui.Dashboard):
        def _draw_map(self, now):
            super()._draw_map(now)
            pos, R, _ = self.be.pose()
            ax = self.ax
            half = (ax.get_xlim()[1] - ax.get_xlim()[0]) / 2
            reach = 0.6 * half
            fwd, left = R[:, 0], R[:, 1]
            a = math.radians(geo.HFOV_DEG / 2)
            ends = [pos + reach * (math.cos(s * a) * fwd + math.sin(s * a) * left) for s in (-1, 1)]
            for e in ends:
                ax.plot(*zip(pos, e), color=gui.YELLOW, lw=1.2, alpha=0.8)
            ax.plot(*zip(*ends), color=gui.YELLOW, lw=1.2, alpha=0.8)
            ax.text(*(pos + reach * fwd), "camera", color=gui.YELLOW, fontsize=8)
            self.canvas.draw_idle()

    return DemoDashboard


def main():
    ap = argparse.ArgumentParser(description="Byte demo (dashboard + demo routine)")
    ap.add_argument("--body", default=os.environ.get("BYTE_BODY", ""), metavar="HOST",
                    help="Pi running body_server.py (or set BYTE_BODY); omit to use this machine's hardware")
    ap.add_argument("--no-laptop-audio", action="store_true", help="don't use this computer's mic/speaker")
    args = ap.parse_args()

    os.chdir(ROOT)
    import gui                                  # needs cv2, numpy, PIL.ImageTk, tkinter
    import robodog as RD
    import dog_brain as brain
    RD.BODY_HOST = args.body
    DL.install()

    root = gui.tk.Tk()
    be = gui.Backend(laptop_audio=not args.no_laptop_audio)
    DL.STATE["be"] = be
    dash = demo_dashboard_class()(root, be)
    root.title("Byte - demo")
    demo_buttons(dash, be)
    from checklist import ChecklistWindow
    ChecklistWindow(root, be, remote=bool(args.body))

    def terminal():
        while True:
            try:
                line = input()
            except (EOFError, KeyboardInterrupt):
                return
            if not RD.handle_line(line, be.bus, be.perc):
                root.after(0, root.destroy)
                return
    threading.Thread(target=terminal, daemon=True).start()
    print(f"Byte DEMO. Real AI: {brain.DOG_MODEL} at {brain.URL}")
    print("Routine: show your face -> say \"Byte, spin\" -> open palm -> thumbs up -> thumbs down.")
    print("Motors enable automatically when the Pi connects. STOP button / space bar stop at once.")
    print(f"Typed: spin | stop | eyes   (AI narration {'on' if brain.narrate else 'off'})")
    root.mainloop()


if __name__ == "__main__":
    main()

import os as _os, sys as _sys
HERE = _os.path.dirname(_os.path.abspath(__file__))
ROOT = _os.path.dirname(HERE)
_sys.path.insert(0, ROOT); _sys.path.insert(0, HERE)
import tkinter as tk, time
from matplotlib.figure import Figure
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.backend_bases import MouseEvent
root = tk.Tk(); root.geometry("600x500")
fig = Figure(figsize=(3, 2), dpi=80); ax = fig.add_subplot(projection="3d"); ax.view_init(25, -60)
c = FigureCanvasTkAgg(fig, master=root); c.get_tk_widget().pack(fill="both", expand=True)
root.update(); c.draw(); root.update()
w, h = c.get_width_height()
def ev(name, x, y, button=1):
    e = MouseEvent(name, c, x, y, button=button); c.callbacks.process(name, e)
before = (ax.elev, ax.azim)
ev("button_press_event", w/2, h/2); 
for i in range(1, 6): ev("motion_notify_event", w/2 + 20*i, h/2 + 5*i)
ev("button_release_event", w/2 + 100, h/2 + 25)
ax.cla(); ax.view_init(ax.elev, ax.azim)   # what the dashboard does on refresh
print("view before", before, "after drag", (round(ax.elev,1), round(ax.azim,1)))
root.destroy()

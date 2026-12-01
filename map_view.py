"""Renders the 3D map (bot = red dot, trail, objects) to an OpenCV image."""
import zlib

import cv2
import matplotlib
matplotlib.use("Agg")  # draw off-screen, show through OpenCV (no GUI toolkit clashes)
import matplotlib.pyplot as plt
import numpy as np

PALETTE = plt.get_cmap("tab10").colors


def label_color(label):
    return PALETTE[zlib.crc32(label.encode()) % len(PALETTE)]


class MapView:
    def __init__(self, width=640, height=480):
        dpi = 100
        self.fig = plt.figure(figsize=(width / dpi, height / dpi), dpi=dpi)
        self.ax = self.fig.add_subplot(projection="3d")
        self.fig.subplots_adjust(left=0, right=0.95, bottom=0.04, top=0.93)
        self.elev, self.azim = 25.0, -60.0

    def rotate(self, d_azim=0.0, d_elev=0.0):
        self.azim += d_azim
        self.elev = float(np.clip(self.elev + d_elev, -89, 89))

    def render(self, pos, R, trail, objects, status=""):
        ax = self.ax
        ax.cla()

        if len(trail) > 1:
            ax.plot(trail[:, 0], trail[:, 1], trail[:, 2], color="0.6", lw=1)

        ax.scatter(0, 0, 0, color="black", marker="x", s=40)   # start point
        pts = [pos, np.zeros(3)] + ([trail] if len(trail) else [])
        for o in objects:
            p = o["pos"]
            c = label_color(o["label"])
            name = o.get("name", o["label"])
            age = o.get("age", 0.0)
            if o.get("movable"):
                faded = age > 2.0                            # not seen for a bit: hollow + "seen Ns ago"
                ax.scatter(*p, s=110, marker="o", depthshade=False,
                           facecolors="none" if faded else [c], edgecolors=[c], linewidths=2)
                if faded:
                    name += f" ({age:.0f}s ago)"
            else:
                ax.scatter(*p, color=c, s=60, marker="s", depthshade=False)
            ax.text(p[0], p[1], p[2] + 0.08, name, color=c, fontsize=8)
            pts.append(p)

        allp = np.vstack([np.atleast_2d(p) for p in pts])
        lo, hi = allp.min(axis=0), allp.max(axis=0)
        mid = (lo + hi) / 2
        half = max((hi - lo).max() / 2 * 1.15, 1.0)
        ax.set_xlim(mid[0] - half, mid[0] + half)
        ax.set_ylim(mid[1] - half, mid[1] + half)
        ax.set_zlim(mid[2] - half, mid[2] + half)
        ax.set_box_aspect((1, 1, 1))

        # bot (red dot) + heading arrow along its forward (body X) axis
        ax.scatter(*pos, color="red", s=90, depthshade=False)
        ax.quiver(*pos, *(R[:, 0] * 0.25 * half), color="red", lw=2)
        ax.set_xlabel("X fwd (m)", fontsize=8)
        ax.set_ylabel("Y left (m)", fontsize=8)
        ax.set_zlabel("Z up (m)", fontsize=8)
        ax.tick_params(labelsize=7)
        ax.view_init(elev=self.elev, azim=self.azim)
        self.fig.suptitle(status, fontsize=9)

        self.fig.canvas.draw()
        img = np.asarray(self.fig.canvas.buffer_rgba())[:, :, :3]
        return cv2.cvtColor(img, cv2.COLOR_RGB2BGR)

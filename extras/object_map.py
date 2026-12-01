"""
Object map in world coordinates.

Static things (chair, tv, bottle...): repeat sightings are averaged into one point.
Movable things (person, dog, cat): each gets an ID ("person 1") and an appearance
signature (clothing color histogram). Every new sighting is matched to the right
ID and that ID's location is UPDATED -> if person 1 walks to another spot, the
map moves person 1 there instead of leaving a stale copy behind.
"""
import numpy as np

MOVABLE = {"person", "dog", "cat"}

# static objects
MERGE_RADIUS = 0.6   # m: same label closer than this = same object (grows with range)
MIN_HITS = 3         # sightings before a static object is shown
MAX_WEIGHT = 20      # caps averaging so a static object can still settle somewhere new

# movable objects
TRACK_MIN_HITS = 2       # sightings before a new person is shown
WALK_SPEED = 1.5         # m/s: how far someone can plausibly walk between sightings
TRACK_GATE = 1.0         # m: base match radius (plus walking allowance, plus range noise)
APP_MAX = 0.55           # appearance distance (0 same .. 1 different) allowed for a nearby match
APP_SAME = 0.30          # this similar = same person even if they show up far away
POS_SMOOTH = 0.5         # 0..1: how fast a tracked position follows new sightings
HIST_SMOOTH = 0.2        # how fast the appearance signature adapts (lighting changes)

STALE_S = 5.0            # unconfirmed sightings older than this are dropped


def app_dist(h1, h2):
    """Bhattacharyya distance between two L1-normalized histograms (0 = identical)."""
    if h1 is None or h2 is None:
        return 0.45          # unknown: neutral, relies on distance
    bc = float(np.sum(np.sqrt(h1 * h2)))
    return float(np.sqrt(max(0.0, 1.0 - bc)))


class ObjectMap:
    def __init__(self):
        self.objs = []
        self.counters = {}

    def _new(self, ob, now):
        label = ob["label"]
        o = {"label": label, "name": label, "pos": np.asarray(ob["pos"], float).copy(),
             "hits": 1, "last": now, "first": now, "movable": label in MOVABLE,
             "hist": ob.get("hist")}
        if o["movable"]:
            self.counters[label] = self.counters.get(label, 0) + 1
            o["name"] = f"{label} {self.counters[label]}"
        self.objs.append(o)
        return o

    # ---------- one camera frame of observations ----------
    def update(self, observations, now):
        """observations: list of dict(label, pos, rng, hist). Returns the name given to each."""
        names = [None] * len(observations)

        # static: merge into nearest same-label object
        for i, ob in enumerate(observations):
            if ob["label"] in MOVABLE:
                continue
            pos = np.asarray(ob["pos"], float)
            radius = max(MERGE_RADIUS, 0.25 * ob["rng"])
            best, bd = None, float("inf")
            for o in self.objs:
                if o["label"] == ob["label"]:
                    d = np.linalg.norm(o["pos"] - pos)
                    if d < bd:
                        best, bd = o, d
            if best is not None and bd < radius:
                n = min(best["hits"], MAX_WEIGHT)
                best["pos"] = (best["pos"] * n + pos) / (n + 1)
                best["hits"] += 1
                best["last"] = now
            else:
                best = self._new(ob, now)
            names[i] = best["name"]

        # movable: one-to-one matching per frame (two people in view -> two IDs)
        idx = [i for i, ob in enumerate(observations) if ob["label"] in MOVABLE]
        pairs = []
        for i in idx:
            ob = observations[i]
            pos = np.asarray(ob["pos"], float)
            for t in self.objs:
                if t["label"] != ob["label"] or not t["movable"]:
                    continue
                dist = float(np.linalg.norm(t["pos"] - pos))
                gate = TRACK_GATE + 0.2 * ob["rng"] + WALK_SPEED * (now - t["last"])
                app = app_dist(ob.get("hist"), t["hist"])
                if dist <= gate and app < APP_MAX:
                    pairs.append((app + 0.3 * dist / gate, i, t, False))
                elif app < APP_SAME:                       # looks the same, moved far: re-identify
                    pairs.append((app + 0.5, i, t, True))
        pairs.sort(key=lambda p: p[0])
        used_obs, used_trk = set(), set()
        for cost, i, t, jumped in pairs:
            if i in used_obs or id(t) in used_trk:
                continue
            used_obs.add(i)
            used_trk.add(id(t))
            ob = observations[i]
            pos = np.asarray(ob["pos"], float)
            if jumped:
                t["pos"] = pos.copy()                       # they moved: put them where they are now
            else:
                t["pos"] = t["pos"] + POS_SMOOTH * (pos - t["pos"])
            if ob.get("hist") is not None:
                if t["hist"] is None:
                    t["hist"] = ob["hist"]
                else:
                    h = (1 - HIST_SMOOTH) * t["hist"] + HIST_SMOOTH * ob["hist"]
                    t["hist"] = h / h.sum()
            t["hits"] += 1
            t["last"] = now
            names[i] = t["name"]
        for i in idx:
            if i not in used_obs:
                names[i] = self._new(observations[i], now)["name"]
        return names

    def prune(self, now):
        keep = []
        for o in self.objs:
            need = TRACK_MIN_HITS if o["movable"] else MIN_HITS
            if o["hits"] >= need or now - o["last"] < STALE_S:
                keep.append(o)
        self.objs = keep

    def confirmed(self, now=None):
        out = []
        for o in self.objs:
            need = TRACK_MIN_HITS if o["movable"] else MIN_HITS
            if o["hits"] >= need:
                o = dict(o)
                o["age"] = 0.0 if now is None else now - o["last"]
                out.append(o)
        return out

    def clear(self):
        self.objs = []
        self.counters = {}

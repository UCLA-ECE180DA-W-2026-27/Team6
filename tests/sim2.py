import os as _os, sys as _sys
HERE = _os.path.dirname(_os.path.abspath(__file__))
ROOT = _os.path.dirname(HERE)
_sys.path.insert(0, ROOT); _sys.path.insert(0, HERE)
_sys.modules["gpiozero"] = None   # fake motors/eyes only, even on the Pi (never toggle the real pins)
import sys, time, math, types
sys.path.insert(0, ".")
exec(open(_os.path.join(HERE, "sim_drive.py")).read().split('print("--- closed-loop')[0])
# person 45 deg to the left: seen a moment ago at that bearing, now outside the 54 deg view
class SeededPerc(FakePerc):
    def __init__(self, w):
        super().__init__(w)
        self.people["varish"] = types.SimpleNamespace(where={"dist": 1.56, "bearing": 40.0, "desc": ""}, last_seen=time.monotonic() - 2)
orig = FakePerc
FakePerc = SeededPerc
run("nuzzle: person last seen 40 deg left (out of view)", "nuzzle", (1.1, 1.1), secs=12)
FakePerc = orig
w = None
import threading
def hide():
    time.sleep(1.0)
    for w_ in [x for x in gc.get_objects() if isinstance(x, World)]: w_.visible = False
import gc
threading.Thread(target=hide, daemon=True).start()
run("follow: person disappears after 1 s", "follow", (2.0, 0.0), secs=12)

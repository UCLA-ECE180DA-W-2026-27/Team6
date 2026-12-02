#!/usr/bin/env python3
"""
Step 2: can each demo action be carried out?  (no inputs, no AI)

  python3 demo/test_action.py                        no hardware: fake drive/eyes/speaker, prints ALL PASSED
  python demo\\test_action.py --live --body HOST      real: eye show on the Pi display, every demo sound on
                                                     the laptop speaker, spin 3 s on the right track, stop.
                                                     TRACKS OFF THE GROUND.
"""
import argparse
import os
import sys
import tempfile
import threading
import time
import types

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT); sys.path.insert(0, HERE)
sys.modules.setdefault("gpiozero", None)

import dog_brain as brain                      # noqa: E402
_TMP = tempfile.mkdtemp(prefix="byte_demo_")
brain.MEM = os.path.join(_TMP, "dog_memory.json"); brain.S = brain.default_state(); brain.D = brain.S["dog"]
import demo_logic as DL                        # noqa: E402

FAILS = []
DEMO_SOUNDS = sorted({x for k in ("greet", "spin", "happy", "sad") for x in DL.STEPS[k].allowed})


def check(cond, what):
    print(("  ok   " if cond else "  FAIL ") + what, flush=True)
    if not cond:
        FAILS.append(what)


class FakeDrive:
    def __init__(self):
        self.enabled, self.sim, self.left, self.right = True, True, 0.0, 0.0
        self.log, self.lock = [], threading.Lock()

    def set(self, l, r):
        with self.lock:
            self.left, self.right = l, r
            self.log.append((time.monotonic(), l, r))

    def stop(self):
        self.set(0.0, 0.0)


class FakeEyes:
    def __init__(self):
        self.moods = []

    def set_mood(self, m, hold_s=8.0):
        self.moods.append(m)

    def mood_from_sound(self, s):
        pass


class FakePlayer:
    def __init__(self):
        self.played = []

    def play(self, name):
        self.played.append(name)

    def is_busy(self):
        return False


def offline():
    print("spin: right track only, steady, until stopped")
    d = FakeDrive()
    nav = DL.DemoNav(d, lambda: None, None)
    nav.do("spin")
    time.sleep(1.0)
    with d.lock:
        cmds = [(l, r) for _, l, r in d.log]
        n = len(cmds)
    check(n >= 15, f"{n} commands in 1 s (~20 Hz keeps the 0.4 s watchdog fed)")
    check(set(cmds) == {(0.0, DL.SPIN_POWER)}, f"every command is left 0, right +{DL.SPIN_POWER} (counter-clockwise)")
    check(nav.status().startswith("spinning"), "status says spinning")
    t0 = time.monotonic()
    nav.cancel()
    time.sleep(0.15)
    with d.lock:
        after = [(l, r) for t, l, r in d.log if t > t0]
    check(after and set(after) == {(0.0, 0.0)}, "cancel -> stop, no spin command after it")
    check(nav.status() == "idle", "status idle after stop")

    print("safety limit")
    DL.SPIN_MAX_S, keep = 0.5, DL.SPIN_MAX_S
    d2 = FakeDrive()
    nav2 = DL.DemoNav(d2, lambda: None, None)
    nav2.do("spin")
    time.sleep(1.0)
    DL.SPIN_MAX_S = keep
    check((d2.left, d2.right) == (0.0, 0.0) and nav2.status() == "idle", "spin ends by itself at SPIN_MAX_S")

    print("other demo actions never drive")
    for a in ("sit", "bark", "wag_tail", "whimper"):
        d3 = FakeDrive()
        nav3 = DL.DemoNav(d3, lambda: None, None)
        nav3.do(a)
        time.sleep(0.2)
        check(all((l, r) == (0.0, 0.0) for _, l, r in d3.log), f"{a}: no track motion")

    print("perform(): only the driving happens at once (sound/eyes wait for the AI)")
    for k in ("greet", "spin", "stop", "happy", "sad"):
        be = types.SimpleNamespace(nav=DL.DemoNav(FakeDrive(), lambda: None, None), eyes=FakeEyes(),
                                   player=FakePlayer())
        DL.perform(DL.STEPS[k], be)
        check(not be.eyes.moods and not be.player.played, f"{k}: no sound/eyes before the AI answers")
        be.nav.cancel()
    be = types.SimpleNamespace(nav=DL.DemoNav(FakeDrive(), lambda: None, None), eyes=FakeEyes(), player=FakePlayer())
    DL.perform(DL.STEPS["spin"], be)
    check(DL.perform(DL.STEPS["greet"], be) is False, "no re-greeting while spinning")
    DL.perform(DL.STEPS["stop"], be)
    time.sleep(0.1)
    check(be.nav.drive.right == 0.0, "stop step stops the spin")

    print("express(): the AI's sound on the speaker + matching eyes")
    for k, snd, mood in (("greet", "curious_huff", "curious"), ("spin", "excited_bark", "excited"),
                         ("stop", "none", "neutral"), ("happy", "happy_bark", "happy"),
                         ("happy", "excited_bark", "excited"), ("sad", "sad_whine", "sad"),
                         ("sad", "scared_whimper", "sad")):
        be = types.SimpleNamespace(eyes=FakeEyes(), player=FakePlayer())
        DL.express(DL.STEPS[k], snd, be)
        check(be.eyes.moods == [mood] and be.player.played == ([] if snd == "none" else [snd]),
              f"{k} + {snd}: eyes {mood}")

    print("think(): AI pick validated (fake AI answers)")
    import dog_brain as B
    for k, ai_sound, want in (("happy", "excited_bark", "excited_bark"), ("happy", "sad_whine", "happy_bark"),
                              ("sad", "scared_whimper", "scared_whimper"), ("spin", None, "excited_bark")):
        DL._llm = lambda *a, s=ai_sound, **kw: ({"thought": "hm", "extras": [], "sound": s, "does": "x"}
                                                if s else None)
        be = types.SimpleNamespace(eyes=FakeEyes(), player=FakePlayer())
        got = DL.think(DL.STEPS[k], None, "test", be)
        check(got == want and be.player.played == [want], f"{k}: AI said {ai_sound} -> plays {want}")
    DL._llm = B.llm
    check(len(B.SOUNDS) == 8 and B.llm.__name__ == "llm" and B.on_action is None,
          "brain's sound list, llm and hooks restored afterwards")

    print("eye show")
    e = FakeEyes()
    DL.eye_show(e, per_s=0, sleep=lambda s: None)
    from eyes import MOODS
    check(e.moods == list(MOODS) + ["neutral"], f"all {len(MOODS)} moods in order, back to neutral")

    print("laptop speaker clips")
    try:
        from audio_module_laptop.audio_player import CLIP_FOR_SOUND, ensure_clips
        ensure_clips()
        for s in DEMO_SOUNDS:
            check(s in CLIP_FOR_SOUND and CLIP_FOR_SOUND[s].exists(), f"{s} -> {CLIP_FOR_SOUND[s].name}")
    except ImportError as ex:
        print(f"  (skipped: {ex})")
    print("\nALL PASSED" if not FAILS else f"\n{len(FAILS)} FAILED: {FAILS}")
    return not FAILS


def live(host, yes):
    import robodog as RD
    body = RD.connect_body(host) if host else None
    if body:
        drive, eyes = body.drive, body.eyes
    else:
        from drive import Drive
        from eyes import start_eyes
        drive, eyes = Drive(), start_eyes()
    from audio_module_laptop.audio_player import LaptopPlayer
    player = LaptopPlayer()
    try:
        print("\n1) Eye show (watch the display)")
        if eyes:
            DL.eye_show(eyes)
        else:
            print("   no eye display")
        print("\n2) Sounds on this computer's speaker")
        for s in DEMO_SOUNDS:
            print(f"   {s}")
            player.play(s)
            time.sleep(max(0.5, player.busy_until - time.monotonic() - 1.0))
        print("\n3) Spin counter-clockwise, right track only, 3 s")
        if not yes and input("   Are the tracks OFF the ground? [y/N] ").strip().lower() != "y":
            print("   skipped")
            return
        nav = DL.DemoNav(drive, lambda: None, None)
        drive.enable(True)
        time.sleep(0.5)
        nav.do("spin")
        seen = []
        for _ in range(30):
            time.sleep(0.1)
            seen.append((drive.left, drive.right))
        nav.cancel()
        time.sleep(0.5)
        print(f"   tracks reported while spinning: {sorted(set(seen))}  (want (0.0, 1.0))")
        print(f"   after stop: left {drive.left:+.0f} right {drive.right:+.0f}  (want 0, 0)")
    finally:
        drive.enable(False)
        if body:
            body.close()
        elif eyes:
            eyes.stop()
        print("done (motors disabled)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--body", default=os.environ.get("BYTE_BODY", ""), metavar="HOST")
    ap.add_argument("--yes", action="store_true", help="don't ask before the spin")
    a = ap.parse_args()
    if a.live:
        live(a.body, a.yes)
    else:
        sys.exit(0 if offline() else 1)

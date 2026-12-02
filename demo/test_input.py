#!/usr/bin/env python3
"""
Step 1: do inputs turn into the right decision?  (no actions are taken)

  python3 demo/test_input.py                          no hardware: fixed cases, prints ALL PASSED
  python demo\\test_input.py --live --body HOST        laptop mic + Pi camera: prints what Byte detects
                                                      and what it WOULD do. Never moves, never plays a sound.
"""
import argparse
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT); sys.path.insert(0, HERE)
sys.modules.setdefault("gpiozero", None)       # never touch real pins from a test

import dog_brain as brain                      # noqa: E402
_TMP = tempfile.mkdtemp(prefix="byte_demo_")   # never touch the real memory files
brain.MEM = os.path.join(_TMP, "dog_memory.json"); brain.S = brain.default_state(); brain.D = brain.S["dog"]
import demo_logic as DL                        # noqa: E402

FAILS = []


def check(cond, what):
    print(("  ok   " if cond else "  FAIL ") + what, flush=True)
    if not cond:
        FAILS.append(what)


def kind(ev):
    s = DL.decide(ev)
    return s.kind if s else None


def offline():
    print("speech (incl. things Whisper tends to write)")
    cases = {"Byte, spin!": "spin", "Hey Byte spin": "spin", "Bite, spin.": "spin", "spin": "spin",
             "Byte spinning": "spin", "Byte, spend!": "spin", "Can you spin around?": "spin",
             "Stop!": "stop", "Byte stop": "stop", "stop spinning": "stop", "Sit.": "stop",
             "Good boy!": None, "What are you looking at?": None, "": None, "Thank you.": None}
    for text, want in cases.items():
        check(kind({"event": "_speech", "value": text, "person": "someone"}) == want, f"{text!r:28} -> {want}")
    check(kind({"event": "_text", "value": "eyes"}) == "eyes", "typed 'eyes' -> eye show")

    print("camera")
    cam = [("new_person", "", "greet"), ("gesture", "open_palm", "stop"), ("gesture", "thumbs_up", "happy"),
           ("gesture", "thumbs_down", "sad"), ("gesture", "peace", None), ("gesture", "fist", None),
           ("gesture", "point", None), ("mood", "happy", None), ("mood", "sad", None),
           ("location", "", None), ("leave", "", None)]
    for e, v, want in cam:
        check(kind({"event": e, "person": "person_1", "value": v}) == want, f"{e} {v:12} -> {want}")

    print("each step: action / default sound / sounds the AI may pick / drive")
    want = {"greet": ("bark", "curious_huff", None), "spin": ("spin", "excited_bark", "spin"),
            "stop": ("sit", "none", "stop"), "happy": ("wag_tail", "happy_bark", None),
            "sad": ("whimper", "sad_whine", None)}
    from eyes import MOODS
    for k, w in want.items():
        s = DL.STEPS[k]
        check((s.action, s.sound, s.drive) == w, f"{k:6} -> {w}")
        check(s.sound in s.allowed and s.action in brain.ACTIONS and set(s.allowed) <= set(brain.SOUNDS),
              f"{k:6} AI may pick {list(s.allowed)}")
        check(all(DL.mood_for(s, snd) in MOODS for snd in s.allowed), f"{k:6} every pick has an eye mood")
    check(not set(DL.STEPS["happy"].allowed) & {"sad_whine", "scared_whimper", "angry_growl"},
          "thumbs up can't sound sad")
    check({DL.mood_for(DL.STEPS["sad"], x) for x in DL.STEPS["sad"].allowed} == {"sad"},
          "thumbs down always shows sad eyes")
    check(DL.mood_for(DL.STEPS["happy"], "excited_bark") == "excited", "eyes follow the AI's sound")
    try:
        from audio_module_laptop.audio_player import CLIP_FOR_SOUND
        for k in ("greet", "spin", "stop", "happy", "sad"):
            snds = [x for x in DL.STEPS[k].allowed if x != "none"]
            check(all(x in CLIP_FOR_SOUND for x in snds), f"{k:6} every allowed sound has a laptop clip")
    except ImportError as e:
        print(f"  (laptop clip check skipped: {e})")
    check(not brain.S["people"], "decide() has no side effects on Byte's memory")
    print("\nALL PASSED" if not FAILS else f"\n{len(FAILS)} FAILED: {FAILS}")
    return not FAILS


def live(host):
    """Real inputs, decisions printed only."""
    import cv2
    import robodog as RD
    from perception import Perception
    import perception
    perception.GESTURE_HOLD_S, perception.GESTURE_COOLDOWN_S = DL.GESTURE_HOLD_S, DL.GESTURE_COOLDOWN_S
    db = os.path.join(_TMP, "face_db.json")
    if os.path.exists(RD.FACE_DB):
        shutil.copy(RD.FACE_DB, db)           # recognise known people; new enrolments go to the temp copy

    def show(src, ev):
        s = DL.decide(ev)
        what = (f"{s.kind.upper():6} action={s.action} drive={s.drive} AI picks from {list(s.allowed)}"
                if s else "(ignored)")
        val = ev.get("value", "")
        print(f"[{src}] {ev.get('person', '')} {ev['event']} {val!r:24} -> {what}", flush=True)

    listener = None
    try:
        import voice
        from audio_module_laptop.whisper_audio2txt import find_laptop_mic
        voice.MIC_DEVICE = find_laptop_mic()
        listener = voice.VoiceListener(lambda t: show("mic", {"event": "_speech", "value": t, "person": "someone"}))
        listener.start()
    except Exception as e:
        print(f"[voice] off ({e})")

    body = RD.connect_body(host) if host else None
    camera = body.camera if body else RD.Camera()
    perc = Perception(RD.MODELS, db)
    print("Live input test: show your face, say \"Byte, spin\", show open palm / thumbs up / thumbs down. q quits.")
    try:
        while True:
            ok, frame = camera.read()
            if not ok:
                if body:
                    continue
                break
            events, frame = perc.process(frame, time.monotonic())
            for ev in events:
                if ev["event"] != "location":
                    show("camera", ev)
            cv2.imshow("Byte input test (q quits)", frame)
            if cv2.waitKey(1) & 0xFF == ord("q"):
                break
    except KeyboardInterrupt:
        pass
    finally:
        if listener:
            listener.stop()
        camera.release()
        if body:
            body.close()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--body", default=os.environ.get("BYTE_BODY", ""), metavar="HOST")
    a = ap.parse_args()
    if a.live:
        live(a.body)
    else:
        sys.exit(0 if offline() else 1)

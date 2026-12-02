"""
Demo routine for Byte: the decision layer and the spin behaviour, kept apart from the main program.

  face seen            -> greet (AI: curious / happy / excited), no driving
  "Byte, spin"         -> counter-clockwise spin, RIGHT track only: 10 s on, 3 s pause, repeating until stopped (SPIN_MAX_S cap)
  open palm / "stop"   -> stop at once, sit
  thumbs up            -> AI: happy or excited bark, matching eyes
  thumbs down          -> AI: sad whine or scared whimper, sad eyes
  "eyes" (typed/button)-> eye show: every mood in turn

Python owns the driving (spin / stop happen the moment the input arrives). The real local AI
(Ollama) picks Byte's reaction - the sound, and with it the eye mood - and writes the thought.
Its pick is checked against what fits the step; an off-script pick is corrected and logged.
Byte always obeys in the demo. Hardware is reached through whatever the dashboard booted
(be.nav / be.eyes / be.player), so this works locally or with the Pi as the body.
"""
import collections
import os
import re
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import dog_brain as brain          # noqa: E402
import navigator                   # noqa: E402

SPIN_POWER = 1.0           # right track forward; left track off (it doesn't work right now)
SPIN_ON_S = 10.0           # each burst of spinning
SPIN_PAUSE_S = 3.0         # rest between bursts
SPIN_MAX_S = 300.0         # safety: the spin loop never runs longer than this
MOOD_HOLD_S = 10.0         # how long the eyes keep a demo mood
EYE_SHOW_S = 2.0           # per mood in the eye show
GESTURE_HOLD_S = 0.25      # palm held this long counts (main program: 0.5 s); the spin gives only a short look
GESTURE_COOLDOWN_S = 2.0   # same gesture again after this long (main program: 5 s), for rehearsals
STALE_S = 15.0             # gestures/greetings older than this when the brain gets to them are skipped

Step = collections.namedtuple("Step", "kind action sound allowed mood drive")
# sound   = default if the AI gives no (usable) answer
# allowed = sounds the AI may pick for this step (anything else is corrected to `sound`)
# mood    = fixed eye mood, or None = follow the sound (eyes.SOUND_TO_MOOD)
STEPS = {
    "greet": Step("greet", "bark", "curious_huff", ("curious_huff", "happy_bark", "excited_bark"), None, None),
    "spin": Step("spin", "spin", "excited_bark", ("excited_bark", "happy_bark"), None, "spin"),
    "stop": Step("stop", "sit", "none", ("none", "happy_bark", "curious_huff"), None, "stop"),
    "happy": Step("happy", "wag_tail", "happy_bark", ("happy_bark", "excited_bark"), None, None),
    "sad": Step("sad", "whimper", "sad_whine", ("sad_whine", "scared_whimper"), "sad", None),
    "eyes": Step("eyes", None, None, (), None, None),
}
SOUND_TO_MOOD = {"happy_bark": "happy", "excited_bark": "excited", "sad_whine": "sad",
                 "angry_growl": "angry", "scared_whimper": "scared", "curious_huff": "curious",
                 "sleepy_yawn": "sleepy", "none": "neutral"}     # same as eyes.SOUND_TO_MOOD (+ none)


def mood_for(step, sound):
    return step.mood or SOUND_TO_MOOD.get(sound, "neutral")


WHY = {     # what the LLM is told happened
    "greet": "you see {who} in front of you",
    "spin": "{who} told you to spin, so you spin around",
    "stop": "{who} told you to stop, so you stop spinning and sit",
    "happy": "{who} gave you a thumbs up",
    "sad": "{who} gave you a thumbs down",
}

SPIN_RE = re.compile(r"\b(spin|spins|spinning|spun|spend|spen|spine|turn around)\b")
STOP_RE = re.compile(r"\b(stop|stopped|stopping|halt|freeze|sit)\b")
EYES_RE = re.compile(r"^\s*(eyes|eye show|show eyes)\s*$")


def decide_text(text):
    """Speech or typed text -> step kind, or None. Whisper-tolerant; 'stop' wins over 'spin'."""
    t = re.sub(r"[^a-z' ]", " ", text.lower())
    if EYES_RE.match(t):
        return "eyes"
    if STOP_RE.search(t):
        return "stop"
    if SPIN_RE.search(t):
        return "spin"
    ev = brain.parse_speech(text, "someone")
    if ev["event"] == "command":
        return {"spin": "spin", "sit": "stop"}.get(ev["value"])
    return None


def decide(ev):
    """One event (camera / mic / typed) -> Step, or None if the demo ignores it. No side effects."""
    e = ev.get("event")
    if e == "new_person":
        kind = "greet"
    elif e == "gesture":
        kind = {"open_palm": "stop", "thumbs_up": "happy", "thumbs_down": "sad"}.get(ev.get("value"))
    elif e in ("_speech", "_text"):
        kind = decide_text(ev.get("value", ""))
    else:
        kind = None                          # mood, location, leave, other gestures: no reaction
    return STEPS[kind] if kind else None


# ---------------- actions ----------------
class DemoNav(navigator.Navigator):
    """Navigator with only two behaviours: spin (right track only, until cancelled) and stop."""

    def _behavior(self, action, key):
        if action == "spin":
            return self._spin_right_track(), "spinning (right track only)"
        self.drive.stop()
        return None, action

    def _spin_right_track(self):
        start = time.monotonic()
        while time.monotonic() - start < SPIN_MAX_S:
            in_burst = (time.monotonic() - start) % (SPIN_ON_S + SPIN_PAUSE_S) < SPIN_ON_S
            yield 0.0, SPIN_POWER if in_burst else 0.0
        print(f"[drive] spin safety limit ({SPIN_MAX_S:g} s) - stopping")


def eye_show(eyes, per_s=EYE_SHOW_S, sleep=time.sleep):
    from eyes import MOODS
    print(f"[eyes] eye show: {', '.join(MOODS)}")
    for m in MOODS:
        eyes.set_mood(m, per_s + 0.5)
        print(f"[eyes] {m}")
        sleep(per_s)
    eyes.set_mood("neutral", 1.0)


def is_spinning(be):
    nav = getattr(be, "nav", None)
    return bool(nav) and nav.status().startswith("spinning")


def perform(step, be):
    """The physical part Python owns: driving (and the eye show). Runs the moment the input arrives,
    before the AI is asked, so 'stop' is instant even while the brain is still thinking.
    Returns False if the step is skipped."""
    nav = getattr(be, "nav", None)
    if step.kind == "greet" and is_spinning(be):
        return False                     # the person comes back into view on every turn: no re-greeting
    if step.kind == "eyes":
        start_eye_show(getattr(be, "eyes", None))
        return True
    if step.drive == "stop" and nav:
        nav.cancel()
    elif step.drive == "spin":
        if nav is None:
            print("[demo] no drivetrain - can't spin")
        else:
            if not nav.drive.enabled:
                print("[demo] motors not enabled yet - check the Pi link")
            nav.do("spin")
    return True


_eye_show_running = threading.Event()


def start_eye_show(eyes):
    if eyes is None:
        print("[eyes] no eye display")
        return
    if _eye_show_running.is_set():
        return
    _eye_show_running.set()

    def show():
        try:
            eye_show(eyes)
        finally:
            _eye_show_running.clear()
    threading.Thread(target=show, daemon=True).start()


LAST_LLM = {"r": None, "s": 0.0}    # the real AI's last raw answer + how long it took
_llm = brain.llm


def _recording_llm(model, msgs, schema=None, temp=0.7, n=80):
    t = time.monotonic()
    r = _llm(model, msgs, schema, temp, n)
    LAST_LLM["r"], LAST_LLM["s"] = r, time.monotonic() - t
    return r


def express(step, sound, be):
    """Sound on the speaker + matching eyes."""
    eyes, player = getattr(be, "eyes", None), getattr(be, "player", None)
    if eyes:
        eyes.set_mood(mood_for(step, sound), SPIN_MAX_S if step.kind == "spin" else MOOD_HOLD_S)
    if player and sound and sound != "none":
        player.play(sound)


def think(step, p, why, be):
    """Ask the real AI for this step: it picks the sound (only among step.allowed) and writes the thought.
    Python validates the pick, then plays it and sets the eyes. Driving was already done by perform().
    Caller holds brain.lock. Returns the sound used."""
    brain.ALLOWED_SOUNDS[step.action] = set(step.allowed)
    brain.SOUND_FOR_ACTION[step.action] = step.sound
    played = []
    saved = brain.on_sound, brain.on_action, brain.SOUNDS, brain.llm
    brain.SOUNDS = list(step.allowed)              # the AI's answer format only offers on-script sounds
    brain.on_sound = lambda snd: played.append(snd)
    brain.on_action = None                         # Python already drove
    brain.llm = _recording_llm
    LAST_LLM["r"] = None
    try:
        brain.think(why, p, step.action)
    finally:
        brain.on_sound, brain.on_action, brain.SOUNDS, brain.llm = saved
    sound = played[0] if played else "none"
    raw = (LAST_LLM["r"] or {}).get("sound")
    if LAST_LLM["r"] is None:
        print(f"[demo] AI gave no answer - default reaction: {sound}")
    elif raw != sound:
        print(f"[demo] AI picked {raw!r}, which doesn't fit '{step.kind}' -> corrected to {sound}")
    else:
        print(f"[demo] AI picked {sound} -> eyes {mood_for(step, sound)}  ({LAST_LLM['s']:.1f} s)")
    express(step, sound, be)
    return sound


# ---------------- event flow ----------------
STATE = {"be": None}       # the dashboard Backend (or a stand-in in tests)
PROGRESS = {}              # step kind -> (time, detail) once Byte has done it (the on-screen checklist)
LISTENERS = []             # callables(kind, detail)


def mark(kind, detail=""):
    PROGRESS[kind] = (time.monotonic(), detail)
    for f in list(LISTENERS):
        try:
            f(kind, detail)
        except Exception:
            pass


def react(ev, be):
    """Called the moment an event is put on the bus (camera, mic or GUI thread): do the physical part
    now. Marks the event so the brain worker only adds the thought."""
    step = decide(ev)
    ev["_step"] = step
    ev["_done"] = bool(step) and perform(step, be)
    return step


def _bookkeeping(ev):
    """Remember who is here / where, without reacting. Caller holds brain.lock."""
    name, e = ev.get("person"), ev.get("event")
    if not name or name == "someone" or e in ("_speech", "_text"):
        return None
    if e == "leave":
        if name in brain.S["here"]:
            brain.S["here"].remove(name)
        return None
    p = brain.person(name)
    brain.arrive(name)
    if ev.get("where"):
        p["where"] = ev["where"]
    if e == "new_person":
        p["meets"] += 1
    elif e == "gesture":
        p["gesture"] = ev.get("value")
        p["gestures"] = (p["gestures"] + [ev.get("value")])[-10:]
    return p


def handle(ev, be):
    """Brain side of one event: bookkeeping + the LLM thought. Returns the Step (or None)."""
    age = time.monotonic() - ev.pop("_t", time.monotonic())
    if "_step" not in ev:                       # not seen by react() (e.g. a test feeding handle directly)
        react(ev, be)
    step, done = ev.pop("_step"), ev.pop("_done")
    e = ev.get("event")
    if e == "_speech":
        print(f"\n[voice] {ev.get('person', 'someone')} said: \"{ev['value']}\"")
    elif e in ("new_person", "gesture"):
        where = ev.get("where") or {}
        print(f"\n[camera] {ev['person']}: {e} {ev.get('value', '')}  ({where.get('desc', '?')})")
    with brain.lock:
        p = _bookkeeping(ev)
        if step is None:
            if e in ("_speech", "_text"):
                print("  (demo: not one of the demo commands - try \"Byte, spin\" or \"stop\")")
            return None
        if step.kind == "eyes" and done:
            mark("eyes", "all moods")
        if not done or step.kind == "eyes":
            return step
        if age > STALE_S and step.kind in ("greet", "happy", "sad"):
            return step                          # it already barked; don't narrate something long past
        if p is None:                            # speech: the closest person in view, else "someone"
            p = brain.person(ev.get("person") or "someone")
        sound = think(step, p, WHY[step.kind].format(who=p["name"] if p else "someone"), be)
        mark(step.kind, f"{p['name'] if p else 'someone'} -> {sound.replace('_', ' ')}, "
                        f"eyes {mood_for(step, sound)}")
        if p is not None and ev.get("person") in brain.S["people"]:
            brain.touched(p)
        brain.last_input = time.time()
        brain.save()
    return step


def worker(bus):
    """Replaces robodog.brain_worker for the demo."""
    while STATE["be"] is None:
        time.sleep(0.05)
    be = STATE["be"]
    put = bus.put

    def fast_put(ev):                           # physical reaction first, thought later
        try:
            react(ev, be)
        except Exception as e:
            print(f"[demo] error reacting to {ev.get('event')}: {e}")
            ev["_step"], ev["_done"] = None, False
        put(ev)
    bus.put = fast_put
    while True:
        ev = bus.get()
        try:
            handle(ev, be)
        except Exception as e:
            print(f"[demo] error handling {ev.get('event')}: {e}")
        print(brain.PROMPT, end="", flush=True)


def install():
    """Patch the main program's modules for the demo (call before gui.Backend() starts booting)."""
    import perception
    import robodog as RD
    RD.brain_worker = worker
    brain.idle_loop = lambda: None                 # no "on its own" actions during the demo
    brain.obey_chance = lambda p: 1.0              # always obeys
    navigator.Navigator = DemoNav                  # gui.Backend builds its Navigator from here
    perception.GESTURE_HOLD_S = GESTURE_HOLD_S
    perception.GESTURE_COOLDOWN_S = GESTURE_COOLDOWN_S

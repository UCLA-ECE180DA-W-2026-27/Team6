#!/usr/bin/env python3
"""Text-mode brain for the robot dog. Type events; the dog reacts.
Rules (relationships, obedience, reactions) live in this code.
The LLM only does two jobs: turn free-form text into events, and give the dog a voice."""
import json, os, random, re, threading, time, urllib.request

DOG_MODEL = "robodog"      # personality model built from the Modelfile
PARSE_MODEL = "qwen2.5:0.5b"  # plain model for turning free text into events
URL = os.environ.get("OLLAMA_URL", "http://localhost:11434/api/chat")
MEM = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dog_memory.json")
IDLE_S = 30                # seconds of no input before the dog acts on its own

MOODS = {"happy": 5, "excited": 4, "calm": 2, "neutral": 1, "tired": 0,
         "sad": -3, "scared": -2, "angry": -6}
MOOD_ACT = {"happy": "spin", "excited": "jump", "calm": "wag_tail", "neutral": "wag_tail",
            "tired": "lie_down", "sad": "nuzzle", "scared": "whimper", "angry": "back_away"}
GESTURES = {"wave": "bark", "point": "follow", "thumbs_up": "wag_tail", "open_palm": "sit",
            "fist": "back_away", "pet": "roll_over", "clap": "jump",
            "thumbs_down": "whimper", "peace": "spin", "love": "nuzzle"}   # last 3 come from the camera
GESTURE_CMDS = {"open_palm": "sit", "point": "come"}   # gestures that count as commands
TRICKS = {"sit": "sit", "down": "lie_down", "lie down": "lie_down", "spin": "spin",
          "roll over": "roll_over", "jump": "jump", "come": "follow", "speak": "bark",
          "bow": "play_bow", "shake": "shake"}
ACTIONS = sorted(set(MOOD_ACT.values()) | set(GESTURES.values()) | set(TRICKS.values())
                 | {"explore", "nap", "ignore", "sniff", "follow"})
ENERGY_COST = {"spin": 4, "jump": 5, "roll_over": 4, "explore": 3, "follow": 2, "play_bow": 2}
PLAYFUL = {"spin", "jump", "roll_over", "play_bow"}
NAV_TO = {"follow", "nuzzle", "sniff", "play_bow", "shake"}   # actions that mean "drive to the person"
NAV_AWAY = {"back_away"}                                     # actions that mean "drive away from them"
PROFILE_EVERY = 4          # AI rewrites a person's character profile every N interactions

# Byte's voice (must match sounds.py). The AI picks one; Python validates it.
SOUNDS = ["happy_bark", "excited_bark", "sad_whine", "angry_growl",
          "scared_whimper", "curious_huff", "sleepy_yawn", "none"]
SOUND_FOR_ACTION = {"spin": "excited_bark", "jump": "excited_bark", "play_bow": "excited_bark",
                    "roll_over": "excited_bark", "wag_tail": "happy_bark", "bark": "happy_bark",
                    "sit": "happy_bark", "shake": "happy_bark", "follow": "happy_bark",
                    "nuzzle": "sad_whine", "whimper": "scared_whimper", "back_away": "scared_whimper",
                    "sniff": "curious_huff", "explore": "curious_huff",
                    "lie_down": "sleepy_yawn", "nap": "sleepy_yawn", "ignore": "none"}
_HAPPY = {"happy_bark", "excited_bark"}
ALLOWED_SOUNDS = {   # the AI may choose among sounds that fit the action; anything else -> default
    **{a: _HAPPY for a in ("spin", "jump", "play_bow", "roll_over", "wag_tail", "sit", "shake", "follow")},
    "bark": _HAPPY | {"angry_growl", "curious_huff"},
    "nuzzle": {"sad_whine", "happy_bark", "scared_whimper"},
    "whimper": {"sad_whine", "scared_whimper"},
    "back_away": {"scared_whimper", "angry_growl"},
    "sniff": {"curious_huff", "happy_bark", "none"}, "explore": {"curious_huff", "excited_bark", "none"},
    "lie_down": {"sleepy_yawn", "sad_whine", "none"}, "nap": {"sleepy_yawn", "none"},
    "ignore": {"none", "sleepy_yawn", "curious_huff"},
}
on_sound = None            # robodog.py sets this to the speaker's play() function
on_action = None           # robodog.py sets this to the navigator: on_action(action, person_key)

# What people say out loud (voice module). Python decides what it means.
PRAISE = re.compile(r"\b(good (boy|girl|dog|job|pup|puppy)|well done|(i )?love you|"
                    r"you'?re (so )?(cute|smart|good|the best)|who'?s a good)\b")
SCOLD = re.compile(r"\b(bad (boy|girl|dog)|no+|stop( it)?|shut up|go away|stupid|hate you|naughty)\b")

lock = threading.Lock()
PROMPT = "> "              # the GUI sets this to "" (no terminal prompt in the window)
last_input = time.time()
narrate = True


def default_state():
    return {"dog": {"name": "Byte", "energy": 80, "happy": 60,
                    "traits": {"playful": 0.8, "lazy": 0.3, "curious": 0.6,
                               "loyal": 0.7, "stubborn": 0.3}},
            "people": {}, "here": []}


def load():
    if os.path.exists(MEM):
        with open(MEM) as f:
            return json.load(f)
    return default_state()


S = load()
D = S["dog"]


def save():
    with open(MEM, "w") as f:
        json.dump(S, f, indent=2)


def clamp(x, lo=0, hi=100):
    return max(lo, min(hi, x))


# ---------- LLM ----------
def llm(model, msgs, schema=None, temp=0.7, n=80):
    body = {"model": model, "messages": msgs, "stream": False, "keep_alive": "30m",
            "options": {"temperature": temp, "num_predict": n}}
    if schema:
        body["format"] = schema
    req = urllib.request.Request(URL, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            txt = json.loads(r.read())["message"]["content"].strip()
        return json.loads(txt) if schema else txt
    except Exception as e:
        print(f"  (llm error: {e})")
        return None


EV_SCHEMA = {"type": "object", "properties": {
    "event": {"type": "string", "enum": ["new_person", "mood", "gesture", "command",
                                         "talk", "leave", "unknown"]},
    "person": {"type": "string"}, "value": {"type": "string"}},
    "required": ["event", "person", "value"]}


def llm_parse(line):
    p = (f"Convert the line into ONE event for a robot dog.\n"
         f"Moods: {', '.join(MOODS)}\nGestures: {', '.join(GESTURES)}\n"
         f"Commands: {', '.join(TRICKS)}\n"
         f"For mood/gesture/command, value must be one of those words. For talk, value is "
         f"what the person said. person = the person's first name in lowercase.\nLine: {line}")
    ev = llm(PARSE_MODEL, [{"role": "user", "content": p}], EV_SCHEMA, temp=0, n=60)
    if not ev:
        return {"event": "unknown"}
    ev["person"] = ev["person"].lower().split()[0] if ev["person"].strip() else ""
    v = ev["value"].lower().strip().replace(" ", "_")
    if ev["event"] == "mood" and v not in MOODS: return {"event": "unknown"}
    if ev["event"] == "gesture" and v not in GESTURES: return {"event": "unknown"}
    if ev["event"] == "command":
        v = v.replace("_", " ")
        if v not in TRICKS: return {"event": "unknown"}
    if ev["event"] != "talk":
        ev["value"] = v
    return ev


# ---------- parsing ----------
def parse(line):
    l = line.strip().lower()
    m = re.match(r"(?:identified )?(?:new person|meet)\s+(\w+)$", l)
    if m: return {"event": "new_person", "person": m[1], "value": ""}
    m = re.match(r"(\w+)\s+(?:is|looks|seems|feels)\s+(\w+)$", l)
    if m and m[2] in MOODS: return {"event": "mood", "person": m[1], "value": m[2]}
    m = re.match(r"(\w+)\s+(?:gestures?|does|makes|shows)\s+(?:an?\s+)?(.+)$", l)
    if m and m[2].replace(" ", "_") in GESTURES:
        return {"event": "gesture", "person": m[1], "value": m[2].replace(" ", "_")}
    m = re.match(r"(\w+)\s+(?:leaves|left)$", l)
    if m: return {"event": "leave", "person": m[1], "value": ""}
    m = re.match(r"(\w+)\s+says\s+(.+)$", l)
    if m:
        cmd = m[2].replace(D["name"].lower(), "").strip(" ,.!?\"'")
        if cmd in TRICKS: return {"event": "command", "person": m[1], "value": cmd}
        return {"event": "talk", "person": m[1], "value": m[2].strip("\"'")}
    return llm_parse(line)


def parse_speech(text, speaker):
    """Spoken sentence -> one event. Commands win, then scolding, then praise, else free talk."""
    t = re.sub(r"[^a-z' ]", " ", text.lower())
    t = re.sub(r"\b(hey|hi|okay|ok|please|" + re.escape(D["name"].lower()) + r"|bite|bites|bright)\b", " ", t)
    t = " ".join(t.split())
    hits = []
    for trick in TRICKS:
        m = re.search(r"\b" + re.escape(trick) + r"\b", t)
        if m:
            hits.append((m.start(), -len(trick), trick))
    base = {"person": speaker, "heard": text.strip()}
    if hits:
        return {**base, "event": "command", "value": sorted(hits)[0][2]}
    if SCOLD.search(t):
        return {**base, "event": "scold", "value": text.strip()}
    if PRAISE.search(t):
        return {**base, "event": "praise", "value": text.strip()}
    return {**base, "event": "talk", "value": text.strip()}


# ---------- people ----------
def person(name, create=True):
    P = S["people"]
    if name == "someone":                    # voice heard, nobody in view: don't store a profile
        return {"name": "Someone", "mood": "neutral", "gesture": None, "rel": 40, "meets": 0,
                "history": [], "gestures": [], "profile": "", "where": None, "events": 0}
    if name not in P:
        if not create: return None
        P[name] = {"name": name.replace("_", " ").title(), "mood": "neutral", "gesture": None,
                   "rel": 50, "meets": 0, "history": []}
    p = P[name]
    p.setdefault("gestures", [])      # recent gestures seen from them
    p.setdefault("profile", "")       # AI-written character profile
    p.setdefault("where", None)       # last known location from the camera
    p.setdefault("events", 0)
    return p


def rename(old, new):
    """Give a camera-ID person (e.g. person_3) their real name. Returns True if done."""
    P = S["people"]
    if old not in P or new in P:
        return False
    P[new] = P.pop(old)
    P[new]["name"] = new.replace("_", " ").title()
    S["here"] = [new if n == old else n for n in S["here"]]
    save()
    return True


def where_text(p):
    w = p.get("where")
    return w["desc"] if w else "location unknown"


def label(rel):
    return ("best friend" if rel >= 75 else "friend" if rel >= 50
            else "acquaintance" if rel >= 25 else "distrusted")


def arrive(name):
    if name != "someone" and name not in S["here"]:
        S["here"].append(name)


def obey_chance(p):
    t = D["traits"]
    if p["rel"] < 25: return 0.0
    c = 0.75 * p["rel"] / 100 + 0.25 * D["happy"] / 100 + 0.2 * (t["loyal"] - t["stubborn"])
    if D["energy"] < 20: c *= 0.5
    return clamp(c, 0, 1)


def summary(p):
    s = (f"{p['name']}: mood {p['mood']}, gesture {p['gesture'] or 'none'}, "
         f"relationship {p['rel']:.0f}/100 ({label(p['rel'])})")
    if p.get("where"):
        s += f", {p['where']['desc']}"
    return s


PROFILE_SCHEMA = {"type": "object", "properties": {"profile": {"type": "string"}}, "required": ["profile"]}


def update_profile(p):
    """AI rewrites the dog's character profile of this person from what it has seen."""
    facts = (f"Name: {p['name']}. Times met: {p['meets']}. Relationship: {p['rel']:.0f}/100 ({label(p['rel'])}).\n"
             f"Moods seen (oldest to newest): {', '.join(p['history']) or 'none'}.\n"
             f"Gestures seen: {', '.join(p.get('gestures', [])) or 'none'}.\n"
             f"Your previous opinion: {p.get('profile') or 'none yet'}")
    prompt = (f"{facts}\nWrite your updated opinion of this person as a character profile: "
              "1-2 short sentences in your dog voice, about what they're like and how you feel about them. "
              "Only use the facts above.")
    r = llm(DOG_MODEL, [{"role": "user", "content": prompt}], PROFILE_SCHEMA, temp=0.7, n=90) if narrate else None
    if r and r.get("profile"):
        p["profile"] = r["profile"].strip()
        print(f"  [profile updated] {p['name']}: \"{p['profile']}\"")


def touched(p):
    """Count an interaction; refresh the AI profile every PROFILE_EVERY of them."""
    p["events"] = p.get("events", 0) + 1
    if p["events"] % PROFILE_EVERY == 0:
        update_profile(p)


# ---------- thinking + acting ----------
EXTRAS = ["wag_tail", "bark", "tilt_head", "perk_ears", "whine", "pant", "tail_tuck", "lick"]
RECENT = []   # short-term memory of the last few things that happened


def remember(s):
    RECENT.append(s)
    del RECENT[:-6]


def mood_word():
    h, e = D["happy"], D["energy"]
    m = "joyful" if h >= 75 else "content" if h >= 50 else "uneasy" if h >= 30 else "gloomy"
    return m + (", sleepy" if e < 25 else ", bouncy" if e > 75 else "")


FALLBACK = {"spin": "Ooh ooh, happy human! Time to spin!",
            "sniff": "Hmm, who's this? Gotta sniff and find out.",
            "nuzzle": "They look sad... I'll stay close.",
            "back_away": "Uh oh, scary vibes. Backing up.",
            "ignore": "Nah. I don't feel like it right now.",
            "nap": "So... sleepy...", "explore": "What's over there?? Must investigate!",
            "wag_tail": "Hehe, I like this!", "jump": "WOW! So exciting!!",
            "sit": "Okay okay, sitting like a good dog.", "bark": "Hi hi hi! Woof!",
            "follow": "Wait for me! Where are we going?", "lie_down": "I'll just flop here.",
            "whimper": "Aww... don't go...", "roll_over": "Belly time!",
            "play_bow": "Play with me! Pleeease!", "shake": "Here, have my paw!"}


def think(why, p=None, action=None):
    """Dog thinks out loud, then acts. If action is None, the dog picks one itself."""
    who = ""
    if p:
        hist = ", ".join(p["history"][-5:]) or "nothing yet"
        who = (f"Person in front of you: {summary(p)}. You've met them {p['meets']} time(s). "
               f"Their recent moods around you: {hist}.\n"
               f"Where they are: {where_text(p)}.\n"
               + (f"Your opinion of them: {p['profile']}\n" if p.get("profile") else ""))
    rule = (f"Your body has ALREADY decided to do: {action}. Your thought should explain why."
            if action else f"Pick ONE action from: {', '.join(ACTIONS)}.")
    prompt = (f"Recent memory: {' | '.join(RECENT) or 'nothing much'}\n"
              f"You feel {mood_word()} (energy {D['energy']:.0f}/100, happiness {D['happy']:.0f}/100).\n"
              f"{who}What just happened: {why}\n{rule}\n"
              "thought: your inner thoughts out loud, 1-2 sentences, first person, dog-like, "
              "about this person and how you feel.\n"
              "extras: 0-2 small body-language extras.\n"
              "sound: the noise you make: happy_bark (happy), excited_bark (very happy, playful), "
              "sad_whine (sad), angry_growl (angry, threatened), scared_whimper (scared, unsure), "
              "curious_huff (curious), sleepy_yawn (tired), or none.\n"
              f"does: one short third-person sentence describing what {D['name']} physically does"
              + (" (mention moving toward them if the action needs it)." if p and p.get("where") else "."))
    props = {"thought": {"type": "string"},
             "extras": {"type": "array", "items": {"type": "string", "enum": EXTRAS}},
             "sound": {"type": "string", "enum": SOUNDS},
             "does": {"type": "string"}}
    req = ["thought", "extras", "sound", "does"]
    if not action:
        props["action"] = {"type": "string", "enum": ACTIONS}
        req = ["action"] + req
    r = llm(DOG_MODEL, [{"role": "user", "content": prompt}],
            {"type": "object", "properties": props, "required": req},
            temp=0.9, n=150) if narrate else None

    action = action or (r or {}).get("action") or "wag_tail"
    extras = [x for x in (r or {}).get("extras", []) if x != action][:2]
    thought = (r or {}).get("thought") or FALLBACK.get(action, "...")
    D["energy"] = clamp(D["energy"] - ENERGY_COST.get(action, 1) + (30 if action == "nap" else 0))

    sound = (r or {}).get("sound")
    if sound not in ALLOWED_SOUNDS.get(action, set(SOUNDS)):
        sound = SOUND_FOR_ACTION.get(action, "happy_bark")      # missing or doesn't fit the action
    print(f"  {D['name']} thinks: \"{thought}\"")
    print(f"  ACTION: {' + '.join([action.upper()] + extras)}" + (f"  (-> {p['name']})" if p else ""))
    if sound != "none":
        print(f"  VOICE: {sound.replace('_', ' ').upper()}")
        if on_sound:
            on_sound(sound)
    if r and r.get("does"):
        print(f"  {r['does']}")
    if p and p.get("where"):
        w = p["where"]
        if action in NAV_TO:
            print(f"  NAV: go to {p['name']} -> {w['desc']}  (map x={w['x']:+.1f} m, y={w['y']:+.1f} m)")
        elif action in NAV_AWAY:
            print(f"  NAV: back away from {p['name']} -> they are {w['desc']}")
    if on_action:
        key = next((k for k, v in S["people"].items() if v is p), None) if p else None
        try:
            on_action(action, key)
        except Exception as e:
            print(f"  (drive error: {e})")
    remember(f"{why} -> I did {action}")
    save()
    return action


def do(action, p=None, why=""):
    return think(why, p, action)


def said(ev):
    return f"said \"{ev['heard']}\", which " if ev.get("heard") else ""


def handle(ev):
    _handle(ev)
    name = ev.get("person", "")
    if ev.get("event") in ("new_person", "mood", "gesture", "command", "talk", "praise", "scold") and name in S["people"]:
        touched(S["people"][name]); save()


def _handle(ev):
    e, name, v = ev.get("event"), ev.get("person", ""), ev.get("value", "")
    if e == "unknown" or (e != "unknown" and not name):
        print("  (didn't understand that)"); return

    existed = name in S["people"]
    if ev.get("where"):                      # camera says where this person is
        person(name)["where"] = ev["where"]

    if e == "location":                      # they moved; just remember it, no reaction
        p = person(name); arrive(name)
        print(f"  ({p['name']} moved: {where_text(p)})")
        return

    if e == "new_person":
        known = existed
        p = person(name); p["meets"] += 1; arrive(name)
        if known:
            print(f"  Recognized {p['name']} ({label(p['rel'])}).")
            do("jump" if p["rel"] >= 75 else "wag_tail" if p["rel"] >= 40 else "back_away",
               p, f"{p['name']}, whom you already know, showed up")
        else:
            print(f"  Registered new person: {p['name']}")
            do("sniff", p, "you met someone new")

    elif e == "mood":
        p = person(name); arrive(name)
        p["mood"] = v
        p["history"] = (p["history"] + [v])[-10:]
        weight = 1.5 if len(p["history"]) <= 3 else 1.0   # first impressions count more
        p["rel"] = clamp(p["rel"] + MOODS[v] * weight)
        D["happy"] = clamp(D["happy"] + MOODS[v] * 0.8)
        act = MOOD_ACT[v]
        if p["rel"] < 25 and act in PLAYFUL:
            act = "sniff"   # cautious around people it doesn't trust
        print(f"  {summary(p)}")
        do(act, p, f"{p['name']} is {v}")

    elif e == "gesture":
        p = person(name); arrive(name)
        p["gesture"] = v
        p["gestures"] = (p["gestures"] + [v])[-10:]
        if v in GESTURE_CMDS:
            _handle({"event": "command", "person": name, "value": GESTURE_CMDS[v]})
        else:
            do(GESTURES[v], p, f"{p['name']} made a {v} gesture")

    elif e == "command":
        p = person(name); arrive(name)
        c = obey_chance(p)
        if random.random() < c:
            p["rel"] = clamp(p["rel"] + 1)
            print(f"  Obeys '{v}' (chance {c:.0%})")
            do(TRICKS[v], p, f"{p['name']} {said(ev)}told you to {v} and you obeyed")
        else:
            print(f"  Refuses '{v}' (chance {c:.0%})")
            do("ignore", p, f"{p['name']} {said(ev)}told you to {v} but you didn't feel like it")

    elif e == "talk":
        p = person(name); arrive(name)
        think(f"{p['name']} says to you: \"{v}\"", p)   # dog chooses its own action

    elif e == "praise":
        p = person(name); arrive(name)
        p["rel"] = clamp(p["rel"] + 3); D["happy"] = clamp(D["happy"] + 3)
        print(f"  Praised! {summary(p)}")
        do("spin" if p["rel"] >= 75 else "wag_tail", p, f"{p['name']} praised you: \"{ev['value']}\"")

    elif e == "scold":
        p = person(name); arrive(name)
        p["rel"] = clamp(p["rel"] - 4); D["happy"] = clamp(D["happy"] - 5)
        print(f"  Scolded. {summary(p)}")
        do("whimper" if p["rel"] >= 50 else "back_away", p, f"{p['name']} scolded you: \"{ev['value']}\"")

    elif e == "leave":
        p = person(name, create=False)
        if name in S["here"]: S["here"].remove(name)
        if p:
            do("whimper" if p["rel"] >= 70 else "lie_down", p, f"{p['name']} left")
            update_profile(p); save()


# ---------- personality: acting on its own ----------
def pick_idle():
    t = D["traits"]
    here = [S["people"][n] for n in S["here"] if n in S["people"]]
    fav = max(here, key=lambda q: q["rel"]) if here else None
    w = {"explore": t["curious"], "sniff": t["curious"] * 0.5,
         "spin": t["playful"] * 0.6 * D["energy"] / 100,
         "play_bow": t["playful"] * 0.6 * D["energy"] / 100,
         "nap": t["lazy"] + (1 - D["energy"] / 100) * 1.5, "lie_down": t["lazy"] * 0.5}
    if fav and fav["rel"] > 60:
        w["follow"] = t["loyal"] * fav["rel"] / 100
        w["nuzzle"] = 0.4
    if D["happy"] < 35:
        w["whimper"] = 0.5
    a = random.choices(list(w), list(w.values()))[0]
    return a, (fav if a in ("follow", "nuzzle", "play_bow") else None)


def idle_loop():
    global last_input
    while True:
        time.sleep(5)
        with lock:
            if time.time() - last_input < IDLE_S:
                continue
            D["energy"] = clamp(D["energy"] + 2)
            a, who = pick_idle()
            print("\n  (on its own)")
            do(a, who, "nobody gave you an instruction, so you chose this yourself")
            print(PROMPT, end="", flush=True)
            last_input = time.time()


def status():
    print(f"  {D['name']}: energy {D['energy']:.0f}, happiness {D['happy']:.0f}, "
          f"traits {D['traits']}")
    for k, p in S["people"].items():
        print(f"   {'*' if k in S['here'] else ' '} {summary(p)}  history={p['history']}")
        if p.get("profile"):
            print(f"       profile: {p['profile']}")


HELP = """Commands:
  new person Alex          | Alex is happy / sad / angry / excited / calm / tired / scared
  Alex gestures wave       | (wave, point, thumbs up, open palm, fist, pet, clap)
  Alex says sit            | Alex says good boy!   (free talk -> LLM picks the action)
  Alex leaves              | anything else in plain English -> LLM tries to parse it
  status | quiet (LLM narration off) | loud (on) | reset | help | quit"""


def main():
    global last_input, narrate, S, D
    print(HELP)
    threading.Thread(target=idle_loop, daemon=True).start()
    while True:
        try:
            line = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        last_input = time.time()
        if not line: continue
        cmd = line.lower()
        with lock:
            if cmd in ("quit", "exit"): break
            elif cmd == "help": print(HELP)
            elif cmd == "status": status()
            elif cmd == "quiet": narrate = False; print("  narration off")
            elif cmd == "loud": narrate = True; print("  narration on")
            elif cmd == "reset":
                S = default_state(); D = S["dog"]; save(); print("  memory wiped")
            else:
                handle(parse(line))
        last_input = time.time()
    save()


if __name__ == "__main__":
    main()

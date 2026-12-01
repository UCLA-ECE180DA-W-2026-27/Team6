"""Byte driven by the real camera (tamagotchi-vision's CameraModule).

What's real:
  - People: everyone memorized in face_memory/faces.json, present when the
    camera sees them, with their live facial expression.
  - Relationship and mood: from `StandInBrain` below, a small placeholder
    for the top-level state machine. Pedro's state machine can replace it;
    the camera side doesn't need to change.

What's not (no hardware yet):
  - Fullness, energy and battery stay at fixed placeholder values.
  - Commands only run on timers, like the mock (reused from MockRobot).
    While "follow_hand" runs, Byte's thought shows where the palm is.

The camera is passed in, so this file never imports OpenCV or MediaPipe and
the tests can use a fake camera. See run_vision.py for the real one.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional, Protocol

from .mock_robot import MOOD_WORDS, THOUGHTS, MockRobot
from .models import (
    ActivityEvent,
    Battery,
    CommandResult,
    Expression,
    Mood,
    Person,
    RobotState,
    StatusMessage,
    Stats,
    relationship_label,
)

# --- presence ---------------------------------------------------------------

# Face detection flickers; count someone as present if seen this recently.
PRESENT_TIMEOUT = 2.0  # seconds
# Coming back after this long counts as a new visit.
NEW_VISIT_GAP = 5 * 60.0  # seconds
# Alone this long and Byte gets sleepy.
LONELY_AFTER = 10 * 60.0  # seconds

# --- stand-in brain tuning --------------------------------------------------

# The proposal: Byte starts wary of new people and warms up with care.
START_RELATIONSHIP = 35.0
SMILE_PER_SECOND = 0.3  # while a present person smiles
ANGRY_PER_SECOND = -0.4  # while a present person looks angry
VISIT_BONUS = 1.0  # each new visit
SAVE_INTERVAL = 10.0  # seconds

FRIEND_SCORE = 55.0  # "friend" and above (models.relationship_label)

# Fixed until the real sensors exist.
PLACEHOLDER_FULLNESS = 100.0
PLACEHOLDER_ENERGY = 100.0
PLACEHOLDER_BATTERY = 100.0

# Happiness eases toward this for each mood.
MOOD_HAPPINESS = {
    Mood.EXCITED: 90.0,
    Mood.HAPPY: 75.0,
    Mood.NEUTRAL: 50.0,
    Mood.SAD: 30.0,
    Mood.ANGRY: 25.0,
    Mood.SLEEPY: 45.0,
}

# CameraModule expression words -> API expression.
EXPRESSIONS = {
    "happy": Expression.HAPPY,
    "neutral": Expression.NEUTRAL,
    "angry": Expression.ANGRY,
    "surprised": Expression.SURPRISED,
    "sad": Expression.SAD,
}


class Camera(Protocol):
    """What VisionRobot needs from tamagotchi-vision's CameraModule."""

    error: Optional[str]

    def start(self) -> None: ...
    def stop(self) -> None: ...
    def latest(self) -> Any: ...  # VisionSnapshot or None
    def known_people(self) -> list[Any]: ...  # list[KnownPerson]
    def rename(self, person_id: int, name: str) -> bool: ...


class StandInBrain:
    """Relationship scores and mood until the real state machine exists.

    Scores are saved to a JSON file (next to faces.json) so Byte remembers
    how it feels about people between runs.
    """

    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = path
        self.scores: dict[str, float] = {}
        self._dirty = False
        self._last_save = time.monotonic()
        self.load()

    def load(self) -> None:
        if self.path is None or not self.path.exists():
            return
        with open(self.path, "r", encoding="utf-8") as f:
            data = json.load(f)
        self.scores = {str(k): float(v) for k, v in data.get("scores", {}).items()}

    def save(self, force: bool = False) -> None:
        if self.path is None or not (self._dirty or force):
            return
        if not force and time.monotonic() - self._last_save < SAVE_INTERVAL:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"scores": self.scores}, f, indent=2)
        os.replace(tmp, self.path)
        self._dirty = False
        self._last_save = time.monotonic()

    def score(self, person_id: str) -> float:
        return self.scores.get(person_id, START_RELATIONSHIP)

    def _bump(self, person_id: str, amount: float) -> None:
        if amount == 0:
            return
        new = min(100.0, max(0.0, self.score(person_id) + amount))
        self.scores[person_id] = round(new, 2)
        self._dirty = True

    def observe(self, person_id: str, expression: Expression, seconds: float) -> None:
        """A present person showed this expression for `seconds`."""
        if expression == Expression.HAPPY:
            self._bump(person_id, SMILE_PER_SECOND * seconds)
        elif expression == Expression.ANGRY:
            self._bump(person_id, ANGRY_PER_SECOND * seconds)

    def on_visit(self, person_id: str) -> None:
        self._bump(person_id, VISIT_BONUS)

    @staticmethod
    def pick_mood(present: list[Person], alone_for: float) -> Mood:
        if not present:
            return Mood.SLEEPY if alone_for >= LONELY_AFTER else Mood.NEUTRAL
        if any(p.expression == Expression.ANGRY for p in present):
            return Mood.ANGRY
        friends = [p for p in present if p.relationship >= FRIEND_SCORE]
        if any(p.expression == Expression.HAPPY for p in friends):
            return Mood.EXCITED
        if friends or any(p.expression == Expression.HAPPY for p in present):
            return Mood.HAPPY
        return Mood.NEUTRAL


def _utc(ts: float) -> datetime:
    return datetime.fromtimestamp(ts, timezone.utc)


class VisionRobot(MockRobot):
    """A RobotBackend fed by the camera module.

    Command handling (busy checks, timers, stop, come_here needing the
    target present) is inherited from MockRobot; presence is real here.
    """

    def __init__(
        self,
        camera: Camera,
        relationships_path: Optional[Path] = None,
        tick_seconds: float = 0.5,
    ) -> None:
        super().__init__(tick_seconds=tick_seconds)
        self.camera = camera
        self.brain = StandInBrain(relationships_path)

        self.people = {}  # drop the mock's made-up people
        self.stats = Stats(
            fullness=PLACEHOLDER_FULLNESS, energy=PLACEHOLDER_ENERGY, happiness=50
        )
        self.battery = Battery(percent=PLACEHOLDER_BATTERY)
        self.thought = "Opening my eyes..."

        self._seen_at: dict[str, float] = {}  # person id -> last time in view
        self._expression: dict[str, Expression] = {}
        self._left_at: dict[str, float] = {}  # person id -> last time present
        self._last_frame: Optional[int] = None
        self._last_tick: Optional[float] = None
        self._alone_since = time.time()
        self._synced = False

    # --- lifecycle ---------------------------------------------------------

    async def start(self) -> None:
        # Skip MockRobot.start (its "mock robot" event); bind the hub instead.
        await super(MockRobot, self).start()
        self.camera.start()
        self._sync_people(time.time())
        self.push_event(ActivityEvent(kind="system", message="Byte is awake (camera)"))
        self.push_event(
            ActivityEvent(
                kind="system",
                message="Fullness, energy and battery are placeholders for now",
            )
        )
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        await super().stop()
        await asyncio.to_thread(self.camera.stop)
        self.brain.save(force=True)

    # --- RobotBackend ------------------------------------------------------

    def rename_person(self, person_id: str, name: str) -> bool:
        # Called from FastAPI's thread pool, so publish thread-safely.
        try:
            face_id = int(person_id)
        except ValueError:
            return False
        name = name.strip()
        if not self.camera.rename(face_id, name):
            return False
        person = self.people.get(person_id)
        if person is not None:
            person.name = name
        self.hub.publish_threadsafe(StatusMessage(data=self.status()))
        return True

    def _on_action_done(self, result: CommandResult) -> None:
        pass  # stats are placeholders; tricks don't change them

    # --- each tick ---------------------------------------------------------

    def tick(self, now: Optional[float] = None) -> None:
        now = time.time() if now is None else now
        dt = 0.0 if self._last_tick is None else min(now - self._last_tick, 5.0)
        self._last_tick = now

        if self.camera.error:
            if self.state != RobotState.ERROR:
                self.state = RobotState.ERROR
                self.thought = "I can't see anything..."
                self.push_event(
                    ActivityEvent(kind="system", message=f"Camera stopped: {self.camera.error}")
                )
            for person in self.people.values():
                person.present = False
                person.expression = Expression.UNKNOWN
            return

        self._sync_people(now)
        snap = self.camera.latest()
        self._read_snapshot(snap)
        self._update_presence(now, dt)

        present = [p for p in self.people.values() if p.present]
        if present:
            self._alone_since = now
        mood = self.brain.pick_mood(present, now - self._alone_since)
        if mood != self.mood:
            self.mood = mood
            self.push_event(ActivityEvent(kind="mood", message=f"Byte feels {MOOD_WORDS[mood]}"))
            self._think(present)

        target = MOOD_HAPPINESS[self.mood]
        happiness = self.stats.happiness + (target - self.stats.happiness) * 0.05
        self.stats.happiness = round(happiness, 1)

        if self.current_action == "follow_hand":
            self.thought = self._hand_thought(snap)
        if self.state != RobotState.ACTION:
            self.state = RobotState.SENSING

        self.brain.save()

    def _sync_people(self, now: float) -> None:
        """Pick up faces the camera memorized and names changed on disk."""
        for known in self.camera.known_people():
            pid = str(known.id)
            person = self.people.get(pid)
            if person is None:
                score = self.brain.score(pid)
                last = known.last_seen or None
                self.people[pid] = Person(
                    id=pid,
                    name=known.name,
                    relationship=score,
                    label=relationship_label(score),
                    last_seen=_utc(last) if last else None,
                )
                self._left_at[pid] = last or now
                if self._synced:
                    self.push_event(
                        ActivityEvent(kind="person_seen", message=f"Byte met someone new: {known.name}")
                    )
            else:
                person.name = known.name
        self._synced = True

    def _read_snapshot(self, snap: Any) -> None:
        if snap is None or snap.frame_index == self._last_frame:
            return
        self._last_frame = snap.frame_index
        for face in snap.faces:
            if face.person_id is None:
                continue  # not memorized yet
            pid = str(face.person_id)
            self._seen_at[pid] = snap.timestamp
            expression = EXPRESSIONS.get(face.expression)
            if expression is not None:
                self._expression[pid] = expression

    def _update_presence(self, now: float, dt: float) -> None:
        for pid, person in self.people.items():
            seen = self._seen_at.get(pid)
            present = seen is not None and now - seen <= PRESENT_TIMEOUT

            if present and not person.present:
                if now - self._left_at.get(pid, 0.0) >= NEW_VISIT_GAP:
                    self.brain.on_visit(pid)
                person.present = True
                self.push_event(ActivityEvent(kind="person_seen", message=f"Saw {person.name}"))
                self._think([person])
            elif not present and person.present:
                person.present = False
                person.expression = Expression.UNKNOWN
                self._left_at[pid] = seen or now
                self.push_event(ActivityEvent(kind="person_left", message=f"{person.name} left"))

            if person.present and seen is not None:
                person.last_seen = _utc(seen)
                person.expression = self._expression.get(pid, Expression.UNKNOWN)
                self.brain.observe(pid, person.expression, dt)

            person.relationship = round(self.brain.score(pid), 1)
            person.label = relationship_label(person.relationship)

    def _think(self, present: list[Person]) -> None:
        name = present[0].name if present else "my human"
        self.thought = self.rng.choice(THOUGHTS[self.mood]).format(name=name)

    @staticmethod
    def _hand_thought(snap: Any) -> str:
        direction = snap.hand.direction if snap is not None else "NONE"
        if direction == "LEFT":
            return "Your hand is to the left! Turning left..."
        if direction == "RIGHT":
            return "Your hand is to the right! Turning right..."
        if direction == "CENTER":
            return "Your hand is right in front of me!"
        return "Where did your hand go? Show me an open palm!"

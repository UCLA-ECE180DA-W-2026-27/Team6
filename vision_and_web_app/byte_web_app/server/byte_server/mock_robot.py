"""A fake Byte that behaves enough like the real one to build the app against.

Time runs faster than real life so you can watch stats change: food and
energy drain over a few minutes, people come and go, and moods shift.
"""

from __future__ import annotations

import asyncio
import random
import uuid
from datetime import datetime, timezone
from typing import Optional

from .models import (
    ActivityEvent,
    Battery,
    ByteStatus,
    CommandRequest,
    CommandResult,
    Expression,
    Mood,
    Person,
    RobotState,
    Stats,
    relationship_label,
)
from .robot import DEFAULT_COMMANDS, RobotBackend

# Seconds each action takes on the mock.
ACTION_SECONDS = {
    "spin": 3.0,
    "sit": 2.0,
    "lie_down": 2.5,
    "bark": 1.0,
    "wag_tail": 2.0,
    "follow_hand": 6.0,
    "come_here": 4.0,
    "fetch": 8.0,
    "stop": 0.2,
}

# Same words the app shows for each mood (web/src/format.ts).
MOOD_WORDS = {
    Mood.HAPPY: "happy",
    Mood.EXCITED: "excited",
    Mood.NEUTRAL: "calm",
    Mood.SAD: "sad",
    Mood.ANGRY: "upset",
    Mood.SLEEPY: "sleepy",
}

THOUGHTS = {
    Mood.HAPPY: [
        "{name} is here! Best day ever!",
        "I think {name} is one of the good ones!",
        "Everything smells like adventure today.",
    ],
    Mood.EXCITED: [
        "Play? Play? Is it play time?!",
        "{name} looks like they want to play!",
    ],
    Mood.NEUTRAL: [
        "Just keeping an eye on things.",
        "Hmm, what's that noise?",
        "I wonder where {name} went.",
    ],
    Mood.SAD: [
        "My tummy is rumbling... batteries please?",
        "Nobody's paying attention to me.",
    ],
    Mood.ANGRY: [
        "Uh oh... {name} is grumpy again. I'm staying back.",
        "Hmph. Not in the mood.",
    ],
    Mood.SLEEPY: [
        "So... sleepy...",
        "Maybe a little nap would help.",
    ],
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


class MockRobot(RobotBackend):
    def __init__(self, tick_seconds: float = 1.0, seed: Optional[int] = None) -> None:
        super().__init__()
        self.tick_seconds = tick_seconds
        self.rng = random.Random(seed)
        self.state = RobotState.SENSING
        self.mood = Mood.NEUTRAL
        self.current_action: Optional[str] = None
        self.thought: Optional[str] = "Booting up... hello world!"
        self.stats = Stats(fullness=80, energy=90, happiness=60)
        self.battery = Battery(percent=100)
        self.people: dict[str, Person] = {}
        for pid, name, score in [
            ("p1", "Alex", 58),
            ("p2", "Sam", 32),
            ("p3", "Jordan", 88),
            ("p4", "Person 4", 45),
        ]:
            self.people[pid] = Person(
                id=pid, name=name, relationship=score, label=relationship_label(score)
            )
        self.people["p1"].present = True
        self.people["p1"].expression = Expression.HAPPY
        self.people["p1"].last_seen = _now()

        self._tick_count = 0
        self._task: Optional[asyncio.Task[None]] = None
        self._action_task: Optional[asyncio.Task[None]] = None
        self._running: Optional[CommandResult] = None
        # Byte naps when tired and wakes up rested, so 'sleepy' doesn't stick.
        self.napping = False

    # --- lifecycle ---------------------------------------------------------

    async def start(self) -> None:
        await super().start()
        self.push_event(ActivityEvent(kind="system", message="Byte is awake (mock robot)"))
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        for task in (self._task, self._action_task):
            if task:
                task.cancel()

    async def _loop(self) -> None:
        while True:
            await asyncio.sleep(self.tick_seconds)
            self.tick()
            self.push_status()

    # --- RobotBackend ------------------------------------------------------

    def status(self) -> ByteStatus:
        people = sorted(
            self.people.values(), key=lambda p: (not p.present, -p.relationship)
        )
        return ByteStatus(
            state=self.state,
            mood=self.mood,
            current_action=self.current_action,
            thought=self.thought,
            stats=self.stats.model_copy(),
            battery=self.battery.model_copy(),
            people=[p.model_copy() for p in people],
            updated_at=_now(),
        )

    async def send_command(self, req: CommandRequest) -> CommandResult:
        info = next((c for c in DEFAULT_COMMANDS if c.id == req.command), None)
        result = CommandResult(
            id=uuid.uuid4().hex[:8],
            command=req.command,
            target_person_id=req.target_person_id,
            status="queued",
        )

        def reject(message: str) -> CommandResult:
            result.status = "rejected"
            result.message = message
            self.push_command(result)
            return result

        if info is None:
            return reject(f"Unknown command '{req.command}'")
        if not info.available:
            return reject(f"{info.label} isn't available yet")
        if self.state == RobotState.ERROR:
            return reject("Byte is in an error state")

        target: Optional[Person] = None
        if info.needs_target:
            target = self.people.get(req.target_person_id or "")
            if target is None:
                return reject("Pick who Byte should go to")
            if not target.present:
                return reject(f"Byte can't see {target.name} right now")

        if req.command == "stop":
            if self._action_task:
                self._action_task.cancel()
            if self._running:
                self._running.status = "failed"
                self._running.message = "Stopped"
                self._running.updated_at = _now()
                self.push_command(self._running)
                self._running = None
            self.state = RobotState.SENSING
            self.current_action = None
            result.status = "done"
            self.push_command(result)
            self.push_status()
            return result

        if self._running is not None:
            return reject(f"Byte is busy ({self._running.command.replace('_', ' ')})")

        self._running = result
        self.napping = False  # a command wakes Byte up
        self.push_command(result)
        self._action_task = asyncio.create_task(self._run_action(result, target))
        return result

    def rename_person(self, person_id: str, name: str) -> bool:
        person = self.people.get(person_id)
        if person is None:
            return False
        person.name = name.strip()
        self.push_status()
        return True

    # --- simulation --------------------------------------------------------

    async def _run_action(self, result: CommandResult, target: Optional[Person]) -> None:
        try:
            self.state = RobotState.ACTION
            self.current_action = result.command
            result.status = "running"
            result.updated_at = _now()
            self.push_command(result)
            self.push_status()
            label = result.command.replace("_", " ")
            to = f" to {target.name}" if target else ""
            self.push_event(ActivityEvent(kind="command", message=f"Doing: {label}{to}"))

            await asyncio.sleep(ACTION_SECONDS.get(result.command, 2.0))

            self._on_action_done(result)
            result.status = "done"
            result.updated_at = _now()
            self.push_command(result)
        finally:
            if self._running is result:
                self._running = None
                self.state = RobotState.SENSING
                self.current_action = None
                self.push_status()

    def _on_action_done(self, result: CommandResult) -> None:
        # Tricks are fun: small happiness bump, small energy cost.
        self.stats.happiness = min(100, self.stats.happiness + 3)
        self.stats.energy = max(0, self.stats.energy - 2)

    def tick(self) -> None:
        """Advance the fake world by one step."""
        self._tick_count += 1
        rng = self.rng

        # Drain care stats (sped up for demos: about 10 minutes to empty).
        self.stats.fullness = max(0, self.stats.fullness - 0.15)
        if not self.napping and self.stats.energy < 20 and self._running is None:
            self.napping = True
            self.push_event(ActivityEvent(kind="mood", message="Byte fell asleep"))
        elif self.napping and self.stats.energy >= 85:
            self.napping = False
            self.push_event(ActivityEvent(kind="mood", message="Byte woke up"))
        resting = self.napping or self.current_action == "lie_down"
        gain = 1.5 if self.napping else 0.5 if resting else -0.08
        self.stats.energy = min(100, max(0, self.stats.energy + gain))
        self.battery.percent = max(0, self.battery.percent - 0.02)

        # Feeding is physical (batteries placed in front of Byte); simulate it.
        if self.stats.fullness < 25 and rng.random() < 0.03:
            feeder = self._random_present() or rng.choice(list(self.people.values()))
            self.stats.fullness = 100
            self._bump(feeder, 4)
            self.push_event(ActivityEvent(kind="command", message=f"{feeder.name} fed Byte"))

        # People come and go.
        if rng.random() < 0.04:
            person = rng.choice(list(self.people.values()))
            person.present = not person.present
            if person.present:
                person.last_seen = _now()
                person.expression = rng.choice(list(Expression)[:-1])
                self.push_event(ActivityEvent(kind="person_seen", message=f"Saw {person.name}"))
            else:
                self.push_event(ActivityEvent(kind="person_left", message=f"{person.name} left"))

        # Present people change expression, which nudges the relationship.
        for person in self.people.values():
            if not person.present:
                continue
            person.last_seen = _now()
            if rng.random() < 0.1:
                person.expression = rng.choice(list(Expression)[:-1])
            if person.expression == Expression.HAPPY:
                self._bump(person, 0.2)
            elif person.expression == Expression.ANGRY:
                self._bump(person, -0.3)

        # Happiness follows care and company.
        friends_here = any(p.present and p.relationship >= 55 for p in self.people.values())
        target = 40 + (25 if friends_here else 0) + (self.stats.fullness - 50) * 0.3
        self.stats.happiness += (max(0, min(100, target)) - self.stats.happiness) * 0.05

        old_mood = self.mood
        self.mood = self._pick_mood()
        if self.mood != old_mood:
            self.push_event(
                ActivityEvent(kind="mood", message=f"Byte feels {MOOD_WORDS[self.mood]}")
            )

        # Every few seconds, "think" (SENSING -> DECISION -> SENSING).
        if self.state != RobotState.ACTION:
            if self._tick_count % 6 == 5:
                self.state = RobotState.DECISION
            elif self.state == RobotState.DECISION:
                self.state = RobotState.SENSING
                someone = self._random_present()
                name = someone.name if someone else "my human"
                self.thought = rng.choice(THOUGHTS[self.mood]).format(name=name)

    def _pick_mood(self) -> Mood:
        if self.napping or self.stats.energy < 20:
            return Mood.SLEEPY
        if self.stats.fullness < 20:
            return Mood.SAD
        if any(p.present and p.expression == Expression.ANGRY for p in self.people.values()):
            return Mood.ANGRY
        if self.stats.happiness > 75:
            return Mood.EXCITED
        if self.stats.happiness > 55:
            return Mood.HAPPY
        if self.stats.happiness < 30:
            return Mood.SAD
        return Mood.NEUTRAL

    def _random_present(self) -> Optional[Person]:
        here = [p for p in self.people.values() if p.present]
        return self.rng.choice(here) if here else None

    @staticmethod
    def _bump(person: Person, amount: float) -> None:
        person.relationship = round(min(100, max(0, person.relationship + amount)), 1)
        person.label = relationship_label(person.relationship)

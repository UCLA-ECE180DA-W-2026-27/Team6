"""Data shapes shared by the Byte server and the web app.

These are the API contract. The TypeScript copies live in web/src/api/types.ts;
keep the two in sync when you change anything here.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Literal, Optional

from pydantic import BaseModel, Field


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class RobotState(str, Enum):
    """Top-level state machine states from the proposal."""

    SENSING = "SENSING"
    DECISION = "DECISION"
    ACTION = "ACTION"
    ERROR = "ERROR"


class Mood(str, Enum):
    HAPPY = "happy"
    EXCITED = "excited"
    NEUTRAL = "neutral"
    SAD = "sad"
    ANGRY = "angry"
    SLEEPY = "sleepy"


class Expression(str, Enum):
    """Facial expression the camera last saw on a person."""

    HAPPY = "happy"
    NEUTRAL = "neutral"
    SAD = "sad"
    ANGRY = "angry"
    SURPRISED = "surprised"
    UNKNOWN = "unknown"


RelationshipLabel = Literal["wary", "neutral", "friend", "best_friend"]


def relationship_label(score: float) -> RelationshipLabel:
    """Turn a 0-100 relationship score into a label.

    Thresholds chosen to match the dog_brain demo output
    (32 -> wary, 58 -> friend).
    """
    if score < 40:
        return "wary"
    if score < 55:
        return "neutral"
    if score < 85:
        return "friend"
    return "best_friend"


class Stats(BaseModel):
    """Care stats. All 0-100, higher is better."""

    fullness: float = Field(ge=0, le=100, description="100 = just fed, 0 = starving")
    energy: float = Field(ge=0, le=100, description="100 = well rested, 0 = exhausted")
    happiness: float = Field(ge=0, le=100)


class Battery(BaseModel):
    percent: float = Field(ge=0, le=100)
    charging: bool = False


class Person(BaseModel):
    id: str
    name: str
    relationship: float = Field(ge=0, le=100)
    label: RelationshipLabel
    expression: Expression = Expression.UNKNOWN
    present: bool = False
    last_seen: Optional[datetime] = None


class ByteStatus(BaseModel):
    """Everything the dashboard needs, sent in full on every update."""

    state: RobotState
    mood: Mood
    current_action: Optional[str] = None
    thought: Optional[str] = Field(None, description="Latest 'Byte thinks' line from the LLM")
    stats: Stats
    battery: Battery
    people: list[Person]
    updated_at: datetime = Field(default_factory=utcnow)


class CommandInfo(BaseModel):
    id: str
    label: str
    description: str
    available: bool = True
    needs_target: bool = False


class CommandRequest(BaseModel):
    command: str
    target_person_id: Optional[str] = None


CommandStatus = Literal["queued", "running", "done", "failed", "rejected"]


class CommandResult(BaseModel):
    id: str
    command: str
    target_person_id: Optional[str] = None
    status: CommandStatus
    message: Optional[str] = None
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class ActivityEvent(BaseModel):
    """Something worth showing in the app's activity feed."""

    kind: Literal["person_seen", "person_left", "command", "mood", "thought", "system"]
    message: str
    at: datetime = Field(default_factory=utcnow)


class RenamePerson(BaseModel):
    name: str = Field(min_length=1, max_length=40)


# --- WebSocket messages (server -> app) -------------------------------------


class StatusMessage(BaseModel):
    type: Literal["status"] = "status"
    data: ByteStatus


class CommandMessage(BaseModel):
    type: Literal["command"] = "command"
    data: CommandResult


class EventMessage(BaseModel):
    type: Literal["event"] = "event"
    data: ActivityEvent

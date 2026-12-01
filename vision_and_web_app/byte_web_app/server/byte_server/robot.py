"""The interface between the web server and Byte.

The web server only talks to a `RobotBackend`. Today that's `MockRobot`;
on the Pi it will be a backend wired into the state machine. Swapping
one for the other needs no changes to the web app.
"""

from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from typing import Optional

from pydantic import BaseModel

from .models import (
    ActivityEvent,
    ByteStatus,
    CommandInfo,
    CommandMessage,
    CommandRequest,
    CommandResult,
    EventMessage,
    StatusMessage,
)

# Commands from the proposal and dog_brain demo. Backends may mark some
# unavailable (e.g. fetch until ball tracking exists).
DEFAULT_COMMANDS: list[CommandInfo] = [
    CommandInfo(id="spin", label="Spin", description="Spin in a circle"),
    CommandInfo(id="sit", label="Sit", description="Sit down"),
    CommandInfo(id="lie_down", label="Lie down", description="Lower to the floor"),
    CommandInfo(id="bark", label="Bark", description="Happy bark"),
    CommandInfo(id="wag_tail", label="Wag tail", description="Wag tail back and forth"),
    CommandInfo(id="follow_hand", label="Follow hand", description="Follow an open palm"),
    CommandInfo(
        id="come_here",
        label="Come here",
        description="Drive to a person",
        needs_target=True,
    ),
    CommandInfo(
        id="fetch",
        label="Fetch",
        description="Find the ball and bring it back",
        available=False,
    ),
    CommandInfo(id="stop", label="Stop", description="Stop moving right away"),
]

# How many events to keep so a newly connected app can show recent activity.
EVENT_HISTORY = 30


class Hub:
    """Fan-out of messages to every connected WebSocket client."""

    def __init__(self) -> None:
        self._queues: set[asyncio.Queue[str]] = set()
        self._loop: Optional[asyncio.AbstractEventLoop] = None

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def subscribe(self) -> asyncio.Queue[str]:
        q: asyncio.Queue[str] = asyncio.Queue(maxsize=100)
        self._queues.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[str]) -> None:
        self._queues.discard(q)

    def publish(self, msg: BaseModel) -> None:
        """Send to all clients. Must be called from the server's event loop."""
        text = msg.model_dump_json()
        for q in list(self._queues):
            if q.full():  # slow client: drop its oldest message
                q.get_nowait()
            q.put_nowait(text)

    def publish_threadsafe(self, msg: BaseModel) -> None:
        """Send from another thread (e.g. the robot's state machine)."""
        if self._loop is None:
            return
        self._loop.call_soon_threadsafe(self.publish, msg)


class RobotBackend(ABC):
    def __init__(self) -> None:
        self.hub = Hub()
        self.events: list[ActivityEvent] = []

    # --- called by the web server ------------------------------------------

    async def start(self) -> None:
        """Called once when the server starts."""
        self.hub.bind_loop(asyncio.get_running_loop())

    async def stop(self) -> None:
        """Called once when the server shuts down."""

    @abstractmethod
    def status(self) -> ByteStatus: ...

    def commands(self) -> list[CommandInfo]:
        return DEFAULT_COMMANDS

    @abstractmethod
    async def send_command(self, req: CommandRequest) -> CommandResult: ...

    @abstractmethod
    def rename_person(self, person_id: str, name: str) -> bool:
        """Return False if no such person."""

    # --- helpers for backends ----------------------------------------------

    def push_status(self) -> None:
        self.hub.publish(StatusMessage(data=self.status()))

    def push_command(self, result: CommandResult) -> None:
        self.hub.publish(CommandMessage(data=result))

    def push_event(self, event: ActivityEvent) -> None:
        self.events.append(event)
        del self.events[:-EVENT_HISTORY]
        self.hub.publish(EventMessage(data=event))

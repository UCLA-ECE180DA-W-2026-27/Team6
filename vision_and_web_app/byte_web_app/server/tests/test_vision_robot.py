"""VisionRobot with a fake camera, so these run without OpenCV or a webcam."""

from dataclasses import dataclass, field
from typing import Optional

from fastapi.testclient import TestClient

from byte_server.app import create_app
from byte_server.models import Expression, Mood, RobotState
from byte_server.vision_robot import (
    LONELY_AFTER,
    PLACEHOLDER_FULLNESS,
    PRESENT_TIMEOUT,
    START_RELATIONSHIP,
    StandInBrain,
    VisionRobot,
)


@dataclass
class Face:
    person_id: Optional[int]
    name: str
    expression: str


@dataclass
class Hand:
    direction: str = "NONE"


@dataclass
class Snapshot:
    timestamp: float
    frame_index: int
    faces: list = field(default_factory=list)
    hand: Hand = field(default_factory=Hand)


@dataclass
class Known:
    id: int
    name: str
    first_seen: float = 0.0
    last_seen: float = 0.0
    times_seen: int = 0


class FakeCamera:
    def __init__(self, people: list[Known]) -> None:
        self.people = {p.id: p for p in people}
        self.snapshot: Optional[Snapshot] = None
        self.error: Optional[str] = None
        self.frames = 0

    def start(self) -> None: ...
    def stop(self) -> None: ...

    def latest(self) -> Optional[Snapshot]:
        return self.snapshot

    def known_people(self) -> list[Known]:
        return list(self.people.values())

    def rename(self, person_id: int, name: str) -> bool:
        if person_id not in self.people:
            return False
        self.people[person_id].name = name
        return True

    def see(self, now: float, *faces: tuple[int, str], hand: str = "NONE") -> None:
        self.frames += 1
        self.snapshot = Snapshot(
            timestamp=now,
            frame_index=self.frames,
            faces=[Face(pid, self.people[pid].name, expr) for pid, expr in faces],
            hand=Hand(hand),
        )


def make_robot(tmp_path=None) -> tuple[VisionRobot, FakeCamera]:
    camera = FakeCamera([Known(1, "Face 1"), Known(2, "Face 2")])
    path = tmp_path / "relationships.json" if tmp_path else None
    return VisionRobot(camera, relationships_path=path), camera


def test_people_come_from_face_memory() -> None:
    robot, camera = make_robot()
    robot.tick(now=1000.0)
    ids = {p.id for p in robot.status().people}
    assert ids == {"1", "2"}
    assert all(not p.present for p in robot.status().people)
    assert all(p.relationship == START_RELATIONSHIP for p in robot.status().people)


def test_presence_expression_and_leaving() -> None:
    robot, camera = make_robot()
    camera.see(1000.0, (1, "happy"))
    robot.tick(now=1000.0)
    person = robot.people["1"]
    assert person.present and person.expression == Expression.HAPPY
    assert not robot.people["2"].present

    # Still present through a short gap in detection...
    robot.tick(now=1000.0 + PRESENT_TIMEOUT - 0.1)
    assert person.present
    # ...gone after the timeout.
    robot.tick(now=1000.0 + PRESENT_TIMEOUT + 0.5)
    assert not person.present and person.expression == Expression.UNKNOWN
    kinds = [e.kind for e in robot.events]
    assert "person_seen" in kinds and "person_left" in kinds


def test_smiles_raise_and_frowns_lower_relationship() -> None:
    robot, camera = make_robot()
    t = 1000.0
    for _ in range(20):
        camera.see(t, (1, "happy"), (2, "angry"))
        robot.tick(now=t)
        t += 1.0
    assert robot.people["1"].relationship > START_RELATIONSHIP
    assert robot.people["2"].relationship < START_RELATIONSHIP


def test_mood_follows_who_is_there() -> None:
    present = []
    assert StandInBrain.pick_mood(present, alone_for=0) == Mood.NEUTRAL
    assert StandInBrain.pick_mood(present, alone_for=LONELY_AFTER) == Mood.SLEEPY

    robot, camera = make_robot()
    camera.see(1000.0, (1, "angry"))
    robot.tick(now=1000.0)
    assert robot.mood == Mood.ANGRY

    camera.see(1001.0, (1, "happy"))
    robot.tick(now=1001.0)
    assert robot.mood == Mood.HAPPY  # smiling, but not a friend yet


def test_relationships_persist(tmp_path) -> None:
    robot, camera = make_robot(tmp_path)
    t = 1000.0
    for _ in range(10):
        camera.see(t, (1, "happy"))
        robot.tick(now=t)
        t += 1.0
    robot.brain.save(force=True)
    score = robot.people["1"].relationship

    again, _ = make_robot(tmp_path)
    again.tick(now=t)
    assert again.people["1"].relationship == score


def test_stats_are_placeholders_and_camera_error() -> None:
    robot, camera = make_robot()
    robot.tick(now=1000.0)
    assert robot.stats.fullness == PLACEHOLDER_FULLNESS
    camera.error = "Camera stopped sending frames"
    robot.tick(now=1001.0)
    assert robot.state == RobotState.ERROR


def test_follow_hand_thought() -> None:
    robot, camera = make_robot()
    robot.current_action = "follow_hand"
    camera.see(1000.0, hand="LEFT")
    robot.tick(now=1000.0)
    assert "left" in robot.thought


def test_api_rename_and_come_here() -> None:
    robot, camera = make_robot()
    with TestClient(create_app(robot, web_dist=None)) as client:
        assert client.patch("/api/people/1", json={"name": "Riley"}).status_code == 200
        assert camera.people[1].name == "Riley"
        assert client.patch("/api/people/99", json={"name": "X"}).status_code == 404
        assert client.patch("/api/people/abc", json={"name": "X"}).status_code == 404

        # Nobody in view: come_here is rejected.
        res = client.post(
            "/api/commands", json={"command": "come_here", "target_person_id": "1"}
        ).json()
        assert res["status"] == "rejected"

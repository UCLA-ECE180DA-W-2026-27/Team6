import time

from fastapi.testclient import TestClient

from byte_server.app import create_app
from byte_server.mock_robot import MockRobot
from byte_server.models import relationship_label


def make_client() -> TestClient:
    # Fast ticks so the WebSocket test doesn't wait long.
    return TestClient(create_app(MockRobot(tick_seconds=0.05, seed=1), web_dist=None))


def test_status_shape() -> None:
    with make_client() as client:
        body = client.get("/api/status").json()
        assert body["state"] in {"SENSING", "DECISION", "ACTION", "ERROR"}
        assert 0 <= body["stats"]["fullness"] <= 100
        assert {p["id"] for p in body["people"]} >= {"p1", "p2"}


def test_command_runs_then_rejects_while_busy() -> None:
    with make_client() as client:
        first = client.post("/api/commands", json={"command": "spin"}).json()
        assert first["status"] == "queued"
        second = client.post("/api/commands", json={"command": "sit"}).json()
        assert second["status"] == "rejected"
        assert "busy" in second["message"]
        stopped = client.post("/api/commands", json={"command": "stop"}).json()
        assert stopped["status"] == "done"


def test_unknown_and_unavailable_commands_rejected() -> None:
    with make_client() as client:
        assert client.post("/api/commands", json={"command": "fly"}).json()["status"] == "rejected"
        assert client.post("/api/commands", json={"command": "fetch"}).json()["status"] == "rejected"


def test_come_here_needs_present_target() -> None:
    with make_client() as client:
        no_target = client.post("/api/commands", json={"command": "come_here"}).json()
        assert no_target["status"] == "rejected"
        ok = client.post(
            "/api/commands", json={"command": "come_here", "target_person_id": "p1"}
        ).json()
        assert ok["status"] == "queued"


def test_rename_person() -> None:
    with make_client() as client:
        body = client.patch("/api/people/p4", json={"name": "Riley"}).json()
        assert any(p["name"] == "Riley" for p in body["people"])
        assert client.patch("/api/people/nope", json={"name": "X"}).status_code == 404


def test_websocket_sends_status_and_command_updates() -> None:
    with make_client() as client, client.websocket_connect("/ws") as ws:
        first = ws.receive_json()
        assert first["type"] == "status"
        client.post("/api/commands", json={"command": "bark"})
        types = set()
        deadline = time.time() + 5
        while time.time() < deadline and "command" not in types:
            types.add(ws.receive_json()["type"])
        assert "command" in types


def test_relationship_labels_match_demo() -> None:
    assert relationship_label(32) == "wary"
    assert relationship_label(58) == "friend"
    assert relationship_label(61) == "friend"
    assert relationship_label(90) == "best_friend"


def test_byte_naps_then_wakes_up() -> None:
    robot = MockRobot(seed=2)
    robot.stats.energy = 15
    robot.tick()
    assert robot.napping and robot.status().mood.value == "sleepy"
    for _ in range(200):
        robot.tick()
        if not robot.napping:
            break
    assert not robot.napping
    assert robot.stats.energy >= 85

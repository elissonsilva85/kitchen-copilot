"""Phase 1 wiring tests for the fixture server (the Core/API agent replaces them in Phase 2)."""

from __future__ import annotations

from fastapi.testclient import TestClient

from backend.api.app import create_app
from backend.shared.schemas import Health, ServerMessage


def test_health() -> None:
    with TestClient(create_app()) as client:
        response = client.get("/api/health")
    assert response.status_code == 200
    health = Health.model_validate(response.json())
    assert health.status == "ok" and health.protocol_version == "1.0"


def test_ws_sends_hello_then_state_and_answers_ping() -> None:
    with TestClient(create_app()) as client, client.websocket_connect("/ws") as ws:
        hello = ServerMessage.model_validate(ws.receive_json()).root
        assert hello.type == "hello" and hello.seq == 0
        state = ServerMessage.model_validate(ws.receive_json()).root
        assert state.type == "state" and state.seq == 1
        ws.send_json({"v": 1, "type": "ping", "ts": 123})
        for _ in range(5):  # a state push may arrive before the pong
            msg = ServerMessage.model_validate(ws.receive_json()).root
            if msg.type == "pong":
                assert msg.payload.client_ts == 123
                break
        else:
            raise AssertionError("no pong received")


def test_ws_rejects_unknown_client_messages() -> None:
    with TestClient(create_app()) as client, client.websocket_connect("/ws") as ws:
        ws.receive_json()  # hello
        ws.send_json({"type": "mark_flipped"})
        for _ in range(5):
            msg = ServerMessage.model_validate(ws.receive_json()).root
            if msg.type == "error":
                assert msg.payload.code == "unsupported_message"
                break
        else:
            raise AssertionError("no error received")

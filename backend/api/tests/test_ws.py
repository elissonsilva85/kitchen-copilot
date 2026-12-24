"""``/ws``, ``/ws/ingest`` and MJPEG, including a real server on a free port."""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
import uvicorn
import websockets
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketTestSession
from starlette.websockets import WebSocketDisconnect

from backend.api.app import create_app
from backend.api.config import AppConfig
from backend.api.tests.conftest import ClientFactory, context
from backend.api.tests.test_units import HEADER, pack
from backend.core.storage import Storage
from backend.shared.schemas import ServerMessage, Settings


def receive(ws: WebSocketTestSession) -> Any:
    return ServerMessage.model_validate(ws.receive_json()).root


def receive_until(ws: WebSocketTestSession, kind: str, limit: int = 60) -> Any:
    for _ in range(limit):
        message = receive(ws)
        if message.type == kind:
            return message
    raise AssertionError(f"no '{kind}' message")


# --------------------------------------------------------------------------- /ws


def test_hello_then_state_with_increasing_seq(client: TestClient) -> None:
    with client.websocket_connect("/ws") as ws:
        messages = [receive(ws) for _ in range(6)]
    assert [m.type for m in messages[:2]] == ["hello", "state"]
    assert [m.seq for m in messages] == list(range(6))
    hello = messages[0].payload
    assert hello.capabilities.vision == "sim" and hello.locale == "en-US"
    assert hello.session_id == messages[1].payload.session.id


def test_ping_pong_and_unsupported_messages(client: TestClient) -> None:
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"v": 1, "type": "ping", "ts": 123})
        assert receive_until(ws, "pong").payload.client_ts == 123
        for bad in ('{"type": "mark_flipped"}', "not json"):
            ws.send_text(bad)
            assert receive_until(ws, "error").payload.code == "unsupported_message"
        ws.send_bytes(b"\0")
        assert receive_until(ws, "error").payload.recoverable


def test_rest_command_is_reflected_quickly(client: TestClient) -> None:
    with client.websocket_connect("/ws") as ws:
        receive_until(ws, "state")
        started = time.monotonic()
        client.post("/api/session/start")
        while receive_until(ws, "state").payload.session.status != "running":
            pass
        assert time.monotonic() - started < 0.3


def test_status_heartbeat_and_audio_test(make_client: ClientFactory) -> None:
    client = make_client(vision="none")  # nothing changes: only heartbeats
    with client.websocket_connect("/ws") as ws:
        receive_until(ws, "state")
        started = time.monotonic()
        receive_until(ws, "state")
        assert time.monotonic() - started < 1.5
        assert receive_until(ws, "status").payload.camera.state == "idle"
        client.post("/api/audio/test", json={"locale": None})
        assert receive_until(ws, "audio").payload.key == "test"


def test_silent_client_is_closed_once_it_has_pinged(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("backend.api.routers.ws.SILENCE_TIMEOUT_S", 0.3)
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"v": 1, "type": "ping", "ts": 1})
        with pytest.raises(WebSocketDisconnect):
            for _ in range(200):
                ws.receive_json()
    assert len(context(client).hub) == 0


# --------------------------------------------------------------------------- /ws/ingest


def close_code(ws: WebSocketTestSession) -> int:
    with pytest.raises(WebSocketDisconnect) as closed:
        ws.receive_json()
    return closed.value.code


def test_ingest(make_client: ClientFactory) -> None:
    client = make_client(vision="none")
    with client.websocket_connect("/ws/ingest?device_hash=1A2B3C4D") as ws:
        ws.send_bytes(pack())
        assert ws.receive_json() == {"type": "ack", "seq": 812, "accepted": True}
        ws.send_bytes(pack({**HEADER, "seq": 813}, b"not a jpeg"))
        assert ws.receive_json() == {
            "type": "ack",
            "seq": 813,
            "accepted": False,
            "reason": "decode_failed",
        }
        assert client.get("/api/frame.jpg").content == b"\xff\xd8data"
        assert client.get("/api/camera").json()["zone_key"] == "browser-1a2b3c4d"
        with client.websocket_connect("/ws/ingest") as second:
            assert close_code(second) == 4409
        client.put("/api/camera", json={"mode": "test"})
        assert close_code(ws) == 4410
    with client.websocket_connect("/ws/ingest") as ws:
        assert close_code(ws) == 4410


@pytest.mark.parametrize("payload", [b"junk", "text"])
def test_malformed_ingest_closes_and_frees_the_slot(make_client: ClientFactory, payload: bytes | str) -> None:
    client = make_client(vision="none")
    for _ in range(2):
        with client.websocket_connect("/ws/ingest?device_hash=../../x") as ws:
            if isinstance(payload, str):
                ws.send_text(payload)
            else:
                ws.send_bytes(payload)
            assert close_code(ws) == 4400
    assert client.get("/api/camera").json()["zone_key"] == "browser-default"


# --------------------------------------------------------------------------- real server


#: One steak through every step in 100 s, with the shortest timers the recipe allows. The flip is
#: long enough (400 ms at 20x) to survive a busy machine.
SHORT_COOK = """
name: short-cook
duration_s: 125
objects:
  - id: a
    keyframes:
      - { t: 0, bbox: [0.40, 0.30, 0.11, 0.09] }
      - { t: 74, bbox: [0.40, 0.30, 0.11, 0.09] }
      - { t: 75, bbox: [0.78, 0.40, 0.11, 0.09] }
    until: 96
    dropouts: [{ t: 32, dur: 8, cause: tongs }]
    appearance: [{ t: 0, brown: 0.1 }, { t: 36, brown: 0.7 }]
"""


@pytest.fixture
def server(tmp_path: Path) -> Iterator[tuple[str, Any]]:
    scenario = tmp_path / "short.yaml"
    scenario.write_text(SHORT_COOK)
    timers = {"pan-seared-steak": {"sear_per_side_s": 30, "baste_s": 15}}
    Storage(tmp_path / "data").save_settings(Settings(recipe_params=timers))
    app = create_app(
        AppConfig(vision="sim", scenario=str(scenario), speed=20, autostart=False, data_dir=tmp_path / "data")
    )
    config = uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning", timeout_graceful_shutdown=1)
    instance = uvicorn.Server(config)
    thread = threading.Thread(target=instance.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not instance.started:
        assert time.monotonic() < deadline
        time.sleep(0.02)
    port = instance.servers[0].sockets[0].getsockname()[1]
    yield f"127.0.0.1:{port}", app
    instance.should_exit = True
    thread.join(10)
    assert not thread.is_alive()


async def test_full_session_over_a_real_socket(server: tuple[str, Any]) -> None:
    """Two minutes of cooking at 20×, started once the client is listening."""
    host, _ = server
    steps: list[str] = []
    spoken: list[str] = []
    async with (
        asyncio.timeout(20),
        httpx.AsyncClient() as http,
        websockets.connect(f"ws://{host}/ws") as ws,
    ):
        assert (await http.post(f"http://{host}/api/session/start")).status_code == 200
        async for raw in ws:
            message = ServerMessage.model_validate_json(raw).root
            if message.type == "audio" and "steak-1" in message.payload.steak_ids:
                spoken.append(message.payload.key)
            if message.type == "event" and message.payload.steak_id == "steak-1":
                if message.payload.kind == "step_started":
                    steps.append(str(message.payload.data["step_id"]))
                if message.payload.kind == "step_completed" and message.payload.data["step_id"] == "baste":
                    break
    assert steps == ["sear_side_1", "sear_side_2", "baste"]
    order = [k for k in spoken if k in ("flip_now", "flipped", "move_now", "done")]
    assert order == ["flip_now", "flipped", "move_now", "done"]


async def test_abrupt_disconnects_are_clean(
    server: tuple[str, Any], caplog: pytest.LogCaptureFixture
) -> None:
    host, app = server
    for path in ("/ws", "/ws/ingest"):
        async with asyncio.timeout(5):
            ws = await websockets.connect(f"ws://{host}{path}")
            await ws.recv() if path == "/ws" else None
            ws.transport.abort()
    for _ in range(100):
        if len(app.state.ctx.hub) == 0:
            break
        await asyncio.sleep(0.05)
    assert len(app.state.ctx.hub) == 0 and app.state.ctx.ingest_socket is None
    assert "Exception in ASGI" not in caplog.text


async def test_mjpeg_stream_ends_with_its_client(server: tuple[str, Any]) -> None:
    host, app = server
    ctx = app.state.ctx
    async with (
        asyncio.timeout(10),
        httpx.AsyncClient() as http,
        http.stream("GET", f"http://{host}/api/stream.mjpg") as response,
    ):
        assert response.headers["content-type"] == "multipart/x-mixed-replace; boundary=frame"
        data = b""
        async for chunk in response.aiter_bytes():
            data += chunk
            if data.count(b"--frame\r\n") >= 3:
                break
        assert data.startswith(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: ")
        assert ctx.stream_count == 1
    for _ in range(100):
        if ctx.stream_count == 0:
            return
        await asyncio.sleep(0.05)
    raise AssertionError("the stream outlived its client")

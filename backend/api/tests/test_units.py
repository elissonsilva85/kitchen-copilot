"""Camera helpers, ingest framing, WebSocket hub, CLI."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from backend.api import cli
from backend.api.camera import mask_credentials, zone_key
from backend.api.config import AppConfig
from backend.api.routers.ingest import MAX_JPEG_BYTES, parse_ingest
from backend.api.ws_hub import QUEUE_SIZE, WsClient, WsHub
from backend.core.clock import FakeClock
from backend.shared.schemas import CameraSelection, ServerMessage
from backend.shared.types import CameraInfo


@pytest.mark.parametrize(
    ("text", "masked"),
    [
        ("rtsp://user:pass@host/live", "rtsp://***@host/live"),
        ("could not open HTTP://u:p@h:80/v (timeout)", "could not open HTTP://***@h:80/v (timeout)"),
        ("rtsp://user:p@ss@host/live", "rtsp://***@host/live"),
        ("rtsp://user:pa/ss?#@host/live", "rtsp://***@host/live"),
        ("rtsp://token@host/live", "rtsp://***@host/live"),
        ("http://192.168.0.12:4747/video", "http://192.168.0.12:4747/video"),
        ("http://host:8080/@user/video", "http://host:8080/@user/video"),
        ("http://host/@user", "http://host/@user"),
        ("mail me@example.com", "mail me@example.com"),
    ],
)
def test_mask_credentials(text: str, masked: str) -> None:
    assert mask_credentials(text) == masked


def test_zone_keys() -> None:
    cams = [CameraInfo("c920-3f2a", 2, "C920", None, "V4L2")]

    def key(**selection: Any) -> str:
        return zone_key(CameraSelection(**selection), "1a2b3c4d", cams)

    assert key(mode="browser") == "browser-1a2b3c4d"
    assert key(mode="device", camera_key="c920-3f2a") == key(mode="device", device_index=2) == "c920-3f2a"
    assert key(mode="device", device_index=5) == "device-5"
    assert key(mode="test") == "test"
    plain = key(mode="url", url="http://10.0.0.5:4747/video")
    assert plain == key(mode="url", url="http://u:p@10.0.0.5:4747/video?x=1")
    assert plain != key(mode="url", url="http://10.0.0.6:4747/video")
    assert key(mode="file", path="a/x.mp4") == key(mode="file", path="/b/x.mp4")
    assert key(mode="file", path="a/x.mp4").startswith("file-")


# --------------------------------------------------------------------------- ingest framing


HEADER = {"seq": 812, "client_ts": 1766595900000, "width": 960, "height": 540}


def pack(header: object = HEADER, jpeg: bytes = b"\xff\xd8data", length: int | None = None) -> bytes:
    raw = json.dumps(header).encode()
    return (len(raw) if length is None else length).to_bytes(4, "big") + raw + jpeg


def test_parse_ingest() -> None:
    frame = parse_ingest(pack({**HEADER, "future_field": 1}))
    assert frame.header.seq == 812 and frame.jpeg == b"\xff\xd8data"


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"\0\0",
        pack(length=0),
        pack(length=2**32 - 1),
        pack(jpeg=b""),
        pack(jpeg=b"\xff" * (MAX_JPEG_BYTES + 1)),
        pack({**HEADER, "seq": -1}),
        pack({"seq": 1}),
        pack([1]),
        (5).to_bytes(4, "big") + b"{bad}" + b"\xff\xd8",
    ],
)
def test_malformed_ingest_frames(data: bytes) -> None:
    with pytest.raises(ValueError):
        parse_ingest(data)


# --------------------------------------------------------------------------- hub


class FakeSocket:
    def __init__(self, gate: asyncio.Event | None = None) -> None:
        self.sent: list[dict[str, Any]] = []
        self.gate = gate

    async def send_text(self, data: str) -> None:
        if self.gate is not None:
            await self.gate.wait()
        self.sent.append(json.loads(data))

    def types(self) -> list[str]:
        return [m["type"] for m in self.sent]


async def settle() -> None:
    for _ in range(100):
        await asyncio.sleep(0)


async def test_messages_are_enveloped_in_order() -> None:
    socket = FakeSocket()
    client = WsClient(socket, FakeClock(0, 1234))
    client.push("pong", '{"client_ts": 7}')
    client.push("error", '{"code": "x", "message": "y", "recoverable": true}')
    task = asyncio.create_task(client.run())
    await settle()
    client.push("pong", '{"client_ts": 8}')
    await settle()
    task.cancel()
    assert socket.types() == ["pong", "error", "pong"]
    assert [(m["seq"], m["ts"], m["v"]) for m in socket.sent] == [(0, 1234, 1), (1, 1234, 1), (2, 1234, 1)]
    for message in socket.sent:
        ServerMessage.model_validate(message)


async def test_slow_client_keeps_audio_and_does_not_block_others() -> None:
    hub, gate = WsHub(FakeClock()), asyncio.Event()
    slow, fast = FakeSocket(gate), FakeSocket()
    clients = [hub.connect(s, "{}", "{}") for s in (slow, fast)]
    tasks = [asyncio.create_task(c.run()) for c in clients]
    await settle()
    for i in range(60):
        hub.broadcast("state", f'{{"n": {i}}}')
        hub.broadcast("event", f'{{"n": {i}}}')
        if i % 6 == 0:
            hub.broadcast("audio", f'{{"n": {i}}}')
        await settle()
    assert len([m for m in fast.sent if m["type"] == "state"]) == 61
    assert slow.sent == []
    gate.set()
    await settle()
    for task in tasks:
        task.cancel()
    assert [m["payload"]["n"] for m in slow.sent if m["type"] == "audio"] == list(range(0, 60, 6))
    assert [m["payload"] for m in slow.sent if m["type"] == "state"] == [{"n": 59}]
    assert [m["seq"] for m in slow.sent] == list(range(len(slow.sent)))  # no false gaps
    assert len(slow.sent) <= QUEUE_SIZE + 1


async def test_client_that_never_reads_is_dropped() -> None:
    client = WsClient(FakeSocket(asyncio.Event()), FakeClock())
    task = asyncio.create_task(client.run())
    client.push("state", "{}")
    for _ in range(QUEUE_SIZE + 1):
        client.push("audio", "{}")
    assert client.overflowed
    task.cancel()


async def test_failed_or_stalled_send_ends_the_connection(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("backend.api.ws_hub.SEND_TIMEOUT_S", 0.01)
    client = WsClient(FakeSocket(asyncio.Event()), FakeClock())
    client.push("state", "{}")
    async with asyncio.timeout(2):
        await client.run()


# --------------------------------------------------------------------------- CLI & imports


def test_cli_hands_options_to_the_app(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr("uvicorn.run", lambda *_, **kwargs: calls.append(kwargs))
    monkeypatch.setattr(os, "environ", {**os.environ, "KC_PORT": "8010"})
    args = ["serve", "--vision", "sim", "--scenario", "id-switch", "--speed", "4", "--no-autostart"]
    cli.main([*args, "--data-dir", str(tmp_path)])
    config = AppConfig()
    assert (config.vision, config.scenario, config.speed, config.autostart) == (
        "sim",
        "id-switch",
        4.0,
        False,
    )
    assert config.data_dir == tmp_path and config.local_only
    assert (calls[0]["host"], calls[0]["port"]) == ("127.0.0.1", 8010)


def test_cli_warns_when_exposed(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    monkeypatch.setattr("uvicorn.run", lambda *_, **__: None)
    monkeypatch.setattr(os, "environ", dict(os.environ))
    cli.main(["serve", "--host", "0.0.0.0", "--port", "8010"])
    assert "WITHOUT authentication" in caplog.text and not AppConfig().local_only


def test_core_and_api_never_import_heavy_vision_packages() -> None:
    code = (
        "import sys, backend.api.app, backend.api.cli, backend.core.sim.runner;"
        "print([m for m in ('cv2', 'torch', 'ultralytics', 'backend.vision') if m in sys.modules])"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout
    assert out.strip() == "[]"

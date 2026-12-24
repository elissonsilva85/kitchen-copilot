"""Phase 1 "fixture server": proves backend ↔ frontend wiring against the frozen contract.

* ``GET /api/health`` → ``Health``
* ``WS /ws`` → ``hello`` once, then the ``state.cooking`` fixture every second; ``ping`` → ``pong``.

Every message is validated against ``backend.shared.schemas`` before it is sent.
The Core/API agent replaces this module with the real app in Phase 2.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import time
from pathlib import Path
from typing import Any

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from backend import __version__
from backend.shared.schemas import PROTOCOL_VERSION, ClientPing, Health, ServerMessage

FIXTURES = Path(__file__).resolve().parents[2] / "contract" / "fixtures" / "messages"
STATE_INTERVAL_S = 1.0


def _now_ms() -> int:
    return time.time_ns() // 1_000_000


def _fixture(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((FIXTURES / name).read_text())
    return data


class _Sender:
    """Stamps seq/ts on outgoing envelopes and validates them against the contract."""

    def __init__(self, ws: WebSocket) -> None:
        self._ws = ws
        self._seq = 0
        self._lock = asyncio.Lock()

    async def send(self, envelope: dict[str, Any]) -> None:
        async with self._lock:
            envelope = {**envelope, "seq": self._seq, "ts": _now_ms()}
            message = ServerMessage.model_validate(envelope)
            await self._ws.send_text(message.model_dump_json())
            self._seq += 1


def create_app() -> FastAPI:
    app = FastAPI(title="kitchen-copilot", version=__version__, summary="Phase 1 fixture server")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/api/health", response_model=Health)
    async def health() -> Health:
        return Health(status="ok", version=__version__, protocol_version=PROTOCOL_VERSION, vision="none")

    @app.websocket("/ws")
    async def ws_endpoint(ws: WebSocket) -> None:
        await ws.accept()
        sender = _Sender(ws)
        hello = _fixture("hello.json")
        hello["payload"]["server_version"] = __version__
        hello["payload"]["capabilities"]["vision"] = "none"
        hello["payload"]["capabilities"]["detector"] = None
        state = _fixture("state.cooking.json")

        async def push_state() -> None:
            while True:
                await sender.send(state)
                await asyncio.sleep(STATE_INTERVAL_S)

        await sender.send(hello)
        pusher = asyncio.create_task(push_state())
        try:
            while True:
                raw = await ws.receive_text()
                try:
                    ping = ClientPing.model_validate_json(raw)
                except ValueError:
                    error = {
                        "code": "unsupported_message",
                        "message": "Only ping is accepted on /ws",
                        "recoverable": True,
                    }
                    await sender.send({"v": 1, "type": "error", "payload": error})
                    continue
                await sender.send({"v": 1, "type": "pong", "payload": {"client_ts": ping.ts}})
        except WebSocketDisconnect:
            pass
        finally:
            pusher.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await pusher

    return app

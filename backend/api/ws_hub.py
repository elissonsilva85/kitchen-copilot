"""WebSocket fan-out for ``/ws``: envelopes, per-client queues, slow-client handling (CONTRACT §1)."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from collections import deque
from typing import Literal, Protocol

from starlette.websockets import WebSocket, WebSocketDisconnect

from backend.shared.protocols import Clock

log = logging.getLogger(__name__)

MessageType = Literal["hello", "state", "audio", "event", "status", "error", "pong"]

QUEUE_SIZE = 32
SEND_TIMEOUT_S = 10.0
#: Snapshots: only the newest one matters, so a newer one replaces a queued one.
_LATEST_ONLY = ("state", "status", "pong")
#: What a full queue gives up, in order. Audio, hello, errors and the newest state are never dropped.
_DROPPABLE: tuple[MessageType, ...] = ("event", "status", "pong")


class TextSocket(Protocol):
    async def send_text(self, data: str) -> None: ...


class WsClient:
    """One connection. ``push`` never blocks; ``run`` sends in order and assigns ``seq``.

    ``seq`` is assigned at send time, so a snapshot that was replaced in the queue doesn't look like
    a gap (a gap tells the client to resync).
    """

    def __init__(self, socket: TextSocket, clock: Clock) -> None:
        self._socket = socket
        self._clock = clock
        self._queue: deque[tuple[MessageType, str]] = deque()
        self._wake = asyncio.Event()
        self._seq = 0
        self.overflowed = False

    def push(self, kind: MessageType, payload_json: str) -> None:
        if kind in _LATEST_ONLY:
            self._drop_oldest(kind)
        if len(self._queue) >= QUEUE_SIZE and not any(self._drop_oldest(k) for k in _DROPPABLE):
            self.overflowed = True  # a full queue of undelivered audio: the connection is dead
        self._queue.append((kind, payload_json))
        self._wake.set()

    def _drop_oldest(self, kind: MessageType) -> bool:
        for i, (queued, _) in enumerate(self._queue):
            if queued == kind:
                del self._queue[i]
                return True
        return False

    async def run(self) -> None:
        """Send until the connection fails, stalls or overflows."""
        while not self.overflowed:
            while self._queue and not self.overflowed:
                kind, payload = self._queue.popleft()
                head = f'"v":1,"type":"{kind}","seq":{self._seq},"ts":{self._clock.wall_ms()}'
                text = f'{{{head},"payload":{payload}}}'  # the payload is already JSON
                self._seq += 1
                try:
                    async with asyncio.timeout(SEND_TIMEOUT_S):
                        await self._socket.send_text(text)
                except Exception as exc:  # closed or stalled: the endpoint cleans up
                    log.debug("WebSocket client gone: %r", exc)
                    return
            self._wake.clear()
            if not self._queue:
                await self._wake.wait()


class WsHub:
    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self._clients: set[WsClient] = set()

    def __len__(self) -> int:
        return len(self._clients)

    def connect(self, socket: TextSocket, hello_json: str, state_json: str) -> WsClient:
        client = WsClient(socket, self._clock)
        client.push("hello", hello_json)
        client.push("state", state_json)
        self._clients.add(client)
        return client

    def disconnect(self, client: WsClient) -> None:
        self._clients.discard(client)

    def broadcast(self, kind: MessageType, payload_json: str) -> None:
        for client in self._clients:
            client.push(kind, payload_json)


async def close_quietly(ws: WebSocket, code: int, reason: str = "") -> None:
    """Close, unless the client is already gone."""
    with contextlib.suppress(RuntimeError, WebSocketDisconnect):
        await ws.close(code, reason)


def error_json(code: str, message: str) -> str:
    return json.dumps({"code": code, "message": message, "recoverable": True})

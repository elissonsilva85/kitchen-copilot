"""``WS /ws``: server → client push (CONTRACT §1)."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from functools import partial

import anyio
from fastapi import APIRouter, WebSocket

from backend.api.deps import Ctx
from backend.api.ws_hub import WsClient, close_quietly, error_json
from backend.shared.schemas import ClientPing

router = APIRouter()

SILENCE_TIMEOUT_S = 30.0


@router.websocket("/ws")
async def push(ws: WebSocket, ctx: Ctx) -> None:
    await ws.accept()
    client = ctx.hub.connect(ws, ctx.hello().model_dump_json(), ctx.state().model_dump_json())
    try:
        async with anyio.create_task_group() as tasks:

            async def first_to_finish(job: Callable[[], Awaitable[None]]) -> None:
                await job()
                tasks.cancel_scope.cancel()

            tasks.start_soon(first_to_finish, client.run)
            tasks.start_soon(first_to_finish, partial(_read, ws, client))
    finally:
        ctx.hub.disconnect(client)
    await close_quietly(ws, 1001)


async def _read(ws: WebSocket, client: WsClient) -> None:
    """Answer pings until the client leaves or goes silent.

    The silence timeout only applies once a client has pinged. Plain tools (websocat, wscat) never
    ping; dead ones are detected by the protocol-level keep-alive of uvicorn.
    """
    pings = False
    while True:
        try:
            async with asyncio.timeout(SILENCE_TIMEOUT_S if pings else None):
                message = await ws.receive()
        except TimeoutError:
            return
        if message["type"] == "websocket.disconnect":
            return
        try:
            ping = ClientPing.model_validate_json(message.get("text") or "")
        except ValueError:
            client.push("error", error_json("unsupported_message", "Only ping is accepted on /ws."))
            continue
        pings = True
        client.push("pong", json.dumps({"client_ts": ping.ts}))

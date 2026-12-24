"""``WS /ws/ingest``: camera frames from the browser (CONTRACT §3)."""

from __future__ import annotations

import re
import struct
from typing import Annotated, NamedTuple

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from backend.api.deps import Ctx
from backend.api.ws_hub import close_quietly

router = APIRouter()

MAX_JPEG_BYTES = 4 * 1024 * 1024
MAX_HEADER_BYTES = 4096
MALFORMED, BUSY, WRONG_MODE = 4400, 4409, 4410
_DEVICE_HASH = re.compile(r"[0-9a-f]{8}")
_JPEG_MAGIC = b"\xff\xd8"


class IngestHeader(BaseModel):
    model_config = ConfigDict(extra="ignore")
    seq: Annotated[int, Field(ge=0)]
    client_ts: int
    width: Annotated[int, Field(gt=0)]
    height: Annotated[int, Field(gt=0)]


class IngestFrame(NamedTuple):
    header: IngestHeader
    jpeg: bytes


def parse_ingest(data: bytes) -> IngestFrame:
    """``[uint32 BE header_len][header JSON][JPEG]``. Raises ``ValueError`` when malformed."""
    if len(data) < 4:
        raise ValueError("frame too short")
    (header_len,) = struct.unpack_from(">I", data)
    if not 0 < header_len <= MAX_HEADER_BYTES or 4 + header_len >= len(data):
        raise ValueError("bad header length")
    if len(data) - 4 - header_len > MAX_JPEG_BYTES:
        raise ValueError("frame larger than 4 MB")
    try:
        header = IngestHeader.model_validate_json(data[4 : 4 + header_len])
    except ValidationError as exc:
        raise ValueError("bad header") from exc
    return IngestFrame(header, data[4 + header_len :])


@router.websocket("/ws/ingest")
async def ingest(ws: WebSocket, ctx: Ctx, device_hash: str = "") -> None:
    await ws.accept()  # a close code only reaches the client after the handshake
    if ctx.selection.mode != "browser":
        await close_quietly(ws, WRONG_MODE, "camera mode is not browser")
        return
    if ctx.ingest_socket is not None:
        await close_quietly(ws, BUSY, "another ingest client is active")
        return
    ctx.ingest_socket = ws
    try:
        device_hash = device_hash.lower()
        ctx.set_device_hash(device_hash if _DEVICE_HASH.fullmatch(device_hash) else None)
        while True:
            message = await ws.receive()
            if message["type"] == "websocket.disconnect":
                return
            try:
                frame = parse_ingest(message.get("bytes") or b"")
            except ValueError as exc:
                await close_quietly(ws, MALFORMED, str(exc))
                return
            if ctx.selection.mode != "browser":
                return  # closed by the camera switch
            accepted = frame.jpeg.startswith(_JPEG_MAGIC) and ctx.pipeline.ingest(
                frame.jpeg, frame.header.client_ts, frame.header.seq
            )
            ack: dict[str, object] = {"type": "ack", "seq": frame.header.seq, "accepted": accepted}
            if not accepted:
                ack["reason"] = "decode_failed"
            await ws.send_json(ack)
    except WebSocketDisconnect:
        return  # left while we were answering
    finally:
        ctx.ingest_socket = None

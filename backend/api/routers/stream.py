"""Video for the backend-opened camera modes: a single frame and an MJPEG stream."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

from fastapi import APIRouter, Request, Response
from fastapi.responses import StreamingResponse

from backend.api.deps import AppContext, Ctx
from backend.api.errors import ApiException
from backend.shared.types import SourceError

router = APIRouter(tags=["video"])

MAX_STREAMS = 4
POLL_S = 1.0  # how often a stream without new frames checks that its client is still there


@router.get("/frame.jpg", response_class=Response, responses={200: {"content": {"image/jpeg": {}}}})
async def frame(ctx: Ctx) -> Response:
    latest = ctx.pipeline.latest_jpeg()
    if latest is None:
        raise ApiException("no_frame", "No camera frame yet.")
    return Response(latest[1], media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.get(
    "/stream.mjpg",
    response_class=StreamingResponse,
    responses={200: {"content": {"multipart/x-mixed-replace": {}}}},
)
async def stream(ctx: Ctx, request: Request) -> StreamingResponse:
    if ctx.selection.mode == "browser":
        raise ApiException("mode_mismatch", "In browser mode the video is local to the browser.")
    if ctx.vision_kind == "none":
        raise ApiException("vision_unavailable", "The server runs without video.")
    if ctx.stream_count >= MAX_STREAMS:
        raise ApiException("vision_unavailable", f"Too many video streams (max {MAX_STREAMS}).")
    return StreamingResponse(
        mjpeg(ctx, request),
        media_type="multipart/x-mixed-replace; boundary=frame",
        headers={"Cache-Control": "no-store"},
    )


async def mjpeg(ctx: AppContext, request: Request) -> AsyncIterator[bytes]:
    ctx.stream_count += 1
    last_id = -1
    try:
        while ctx.selection.mode != "browser" and not await request.is_disconnected():
            try:
                async with asyncio.timeout(POLL_S):
                    last_id, jpeg = await ctx.pipeline.next_jpeg(last_id)
            except TimeoutError:
                continue
            except SourceError:  # the pipeline stopped: end the response
                return
            yield (
                b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n" % len(jpeg)
                + jpeg
                + b"\r\n"
            )
    finally:
        ctx.stream_count -= 1

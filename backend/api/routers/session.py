from __future__ import annotations

from fastapi import APIRouter

from backend.api.deps import Ctx
from backend.shared.schemas import SessionState, StartSessionRequest

router = APIRouter(prefix="/session", tags=["session"])


@router.get("")
async def get_session(ctx: Ctx) -> SessionState:
    return ctx.state()


@router.post("/start")
async def start(ctx: Ctx, body: StartSessionRequest | None = None) -> SessionState:
    ctx.start_session(body.recipe_id if body else None)
    return ctx.state()


@router.post("/pause")
async def pause(ctx: Ctx) -> SessionState:
    ctx.engine.pause()
    return ctx.state()


@router.post("/resume")
async def resume(ctx: Ctx) -> SessionState:
    ctx.engine.resume()
    return ctx.state()


@router.post("/stop")
async def stop(ctx: Ctx) -> SessionState:
    ctx.engine.stop()
    return ctx.state()


@router.post("/reset")
async def reset(ctx: Ctx) -> SessionState:
    ctx.engine.reset()
    return ctx.state()


@router.post("/undo")
async def undo(ctx: Ctx) -> SessionState:
    """Undo the most recent transition of any steak."""
    ctx.engine.undo()
    return ctx.state()

from __future__ import annotations

from fastapi import APIRouter

from backend.api.deps import Ctx
from backend.shared.schemas import SessionState, SteakActionRequest

router = APIRouter(prefix="/session/steaks", tags=["session"])


@router.post("/{steak_id}/actions")
async def steak_action(ctx: Ctx, steak_id: str, body: SteakActionRequest) -> SessionState:
    ctx.engine.apply_action(steak_id, body)
    return ctx.state()

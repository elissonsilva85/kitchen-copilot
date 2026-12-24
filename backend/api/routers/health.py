from __future__ import annotations

from fastapi import APIRouter

from backend.api.deps import Ctx
from backend.shared.schemas import Health

router = APIRouter(tags=["health"])


@router.get("/health")
async def health(ctx: Ctx) -> Health:
    return ctx.health()

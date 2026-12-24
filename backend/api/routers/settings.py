from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from backend.api.deps import Ctx
from backend.shared.schemas import Settings

router = APIRouter(prefix="/settings", tags=["settings"])


@router.get("")
async def get_settings(ctx: Ctx) -> Settings:
    return ctx.public_settings()


@router.patch("")
async def patch_settings(ctx: Ctx, body: dict[str, Any]) -> Settings:
    """RFC 7386 merge patch of ``Settings``. ``null`` resets a value to its default."""
    ctx.patch_settings(body)
    return ctx.public_settings()

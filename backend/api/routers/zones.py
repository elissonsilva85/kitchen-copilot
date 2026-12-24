from __future__ import annotations

from fastapi import APIRouter

from backend.api.deps import Ctx
from backend.shared.schemas import ZoneConfig

router = APIRouter(prefix="/zones", tags=["zones"])


@router.get("")
async def get_zones(ctx: Ctx, camera_key: str | None = None) -> ZoneConfig:
    return ctx.zones(camera_key or ctx.active_zone_key())


@router.put("")
async def put_zones(ctx: Ctx, body: ZoneConfig) -> ZoneConfig:
    return ctx.save_zones(body)

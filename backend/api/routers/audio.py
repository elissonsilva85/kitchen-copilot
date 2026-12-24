from __future__ import annotations

from fastapi import APIRouter

from backend.api.deps import Ctx
from backend.shared.schemas import AudioTestRequest

router = APIRouter(prefix="/audio", tags=["audio"])


@router.post("/test", status_code=204)
async def test_audio(ctx: Ctx, body: AudioTestRequest) -> None:
    """Broadcast an ``audio`` event with key ``test``."""
    ctx.engine.test_audio(body.locale)

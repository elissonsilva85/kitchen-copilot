from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter

from backend.api.camera import resolve_request
from backend.api.deps import Ctx
from backend.shared.schemas import CameraInfo, CameraList, CameraSelectionRequest, CameraState

router = APIRouter(tags=["camera"])

NO_CAMERAS_HINT = "No cameras visible to the server (WSL2?). Use Browser camera or a Stream URL."


@router.get("/cameras")
async def list_cameras(ctx: Ctx) -> CameraList:
    cameras = [CameraInfo(**asdict(c)) for c in ctx.pipeline.list_cameras()]
    return CameraList(cameras=cameras, hint=None if cameras else NO_CAMERAS_HINT)


@router.get("/camera")
async def get_camera(ctx: Ctx) -> CameraState:
    return ctx.camera_state()


@router.put("/camera", status_code=202)
async def put_camera(ctx: Ctx, body: CameraSelectionRequest) -> CameraState:
    """Select the video source. Opening is asynchronous: watch ``status``."""
    await ctx.select_camera(resolve_request(body, ctx.selection))
    return ctx.camera_state()

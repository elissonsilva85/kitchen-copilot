"""FastAPI application factory."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend import __version__
from backend.api.config import AppConfig
from backend.api.deps import AppContext
from backend.api.errors import install_error_handlers
from backend.api.routers import (
    audio,
    camera,
    health,
    ingest,
    recipes,
    session,
    settings,
    steaks,
    stream,
    tts,
    ws,
    zones,
)

DEV_ORIGINS = ["http://localhost:5173", "http://127.0.0.1:5173"]


def create_app(config: AppConfig | None = None) -> FastAPI:
    """Without ``config``, read ``KC_*`` environment variables (this is how uvicorn calls it)."""
    app_config = config or AppConfig()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        ctx = AppContext(app_config)
        app.state.ctx = ctx
        await ctx.start()
        try:
            yield
        finally:
            await ctx.stop()

    app = FastAPI(
        title="kitchen-copilot",
        version=__version__,
        summary="100% local AI cooking assistant",
        lifespan=lifespan,
    )
    app.add_middleware(CORSMiddleware, allow_origins=DEV_ORIGINS, allow_methods=["*"], allow_headers=["*"])
    install_error_handlers(app)
    for module in (health, session, steaks, recipes, zones, settings, camera, stream, audio, tts):
        app.include_router(module.router, prefix="/api")
    app.include_router(ws.router)
    app.include_router(ingest.router)
    return app

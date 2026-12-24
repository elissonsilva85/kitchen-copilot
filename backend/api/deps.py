"""Composition root: builds and wires storage, engine, vision and the WebSocket hub."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Annotated, Any

import psutil
from fastapi import Depends, WebSocket
from pydantic import ValidationError
from starlette.requests import HTTPConnection

from backend import __version__
from backend.api.camera import mask_credentials, mask_selection, to_spec, zone_key
from backend.api.config import AppConfig
from backend.api.errors import ApiException, validation_details
from backend.api.null_vision import NullVisionPipeline
from backend.api.ws_hub import WsHub, close_quietly
from backend.core.clock import ScaledClock, SystemClock
from backend.core.engine import EngineListener, SessionEngine
from backend.core.projection import build_state
from backend.core.recipes import ParamError, RecipeDef, load_recipes, resolve_params
from backend.core.sim.pipeline import SimulatedVisionPipeline
from backend.core.sim.scenario import Scenario, load_scenario
from backend.core.storage import Storage
from backend.shared.protocols import Clock, VisionPipeline
from backend.shared.schemas import (
    PROTOCOL_VERSION,
    CameraSelection,
    CameraState,
    CameraStatus,
    Capabilities,
    Health,
    Hello,
    ServerStatus,
    SessionState,
    Settings,
    SystemStatus,
    VisionKind,
    Zone,
    ZoneConfig,
)
from backend.shared.types import CameraInfo, SourceError, VisionConfig
from backend.tts import TtsService

log = logging.getLogger(__name__)

TICK_S = 0.1
STATE_MIN_INTERVAL_S = 0.2
HEARTBEAT_S = 1.0


class AppContext:
    """Everything one server instance owns. Lives on ``app.state.ctx``."""

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.recipes = load_recipes(config.recipes_dir)
        self.storage = Storage(config.data_dir)
        self.settings = self._usable_settings(self.storage.load_settings())
        self.selection = self.settings.camera
        self.device_hash: str | None = None
        self.scenario: Scenario | None = None
        self.vision_kind: VisionKind = config.vision
        self.vision_ok = True

        self.clock: Clock = SystemClock()
        if config.vision == "sim":
            self.scenario = load_scenario(config.scenario)
            self.clock = ScaledClock(config.speed)
            # The simulator is its own camera. Not saved: the user's real choice stays in settings.
            self.selection = CameraSelection(mode="test")
        self.pipeline = self._create_pipeline()
        self.tts = TtsService(config.tts_dir)

        self.hub = WsHub(self.clock)
        self._dirty = asyncio.Event()
        self.engine = SessionEngine(
            self.recipes[self.settings.recipe_id],
            self.settings,
            self.clock,
            EngineListener(
                on_event=lambda e: self.hub.broadcast("event", e.model_dump_json()),
                on_audio=lambda a: self.hub.broadcast("audio", a.model_dump_json()),
                on_error=lambda e: self.hub.broadcast("error", e.model_dump_json()),
                on_change=self._dirty.set,
            ),
        )
        self.ingest_socket: WebSocket | None = None
        self.stream_count = 0
        self._real_clock = SystemClock()
        self._booted_ms = self._real_clock.mono_ms()
        self._tasks: list[asyncio.Task[None]] = []
        self._unsubscribe: Callable[[], None] = lambda: None

    # ------------------------------------------------------------------ lifecycle

    def _usable_settings(self, settings: Settings) -> Settings:
        """Saved settings may refer to recipes or params that no longer exist."""
        if settings.recipe_id not in self.recipes:
            fallback = Settings().recipe_id
            recipe_id = fallback if fallback in self.recipes else next(iter(self.recipes))
            log.warning("Recipe '%s' is gone, using '%s'", settings.recipe_id, recipe_id)
            settings = settings.model_copy(update={"recipe_id": recipe_id})
        params: dict[str, dict[str, int]] = {}
        for recipe_id, recipe in self.recipes.items():
            try:
                params[recipe_id] = resolve_params(recipe.recipe, settings.recipe_params.get(recipe_id, {}))
            except ParamError as exc:
                log.warning("Resetting the timers of '%s': %s", recipe_id, exc)
                params[recipe_id] = resolve_params(recipe.recipe, {})
        return settings.model_copy(update={"recipe_params": params})

    def vision_config(self) -> VisionConfig:
        return VisionConfig(self.settings.detection, self.settings.tracking.tracker_buffer_s)

    def _create_pipeline(self) -> VisionPipeline:
        config = self.vision_config()
        if self.scenario is not None:
            return SimulatedVisionPipeline(self.scenario, config, self.clock, self.config.speed)
        if self.config.vision == "real":
            try:
                # Imported here only: core/api must work without the vision extra.
                from backend.vision import create_pipeline

                return create_pipeline(config, self.clock)
            except (ImportError, RuntimeError) as exc:  # RuntimeError: the vision extra isn't installed
                log.error("Vision is unavailable, continuing without detections: %s", exc)
                self.vision_kind, self.vision_ok = "none", False
                return NullVisionPipeline(config, f"Vision is off. {exc}")
        return NullVisionPipeline(config)

    async def start(self) -> None:
        await self.pipeline.start()
        self.tts.warm_up()
        self._unsubscribe = self.pipeline.subscribe(self.engine.on_frame)
        try:
            self._open_camera(self.selection)
        except SourceError as exc:  # e.g. the saved video file is gone: the user picks another
            log.warning("Saved camera can't be opened: %s", mask_credentials(exc.message))
        self.load_active_zones()
        speed = self.config.speed if self.scenario else 1.0
        self._tasks = [
            asyncio.create_task(self._every(max(0.01, TICK_S / speed), self._tick), name="tick"),
            asyncio.create_task(self._every(0, self._push_state), name="state"),
            asyncio.create_task(self._every(HEARTBEAT_S, self._push_status), name="status"),
        ]
        autostart = self.config.autostart
        if autostart if autostart is not None else self.scenario is not None:
            self.start_session(None)

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._unsubscribe()
        await self.pipeline.stop()
        self.tts.close()

    async def _every(self, interval_s: float, step: Callable[[], Awaitable[None]]) -> None:
        """Keep a background job alive: timers and alerts must survive any single failure."""
        while True:
            try:
                await step()
            except Exception:
                log.exception("Background job failed, retrying")
                await asyncio.sleep(HEARTBEAT_S)
            await asyncio.sleep(interval_s)

    async def _tick(self) -> None:
        self.engine.tick()

    async def _push_state(self) -> None:
        """Broadcast on change, at most 5 times per second, and at least once per second."""
        try:
            async with asyncio.timeout(HEARTBEAT_S - STATE_MIN_INTERVAL_S):
                await self._dirty.wait()
        except TimeoutError:
            pass
        self._dirty.clear()
        if len(self.hub):
            self.hub.broadcast("state", self.state().model_dump_json())
        await asyncio.sleep(STATE_MIN_INTERVAL_S)

    async def _push_status(self) -> None:
        if len(self.hub):
            self.hub.broadcast("status", self.status().model_dump_json())

    # ------------------------------------------------------------------ views

    def state(self) -> SessionState:
        return build_state(self.engine)

    def health(self) -> Health:
        ok = self.vision_ok and self.pipeline.status().inference.error is None
        return Health(
            status="ok" if ok else "degraded",
            version=__version__,
            protocol_version=PROTOCOL_VERSION,
            vision=self.vision_kind,
        )

    def hello(self) -> Hello:
        return Hello(
            protocol_version=PROTOCOL_VERSION,
            server_version=__version__,
            session_id=self.engine.session_id,
            capabilities=Capabilities(
                camera_modes=["browser", "device", "url", "file", "test"],
                vision=self.vision_kind,
                detector=self.pipeline.status().inference.model,
                tts_engines=["browser", "server"] if self.tts.available else ["browser"],
            ),
            locale=self.settings.audio.locale,
        )

    def status(self) -> SystemStatus:
        vision = self.pipeline.status()
        return SystemStatus(
            camera=self._camera_status(vision.camera),
            inference=vision.inference,
            stream=vision.stream.model_copy(update={"clients": self.stream_count}),
            server=ServerStatus(
                uptime_s=(self._real_clock.mono_ms() - self._booted_ms) // 1000,
                cpu_percent=psutil.cpu_percent(),
            ),
        )

    def _camera_status(self, status: CameraStatus) -> CameraStatus:
        return status.model_copy(
            update={
                "source_label": mask_credentials(status.source_label) if status.source_label else None,
                "error": mask_credentials(status.error) if status.error else None,
            }
        )

    def camera_state(self) -> CameraState:
        return CameraState(
            selection=mask_selection(self.selection),
            zone_key=self.active_zone_key(),
            status=self._camera_status(self.pipeline.status().camera),
        )

    def public_settings(self) -> Settings:
        return self.settings.model_copy(update={"camera": mask_selection(self.settings.camera)})

    # ------------------------------------------------------------------ session

    def recipe(self, recipe_id: str) -> RecipeDef:
        recipe = self.recipes.get(recipe_id)
        if recipe is None:
            raise ApiException("recipe_not_found", f"There is no recipe '{recipe_id}'.")
        return recipe

    def start_session(self, recipe_id: str | None) -> None:
        recipe = self.recipe(recipe_id or self.settings.recipe_id)
        if self.engine.in_session:
            raise ApiException("session_running", "A session is already running.")
        self._use_recipe(recipe)
        if isinstance(self.pipeline, SimulatedVisionPipeline):
            self.pipeline.restart()
        self.engine.start()

    def _use_recipe(self, recipe: RecipeDef) -> None:
        if recipe.id != self.engine.recipe.id:
            self.engine.set_recipe(recipe)
            self.load_active_zones()

    # ------------------------------------------------------------------ zones

    def active_zone_key(self) -> str:
        return zone_key(self.selection, self.device_hash, self._devices(self.selection))

    def zones(self, key: str) -> ZoneConfig:
        """Stored shapes for ``key``, on the active recipe's zones (missing ones: ``shape: null``)."""
        zones = self.engine.recipe.recipe.zones
        stored = self.storage.load_zones(key)
        if stored is None and self.scenario is not None and key == "test":
            stored = self.scenario.zone_config(key, {z.id: (z.label, z.color) for z in zones})
        known = {z.id: z for z in stored.zones} if stored else {}
        return ZoneConfig(
            camera_key=key,
            zones=[known.get(z.id) or Zone(id=z.id, label=z.label, color=z.color, shape=None) for z in zones],
            reference_frame_id=stored.reference_frame_id if stored else None,
            updated_at=stored.updated_at if stored else None,
        )

    def load_active_zones(self) -> None:
        """Use the active camera's zones.

        During a session, a camera without zones keeps the current ones: switching from a dead
        webcam to the phone must not blind the session.
        """
        config = self.zones(self.active_zone_key())
        if self.engine.in_session and all(z.shape is None for z in config.zones):
            log.warning("No zones for camera '%s': keeping the session's zones", config.camera_key)
            return
        self.engine.set_zones(config)

    def save_zones(self, config: ZoneConfig) -> ZoneConfig:
        if self.engine.in_session:
            raise ApiException("session_running", "Stop the session before editing zones.")
        expected = self.engine.recipe.zone_ids
        given = [z.id for z in config.zones]
        if sorted(given) != sorted(expected):
            raise ApiException(
                "zones_invalid",
                "Zones must match the recipe's zones.",
                {"expected": expected, "given": given},
            )
        if not config.camera_key:
            raise ApiException("zones_invalid", "camera_key is required.")
        latest = self.pipeline.latest_jpeg()
        saved = config.model_copy(
            update={"reference_frame_id": latest[0] if latest else None, "updated_at": self.clock.wall_ms()}
        )
        self.storage.save_zones(saved)
        if saved.camera_key == self.active_zone_key():
            self.engine.set_zones(saved)
        return saved

    # ------------------------------------------------------------------ settings

    def patch_settings(self, patch: dict[str, Any]) -> None:
        current = self.settings.model_dump()
        camera = patch.pop("camera", None) if "camera" in patch else None
        if camera is not None and camera != self.public_settings().camera.model_dump():
            raise self._invalid("camera", "Read-only here: use PUT /api/camera.")
        try:
            settings = Settings.model_validate(_merge(current, patch))
        except ValidationError as exc:
            raise ApiException("validation_error", "Settings are invalid.", validation_details(exc)) from exc
        if settings.recipe_id not in self.recipes:
            raise self._invalid("recipe_id", f"There is no recipe '{settings.recipe_id}'.")
        params: dict[str, dict[str, int]] = {}
        for recipe_id, overrides in settings.recipe_params.items():
            if recipe_id not in self.recipes:
                raise self._invalid(f"recipe_params.{recipe_id}", f"There is no recipe '{recipe_id}'.")
            try:
                params[recipe_id] = resolve_params(self.recipes[recipe_id].recipe, overrides)
            except ParamError as exc:
                raise self._invalid(f"recipe_params.{recipe_id}.{exc.param_id}", str(exc)) from exc
        for recipe_id, recipe in self.recipes.items():  # removed by the patch = back to defaults
            params.setdefault(recipe_id, resolve_params(recipe.recipe, {}))
        self.settings = settings.model_copy(update={"recipe_params": params})
        self.storage.save_settings(self.settings)
        self.engine.apply_settings(self.settings)
        self.pipeline.configure(self.vision_config())
        if not self.engine.in_session:
            self._use_recipe(self.recipes[self.settings.recipe_id])

    @staticmethod
    def _invalid(path: str, message: str) -> ApiException:
        error = {"loc": ["body", *path.split(".")], "msg": message, "type": "value_error"}
        return ApiException("validation_error", "Settings are invalid.", {"errors": [error]})

    # ------------------------------------------------------------------ camera

    def _devices(self, selection: CameraSelection) -> list[CameraInfo]:
        """Only ``device`` mode needs them, and asking the OS can be slow on some systems."""
        return self.pipeline.list_cameras() if selection.mode == "device" else []

    def _open_camera(self, selection: CameraSelection) -> None:
        cameras = self._devices(selection)
        self.pipeline.select_source(to_spec(selection, self.config.data_dir, self.config.local_only, cameras))

    async def select_camera(self, selection: CameraSelection) -> None:
        self._open_camera(selection)
        self.selection = selection
        self.settings = self.settings.model_copy(update={"camera": selection})
        self.engine.settings = self.settings
        self.storage.save_settings(self.settings)
        self.load_active_zones()
        if selection.mode != "browser" and self.ingest_socket is not None:
            await close_quietly(self.ingest_socket, 4410, "camera mode is not browser")

    def set_device_hash(self, device_hash: str | None) -> None:
        if device_hash is not None and device_hash != self.device_hash:
            self.device_hash = device_hash
            self.load_active_zones()


def _merge(target: Any, patch: Any) -> Any:
    """RFC 7386 JSON merge patch."""
    if not isinstance(patch, dict):
        return patch
    merged = dict(target) if isinstance(target, dict) else {}
    for key, value in patch.items():
        if value is None:
            merged.pop(key, None)
        else:
            merged[key] = _merge(merged.get(key), value)
    return merged


def get_ctx(connection: HTTPConnection) -> AppContext:
    ctx: AppContext = connection.app.state.ctx
    return ctx


Ctx = Annotated[AppContext, Depends(get_ctx)]

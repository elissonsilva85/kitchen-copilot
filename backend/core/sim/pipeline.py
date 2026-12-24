"""``SimulatedVisionPipeline``: a scenario behind the shared ``VisionPipeline`` protocol."""

from __future__ import annotations

import asyncio
import io
import logging
from collections.abc import Callable

from PIL import Image, ImageDraw

from backend.core.sim.scenario import HEIGHT, WIDTH, Scenario
from backend.shared.protocols import Clock
from backend.shared.schemas import CameraStatus, InferenceStatus, StreamStatus
from backend.shared.types import (
    BBox,
    CameraInfo,
    DetectionFrame,
    SourceSpec,
    VisionConfig,
    VisionStatus,
)

log = logging.getLogger(__name__)

RENDER_SIZE = (960, 540)
_CAMERA = CameraInfo("c920-3f2a", 0, "HD Pro Webcam C920", "/dev/video0", "sim")


class SimulatedVisionPipeline:
    """Plays the scenario on the injected clock and holds its final state at the end.

    It accepts every camera selection, so the camera API can be exercised without hardware;
    the detections always come from the scenario.
    """

    def __init__(self, scenario: Scenario, config: VisionConfig, clock: Clock, speed: float = 1.0) -> None:
        self.scenario = scenario
        self._config = config
        self._clock = clock
        self._speed = speed
        self._spec = SourceSpec(mode="test")
        self._started_ms = clock.mono_ms()
        self._frame_id = 0
        self._frame: DetectionFrame | None = None
        self._jpeg: tuple[int, bytes] | None = None
        self._subscribers: list[Callable[[DetectionFrame], None]] = []
        self._new_frame = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._stream_clients = 0

    async def start(self) -> None:
        self.restart()
        self._task = asyncio.create_task(self._run(), name="sim-vision")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None

    def restart(self) -> None:
        """Back to the start of the scenario (called when a session starts)."""
        self._started_ms = self._clock.mono_ms()

    def configure(self, config: VisionConfig) -> None:
        self._config = config

    def list_cameras(self) -> list[CameraInfo]:
        return [_CAMERA]

    def select_source(self, spec: SourceSpec) -> None:
        self._spec = spec

    def subscribe(self, cb: Callable[[DetectionFrame], None]) -> Callable[[], None]:
        self._subscribers.append(cb)

        def unsubscribe() -> None:
            if cb in self._subscribers:
                self._subscribers.remove(cb)

        return unsubscribe

    def latest_jpeg(self) -> tuple[int, bytes] | None:
        frame = self._frame
        if frame is None:
            return None
        if self._jpeg is None or self._jpeg[0] != frame.frame_id:
            self._jpeg = (frame.frame_id, self._render(frame))
        return self._jpeg

    async def next_jpeg(self, after_frame_id: int) -> tuple[int, bytes]:
        self._stream_clients += 1
        try:
            while True:
                if self._frame is not None and self._frame.frame_id > after_frame_id:
                    latest = self.latest_jpeg()
                    assert latest is not None
                    return latest
                await self._new_frame.wait()
        finally:
            self._stream_clients -= 1

    def ingest(self, jpeg: bytes, client_ts: int, seq: int) -> bool:
        return True

    def status(self) -> VisionStatus:
        up = self.scenario.camera_up(self._time())
        fps = self._config.detection.inference_fps
        return VisionStatus(
            camera=CameraStatus(
                state="live" if up else "no_signal",
                mode=self._spec.mode,
                source_label=self._spec.url or self._spec.path or f"Scenario: {self.scenario.name}",
                camera_key=self._spec.camera_key,
                width=WIDTH,
                height=HEIGHT,
                fps=fps if up else 0.0,
                error=None,
            ),
            inference=InferenceStatus(
                fps=fps if up else 0.0,
                latency_ms_p50=40,
                latency_ms_p95=55,
                model="sim",
                imgsz=self._config.detection.imgsz,
                device="cpu",
                error=None,
            ),
            stream=StreamStatus(fps=fps if self._stream_clients else 0.0, clients=self._stream_clients),
        )

    # ------------------------------------------------------------------ internals

    def _time(self) -> float:
        return min((self._clock.mono_ms() - self._started_ms) / 1000, self.scenario.duration_s)

    async def _run(self) -> None:
        while True:
            t = self._time()
            if self.scenario.camera_up(t):
                self._frame_id += 1
                frame = self.scenario.frame_at(
                    t, self._frame_id, self._clock.mono_ms(), self._clock.wall_ms()
                )
                self._frame = frame
                self._new_frame.set()
                self._new_frame = asyncio.Event()
                for cb in list(self._subscribers):
                    try:
                        cb(frame)
                    except Exception:
                        log.exception("Frame subscriber failed")
            await asyncio.sleep(1 / (self._config.detection.inference_fps * self._speed))

    def _render(self, frame: DetectionFrame) -> bytes:
        width, height = RENDER_SIZE
        image = Image.new("RGB", RENDER_SIZE, (38, 40, 44))
        draw = ImageDraw.Draw(image)

        def rect(b: BBox) -> tuple[float, float, float, float]:
            return (b.x * width, b.y * height, b.x2 * width, b.y2 * height)

        for zone in self.scenario.zones:
            draw.polygon([(x * width, y * height) for x, y in zone.points], fill=(58, 61, 66))
        for target in frame.targets:
            brown = target.appearance.brown_score if target.appearance else 0.0
            color = (round(190 - 90 * brown), round(70 - 10 * brown), round(70 - 40 * brown))
            draw.ellipse(rect(target.bbox), fill=color, outline=(240, 220, 210), width=2)
        for occluder in frame.occluders:
            draw.rounded_rectangle(rect(occluder.bbox), radius=14, fill=(224, 172, 138))
        draw.text((12, 10), f"{self.scenario.name}  t={self._time():.0f}s", fill=(235, 235, 235))
        out = io.BytesIO()
        image.save(out, "JPEG", quality=self._config.jpeg_quality)
        return out.getvalue()

"""No detections: ``--vision none``, or real vision that could not start.

Browser frames are kept so zones can still be calibrated.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable

from backend.shared.schemas import CameraStatus, InferenceStatus, StreamStatus
from backend.shared.types import CameraInfo, DetectionFrame, SourceSpec, VisionConfig, VisionStatus


class NullVisionPipeline:
    def __init__(self, config: VisionConfig, error: str | None = None) -> None:
        self._config = config
        self._error = error  # why there is no vision, when it was asked for
        self._spec = SourceSpec(mode="browser")
        self._jpeg: tuple[int, bytes] | None = None

    async def start(self) -> None:
        return None

    async def stop(self) -> None:
        return None

    def configure(self, config: VisionConfig) -> None:
        self._config = config

    def list_cameras(self) -> list[CameraInfo]:
        return []

    def select_source(self, spec: SourceSpec) -> None:
        self._spec = spec
        self._jpeg = None

    def subscribe(self, cb: Callable[[DetectionFrame], None]) -> Callable[[], None]:
        return lambda: None

    def latest_jpeg(self) -> tuple[int, bytes] | None:
        return self._jpeg

    async def next_jpeg(self, after_frame_id: int) -> tuple[int, bytes]:
        await asyncio.Event().wait()
        raise AssertionError("unreachable")

    def ingest(self, jpeg: bytes, client_ts: int, seq: int) -> bool:
        self._jpeg = (self._jpeg[0] + 1 if self._jpeg else 1, jpeg)
        return True

    def status(self) -> VisionStatus:
        return VisionStatus(
            camera=CameraStatus(
                state="idle",
                mode=self._spec.mode,
                source_label=self._spec.url or self._spec.path,
                camera_key=self._spec.camera_key,
                width=None,
                height=None,
                fps=None,
                error=None,
            ),
            inference=InferenceStatus(
                fps=0,
                latency_ms_p50=0,
                latency_ms_p95=0,
                model=None,
                imgsz=self._config.detection.imgsz,
                device="cpu",
                error=self._error,
            ),
            stream=StreamStatus(fps=0, clients=0),
        )

"""Structural interfaces between subsystems (CONTRACT §4.2). FROZEN after Phase 1.

Threading contract for ``VisionPipeline``: implementations may use any threads or
processes internally, but ``subscribe`` callbacks are ALWAYS invoked on the asyncio
event-loop thread, and every method is safe to call from that thread.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Protocol, runtime_checkable

from backend.shared.types import CameraInfo, DetectionFrame, SourceSpec, VisionConfig, VisionStatus


@runtime_checkable
class Clock(Protocol):
    def mono_ms(self) -> int:
        """Monotonic milliseconds (for all timing logic)."""
        ...

    def wall_ms(self) -> int:
        """Wall-clock epoch milliseconds (only for serialization)."""
        ...


@runtime_checkable
class VisionPipeline(Protocol):
    async def start(self) -> None: ...

    async def stop(self) -> None: ...

    def configure(self, config: VisionConfig) -> None:
        """Apply new settings at the next inference iteration (may reload the model, non-blocking)."""
        ...

    def list_cameras(self) -> list[CameraInfo]: ...

    def select_source(self, spec: SourceSpec) -> None:
        """Validate synchronously (raise ``SourceError``), then open asynchronously."""
        ...

    def subscribe(self, cb: Callable[[DetectionFrame], None]) -> Callable[[], None]:
        """Register a frame callback (invoked on the loop thread). Returns an unsubscribe function."""
        ...

    def latest_jpeg(self) -> tuple[int, bytes] | None:
        """``(frame_id, jpeg)`` of the newest frame, or ``None``."""
        ...

    async def next_jpeg(self, after_frame_id: int) -> tuple[int, bytes]:
        """Wait for a frame newer than ``after_frame_id`` (MJPEG streaming)."""
        ...

    def ingest(self, jpeg: bytes, client_ts: int, seq: int) -> bool:
        """Browser mode: hand over one JPEG frame. ``False`` if rejected."""
        ...

    def status(self) -> VisionStatus: ...


#: Factory signature implemented by ``backend.vision.create_pipeline`` and the core simulator.
PipelineFactory = Callable[[VisionConfig, Clock], VisionPipeline]

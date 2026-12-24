"""Phase 1 stub. The Vision agent implements ``VisionPipeline`` here in Phase 2."""

from __future__ import annotations

from backend.shared.protocols import Clock, VisionPipeline
from backend.shared.types import VisionConfig


def create_pipeline(config: VisionConfig, clock: Clock) -> VisionPipeline:
    """Build the real vision pipeline (camera/stream/file/ingest → detections)."""
    raise NotImplementedError("backend.vision is implemented in Phase 2 (see agent-vision work order)")

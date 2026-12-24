"""Computer vision: frame sources, detection, tracking (owned by the Vision agent from Phase 2).

Public entry point: ``create_pipeline(config, clock) -> VisionPipeline`` (CONTRACT §4.2).
Importing this package is cheap and works without the ``vision`` extra; building a pipeline needs it.
"""

from __future__ import annotations

from backend.shared.protocols import Clock, VisionPipeline
from backend.shared.types import VisionConfig

__all__ = ["create_pipeline"]


def create_pipeline(config: VisionConfig, clock: Clock) -> VisionPipeline:
    """Build the real vision pipeline. Raises ``RuntimeError`` if the ``vision`` extra isn't installed."""
    try:
        from backend.vision.pipeline import create_pipeline as create
    except ModuleNotFoundError as exc:
        if exc.name is not None and exc.name.startswith("backend"):
            raise
        raise RuntimeError(
            f"Vision needs the '{exc.name}' package. Install it with: uv sync --extra vision"
        ) from exc
    return create(config, clock)

"""Computer vision: frame sources, detection, tracking (owned by the Vision agent from Phase 2).

Public entry point: ``create_pipeline(config, clock) -> VisionPipeline`` (CONTRACT §4.2).
"""

from backend.vision.pipeline import create_pipeline

__all__ = ["create_pipeline"]

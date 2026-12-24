"""Detector names used by ``KC_DETECTOR`` and the command-line tools."""

from __future__ import annotations

from backend.vision.detectors.base import DetectorFactory
from backend.vision.detectors.fake import empty_factory, oracle_factory
from backend.vision.detectors.yolo_world import yolo_world_factory
from backend.vision.detectors.yoloe import yoloe_factory

DETECTORS = ("world", "yoloe", "fake-oracle", "fake-empty")
DEFAULT_DETECTOR = "world"


def detector_factory(name: str = DEFAULT_DETECTOR) -> DetectorFactory:
    match name:
        case "world":
            return yolo_world_factory()
        case "yoloe":
            return yoloe_factory()
        case "fake-oracle":
            return oracle_factory
        case "fake-empty":
            return empty_factory
    raise ValueError(f"Unknown detector '{name}' (known: {', '.join(DETECTORS)})")

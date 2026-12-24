"""Real YOLO-World. Run with ``-m model`` after ``python -m backend.vision.tools.download_models``."""

from __future__ import annotations

import importlib.util
import socket
from collections.abc import Sized
from functools import partial
from pathlib import Path
from typing import NoReturn

import cv2
import numpy as np
import pytest

from backend.shared.schemas import DetectionSettings
from backend.shared.types import SourceSpec
from backend.vision.detectors._ultralytics import import_ultralytics
from backend.vision.detectors.base import Detector, PromptSet
from backend.vision.detectors.yolo_world import DEFAULT_WEIGHTS, yolo_world_factory
from backend.vision.frame_buffer import Frame, Image
from backend.vision.paths import models_dir
from backend.vision.pipeline import VisionPipelineImpl
from backend.vision.tests.helpers import SystemClock, config, eventually

pytestmark = [
    pytest.mark.model,
    pytest.mark.skipif(not (models_dir() / DEFAULT_WEIGHTS).is_file(), reason="weights not downloaded"),
]


def _more_than(items: Sized, count: int) -> bool:
    return len(items) > count


def _photo() -> Image:
    """A street photo with people, shipped with Ultralytics."""
    spec = importlib.util.find_spec("ultralytics")
    assert spec is not None and spec.origin is not None
    image = cv2.imread(str(Path(spec.origin).parent / "assets" / "bus.jpg"))
    assert image is not None
    return np.asarray(image, np.uint8)


@pytest.fixture(scope="module")
def detector() -> Detector:
    settings = DetectionSettings(target_prompts=["person"], occluder_prompts=["hand"], distractor_prompts=[])
    with pytest.MonkeyPatch.context() as patch:

        def no_network(*_: object, **__: object) -> NoReturn:
            raise AssertionError("loading a downloaded model must not use the network")

        patch.setattr(socket, "getaddrinfo", no_network)
        patch.setattr(socket.socket, "connect", no_network)
        return yolo_world_factory()(PromptSet.from_settings(settings))


def test_analytics_are_disabled(detector: Detector) -> None:
    ultralytics = import_ultralytics()
    events = importlib.import_module("ultralytics.utils.events")
    assert ultralytics.settings["sync"] is False and events.events.enabled is False
    assert (models_dir() / ".ultralytics").is_dir()  # its settings live here, not in the home folder


@pytest.mark.parametrize("imgsz", [640, 480, 416])
def test_detections_are_normalized_and_labelled(detector: Detector, imgsz: int) -> None:
    detections = detector.detect(Frame(1, 1, _photo(), 0, 0), imgsz=imgsz, conf=0.05)
    people = [d for d in detections if d.label == "person" and d.score > 0.5]
    assert len(people) >= 3 and all(d.role == "target" for d in people)
    for d in detections:
        assert 0 <= d.bbox.x <= d.bbox.x2 <= 1 + 1e-6 and 0 <= d.bbox.y <= d.bbox.y2 <= 1 + 1e-6
        assert d.label in ("person", "hand") and 0 < d.score <= 1
    assert detector.name == "yolov8s-worldv2"


async def test_the_pipeline_tracks_with_the_real_model() -> None:
    settings = {"target_prompts": ["person"], "inference_fps": 10, "imgsz": 480, "max_area": 0.5}
    pipeline = VisionPipelineImpl(config(**settings), SystemClock(), yolo_world_factory())
    jpeg = cv2.imencode(".jpg", cv2.resize(_photo(), (720, 960)))[1].tobytes()
    ids: list[set[int | None]] = []
    pipeline.subscribe(lambda f: ids.append({t.track_id for t in f.targets}))
    await pipeline.start()
    try:
        pipeline.select_source(SourceSpec(mode="browser"))
        await eventually(lambda: pipeline.status().inference.model, within=60)
        for seq in range(8):
            pipeline.ingest(jpeg, 0, seq)
            await eventually(partial(_more_than, ids, seq), within=10)
    finally:
        await pipeline.stop()
    # The other people are filtered out on purpose: they're far taller than any piece of food.
    assert ids[2:] == [{1}] * 6

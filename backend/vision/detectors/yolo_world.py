"""YOLO-World v2: the default open-vocabulary detector."""

from __future__ import annotations

from pathlib import Path

from backend.vision.detectors import _ultralytics
from backend.vision.detectors.base import DetectorFactory, PromptSet
from backend.vision.detectors.embeddings import TextEmbeddings
from backend.vision.detectors.yolo import UltralyticsDetector

DEFAULT_WEIGHTS = "yolov8s-worldv2.pt"


def yolo_world_factory(
    weights: str = DEFAULT_WEIGHTS, embeddings: TextEmbeddings | None = None
) -> DetectorFactory:
    def build(prompts: PromptSet) -> UltralyticsDetector:
        nonlocal embeddings
        ultralytics = _ultralytics.import_ultralytics()
        embeddings = embeddings or TextEmbeddings()
        vectors = _ultralytics.torch().from_numpy(embeddings.get(prompts.texts)).unsqueeze(0)
        model = ultralytics.YOLOWorld(str(_ultralytics.ensure_weights(weights)))
        # set_classes() would run CLIP; hand it our cached vectors and let it do the rest.
        model.model.get_text_pe = lambda text, **_: vectors
        model.set_classes(list(prompts.texts))
        return UltralyticsDetector(Path(weights).stem, model, prompts, _ultralytics.pick_device())

    return build

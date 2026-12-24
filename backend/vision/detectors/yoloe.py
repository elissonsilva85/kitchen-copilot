"""YOLOE: benchmark candidate behind the same interface (not the default).

Its prompt embeddings come from MobileCLIP (600 MB, fetched once) plus a layer of the checkpoint
itself, so they're cached per model and prompt list.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from backend.vision.detectors import _ultralytics
from backend.vision.detectors.base import DetectorFactory, PromptSet
from backend.vision.detectors.yolo import UltralyticsDetector
from backend.vision.paths import models_dir

DEFAULT_WEIGHTS = "yoloe-11s-seg.pt"
TEXT_ENCODER = "mobileclip_blt.ts"


def yoloe_factory(weights: str = DEFAULT_WEIGHTS) -> DetectorFactory:
    def build(prompts: PromptSet) -> UltralyticsDetector:
        ultralytics = _ultralytics.import_ultralytics()
        model = ultralytics.YOLOE(str(_ultralytics.ensure_weights(weights)))
        stem = Path(weights).stem
        digest = hashlib.sha256(json.dumps([stem, *prompts.texts]).encode()).hexdigest()[:16]
        cache = models_dir().resolve() / "embeddings" / f"{stem}-{digest}.npz"
        if cache.is_file():
            model.load_prompt_embeddings(cache)
        else:
            _ultralytics.require_clip()  # for its tokenizer
            _ultralytics.ensure_weights(TEXT_ENCODER)
            model.set_classes(list(prompts.texts))
            cache.parent.mkdir(parents=True, exist_ok=True)
            model.save_prompt_embeddings(cache)
        return UltralyticsDetector(stem, model, prompts, _ultralytics.pick_device())

    return build

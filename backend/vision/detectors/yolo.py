"""Shared inference code of the Ultralytics-based detectors."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

import numpy as np

from backend.shared.schemas import InferenceDevice
from backend.shared.types import BBox
from backend.vision.detectors import _ultralytics
from backend.vision.detectors.base import PromptSet, RawDetection

if TYPE_CHECKING:
    from backend.vision.frame_buffer import Frame

_NMS_IOU = 0.6
_MAX_DETECTIONS = 100
_WARMUP_IMAGE = np.zeros((384, 640, 3), np.uint8)
_chosen_threads: int | None = None  # measured once per process, not on every prompt change


class UltralyticsDetector:
    """Wraps a model whose classes are already set to ``prompts``."""

    def __init__(self, name: str, model: Any, prompts: PromptSet, device: InferenceDevice) -> None:
        global _chosen_threads
        self._name, self._model, self._prompts, self._device = name, model, prompts, device
        self._torch = _ultralytics.torch()
        self._threads = _chosen_threads or _ultralytics.thread_candidates()[-1]
        # The first calls build the predictor and are much slower: do them here, on the background thread.
        self._predict(_WARMUP_IMAGE, 640, 0.5)
        if device == "cpu" and _chosen_threads is None:
            _chosen_threads = _ultralytics.fewest_good_threads(
                _ultralytics.thread_candidates(), self._measure
            )
            self._threads = _chosen_threads

    @property
    def name(self) -> str:
        return self._name

    @property
    def device(self) -> InferenceDevice:
        return self._device

    @property
    def threads(self) -> int:
        return self._threads

    def _measure(self, threads: int) -> float:
        """Latency in ms with ``threads`` threads."""
        self._threads = threads
        self._predict(_WARMUP_IMAGE, 640, 0.5)  # the first call after a change starts new threads
        started = time.perf_counter()
        self._predict(_WARMUP_IMAGE, 640, 0.5)
        return (time.perf_counter() - started) * 1000

    def detect(self, frame: Frame, *, imgsz: int, conf: float) -> list[RawDetection]:
        boxes = self._predict(frame.image, imgsz, conf).boxes
        if boxes is None:
            return []
        xyxyn = boxes.xyxyn.cpu().numpy().astype(float)
        scores = boxes.conf.cpu().numpy().astype(float)
        classes = boxes.cls.cpu().numpy().astype(int)
        return [
            RawDetection(
                BBox.from_xyxy(*(float(v) for v in xyxy)).clamp(),
                float(score),
                self._prompts.texts[cls],
                self._prompts.roles[cls],
            )
            for xyxy, score, cls in zip(xyxyn, scores, classes, strict=True)
        ]

    def _predict(self, image: Any, imgsz: int, conf: float) -> Any:
        # Per call: the setting belongs to the calling thread, and Ultralytics sets OMP_NUM_THREADS=1.
        if self._device == "cpu" and self._torch.get_num_threads() != self._threads:
            self._torch.set_num_threads(self._threads)
        return self._model.predict(
            image,
            imgsz=imgsz,
            conf=conf,
            iou=_NMS_IOU,
            max_det=_MAX_DETECTIONS,
            device=self._device,
            verbose=False,
        )[0]

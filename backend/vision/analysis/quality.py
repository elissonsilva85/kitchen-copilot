"""Frame-level quality: blur, exposure and global motion → ``degraded`` (core freezes zone changes)."""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from backend.shared.schemas import SceneReason
from backend.shared.types import FrameQuality
from backend.vision.frame_buffer import Image

_WIDTH = 320


@dataclass(frozen=True, slots=True)
class QualityThresholds:
    """Defaults to be tuned on recordings (Phase 4)."""

    min_blur: float = 15.0
    min_brightness: float = 25.0
    max_brightness: float = 235.0
    max_global_motion: float = 28.0


class QualityAnalyzer:
    """Stateful: global motion compares against the previous analysed frame."""

    def __init__(self, thresholds: QualityThresholds | None = None) -> None:
        self.thresholds = thresholds or QualityThresholds()
        self._previous: Image | None = None

    def reset(self) -> None:
        self._previous = None

    def analyze(self, image: Image) -> FrameQuality:
        height, width = image.shape[:2]
        size = (_WIDTH, max(1, round(height * _WIDTH / width)))
        small = cv2.resize(image, size, interpolation=cv2.INTER_AREA)
        gray = np.asarray(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), dtype=np.uint8)

        blur = float(np.var(cv2.Laplacian(gray, cv2.CV_32F)))
        brightness = float(gray.mean())
        previous, self._previous = self._previous, gray
        motion = 0.0
        if previous is not None and previous.shape == gray.shape:
            motion = float(np.mean(cv2.absdiff(gray, previous)))

        t = self.thresholds
        reasons: list[SceneReason] = []
        if brightness < t.min_brightness:
            reasons.append("dark")
        elif brightness > t.max_brightness:
            reasons.append("overexposed")
        if blur < t.min_blur:
            reasons.append("blur")
        if motion > t.max_global_motion:
            reasons.append("global_motion")
        return FrameQuality(blur, brightness, motion, bool(reasons), tuple(reasons))

"""``mode=test``: a synthetic overhead kitchen scene with known ground truth. No camera, no model.

One steak rests on the board, one sears on the griddle and is regularly covered by a hand, and one
travels from the griddle to the pan and back. Every frame is a pure function of time.
"""

from __future__ import annotations

import math
import time

import cv2
import numpy as np

from backend.shared.types import BBox
from backend.vision.detectors.base import RawDetection
from backend.vision.frame_buffer import Image
from backend.vision.sources.base import FrameSource, SourceFrame

HAND_PERIOD_S = 12.0
HAND_START_S = 6.0
HAND_COVER_S = 2.0
TRAVEL_PERIOD_S = 30.0

_RAW = (70, 70, 175)  # BGR
_SEARED = (35, 55, 95)
_SKIN = (140, 170, 220)


def _hand_center(t: float) -> tuple[float, float] | None:
    """The hand slides in from the bottom, rests on the middle steak for 2 s, and leaves."""
    phase = (t % HAND_PERIOD_S) - HAND_START_S
    reach = 0.5  # seconds to slide in or out
    if not -reach < phase < HAND_COVER_S + reach:
        return None
    away = max(0.0, -phase, phase - HAND_COVER_S) / reach
    return 0.48, 0.32 + away * 0.75


def _travel(t: float) -> float:
    """0 (griddle) → 1 (pan) → 0, resting at both ends."""
    return min(1.0, max(0.0, 0.5 - 1.6 * math.cos(2 * math.pi * t / TRAVEL_PERIOD_S)))


def _around(cx: float, cy: float, w: float, h: float) -> BBox:
    return BBox.from_xyxy(cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2).clamp()


def _steaks(t: float) -> list[tuple[BBox, str]]:
    return [
        (_around(0.16, 0.72, 0.12, 0.13), "raw steak"),
        (_around(0.48, 0.32, 0.12, 0.14), "steak"),
        (_around(0.48 + 0.34 * _travel(t), 0.68, 0.12, 0.13), "seared steak"),
    ]


def _hand(t: float) -> BBox | None:
    center = _hand_center(t)
    box = _around(*center, 0.17, 0.24) if center else None
    return box if box is not None and box.area > 0.005 else None


def scene_truth(t: float) -> tuple[RawDetection, ...]:
    """Ground truth at ``t`` seconds: a covered steak is missed, a partly covered one scores lower."""
    hand = _hand(t)
    out: list[RawDetection] = []
    for box, label in _steaks(t):
        covered = box.intersection(hand) / box.area if hand else 0.0
        if covered < 0.7:
            out.append(RawDetection(box, 0.85 * (1 - covered), label, "target"))
    if hand is not None:
        out.append(RawDetection(hand, 0.8, "hand", "occluder"))
    return tuple(out)


class PatternSource(FrameSource):
    label = "Test pattern"

    def __init__(self, width: int = 1280, height: int = 720, fps: int = 30) -> None:
        super().__init__()
        self._size, self._fps = (width, height), max(1, fps)
        self._start = 0.0
        self._count = 0
        self._background = self._draw_background()

    def open(self) -> None:
        self._start, self._count = time.monotonic(), 0

    def read(self) -> SourceFrame | None:
        due = self._start + self._count / self._fps
        delay = due - time.monotonic()
        if delay > 0 and self.cancelled.wait(delay):
            return None
        if delay < -0.5:
            self._start -= delay  # machine too slow: don't race to catch up
        t = self._count / self._fps
        self._count += 1
        return SourceFrame(self.render(t), truth=scene_truth(t))

    def render(self, t: float) -> Image:
        image = self._background.copy()
        width, height = self._size
        colors = {"raw steak": _RAW, "steak": _SEARED, "seared steak": _SEARED}
        shapes = [(box, colors[label]) for box, label in _steaks(t)]
        hand = _hand(t)
        if hand is not None:
            shapes.append((hand, _SKIN))
        for box, color in shapes:
            center = (round(box.center[0] * width), round(box.center[1] * height))
            axes = (round(box.w * width / 2), round(box.h * height / 2))
            cv2.ellipse(image, center, axes, 0, 0, 360, color, -1, cv2.LINE_AA)
            marbling = tuple(min(255, c + 25) for c in color)
            inner = (max(1, axes[0] // 2), max(1, axes[1] // 3))
            cv2.ellipse(image, center, inner, 20, 0, 360, marbling, 2, cv2.LINE_AA)
        cv2.putText(
            image,
            f"TEST {t:.1f}s",
            (round(0.8 * width), 28),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.7,
            (200, 200, 200),
            2,
        )
        return image

    def _draw_background(self) -> Image:
        width, height = self._size
        noise = np.random.default_rng(0).integers(-12, 13, (height, width, 1), dtype=np.int16)
        image = np.clip(np.full((height, width, 3), (52, 50, 48), np.int16) + noise, 0, 255).astype(np.uint8)

        def px(x: float, y: float) -> tuple[int, int]:
            return round(x * width), round(y * height)

        cv2.rectangle(image, px(0.02, 0.50), px(0.30, 0.95), (90, 130, 165), -1)  # board
        cv2.rectangle(image, px(0.34, 0.08), px(0.63, 0.92), (30, 30, 32), -1)  # griddle
        cv2.ellipse(image, px(0.82, 0.66), px(0.15, 0.26), 0, 0, 360, (45, 45, 50), -1, cv2.LINE_AA)  # pan
        cv2.rectangle(image, px(0.34, 0.08), px(0.63, 0.92), (110, 110, 115), 2)
        return image

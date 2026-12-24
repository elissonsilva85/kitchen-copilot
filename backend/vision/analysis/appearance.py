"""Cheap appearance descriptor: mean Lab colour of a box's inner 60% and a "seared-ness" score."""

from __future__ import annotations

import math

import cv2

from backend.shared.types import Appearance, BBox
from backend.vision.frame_buffer import Image

INNER = 0.60
_MAX_SIDE = 48  # crops are shrunk to this before the colour conversion, which bounds the cost


def _sigmoid(x: float) -> float:
    return 1 / (1 + math.exp(-max(-60.0, min(60.0, x))))


def brown_score(mean_lab: tuple[float, float, float]) -> float:
    """0..1: dark, and only slightly red (OpenCV 8-bit Lab, a/b centred on 128).

    Raw beef is bright and strongly red (L ≈ 110–150, a ≈ 155–175). A seared crust is dark with a mild
    red/yellow cast (L ≈ 50–95, a ≈ 133–150). The constants are first guesses, to be calibrated on
    recordings (Phase 4). Nothing may depend on the absolute value yet, only on its change over time.
    """
    lightness, a, _ = mean_lab
    dark = _sigmoid((105 - lightness) / 10)
    warm = _sigmoid((a - 131) / 1.5)
    not_raw_red = _sigmoid((156 - a) / 3)
    return dark * warm * not_raw_red


def measure_appearance(image: Image, box: BBox) -> Appearance:
    height, width = image.shape[:2]
    cx, cy = box.center
    half_w, half_h = box.w * INNER / 2, box.h * INNER / 2
    x1 = min(width - 1, max(0, int((cx - half_w) * width)))
    y1 = min(height - 1, max(0, int((cy - half_h) * height)))
    x2 = min(width, max(x1 + 1, round((cx + half_w) * width)))
    y2 = min(height, max(y1 + 1, round((cy + half_h) * height)))
    crop = image[y1:y2, x1:x2]
    scale = _MAX_SIDE / max(crop.shape[:2])
    if scale < 1:
        size = (max(1, round(crop.shape[1] * scale)), max(1, round(crop.shape[0] * scale)))
        lab = cv2.cvtColor(cv2.resize(crop, size, interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2LAB)
    else:
        lab = cv2.cvtColor(crop, cv2.COLOR_BGR2LAB)
    mean = cv2.mean(lab)
    mean_lab = (float(mean[0]), float(mean[1]), float(mean[2]))
    return Appearance(mean_lab=mean_lab, brown_score=brown_score(mean_lab))

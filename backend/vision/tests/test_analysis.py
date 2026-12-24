from __future__ import annotations

import time

import cv2
import numpy as np
import pytest

from backend.shared.types import BBox
from backend.vision.analysis.appearance import measure_appearance
from backend.vision.analysis.quality import QualityAnalyzer
from backend.vision.frame_buffer import Image
from backend.vision.sources.pattern_source import PatternSource


def _scene() -> Image:
    return PatternSource().render(0)


def _reasons(*images: Image) -> tuple[str, ...]:
    analyzer = QualityAnalyzer()
    for image in images:
        quality = analyzer.analyze(image)
    assert quality.degraded is bool(quality.reasons)
    return quality.reasons


def test_a_normal_scene_is_fine() -> None:
    assert _reasons(_scene(), _scene()) == ()


def test_each_problem_is_recognized() -> None:
    scene = _scene()
    assert _reasons(np.asarray(cv2.GaussianBlur(scene, (0, 0), 25), np.uint8)) == ("blur",)
    assert "dark" in _reasons((scene // 12).astype(np.uint8))
    assert "overexposed" in _reasons(np.clip(scene.astype(int) + 215, 0, 255).astype(np.uint8))


def test_a_bumped_camera_is_global_motion_but_a_hand_is_not() -> None:
    rng = np.random.default_rng(3)
    coarse = rng.integers(0, 255, (18, 32, 3), np.uint8)
    scene = np.asarray(cv2.resize(coarse, (1280, 720), interpolation=cv2.INTER_NEAREST), np.uint8)
    assert _reasons(scene, np.roll(scene, 100, axis=1)) == ("global_motion",)
    pattern = PatternSource()
    assert _reasons(pattern.render(5.0), pattern.render(7.0)) == ()


def test_global_motion_forgets_the_previous_source() -> None:
    analyzer = QualityAnalyzer()
    analyzer.analyze(np.zeros((90, 160, 3), np.uint8))
    analyzer.reset()
    assert analyzer.analyze(np.full((90, 160, 3), 200, np.uint8)).global_motion == 0


def _solid(bgr: tuple[int, int, int]) -> Image:
    return np.full((720, 1280, 3), bgr, np.uint8)


def test_appearance_separates_raw_from_seared() -> None:
    box = BBox(0.4, 0.4, 0.2, 0.2)
    raw, seared = (measure_appearance(_solid(c), box) for c in ((70, 70, 175), (35, 55, 95)))
    assert raw.brown_score < 0.2 < 0.7 < seared.brown_score
    assert raw.mean_lab[0] > seared.mean_lab[0]
    gray_pan = measure_appearance(_solid((45, 45, 45)), box)
    assert gray_pan.brown_score < 0.3


def test_appearance_only_looks_at_the_inner_part() -> None:
    image = _solid((255, 255, 255))
    image[320:400, 560:720] = (35, 55, 95)  # the inner ~62% of the box
    inner = measure_appearance(image, BBox(0.4, 0.41, 0.2, 0.18))
    assert inner.mean_lab[0] < 80


@pytest.mark.parametrize("box", [BBox(0, 0, 1, 1), BBox(0.9999, 0.9999, 1e-6, 1e-6), BBox(0.5, 0, 1e-6, 1)])
def test_appearance_survives_extreme_boxes(box: BBox) -> None:
    assert 0 <= measure_appearance(_solid((10, 20, 30)), box).brown_score <= 1


def test_appearance_is_cheap() -> None:
    image, box = _scene(), BBox(0.3, 0.3, 0.3, 0.3)
    samples = []
    for _ in range(30):
        started = time.perf_counter()
        measure_appearance(image, box)
        samples.append(time.perf_counter() - started)
    assert sorted(samples)[15] < 0.003  # typically well below 1 ms

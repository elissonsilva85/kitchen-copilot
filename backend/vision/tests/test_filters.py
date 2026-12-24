from __future__ import annotations

import pytest

from backend.shared.schemas import DetectionSettings
from backend.vision.detectors.base import RawDetection
from backend.vision.filters import FilterParams, filter_detections
from backend.vision.tests.helpers import raw

P = FilterParams()


@pytest.mark.parametrize(
    ("name", "det", "kept"),
    [
        ("plausible", raw(0.4, 0.4), True),
        ("low score is left to the tracker", raw(0.4, 0.4, score=0.06), True),
        ("below conf_keep", raw(0.4, 0.4, score=0.04), False),
        ("too small", raw(0.4, 0.4, 0.04, 0.04), False),
        ("too large", raw(0.1, 0.1, 0.5, 0.5), False),
        ("too wide", raw(0.1, 0.4, 0.4, 0.1), False),
        ("too tall", raw(0.4, 0.1, 0.1, 0.4), False),
        ("degenerate", raw(0.4, 0.4, 0.0, 0.1), False),
    ],
)
def test_target_rules(name: str, det: RawDetection, kept: bool) -> None:
    assert bool(filter_detections([det], P).targets) is kept, name


def test_aspect_uses_real_proportions() -> None:
    det = raw(0.4, 0.4, 0.05, 0.2)  # 1:4 in normalized units
    assert not filter_detections([det], P).targets
    assert filter_detections([det], P, frame_aspect=16 / 9).targets  # 0.44:1 on a 16:9 frame


def test_nms_is_class_agnostic_and_keeps_the_best_label() -> None:
    dets = [raw(0.40, 0.4, score=0.5), raw(0.41, 0.4, score=0.7, label="raw steak"), raw(0.7, 0.4, score=0.3)]
    kept = filter_detections(dets, P).targets
    assert [(d.label, d.score) for d in kept] == [("raw steak", 0.7), ("steak", 0.3)]


def test_a_target_that_is_really_the_pan_is_dropped() -> None:
    pan = raw(0.3, 0.3, 0.3, 0.3, label="frying pan", role="distractor", score=0.4)
    whole_pan, steak_in_pan = raw(0.31, 0.31, 0.29, 0.29), raw(0.4, 0.4)
    kept = filter_detections([pan, whole_pan, steak_in_pan], P).targets
    assert [d.bbox.x for d in kept] == [steak_in_pan.bbox.x]
    unsure_pan = raw(0.3, 0.3, 0.3, 0.3, label="frying pan", role="distractor", score=0.1)
    assert len(filter_detections([unsure_pan, whole_pan], P).targets) == 1


def test_occluders_need_more_confidence_and_skip_the_target_rules() -> None:
    hand = raw(0.0, 0.2, 0.9, 0.6, label="hand", role="occluder", score=0.3)
    weak = raw(0.1, 0.1, label="tongs", role="occluder", score=0.1)
    result = filter_detections([hand, weak], P)
    assert [d.label for d in result.occluders] == ["hand"] and not result.targets


def test_targets_are_capped_by_score() -> None:
    dets = [
        raw(0.02 + 0.1 * (i % 9), 0.02 + 0.2 * (i // 9), 0.08, 0.08, score=0.1 + i / 100) for i in range(30)
    ]
    kept = filter_detections(dets, P).targets
    assert len(kept) == 16 and min(d.score for d in kept) == pytest.approx(0.24)


def test_boxes_are_clamped_into_the_frame() -> None:
    box = filter_detections([raw(0.95, -0.02, 0.1, 0.1)], P).targets[0].bbox
    assert box.y == 0 and box.x2 <= 1


def test_params_follow_the_settings() -> None:
    params = FilterParams.from_settings(DetectionSettings(conf_keep=0.2, min_area=0.01, max_area=0.5))
    assert (params.conf_keep, params.min_area, params.max_area) == (0.2, 0.01, 0.5)

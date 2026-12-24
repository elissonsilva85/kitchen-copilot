from __future__ import annotations

import pytest

from backend.shared.protocols import Clock
from backend.shared.types import BBox, SourceError


def test_bbox_geometry() -> None:
    a = BBox(0.1, 0.1, 0.2, 0.2)
    b = BBox(0.2, 0.2, 0.2, 0.2)
    assert a.center == pytest.approx((0.2, 0.2))
    assert a.area == pytest.approx(0.04)
    assert a.xyxy == pytest.approx((0.1, 0.1, 0.3, 0.3))
    assert a.intersection(b) == pytest.approx(0.01)
    assert a.iou(b) == pytest.approx(0.01 / 0.07)
    assert a.iou(BBox(0.8, 0.8, 0.1, 0.1)) == 0.0


def test_bbox_clamp_and_from_xyxy() -> None:
    clamped = BBox(-0.1, 0.9, 0.3, 0.3).clamp()
    assert clamped.xyxy == pytest.approx((0.0, 0.9, 0.2, 1.0))
    assert BBox.from_xyxy(0.1, 0.2, 0.4, 0.6).xyxy == pytest.approx((0.1, 0.2, 0.4, 0.6))


def test_source_error_carries_code() -> None:
    err = SourceError("source_invalid", "bad url")
    assert err.code == "source_invalid" and str(err) == "bad url"


def test_clock_protocol_is_structural() -> None:
    class FixedClock:
        def mono_ms(self) -> int:
            return 1

        def wall_ms(self) -> int:
            return 2

    assert isinstance(FixedClock(), Clock)

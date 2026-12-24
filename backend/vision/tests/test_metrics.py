from __future__ import annotations

import pytest

from backend.vision.metrics import FpsMeter, LatencyWindow


def test_fps_measures_the_rate_and_falls_when_events_stop() -> None:
    meter = FpsMeter(window_s=3)
    assert meter.fps(0) == 0
    for i in range(9):
        meter.tick(i * 0.25)
    assert meter.fps(2.0) == pytest.approx(4)
    assert meter.fps(3.0) < 3.0
    assert meter.fps(10) == 0


def test_latency_percentiles() -> None:
    window = LatencyWindow(size=100)
    assert window.percentile(50) == 0
    for ms in range(200):  # only 100..199 remain
        window.add(ms)
    assert window.percentile(50) == pytest.approx(150, abs=1)
    assert window.percentile(95) == pytest.approx(194, abs=1)
    window.reset()
    assert window.percentile(95) == 0

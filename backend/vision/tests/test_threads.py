from __future__ import annotations

import pytest

from backend.vision.detectors._ultralytics import fewest_good_threads, thread_candidates


@pytest.mark.parametrize(
    ("cpus", "expected"), [(1, (1,)), (2, (1,)), (4, (2,)), (8, (2, 4)), (12, (2, 4, 6)), (32, (2, 4, 16))]
)
def test_candidates(cpus: int, expected: tuple[int, ...], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("KC_TORCH_THREADS", raising=False)
    assert thread_candidates(cpus) == expected
    monkeypatch.setenv("KC_TORCH_THREADS", "3")
    assert thread_candidates(cpus) == (3,)


@pytest.mark.parametrize(
    ("times", "chosen"),
    [
        ({2: 150.0, 4: 190.0, 6: 155.0}, 2),  # hybrid laptop CPU
        ({2: 160.0, 4: 150.0, 6: 145.0}, 2),  # a small gain isn't worth three times the load
        ({2: 300.0, 4: 160.0, 6: 150.0}, 4),
        ({2: 300.0, 4: 200.0, 6: 100.0}, 6),
    ],
)
def test_the_fewest_threads_that_are_about_as_fast_win(times: dict[int, float], chosen: int) -> None:
    assert fewest_good_threads(tuple(times), times.__getitem__) == chosen

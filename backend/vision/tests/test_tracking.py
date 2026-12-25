from __future__ import annotations

import random

from backend.vision.detectors.base import RawDetection
from backend.vision.tests.helpers import raw
from backend.vision.tracking import ByteTracker, TrackerParams

STEP = 250  # ms between frames at 4 FPS
# A high/low split above the default, where the two differ and there is something to test.
SPLIT = TrackerParams(conf_new=0.30)


def run(
    tracker: ByteTracker, frames: list[list[RawDetection]], start: int = 0, step: int = STEP
) -> list[list[int]]:
    return [[t.track_id for t in tracker.update(f, start + i * step)] for i, f in enumerate(frames)]


def test_a_track_is_emitted_after_three_consecutive_hits() -> None:
    assert run(ByteTracker(), [[raw(0.4, 0.4)]] * 5) == [[], [], [1], [1], [1]]


def test_one_and_two_frame_flickers_never_become_tracks() -> None:
    flicker = [[raw(0.4, 0.4)], [], [raw(0.4, 0.4)], [raw(0.4, 0.4)], [], []]
    assert run(ByteTracker(), flicker) == [[]] * 6


def test_low_scores_never_start_a_track_but_keep_one_alive() -> None:
    low = [raw(0.4, 0.4, score=0.08)]
    assert run(ByteTracker(SPLIT), [low] * 8) == [[]] * 8
    assert run(ByteTracker(SPLIT), [[raw(0.4, 0.4)]] * 3 + [low] * 8)[3:] == [[1]] * 8


def test_a_score_hovering_around_the_threshold_still_confirms() -> None:
    scores = [0.32, 0.27, 0.33, 0.28, 0.31]
    assert run(ByteTracker(SPLIT), [[raw(0.4, 0.4, score=s)] for s in scores])[-1] == [1]


def test_by_default_a_weak_detection_starts_a_track() -> None:
    assert run(ByteTracker(), [[raw(0.4, 0.4, score=0.06)]] * 3)[-1] == [1]


def test_jitter_keeps_the_id() -> None:
    rng = random.Random(1)
    frames = [
        [raw(0.4 + rng.uniform(-0.012, 0.012), 0.4 + rng.uniform(-0.012, 0.012), score=rng.uniform(0.1, 0.6))]
        for _ in range(200)
    ]
    ids = {i for frame in run(ByteTracker(TrackerParams(conf_new=0.1)), frames) for i in frame}
    assert ids == {1}


def test_dropout_within_the_buffer_keeps_the_id() -> None:
    tracker = ByteTracker(TrackerParams(buffer_s=5))
    ids = run(tracker, [[raw(0.4, 0.4)]] * 4 + [[]] * 8 + [[raw(0.41, 0.4)]])  # 2 s gone
    assert ids[4:12] == [[]] * 8 and ids[-1] == [1]


def test_dropout_beyond_the_buffer_gets_a_new_id() -> None:
    tracker = ByteTracker(TrackerParams(buffer_s=2))
    ids = run(tracker, [[raw(0.4, 0.4)]] * 4 + [[]] * 10 + [[raw(0.4, 0.4)]] * 3)
    assert ids[-1] == [2]


def test_the_buffer_is_in_seconds_whatever_the_frame_rate() -> None:
    for step in (100, 500, 1500):
        tracker = ByteTracker(TrackerParams(buffer_s=5))
        run(tracker, [[raw(0.4, 0.4)]] * 3, step=step)
        assert [t.track_id for t in tracker.update([raw(0.4, 0.4)], 2 * step + 4500)] == [1]


def test_irregular_timing_does_not_break_a_moving_track() -> None:
    tracker, now, ids = ByteTracker(), 0, set()
    for i in range(30):
        now += (150, 420, 260)[i % 3]
        ids |= {t.track_id for t in tracker.update([raw(0.1 + now * 0.00006, 0.4)], now)}  # 6 %/s
    assert ids == {1}


def test_neighbours_keep_their_own_ids() -> None:
    pair = [raw(0.40, 0.4), raw(0.505, 0.4)]
    ids = run(ByteTracker(), [pair, pair[::-1]] * 10)
    assert ids[2:] == [[1, 2]] * 18


def test_crossing_boxes_never_create_a_third_id() -> None:
    """The two IDs may end up swapped (core repairs that); what matters is that none is lost."""
    frames = [[raw(0.2 + 0.02 * i, 0.4), raw(0.6 - 0.02 * i, 0.42)] for i in range(21)]
    ids = run(ByteTracker(), frames)
    assert {i for frame in ids for i in frame} == {1, 2} and sorted(ids[-1]) == [1, 2]


def test_reset_never_reuses_ids() -> None:
    tracker = ByteTracker()
    run(tracker, [[raw(0.4, 0.4)]] * 3)
    tracker.reset()
    assert run(tracker, [[raw(0.4, 0.4)]] * 3, start=5000)[-1] == [2]


def test_output_carries_the_detectors_own_box() -> None:
    tracker, det = ByteTracker(), raw(0.4, 0.4, score=0.5)
    for i in range(3):
        out = tracker.update([det], i * STEP)
    assert out[0].detection == det


def test_time_standing_still_or_going_back_is_harmless() -> None:
    tracker = ByteTracker()
    for now in (1000, 1000, 1000, 400, 650):
        out = tracker.update([raw(0.4, 0.4)], now)
    assert [t.track_id for t in out] == [1]

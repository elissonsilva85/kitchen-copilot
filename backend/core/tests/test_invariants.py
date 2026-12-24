"""CONTRACT §5: each behavioral invariant, by number."""

from __future__ import annotations

import pytest

from backend.core.tests.harness import (
    BASTE,
    NOWHERE,
    PREP,
    RAW,
    SEAR,
    SEARED,
    Kitchen,
    flip_due,
    hand,
    make_settings,
    move_due,
    on_griddle,
    steak,
)
from backend.shared.types import BBox


def test_inv1_absence_never_ends_zone() -> None:
    k = on_griddle()
    k.run(60)
    assert k[1].zone_id == "sear" and k.step() == "sear_side_1"
    assert "zone_left" not in k.kinds()


@pytest.mark.parametrize("elsewhere", [BASTE, NOWHERE], ids=["other-zone", "in-transit"])
def test_inv1_exit_needs_three_seconds_of_positive_evidence(elsewhere: BBox) -> None:
    k = on_griddle()
    k.run(3, steak(elsewhere))  # last frame at 2.75 s
    assert k[1].zone_id == "sear"
    k.run(0.5, steak(elsewhere))
    assert k[1].zone_id == ("baste" if elsewhere is BASTE else None)


def test_inv1_missed_frames_do_not_count_toward_an_exit() -> None:
    k = on_griddle()
    k.run(1, steak(BASTE))
    k.run(2.5)  # not detected: neither for nor against
    k.run(1, steak(BASTE))
    assert k[1].zone_id == "sear"


def test_inv1_a_frame_gap_does_not_count_toward_an_exit() -> None:
    k = on_griddle()
    k.run(1, steak(BASTE))
    k.idle(2.5)
    k.frame(steak(BASTE))
    assert k[1].zone_id == "sear"


def test_inv2_hand_occlusion_keeps_zone_and_timer() -> None:
    k = on_griddle()
    before = k.elapsed()
    k.run(4, occluders=(hand(SEAR),))
    s = k[1]
    assert (s.sighting.visibility.state, s.zone_id, k.step()) == ("occluded", "sear", "sear_side_1")
    assert k.elapsed() == before + 4000


def test_inv2_covered_is_occluded_for_any_duration() -> None:
    k = on_griddle()
    k.run(200, occluders=(hand(SEAR),))
    assert k.sight() == "occluded" and k.phase() == "action_due"
    k.run(200, steak(BBox(SEAR.x + 0.03, SEAR.y, SEAR.w, SEAR.h), track=9))
    assert len(k.engine.steaks) == 1


def test_inv2_covered_by_another_steak_is_occluded() -> None:
    k = Kitchen()
    neighbor = BBox(SEAR.x + SEAR.w, SEAR.y, SEAR.w, SEAR.h)
    k.run(5, steak(SEAR, 1), steak(neighbor, 2))
    merged = BBox(SEAR.x, SEAR.y, 2 * SEAR.w, SEAR.h)
    k.run(60, steak(merged, 1))
    assert k.sight(2) == "occluded"


def test_inv2_uncovered_goes_occluded_then_lost() -> None:
    k = on_griddle()
    k.run(3)
    assert k.sight() == "occluded"
    k.run(16)
    assert k.sight() == "occluded"
    k.run(2)
    assert k.sight() == "lost"


def test_inv3_timer_survives_occlusion_loss_and_id_change() -> None:
    k = on_griddle()
    started = k[1].progress.timer
    k.run(3, occluders=(hand(SEAR),))
    k.run(30)  # lost
    k.run(2, steak(SEAR, track=7))
    assert k[1].progress.timer is started and k[1].sighting.track_id == 7
    assert k.elapsed() == 40_000


def test_inv4_timer_runs_while_lost_and_stops_when_removed() -> None:
    k = on_griddle()
    k.run(100)
    assert k.sight() == "lost" and k.elapsed() == 105_000
    k.run(45)
    assert k.phase() == "removed"
    stopped = k.elapsed()
    k.run(10)
    assert k.elapsed() == stopped and not k.state().steaks[0].timer.running  # type: ignore[union-attr]


def test_inv4_timer_pauses_only_after_confirmed_entry_into_non_cooking_zone() -> None:
    k = on_griddle()
    k.run(3, steak(PREP))
    assert k.phase() == "cooking" and k.elapsed() == 8000
    k.run(10, steak(PREP))
    assert k.phase() == "paused" and k.elapsed() == 8000
    k.run(10, steak(SEAR))  # back on the heat: resumes from the first sight of it there
    assert k.phase() == "cooking" and k.elapsed() == 18_000


def test_inv4_in_transit_does_not_pause() -> None:
    k = on_griddle()
    k.run(10, steak(NOWHERE))
    assert k[1].zone_id is None and k.phase() == "cooking" and k.elapsed() == 15_000


@pytest.mark.parametrize("gap_s", [3, 8, 15, 60])
def test_inv5_brief_disappearance_same_zone_keeps_id(gap_s: int) -> None:
    k = on_griddle()
    k.run(gap_s)
    k.run(1, steak(SEAR, track=23))
    assert [s.id for s in k.engine.steaks] == ["steak-1"]
    assert k.elapsed() == (6 + gap_s) * 1000
    rebound = next(e for e in k.events if e.kind == "track_rebound")
    assert rebound.steak_id == "steak-1"
    assert rebound.data["old_track_id"] == 1 and rebound.data["new_track_id"] == 23
    assert rebound.data["reason"] == "reid_same_zone"


def test_inv5_everything_within_reid_distance_binds() -> None:
    """Worst case: at the edge of the radius, half the size, almost removed."""
    k = on_griddle()
    k.run(135)
    k.run(1, steak(BBox(SEAR.x + 0.115, SEAR.y + 0.02, SEAR.w, SEAR.h / 2), track=5))
    assert len(k.engine.steaks) == 1 and k[1].sighting.track_id == 5


def test_inv5_expected_next_zone_keeps_id_and_never_creates() -> None:
    k = move_due()
    k.run(3)
    k.run(6, steak(BASTE, track=40))
    assert [s.id for s in k.engine.steaks] == ["steak-1"]
    assert k.step() == "baste"
    assert k.elapsed() == 6000  # backdated to the first sight in the pan


def test_inv5_a_steak_still_in_place_is_not_the_new_track() -> None:
    k = move_due()
    k.run(5, steak(SEAR, 1), steak(BASTE, 40))
    assert [s.id for s in k.engine.steaks] == ["steak-1", "steak-2"]
    assert k.step(1) == "sear_side_2"


def test_inv6_occlusion_before_due_never_flips() -> None:
    k = on_griddle(look=RAW)
    k.run(55, steak(SEAR, look=RAW))
    k.run(4, occluders=(hand(SEAR),))
    k.run(5, steak(SEAR, look=SEARED))
    assert k.step() == "sear_side_1" and k.elapsed() == 69_000
    assert "flip_detected" not in k.kinds()


def test_inv6_disturbance_after_due_is_the_flip() -> None:
    k = flip_due()
    k.run(3, occluders=(hand(SEAR),))
    k.run(1, steak(SEAR))
    assert k.step() == "sear_side_2" and k.elapsed() == 1000
    assert k[1].progress.history[0].ended_by == "auto_flip"


def test_inv6_disturbance_longer_than_the_window_is_not_a_flip() -> None:
    k = flip_due()
    k.run(16, occluders=(hand(SEAR),))
    k.run(3, steak(SEAR))
    assert k.step() == "sear_side_1"


def test_inv7_one_frame_flicker_no_steak() -> None:
    k = Kitchen()
    for track in range(10):
        k.run(0.25, steak(PREP, track))
        k.run(1)
    assert k.engine.steaks == []


def test_inv7_hits_must_fall_within_the_window() -> None:
    k = Kitchen()  # 3 hits within 1.125 s are needed
    for _ in range(10):
        k.run(0.25, steak(PREP))
        k.run(0.5)
    assert k.engine.steaks == []
    k.run(0.75, steak(PREP))
    assert len(k.engine.steaks) == 1


def test_inv8_degraded_freezes_transitions() -> None:
    k = on_griddle()
    k.run(10, steak(BASTE), degraded=True)
    assert k[1].zone_id == "sear" and k.step() == "sear_side_1"
    assert k.elapsed() == 15_000
    assert k.state().scene.degraded and k.state().scene.reasons == ["blur"]
    k.run(4, steak(BASTE))
    assert k[1].zone_id == "baste"


def test_inv8_degraded_frames_create_and_lose_nothing() -> None:
    k = on_griddle(make_settings(audio={"announce_detections": False}))
    k.run(300, steak(PREP, 50), degraded=True)
    assert [s.id for s in k.engine.steaks] == ["steak-1"]
    assert k.sight() == "occluded"

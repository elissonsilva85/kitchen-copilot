"""Track → steak binding: re-identification, swaps, FIFO moves, duplicates."""

from __future__ import annotations

from backend.core.tests.harness import BASTE, PREP, SEAR, SEAR_2, Kitchen, steak
from backend.shared.types import BBox

FAR_RIGHT = BBox(0.86, 0.62, 0.11, 0.09)


def two_due_to_move(second_later_s: float = 5) -> Kitchen:
    k = Kitchen()
    k.run(5, steak(SEAR, 1), steak(SEAR_2, 2))
    k.act("mark_flipped", "steak-2")  # due first
    k.run(second_later_s, steak(SEAR, 1), steak(SEAR_2, 2))
    k.act("mark_flipped", "steak-1")
    k.run(151, steak(SEAR, 1), steak(SEAR_2, 2))
    assert (k.phase(), k.phase(2)) == ("action_due", "action_due")
    return k


def test_two_steaks_crossing_ids_are_rebound() -> None:
    k = Kitchen()
    k.run(5, steak(SEAR, 1), steak(SEAR_2, 2))
    k.run(2, steak(SEAR, 2), steak(SEAR_2, 1))
    assert (k[1].sighting.track_id, k[2].sighting.track_id) == (2, 1)
    assert (k[1].sighting.bbox, k[2].sighting.bbox) == (SEAR, SEAR_2)
    assert [e.data["reason"] for e in k.events if e.kind == "track_rebound"] == ["swap_detected"] * 2


def test_ambiguous_move_goes_to_the_steak_due_first() -> None:
    k = two_due_to_move()
    k.run(2)
    k.run(5, steak(BASTE, 30))
    assert (k.step(2), k.step(1)) == ("baste", "sear_side_2")
    k.run(5, steak(BASTE, 30), steak(FAR_RIGHT, 31))
    assert k.step(1) == "baste" and len(k.engine.steaks) == 2


def test_two_new_tracks_at_once_are_both_matched() -> None:
    k = Kitchen()
    k.run(5, steak(SEAR, 1), steak(SEAR_2, 2))
    k.run(8)
    k.run(1, steak(SEAR_2, 11), steak(SEAR, 12))
    assert (k[1].sighting.track_id, k[2].sighting.track_id) == (12, 11)


def test_carried_from_prep_to_the_griddle_keeps_its_id() -> None:
    k = Kitchen()
    k.run(5, steak(PREP, 1))
    k.run(7)
    k.run(5, steak(SEAR, 2))
    assert [s.id for s in k.engine.steaks] == ["steak-1"] and k.step() == "sear_side_1"
    assert k.elapsed() == 5000


def test_back_on_the_griddle_with_a_new_track_resumes_the_timer() -> None:
    k = Kitchen()
    k.run(5, steak(SEAR, 1))
    k.run(5, steak(PREP, 1))
    assert k.phase() == "paused"
    k.run(6)
    k.run(5, steak(SEAR_2, 2))
    assert [s.id for s in k.engine.steaks] == ["steak-1"] and k.phase() == "cooking"


def test_unrelated_new_track_creates_a_steak() -> None:
    k = Kitchen()
    k.run(5, steak(SEAR, 1))
    k.run(3, steak(PREP, 2))  # steak 1 is hidden, but nothing sends it to prep
    assert [s.id for s in k.engine.steaks] == ["steak-1", "steak-2"]


def test_duplicate_box_on_a_visible_steak_is_ignored() -> None:
    k = Kitchen()
    k.run(3, steak(SEAR, 1))
    k.run(5, steak(SEAR, 1), steak(BBox(SEAR.x + 0.01, SEAR.y, SEAR.w, SEAR.h), 2))
    assert len(k.engine.steaks) == 1


def test_untracked_and_unzoned_detections_are_ignored() -> None:
    k = Kitchen()
    k.run(5, steak(SEAR, None), steak(BBox(0.05, 0.1, 0.1, 0.1), 4))
    assert k.engine.steaks == []


def test_same_track_twice_in_a_frame_uses_the_best_box() -> None:
    k = Kitchen()
    k.run(3, steak(PREP, 1, score=0.2), steak(SEAR, 1, score=0.8), steak(PREP, 1, score=0.3))
    assert k[1].sighting.bbox == SEAR

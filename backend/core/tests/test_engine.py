"""Step state machine, manual actions, undo, session lifecycle and robustness."""

from __future__ import annotations

import contextlib
import math
import random

import pytest

from backend.core.models import ActionError
from backend.core.tests.harness import (
    BASTE,
    NOWHERE,
    PREP,
    PREP_2,
    RAW,
    SEAR,
    SEAR_2,
    SEARED,
    ZONES,
    Kitchen,
    flip_due,
    hand,
    make_settings,
    move_due,
    on_griddle,
    steak,
)
from backend.shared.types import BBox, Detection


def rejects(k: Kitchen, code: str, action: str, steak_id: str = "steak-1", **params: object) -> None:
    with pytest.raises(ActionError) as err:
        k.act(action, steak_id, **params)
    assert err.value.code == code


# --------------------------------------------------------------------------- transitions


def test_two_steaks_happy_path() -> None:
    k = Kitchen()
    k.run(5, steak(PREP, 1), steak(PREP_2, 2))
    assert k.last("steaks_seen").text == "I see 2 steaks ready."
    k.run(5, steak(SEAR, 1), steak(PREP_2, 2))
    k.run(140, steak(SEAR, 1), steak(SEAR_2, 2))
    assert (k.step(1), k.step(2)) == ("sear_side_1", "sear_side_1")
    k.run(6, steak(SEAR, 1), steak(SEAR_2, 2))
    assert (k.phase(), k.phase(2)) == ("action_due", "cooking")
    k.run(5, steak(SEAR, 1), steak(SEAR_2, 2))
    for box, other in ((SEAR, steak(SEAR_2, 2)), (SEAR_2, steak(SEAR, 1))):
        k.run(3, other, occluders=(hand(box),))
        k.run(1, steak(SEAR, 1), steak(SEAR_2, 2))
    assert (k.step(1), k.step(2)) == ("sear_side_2", "sear_side_2")
    k.run(152, steak(SEAR, 1), steak(SEAR_2, 2))
    second_pan = BBox(0.86, 0.6, 0.11, 0.09)
    k.run(62, steak(BASTE, 1), steak(second_pan, 2))
    assert (k.phase(), k.phase(2)) == ("action_due", "action_due")
    assert k.last("done").text == "Steak #1 and #2 done. Take them off and let them rest."
    k.run(25)
    assert (k.phase(), k.phase(2)) == ("done", "done")
    for number in (1, 2):
        assert [(h.step_id, h.ended_by) for h in k[number].progress.history] == [
            ("sear_side_1", "auto_flip"),
            ("sear_side_2", "auto_move"),
            ("baste", "removed"),
        ]


def test_steak_already_on_the_griddle_starts_side_one() -> None:
    k = on_griddle()
    assert k.phase() == "cooking" and k.elapsed() == 5000  # backdated to the first detection
    assert "skipped_step" not in k[1].progress.attention


def test_baste_steak_taken_to_prep_is_done() -> None:
    k = move_due()
    k.run(63, steak(BASTE))
    assert k.phase() == "action_due"
    k.run(4, steak(PREP))
    assert k.phase() == "done" and k[1].progress.history[-1].ended_by == "removed"


def test_skipping_a_step_is_flagged() -> None:
    k = on_griddle()
    k.run(4, steak(BASTE))
    assert k.step() == "baste" and k[1].progress.attention.keys() == {"skipped_step"}
    assert k.last("unexpected_zone").text.startswith("Steak #1 went straight to the finishing pan.")
    status = {i.step_id: i.status for i in k.state().checklist}
    assert status["sear_side_1"] == "done" and status["sear_side_2"] == "skipped"
    assert status["baste"] == "active"


def test_going_back_to_an_earlier_cooking_zone_keeps_the_step() -> None:
    k = move_due()
    k.run(10, steak(BASTE))
    k.run(4, steak(SEAR))
    assert k.step() == "baste" and k.elapsed() == 14_000
    assert k.state().steaks[0].attention.reason == "unexpected_zone"  # type: ignore[union-attr]
    k.run(4, steak(BASTE))
    assert k.state().steaks[0].attention is None


def test_overdue_steak_off_the_heat_pauses_and_is_due_again_when_back() -> None:
    k = flip_due()
    k.run(5, steak(PREP))
    assert k.phase() == "paused" and k.state().steaks[0].pending_action is None
    k.run(5, steak(SEAR))
    assert k.phase() == "action_due"
    assert k.said().count("flip_now") == 2


def test_removed_steak_is_restored_when_found() -> None:
    k = on_griddle()
    k.run(141)
    assert k.phase() == "removed"
    k.run(1, steak(SEAR, track=8))
    assert k.phase() == "cooking" and k.sight() == "visible"
    assert k.kinds()[-1] == "steak_found" and k.said()[-1] == "found"
    running_from = k.elapsed()
    k.run(5, steak(SEAR, track=8))
    assert k.elapsed() == running_from + 5000


def test_changed_params_only_affect_steps_not_started() -> None:
    k = on_griddle()
    k.engine.apply_settings(
        make_settings().model_copy(update={"recipe_params": {"pan-seared-steak": {"sear_per_side_s": 60}}})
    )
    assert k[1].progress.timer and k[1].progress.timer.duration_ms == 150_000
    k.act("mark_flipped")
    assert k[1].progress.timer.duration_ms == 60_000


def test_timers_fire_without_any_frames() -> None:
    k = on_griddle()
    k.run(110, steak(SEAR))
    k.idle(60)
    assert "flip_now" in k.said() and k.said().count("camera_lost") == 1
    assert k.sight() == "visible"  # no frames is no evidence of absence
    assert k.state().scene.reasons == ["no_signal"]
    k.run(1, steak(SEAR))
    assert k.said()[-1] == "camera_restored" and not k.state().scene.degraded


# --------------------------------------------------------------------------- flips


def test_pressed_but_not_flipped_is_rejected_by_appearance() -> None:
    k = flip_due(look=RAW)
    k.run(3, occluders=(hand(SEAR),))
    k.run(2, steak(SEAR, look=RAW))
    assert k.step() == "sear_side_1"
    k.run(3, occluders=(hand(SEAR),))
    k.run(2, steak(SEAR, look=SEARED))
    assert k.step() == "sear_side_2"


def test_same_look_at_low_confidence_is_accepted() -> None:
    k = flip_due(look=RAW)
    k.run(3, occluders=(hand(SEAR),))
    k.run(1, steak(SEAR, score=0.2, look=RAW))
    assert k.step() == "sear_side_2"


@pytest.mark.parametrize("missed", [0.25, 0.5])
def test_missed_detections_are_not_a_flip(missed: float) -> None:
    k = flip_due()
    k.run(missed)
    k.run(5, steak(SEAR))
    assert k.step() == "sear_side_1"


def test_flip_waits_until_the_steak_is_back_in_place() -> None:
    k = flip_due()
    k.run(1, occluders=(hand(SEAR),))
    k.run(1, steak(BBox(SEAR.x + 0.15, SEAR.y, SEAR.w, SEAR.h)))  # held in tongs, in plain view
    assert k.step() == "sear_side_1"
    k.run(1, steak(SEAR))
    assert k.step() == "sear_side_2"


@pytest.mark.parametrize(
    ("elapsed_s", "look", "flips"), [(100, SEARED, True), (100, RAW, False), (40, SEARED, False)]
)
def test_early_flip_needs_opt_in_strong_change_and_half_the_time(
    elapsed_s: int, look: object, flips: bool
) -> None:
    k = on_griddle(make_settings(tracking={"allow_early_flip": True}), RAW)
    k.run(elapsed_s - 5, steak(SEAR, look=RAW))
    k.run(3, occluders=(hand(SEAR),))
    k.run(1, steak(SEAR, look=look))  # type: ignore[arg-type]
    assert (k.step() == "sear_side_2") is flips


# --------------------------------------------------------------------------- manual actions


def test_mark_flipped() -> None:
    k = on_griddle()
    k.act("mark_flipped")
    assert k.step() == "sear_side_2" and k[1].progress.history[0].ended_by == "manual_flip"
    assert k.said()[-1] == "flipped"
    rejects(k, "invalid_action", "mark_flipped")


def test_mark_moved_sticks_while_the_camera_still_shows_the_old_place() -> None:
    k = move_due()
    k.act("mark_moved", to_zone_id="baste")
    assert k.step() == "baste" and k[1].zone_id == "baste"
    k.run(10, steak(SEAR))
    assert k[1].zone_id == "baste" and not k[1].progress.attention
    k.run(5, steak(BASTE))
    k.run(5, steak(SEAR))  # seen elsewhere in between: the evidence counts again
    assert k[1].zone_id == "sear"


def test_mark_moved_then_found_in_the_new_zone_with_a_new_track() -> None:
    k = move_due()
    k.act("mark_moved", to_zone_id="baste")
    k.run(5)
    k.run(3, steak(BASTE, track=60))
    assert [s.id for s in k.engine.steaks] == ["steak-1"] and k[1].sighting.track_id == 60


def test_mark_moved_to_prep_pauses_and_back_resumes() -> None:
    k = on_griddle()
    k.act("mark_moved", to_zone_id="prep")
    assert k.phase() == "paused"
    k.act("mark_moved", to_zone_id="sear")
    assert k.phase() == "cooking"
    for zone in ("sear", "oven"):
        rejects(k, "invalid_action", "mark_moved", to_zone_id=zone)


def test_mark_moved_finishes_a_steak_due_to_come_off() -> None:
    k = move_due()
    k.run(63, steak(BASTE))
    k.act("mark_moved", to_zone_id="prep")
    assert k.phase() == "done"
    rejects(k, "invalid_action", "mark_moved", to_zone_id="prep")


def test_adjust_time() -> None:
    k = flip_due()
    k.act("adjust_time", delta_ms=15_000)
    s = k.state().steaks[0]
    assert s.phase == "cooking" and s.pending_action is None and s.timer and s.timer.duration_ms == 165_000
    k.run(15, steak(SEAR))
    assert k.phase() == "action_due" and k.said().count("flip_now") == 2
    rejects(k, "invalid_action", "adjust_time", delta_ms=-165_000)


def test_actions_without_a_timer_are_rejected() -> None:
    k = Kitchen()
    k.run(2, steak(PREP))
    rejects(k, "invalid_action", "adjust_time", delta_ms=1000)
    rejects(k, "invalid_action", "restart_step")
    rejects(k, "invalid_action", "undo")
    rejects(k, "invalid_action", "swap_with", other_steak_id="steak-1")
    rejects(k, "steak_not_found", "skip_step", "steak-9")


def test_skip_step_to_the_end() -> None:
    k = Kitchen()
    k.run(2, steak(PREP))
    seen = []
    for _ in range(4):
        k.act("skip_step")
        seen.append((k.step(), k.phase()))
    assert seen == [
        ("sear_side_1", "cooking"),
        ("sear_side_2", "cooking"),
        ("baste", "cooking"),
        ("baste", "done"),
    ]
    assert {i.status for i in k.state().checklist if i.steak_id} == {"skipped"}
    rejects(k, "invalid_action", "skip_step")


def test_taking_a_due_steak_off_completes_the_last_step() -> None:
    """The UI's "Taken off" button sends skip_step while ``remove`` is pending."""
    k = move_due()
    k.run(63, steak(BASTE))
    assert k.state().steaks[0].pending_action.kind == "remove"  # type: ignore[union-attr]
    k.act("skip_step")
    state = k.state()
    assert k.phase() == "done" and k[1].progress.history[-1].ended_by == "manual"
    assert {i.step_id: i.status for i in state.checklist}["baste"] == "done"
    assert state.next_action is None and state.zones[2].steak_count == 0
    said = len(k.said())
    k.run(5, steak(BASTE))  # still in the pan for a moment, then gone for good
    k.run(150)
    assert k.phase() == "done" and len(k.state().steaks) == 1 and len(k.said()) == said
    k.act("undo")
    assert k.phase() == "action_due"


def test_restart_step() -> None:
    k = flip_due()
    k.act("restart_step")
    assert k.phase() == "cooking" and k.elapsed() == 0
    k.act("undo")
    assert k.phase() == "action_due" and k.elapsed() == 151_000


def test_restart_step_off_the_heat_stays_paused() -> None:
    k = on_griddle()
    k.run(5, steak(PREP))
    k.act("restart_step")
    k.run(5, steak(PREP))
    assert k.phase() == "paused" and k.elapsed() == 0


def test_dismissed_box_does_not_come_back() -> None:
    k = Kitchen()
    k.run(2, steak(PREP, 1))
    k.act("dismiss")
    k.run(3, steak(PREP, 1))
    k.run(3)
    k.run(3, steak(BBox(PREP.x + 0.01, PREP.y, PREP.w, PREP.h), 2))
    assert k.engine.steaks == []
    k.run(3, steak(SEAR, 3))
    assert [s.id for s in k.engine.steaks] == ["steak-2"]  # numbers are never reused


def test_swap_with_exchanges_the_objects_not_the_timers() -> None:
    k = Kitchen()
    k.run(5, steak(SEAR, 1))
    k.run(5, steak(SEAR, 1), steak(PREP, 2))
    k.act("swap_with", other_steak_id="steak-2")
    one, two = k[1], k[2]
    assert (one.sighting.track_id, one.zone_id, k.step(1)) == (2, "prep", "sear_side_1")
    assert (two.sighting.track_id, two.zone_id, k.step(2)) == (1, "sear", "wait")
    assert k.kinds()[-1] == "labels_swapped"


# --------------------------------------------------------------------------- undo


def test_undo_after_auto_flip_restores_side_one_and_its_timer() -> None:
    k = flip_due()
    k.run(3, occluders=(hand(SEAR),))
    k.run(6, steak(SEAR))
    assert k.step() == "sear_side_2"
    k.act("undo")
    assert k.step() == "sear_side_1" and k.phase() == "action_due"
    assert k.elapsed() == 160_000 and k[1].progress.history == []
    k.run(2, steak(SEAR))
    assert k.said().count("flip_now") == 1  # not announced again
    rejects(k, "invalid_action", "undo")  # one level


def test_session_undo_reverts_the_most_recent_transition() -> None:
    k = Kitchen()
    k.run(5, steak(SEAR, 1), steak(SEAR_2, 2))
    k.act("mark_flipped", "steak-2")
    k.act("mark_flipped", "steak-1")
    k.engine.undo()
    assert (k.step(1), k.step(2)) == ("sear_side_1", "sear_side_2")
    k.engine.undo()
    assert (k.step(1), k.step(2)) == ("sear_side_1", "sear_side_1")
    with pytest.raises(ActionError, match="Nothing to undo"):
        k.engine.undo()


def test_undo_does_not_count_a_session_pause_as_cooking() -> None:
    k = on_griddle()
    k.act("mark_flipped")
    k.engine.pause()
    k.idle(300)
    k.engine.resume()
    k.act("undo")
    assert k.elapsed() == 5000


# --------------------------------------------------------------------------- session


def test_pause_and_resume() -> None:
    k = on_griddle()
    k.engine.pause()
    k.engine.pause()  # idempotent
    k.run(200, steak(SEAR))
    assert k.elapsed() == 5000 and "flip_now" not in k.said()
    assert k.state().session.status == "paused" and k.state().session.paused_at
    k.engine.resume()
    k.engine.resume()
    k.run(1, steak(SEAR))
    assert k.elapsed() == 6000 and "camera_lost" not in k.said()


def test_step_started_while_paused_waits_for_resume() -> None:
    k = Kitchen()
    k.engine.pause()
    k.run(5, steak(SEAR))
    assert k.step() == "sear_side_1" and k.elapsed() == 0


def test_stop_start_and_reset() -> None:
    k = on_griddle()
    first = k.engine.session_id
    k.engine.stop()
    k.run(10, steak(SEAR))
    assert k.state().session.status == "finished" and k.elapsed() == 5000
    for call in (k.engine.stop, k.engine.pause, k.engine.resume, k.engine.undo):
        with pytest.raises(ActionError) as err:
            call()
        assert err.value.code == "session_not_running"
    k.engine.start()
    assert k.engine.session_id != first and k.engine.steaks == []
    with pytest.raises(ActionError):
        k.engine.start()
    k.engine.reset()
    assert k.state().session.status == "idle" and k.state().session.started_at is None


def test_idle_session_tracks_nothing() -> None:
    k = Kitchen(start=False)
    k.run(5, steak(SEAR))
    assert k.engine.steaks == [] and k.state().frame is not None


def test_without_zones_no_steaks_and_a_prompt() -> None:
    k = Kitchen(zones=False)
    k.run(5, steak(PREP))
    assert k.engine.steaks == [] and k.said() == ["zones_missing"]
    assert k.audio[0].text == "Please set up the zones first."
    assert k.state().checklist[0].status == "active"
    k.engine.set_zones(ZONES)
    assert k.state().checklist[0].status == "done"


# --------------------------------------------------------------------------- robustness


def test_more_than_ten_steaks_are_refused_with_a_warning() -> None:
    k = Kitchen()
    boxes = [BBox(0.34 + 0.06 * (i % 5), 0.15 + 0.12 * (i // 5), 0.05, 0.05) for i in range(12)]
    k.run(4, *(steak(b, i) for i, b in enumerate(boxes)))
    assert len(k.engine.steaks) == 10
    assert k.state().steaks[-1].attention.reason == "too_many_steaks"  # type: ignore[union-attr]
    k.run(8, *(steak(b, i) for i, b in enumerate(boxes[:10])))
    assert k.state().steaks[-1].attention is None


def test_wall_clock_jump_does_not_touch_timers() -> None:
    k = on_griddle()
    started = k.state().session.started_at
    k.clock.jump_wall(3_600_000)
    k.run(5, steak(SEAR))
    assert k.elapsed() == 10_000
    assert k.state().session.started_at == (started or 0) + 3_600_000


def test_slow_inference_still_creates_steaks() -> None:
    """At 1.5 FPS, 3 hits never fit in a window sized for the configured 4 FPS."""
    k = Kitchen()
    for _ in range(8):
        k.frame(steak(PREP))
        k.idle(0.65)
    assert len(k.engine.steaks) == 1


def test_scene_degraded_is_debounced() -> None:
    k = on_griddle()
    k.run(1, steak(SEAR), degraded=True)
    k.run(1, steak(SEAR))
    assert "scene_degraded" not in k.kinds()
    k.run(3, steak(SEAR), degraded=True)
    k.run(3, steak(SEAR))
    assert k.kinds().count("scene_degraded") == 1 and k.kinds().count("scene_ok") == 1


def test_a_failing_frame_is_skipped(monkeypatch: pytest.MonkeyPatch) -> None:
    k = on_griddle()
    with monkeypatch.context() as patch:
        patch.setattr(k.engine._registry, "update", lambda *_: 1 / 0)
        k.run(1, steak(SEAR))
    k.run(1, steak(SEAR))
    assert k.elapsed() == 7000 and k.sight() == "visible"


@pytest.mark.parametrize("seed", range(6))
def test_fuzz_random_frames_always_give_a_valid_state(seed: int, caplog: pytest.LogCaptureFixture) -> None:
    rng = random.Random(seed)
    k = Kitchen(make_settings(tracking={"allow_early_flip": True}))
    actions: list[tuple[str, dict[str, object]]] = [
        ("mark_flipped", {}),
        ("mark_moved", {"to_zone_id": "baste"}),
        ("mark_moved", {"to_zone_id": "prep"}),
        ("adjust_time", {"delta_ms": -100_000}),
        ("skip_step", {}),
        ("restart_step", {}),
        ("undo", {}),
        ("dismiss", {}),
        ("swap_with", {"other_steak_id": "steak-2"}),
    ]

    def box() -> BBox:
        if rng.random() < 0.05:
            return BBox(math.nan, rng.uniform(-1, 2), rng.choice([0, math.inf, 0.1]), 0.1)
        return BBox(
            rng.uniform(-0.1, 1), rng.uniform(-0.1, 1), rng.uniform(0.001, 0.3), rng.uniform(0.001, 0.3)
        )

    places = [box() for _ in range(6)] + [PREP, SEAR, BASTE, NOWHERE]
    for i in range(500):
        targets = [
            Detection(rng.choice(places), rng.random(), "steak", "target", rng.choice([None, *range(9)]), RAW)
            for _ in range(rng.randrange(6))
        ]
        k.frame(*targets, occluders=(hand(box()),), degraded=rng.random() < 0.1)
        k.idle(rng.choice([0.25, 0.25, 1, 20]))
        if i % 7 == 0 and k.engine.steaks:
            action, params = rng.choice(actions)
            with contextlib.suppress(ActionError):
                k.act(action, rng.choice(k.engine.steaks).id, **params)
        k.state()  # raises if anything violates the contract models
    assert "Skipping frame" not in caplog.text

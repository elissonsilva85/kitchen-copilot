"""Every scenario in ``sim/scenarios`` with its expected event sequence."""

from __future__ import annotations

import asyncio
import io
import json
from pathlib import Path

import pytest
from PIL import Image

from backend.core.clock import FakeClock, ScaledClock
from backend.core.projection import build_state
from backend.core.sim.pipeline import SimulatedVisionPipeline
from backend.core.sim.runner import ScenarioRun, start_scenario
from backend.core.sim.scenario import load_scenario, scenario_names
from backend.core.tests.harness import RECIPE
from backend.shared.protocols import VisionPipeline
from backend.shared.schemas import DetectionSettings, ServerMessage, SteakActionRequest
from backend.shared.types import DetectionFrame, SourceSpec, VisionConfig

FIXTURES = Path(__file__).resolve().parents[3] / "contract" / "fixtures" / "messages"

STEPS = ("step_started", "step_completed", "action_due", "flip_detected", "steak_removed", "undo")


def play(name: str) -> ScenarioRun:
    return start_scenario(load_scenario(name), RECIPE)


def story(run: ScenarioRun, steak_id: str = "steak-1") -> list[str]:
    """The steak's step events, as ``kind:step``."""
    return [
        f"{e.kind}:{e.data.get('step_id', '')}".rstrip(":")
        for _, e in run.events
        if e.kind in STEPS and e.steak_id == steak_id
    ]


SIDE_1 = ["step_started:sear_side_1"]
FLIP = [
    "action_due:sear_side_1",
    "flip_detected",
    "step_completed:sear_side_1",
    "step_started:sear_side_2",
]
MOVE = ["action_due:sear_side_2", "step_completed:sear_side_2", "step_started:baste"]
OFF = ["action_due:baste", "step_completed:baste"]

#: scenario → (steaks created, steps of steak-1, track rebinds by reason)
EXPECTED: dict[str, tuple[int, list[str], list[str]]] = {
    "two-steaks": (2, SIDE_1 + FLIP + MOVE + OFF, []),
    "occlusion-flip": (1, SIDE_1 + FLIP, []),
    "occlusion-before-due": (1, SIDE_1, []),
    "long-occlusion": (1, [*SIDE_1, "action_due:sear_side_1"], ["reid_same_zone"]),
    "id-switch": (2, SIDE_1, ["reid_same_zone"] * 2 + ["swap_detected"] * 2),
    "brief-disappearance-same-zone": (1, SIDE_1, ["reid_same_zone"] * 3),
    "carry-to-baste": (1, SIDE_1 + FLIP + MOVE, ["reid_expected_zone"]),
    "false-positives": (1, [], []),
    "three-steaks-touching": (3, SIDE_1, ["reid_same_zone"]),
    "camera-loss": (1, [*SIDE_1, "action_due:sear_side_1"], []),
    "skip-sear": (1, [*SIDE_1, "step_completed:sear_side_1", "step_started:baste"], []),
    "back-to-prep": (1, SIDE_1, []),
}


def test_every_scenario_is_covered() -> None:
    assert sorted(EXPECTED) == scenario_names()
    with pytest.raises(ValueError, match="unknown scenario 'nope'"):
        load_scenario("nope")


@pytest.mark.parametrize("name", EXPECTED)
def test_scenario(name: str) -> None:
    created, steps, rebinds = EXPECTED[name]
    run = play(name).finish()
    assert run.event_log("steak_created") == [("steak_created", f"steak-{i + 1}") for i in range(created)]
    assert story(run) == steps
    assert [e.data["reason"] for _, e in run.events if e.kind == "track_rebound"] == rebinds


def test_two_steaks_announcements_in_order() -> None:
    run = play("two-steaks").finish()
    assert story(run, "steak-2") == story(run, "steak-1")
    spoken = [a.key for _, a in run.audio if "steak-1" in a.steak_ids and a.key != "moved"]
    assert spoken == [
        "step_started",
        "pre_alert",
        "flip_now",
        "flipped",
        "pre_alert",
        "move_now",
        "step_started",
        "pre_alert",
        "done",
        "reminder",
    ]


def test_occlusion_before_due_leaves_the_timer_alone() -> None:
    run = play("occlusion-before-due").finish()
    timer = build_state(run.engine).steaks[0].timer
    assert timer and timer.elapsed_ms == 145_250  # since the first sight on the griddle


def test_long_occlusion_never_loses_the_steak() -> None:
    run = play("long-occlusion").finish()
    assert run.event_log("steak_lost") == [] and "flip_now" in run.audio_keys()


def test_camera_loss_still_announces_the_flip() -> None:
    run = play("camera-loss").until(170)
    assert build_state(run.engine).scene.reasons == ["no_signal"]
    assert run.audio_keys()[-2:] == ["pre_alert", "flip_now"]


def test_back_to_prep_pauses_and_resumes() -> None:
    run = play("back-to-prep").until(70)
    paused = build_state(run.engine).steaks[0]
    assert paused.phase == "paused" and paused.timer and not paused.timer.running
    resumed = build_state(run.finish().engine).steaks[0]
    assert resumed.phase == "cooking" and resumed.timer and resumed.timer.running
    # 41 s before + 3 s to confirm it left + 43 s after
    assert resumed.timer.elapsed_ms == pytest.approx(87_000, abs=500)


# --------------------------------------------------------------------------- projection snapshots


def shape(value: object) -> object:
    """Structure only: keys and value types."""
    if isinstance(value, dict):
        return {k: shape(v) for k, v in value.items()}
    if isinstance(value, list):
        return [shape(v) for v in value]
    return (
        "number" if isinstance(value, int | float) and not isinstance(value, bool) else type(value).__name__
    )


def fixture_state(name: str) -> dict[str, object]:
    message = json.loads((FIXTURES / name).read_text())
    ServerMessage.model_validate(message)
    payload: dict[str, object] = message["payload"]
    return payload


def test_idle_state_matches_the_fixture() -> None:
    run = play("two-steaks")
    run.engine.reset()
    run.engine.set_zones(None)
    state = build_state(run.engine).model_dump(mode="json")
    expected = fixture_state("state.idle.json")
    state["session"]["id"] = expected["session"]["id"]  # type: ignore[index]
    assert state == expected


def test_flip_due_state_matches_the_fixture() -> None:
    run = play("two-steaks").until(161)
    state = build_state(run.engine).model_dump(mode="json")
    expected = fixture_state("state.flip-due.json")
    for key in ("session", "frame", "zones", "steaks", "next_action", "scene"):
        assert shape(state[key]) == shape(expected[key]), key
    assert state["next_action"]["text"] == "Flip Steak #1 now"
    assert state["next_action"]["due_at"] == state["steaks"][0]["pending_action"]["due_since"]
    items = {i["id"]: i for i in state["checklist"]}
    for item in expected["checklist"]:  # type: ignore[attr-defined]
        assert items[item["id"]]["status"] == item["status"]
        assert shape(items[item["id"]]) == shape(item)


def test_cooking_state_matches_the_fixture() -> None:
    """Steak 1 on side two under a hand, steak 2 still waiting (as in ``state.cooking``)."""
    run = play("two-steaks").until(11.5)
    run.engine.apply_action(
        "steak-1", SteakActionRequest.model_validate({"action": "mark_moved", "to_zone_id": "sear"})
    )
    run.engine.apply_action("steak-1", SteakActionRequest.model_validate({"action": "mark_flipped"}))
    scenario = run.scenario
    scenario.objects[0].dropouts[0].t = 11.5
    run.until(12)
    state = build_state(run.engine).model_dump(mode="json")
    expected = fixture_state("state.cooking.json")
    for key in ("session", "frame", "zones", "occluders", "scene"):
        assert shape(state[key]) == shape(expected[key]), key
    assert shape(state["steaks"][0]) == shape(expected["steaks"][0])  # type: ignore[index]
    for field in ("presence", "phase", "step", "zone_id"):
        for i in (0, 1):
            assert state["steaks"][i][field] == expected["steaks"][i][field]  # type: ignore[index]
    statuses = {i["id"]: i["status"] for i in state["checklist"]}
    for item in expected["checklist"]:  # type: ignore[attr-defined]
        assert statuses[item["id"]] == item["status"]


def test_next_action_urgency() -> None:
    run = play("two-steaks").until(5)
    action = build_state(run.engine).next_action
    assert action and (action.text, action.urgency) == ("Move Steak #1 and #2 to Sear / Griddle", "info")
    action = build_state(run.until(100).engine).next_action
    assert action and (action.kind, action.urgency) == ("flip", "info")
    action = build_state(run.until(144.5).engine).next_action
    assert action and action.urgency == "soon" and action.text == "Flip Steak #1 in 0:15"


# --------------------------------------------------------------------------- simulated pipeline


async def test_simulated_pipeline() -> None:
    clock = ScaledClock(50)
    config = VisionConfig(DetectionSettings())
    pipeline = SimulatedVisionPipeline(load_scenario("two-steaks"), config, clock, 50)
    assert isinstance(pipeline, VisionPipeline)
    assert pipeline.latest_jpeg() is None
    frames: list[DetectionFrame] = []

    def broken(_: DetectionFrame) -> None:
        raise RuntimeError("subscriber bug")

    pipeline.subscribe(broken)
    unsubscribe = pipeline.subscribe(frames.append)
    await pipeline.start()
    async with asyncio.timeout(5):
        first, jpeg = await pipeline.next_jpeg(-1)
        second, _ = await pipeline.next_jpeg(first)
    assert second > first and Image.open(io.BytesIO(jpeg)).size == (960, 540)
    assert frames and frames[0].targets
    pipeline.select_source(SourceSpec(mode="url", url="http://cam/video"))
    status = pipeline.status()
    assert (status.camera.state, status.camera.mode) == ("live", "url")
    unsubscribe()
    unsubscribe()
    await pipeline.stop()
    count = len(frames)
    await asyncio.sleep(0.05)
    assert len(frames) == count


async def test_simulated_camera_loss() -> None:
    clock = FakeClock()
    pipeline = SimulatedVisionPipeline(load_scenario("camera-loss"), VisionConfig(DetectionSettings()), clock)
    clock.advance(130_000)
    assert pipeline.status().camera.state == "no_signal"
    pipeline.restart()
    assert pipeline.status().camera.state == "live"

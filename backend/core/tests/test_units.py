"""Clock, timers, zones, presence hysteresis, recipes, storage and projection helpers."""

from __future__ import annotations

import json
import stat
from pathlib import Path
from typing import Any

import pytest
import yaml

from backend.core.clock import FakeClock, ScaledClock, SystemClock, WallMapper
from backend.core.presence import ZoneTracker
from backend.core.projection import wire_bbox
from backend.core.recipes import (
    ParamError,
    RecipeError,
    load_recipe,
    load_recipes,
    parse_recipe,
    resolve_params,
)
from backend.core.storage import Storage
from backend.core.tests.harness import RECIPE, ZONES
from backend.core.timers import StepTimer
from backend.core.zones import ZoneMap
from backend.shared.protocols import Clock
from backend.shared.schemas import CameraSelection, Recipe, Settings, TrackingSettings
from backend.shared.types import BBox

ROOT = Path(__file__).resolve().parents[3]
RECIPE_FILE = ROOT / "recipes" / "pan-seared-steak.yaml"

# --------------------------------------------------------------------------- clock & timers


def test_clocks() -> None:
    fake = FakeClock(0, 1000)
    for clock in (SystemClock(), ScaledClock(2), fake):
        assert isinstance(clock, Clock)
    scaled = ScaledClock(10, fake)
    fake.advance(100)
    assert (scaled.mono_ms(), scaled.wall_ms()) == (1000, 2000)
    with pytest.raises(ValueError):
        fake.advance(-1)
    with pytest.raises(ValueError):
        ScaledClock(0)


def test_wall_mapper_ignores_rounding_but_follows_real_jumps() -> None:
    clock = FakeClock(0, 1000)
    to_wall = WallMapper(clock)
    clock.jump_wall(1)
    assert to_wall(500) == 1500
    clock.jump_wall(60_000)
    assert to_wall(500) == 61_501


def test_timer_holds_are_independent() -> None:
    t = StepTimer.start(10_000, at=0)
    t.hold("zone", 2000)
    t.hold("session", 3000)
    t.release("zone", 4000)
    assert not t.running and t.elapsed(5000) == 2000
    t.release("session", 5000)
    assert t.running and t.elapsed(6000) == 3000
    t.release("session", 9000)  # not held: no effect
    assert (t.remaining(6000), t.overdue(14_000)) == (7000, 1000)


def test_timer_release_cannot_be_backdated_before_the_hold() -> None:
    t = StepTimer.start(10_000, at=0)
    t.hold("zone", 5000)
    t.release("zone", 1000)
    assert t.elapsed(5000) == 5000


# --------------------------------------------------------------------------- zones


def zone_map(**shapes: list[tuple[float, float]]) -> ZoneMap:
    zones = [
        z.model_copy(update={"shape": z.shape and z.shape.model_copy(update={"points": shapes[z.id]})})
        for z in ZONES.zones
        if z.id in shapes
    ]
    return ZoneMap(ZONES.model_copy(update={"zones": zones}), RECIPE.zone_ids)


def test_best_zone() -> None:
    left = [(0.0, 0.0), (0.5, 0.0), (0.5, 1.0), (0.0, 1.0)]
    right = [(0.5, 0.0), (1.0, 0.0), (1.0, 1.0), (0.5, 1.0)]
    zones = zone_map(sear=left, baste=right)
    assert not zones.complete
    assert zones.best_zone(BBox(0.40, 0.4, 0.15, 0.1)) == "sear"
    assert zones.best_zone(BBox(0.45, 0.4, 0.10, 0.1)) == "baste"  # tie: the later recipe zone
    assert zones.best_zone(BBox(0.60, 0.4, 0.005, 0.005)) == "baste"  # tiny: center point
    assert zone_map(sear=left).best_zone(BBox(0.45, 0.4, 0.2, 0.1)) is None  # only 25% inside
    assert ZoneMap(None, RECIPE.zone_ids).best_zone(BBox(0.4, 0.4, 0.1, 0.1)) is None


def test_overlapping_zones_pick_the_largest_ratio() -> None:
    outer = [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]
    inner = [(0.4, 0.4), (0.6, 0.4), (0.6, 0.6), (0.4, 0.6)]
    zones = zone_map(sear=outer, baste=inner)
    assert zones.best_zone(BBox(0.45, 0.45, 0.1, 0.1)) == "baste"
    assert zones.best_zone(BBox(0.55, 0.45, 0.1, 0.1)) == "sear"


# --------------------------------------------------------------------------- presence


CFG = TrackingSettings()


def observe(tracker: ZoneTracker, zones: list[str | None], start: int = 0) -> list[tuple[str | None, int]]:
    changes = []
    for i, zone in enumerate(zones):
        if change := tracker.observe(zone, start + i * 250, CFG):
            changes.append((change.to_zone, change.at_ms))
    return changes


def test_first_entry_needs_one_second_and_is_backdated() -> None:
    assert observe(ZoneTracker(), ["sear"] * 4) == []
    assert observe(ZoneTracker(), ["sear"] * 5) == [("sear", 0)]


def test_jittery_boundary_does_not_flap() -> None:
    assert observe(ZoneTracker("sear"), ["sear", None, "baste", None] * 40) == []


def test_move_through_transit_backdates_to_the_new_zone() -> None:
    assert observe(ZoneTracker("sear"), [None] * 6 + ["baste"] * 10) == [("baste", 1500)]


def test_evidence_is_dropped_after_a_long_gap() -> None:
    tracker = ZoneTracker("sear")
    observe(tracker, ["baste"] * 12)
    tracker.miss()
    assert observe(tracker, ["baste"] * 5, start=10_000) == []


# --------------------------------------------------------------------------- recipes


def test_flagship_recipe_matches_the_contract_fixture() -> None:
    fixture = json.loads((ROOT / "contract/fixtures/rest/recipe.pan-seared-steak.json").read_text())
    assert RECIPE.recipe == Recipe.model_validate(fixture)
    summary = json.loads((ROOT / "contract/fixtures/rest/recipes.json").read_text())["recipes"][0]
    assert RECIPE.summary().model_dump() == summary


def broken(path: str, value: object) -> dict[str, Any]:
    raw: Any = yaml.safe_load(RECIPE_FILE.read_text())
    *parents, last = [int(p) if p.isdigit() else p for p in path.split("/")]
    node = raw
    for part in parents:
        node = node[part]
    node[last] = value
    return raw  # type: ignore[no-any-return]


@pytest.mark.parametrize(
    ("path", "value", "message"),
    [
        ("steps/2/zone_id", "grill", "steps[2].zone_id: unknown zone 'grill'"),
        ("steps/1/duration_param", "nope", "steps[1].duration_param: unknown param 'nope'"),
        ("steps/1/duration_param", None, "steps[1].duration_param: a timed step needs"),
        ("steps/2/on_complete", {"action": "move"}, "steps[2].on_complete.to_zone_id: a move needs"),
        ("steps/2/on_complete/to_zone_id", "x", "steps[2].on_complete.to_zone_id: unknown zone 'x'"),
        ("steps/2/id", "wait", "steps[2].id: duplicate id 'wait'"),
        ("steps", "soon", "steps: Input should be a valid list"),
        ("params/0/default", 5, "params[0]: Value error, param default must be within"),
        ("zones/0/color", "blue", "zones[0].color: String should match"),
        ("prompts/en-US/flip_now", "Flip {who}", "prompts.en-US.flip_now: unknown placeholder {who}"),
        ("prompts/en-US/flip_now", "Flip {steak", "prompts.en-US.flip_now: expected '}'"),
        ("prompts/en-US/flip_now", 7, "prompts.en-US.flip_now: expected text"),
        ("prompts/en-US", "hi", "prompts.en-US: expected a mapping"),
        ("prompts", {}, "prompts: a 'en-US' block is required"),
    ],
)
def test_recipe_errors_name_the_path(path: str, value: object, message: str) -> None:
    with pytest.raises(RecipeError) as err:
        parse_recipe(broken(path, value), "r.yaml")
    assert str(err.value).startswith(f"r.yaml: {message}")


def test_broken_recipe_files_are_skipped(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    (tmp_path / "a.yaml").write_text(RECIPE_FILE.read_text())
    (tmp_path / "b.yaml").write_text("id: [")
    (tmp_path / "c.yaml").write_text("- a list")
    (tmp_path / "d.yaml").write_text(RECIPE_FILE.read_text())
    assert list(load_recipes(tmp_path)) == ["pan-seared-steak"]
    for reason in ("b.yaml: invalid YAML", "c.yaml: (root)", "d.yaml: duplicate id"):
        assert reason in caplog.text
    with pytest.raises(RecipeError):
        load_recipe(tmp_path / "b.yaml")
    with pytest.raises(RecipeError, match="no valid recipe"):
        load_recipes(tmp_path / "none")


def test_resolve_params() -> None:
    assert resolve_params(RECIPE.recipe, {"baste_s": 90}) == {"sear_per_side_s": 150, "baste_s": 90}
    for overrides in ({"baste_s": 5}, {"baste_s": 9999}, {"rest_s": 60}):
        with pytest.raises(ParamError):
            resolve_params(RECIPE.recipe, overrides)


# --------------------------------------------------------------------------- storage


def test_storage_round_trip(tmp_path: Path) -> None:
    storage = Storage(tmp_path / "data")
    assert storage.load_settings() == Settings() and storage.load_zones("test") is None
    settings = Settings(camera=CameraSelection(mode="url", url="rtsp://u:p@h/live"))
    storage.save_settings(settings)
    storage.save_zones(ZONES)
    assert storage.load_settings() == settings and storage.load_zones("test") == ZONES
    path = tmp_path / "data" / "settings.json"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600  # may hold camera credentials
    assert sorted(p.name for p in path.parent.iterdir()) == ["settings.json", "zones"]


@pytest.mark.parametrize(
    "content", ["{", "[]", '{"schema_version": 99}', '{"schema_version": 1, "data": {"x": 1}}']
)
def test_corrupt_file_is_backed_up(tmp_path: Path, content: str, caplog: pytest.LogCaptureFixture) -> None:
    (tmp_path / "settings.json").write_text(content)
    assert Storage(tmp_path).load_settings() == Settings()
    assert (tmp_path / "settings.json.bak").read_text() == content
    assert "unreadable" in caplog.text


@pytest.mark.parametrize("key", ["../../evil", "/etc/passwd", "..", "a/b", "", "x" * 300, "câmera 1"])
def test_camera_keys_never_escape_the_zones_directory(tmp_path: Path, key: str) -> None:
    storage = Storage(tmp_path / "data")
    config = ZONES.model_copy(update={"camera_key": key})
    storage.save_zones(config)
    assert storage.load_zones(key) == config
    files = [p for p in tmp_path.rglob("*") if p.is_file()]
    assert len(files) == 1 and files[0].parent == tmp_path / "data" / "zones"


def test_failed_save_keeps_the_old_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    storage = Storage(tmp_path)
    storage.save_zones(ZONES)
    monkeypatch.setattr("os.fsync", lambda _: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        storage.save_zones(ZONES.model_copy(update={"updated_at": 9}))
    assert storage.load_zones("test") == ZONES
    assert len(list((tmp_path / "zones").iterdir())) == 1


# --------------------------------------------------------------------------- projection


@pytest.mark.parametrize(
    "box",
    [
        BBox(0.333333, 0.333333, 0.666667, 0.666667),
        BBox(-0.2, 0.5, 0.4, 0.9),
        BBox(1.5, 1.5, 0.1, 0.1),
        BBox(0.999999, 0.0, 0.5, 1e-9),
    ],
)
def test_wire_bbox_is_always_valid(box: BBox) -> None:
    wire_bbox(box)  # the contract model validates

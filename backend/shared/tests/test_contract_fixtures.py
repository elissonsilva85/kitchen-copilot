"""Every contract fixture validates against its model; every invalid fixture is rejected.

Integrator-owned (frozen). The frontend runs the same fixtures through Ajv against the
generated JSON Schema, so both sides agree on one set of examples.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel, ValidationError

from backend.shared import schemas

FIXTURES = Path(__file__).resolve().parents[3] / "contract" / "fixtures"
INDEX: dict[str, list[dict[str, str]]] = json.loads((FIXTURES / "index.json").read_text())

#: Models whose fixtures are server output: they must round-trip byte-for-byte
#: (proves "every field always present", no extra keys, no lossy coercion).
RESPONSE_MODELS = {
    "ServerMessage",
    "Health",
    "RecipeList",
    "Recipe",
    "ZoneConfig",
    "Settings",
    "CameraList",
    "CameraState",
    "ApiError",
    "TtsStatus",
}


def _load(rel: str) -> Any:
    return json.loads((FIXTURES / rel).read_text())


def _model(name: str) -> type[BaseModel]:
    model = getattr(schemas, name)
    assert isinstance(model, type) and issubclass(model, BaseModel), name
    return model


def _deep_merge(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    """RFC 7386 JSON merge patch (null deletes; objects merge recursively)."""
    out = dict(base)
    for key, value in patch.items():
        if value is None:
            out.pop(key, None)
        elif isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def test_index_lists_every_fixture_file() -> None:
    on_disk = {p.relative_to(FIXTURES).as_posix() for p in FIXTURES.rglob("*.json")} - {"index.json"}
    indexed = {entry["file"] for group in INDEX.values() for entry in group}
    assert on_disk == indexed


@pytest.mark.parametrize("entry", INDEX["messages"], ids=lambda e: e["file"])
def test_message_fixture_is_valid(entry: dict[str, str]) -> None:
    data = _load(entry["file"])
    msg = schemas.ServerMessage.model_validate(data)
    assert msg.root.type == entry["type"]
    assert msg.model_dump(mode="json") == data


@pytest.mark.parametrize("entry", INDEX["rest"], ids=lambda e: e["file"])
def test_rest_fixture_is_valid(entry: dict[str, str]) -> None:
    data = _load(entry["file"])
    if entry["model"] == "SettingsPatch":
        merged = _deep_merge(schemas.Settings().model_dump(mode="json"), data)
        schemas.Settings.model_validate(merged)
        return
    model = _model(entry["model"])
    parsed = model.model_validate(data)
    if entry["model"] in RESPONSE_MODELS:
        assert parsed.model_dump(mode="json") == data


@pytest.mark.parametrize("entry", INDEX["invalid"], ids=lambda e: e["file"])
def test_invalid_fixture_is_rejected(entry: dict[str, str]) -> None:
    with pytest.raises(ValidationError):
        _model(entry["model"]).model_validate(_load(entry["file"]))


def test_settings_defaults_match_fixture() -> None:
    """The documented defaults (CONTRACT §2.3) are the code defaults."""
    assert schemas.Settings().model_dump(mode="json") == _load("rest/settings.json")


def test_approved_defaults() -> None:
    s = schemas.Settings()
    assert s.camera.mode == "browser"  # decision 2: browser camera is primary
    assert s.tracking.allow_early_flip is False  # decision 4: no auto early flips
    assert s.audio.locale == "pt-BR"  # the owner's choice; en-US stays the prompts' fallback
    assert s.tracking.exit_confirm_ms == 3000
    assert s.tracking.occlusion_grace_ms == 3000


def test_every_camera_mode_has_a_selection_fixture() -> None:
    modes = {
        _load(e["file"])["mode"] for e in INDEX["rest"] if e["file"].startswith("rest/camera-selection.")
    }
    assert modes == {"browser", "device", "url", "file", "test"}


def test_every_steak_action_has_a_fixture() -> None:
    actions = {
        _load(e["file"])["action"] for e in INDEX["rest"] if e["file"].startswith("rest/steak-action.")
    }
    assert actions == {
        "mark_flipped",
        "mark_moved",
        "adjust_time",
        "skip_step",
        "restart_step",
        "undo",
        "dismiss",
        "swap_with",
    }


def test_every_message_type_has_a_fixture() -> None:
    types = {e["type"] for e in INDEX["messages"]}
    assert types == {"hello", "state", "audio", "event", "status", "error", "pong"}

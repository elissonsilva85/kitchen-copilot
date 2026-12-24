"""Every REST endpoint: happy paths, error envelope and codes (CONTRACT §2)."""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from backend.api.tests.conftest import ClientFactory, context, fixture
from backend.shared.schemas import (
    ApiError,
    CameraList,
    CameraState,
    Health,
    Recipe,
    RecipeList,
    SessionState,
    Settings,
    ZoneConfig,
)

CONTRACT_ENDPOINTS = {
    ("get", "/api/health"),
    ("get", "/api/session"),
    *(("post", f"/api/session/{a}") for a in ("start", "pause", "resume", "stop", "reset", "undo")),
    ("post", "/api/session/steaks/{steak_id}/actions"),
    ("get", "/api/recipes"),
    ("get", "/api/recipes/{recipe_id}"),
    ("get", "/api/zones"),
    ("put", "/api/zones"),
    ("get", "/api/settings"),
    ("patch", "/api/settings"),
    ("get", "/api/cameras"),
    ("get", "/api/camera"),
    ("put", "/api/camera"),
    ("get", "/api/frame.jpg"),
    ("get", "/api/stream.mjpg"),
    ("post", "/api/audio/test"),
    ("post", "/api/tts"),
    ("get", "/api/tts/status"),
}


def expect_error(response: Any, status: int, code: str) -> ApiError:
    assert response.status_code == status, response.text
    error = ApiError.model_validate(response.json())
    assert error.error.code == code
    return error


def wait_for(condition: Callable[[], bool], timeout_s: float = 5) -> None:
    deadline = time.monotonic() + timeout_s
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.02)


def test_openapi_lists_exactly_the_contract(client: TestClient) -> None:
    paths = client.get("/openapi.json").json()["paths"]
    assert {(method, path) for path, ops in paths.items() for method in ops} == CONTRACT_ENDPOINTS
    assert len(CONTRACT_ENDPOINTS) == 23


def test_health(client: TestClient) -> None:
    health = Health.model_validate(client.get("/api/health").json())
    assert (health.status, health.protocol_version, health.vision) == ("ok", "1.0", "sim")


def test_unknown_paths_use_the_error_envelope(client: TestClient) -> None:
    expect_error(client.get("/api/nope"), 404, "not_found")
    expect_error(client.delete("/api/health"), 405, "not_found")


def test_unexpected_errors_use_the_error_envelope(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(context(client), "health", lambda: 1 / 0)
    quiet = TestClient(client.app, raise_server_exceptions=False)
    error = expect_error(quiet.get("/api/health"), 500, "internal_error")
    assert "division" not in error.error.message


# --------------------------------------------------------------------------- session


def test_session_lifecycle(client: TestClient) -> None:
    def status(response: Any) -> str:
        assert response.status_code == 200, response.text
        return SessionState.model_validate(response.json()).session.status

    assert status(client.get("/api/session")) == "idle"
    for action in ("pause", "resume", "stop", "undo"):
        expect_error(client.post(f"/api/session/{action}"), 409, "session_not_running")
    expect_error(
        client.post("/api/session/steaks/steak-1/actions", json={"action": "undo"}),
        409,
        "session_not_running",
    )
    assert status(client.post("/api/session/start", json=fixture("rest/session-start.json"))) == "running"
    expect_error(client.post("/api/session/start", json={"recipe_id": None}), 409, "session_running")
    assert status(client.post("/api/session/pause")) == "paused"
    expect_error(client.post("/api/session/start"), 409, "session_running")
    assert status(client.post("/api/session/resume")) == "running"
    expect_error(client.post("/api/session/undo"), 409, "invalid_action")
    assert status(client.post("/api/session/stop")) == "finished"
    assert status(client.post("/api/session/start")) == "running"
    assert status(client.post("/api/session/reset")) == "idle"
    expect_error(client.post("/api/session/start", json={"recipe_id": "soup"}), 404, "recipe_not_found")


def test_simulator_starts_a_session_by_itself(make_client: ClientFactory) -> None:
    client = make_client(autostart=True)
    assert client.get("/api/session").json()["session"]["status"] == "running"


def test_steak_actions(make_client: ClientFactory) -> None:
    client = make_client(speed=20)
    client.post("/api/session/start")
    wait_for(lambda: [s["zone_id"] for s in client.get("/api/session").json()["steaks"]] == ["prep"] * 2)
    client.post("/api/session/pause")
    url = "/api/session/steaks/steak-1/actions"

    def act(name: str) -> SessionState:
        response = client.post(url, json=fixture(f"rest/steak-action.{name}.json"))
        assert response.status_code == 200, f"{name}: {response.text}"
        return SessionState.model_validate(response.json())

    assert act("skip_step").steaks[0].step.id == "sear_side_1"
    adjusted = act("adjust_time").steaks[0].timer
    assert adjusted and adjusted.duration_ms > 150_000
    assert act("restart_step").steaks[0].phase == "cooking"
    assert act("mark_flipped").steaks[0].step.id == "sear_side_2"
    assert act("undo").steaks[0].step.id == "sear_side_1"
    assert act("mark_moved").steaks[0].step.id == "baste"
    act("swap_with")
    assert [s.id for s in act("dismiss").steaks] == ["steak-2"]

    expect_error(client.post(url, json={"action": "undo"}), 404, "steak_not_found")
    url = "/api/session/steaks/steak-2/actions"
    expect_error(client.post(url, json={"action": "mark_flipped"}), 409, "invalid_action")
    for bad in (
        fixture("invalid/steak-action.unknown.json"),
        {"action": "adjust_time", "delta_ms": 600_001},
        {"action": "mark_moved"},
    ):
        expect_error(client.post(url, json=bad), 422, "validation_error")


# --------------------------------------------------------------------------- recipes & zones


def test_recipes(client: TestClient) -> None:
    assert RecipeList.model_validate(client.get("/api/recipes").json()).model_dump() == fixture(
        "rest/recipes.json"
    )
    body = client.get("/api/recipes/pan-seared-steak").json()
    assert Recipe.model_validate(body) and body == fixture("rest/recipe.pan-seared-steak.json")
    expect_error(client.get("/api/recipes/soup"), 404, "recipe_not_found")


def test_zones_round_trip(make_client: ClientFactory) -> None:
    client = make_client(vision="none")
    empty = ZoneConfig.model_validate(client.get("/api/zones").json())
    assert empty.camera_key == "browser-default" and all(z.shape is None for z in empty.zones)
    assert client.get("/api/session").json()["checklist"][0]["status"] == "active"

    body = {**fixture("rest/zones.json"), "camera_key": "browser-default", "updated_at": 5}
    response = client.put("/api/zones", json=body)
    assert response.status_code == 200
    saved = response.json()
    assert saved["zones"] == body["zones"]
    assert saved["updated_at"] > 5 and saved["reference_frame_id"] is None  # set by the server
    assert client.get("/api/zones").json() == saved
    assert client.get("/api/session").json()["checklist"][0]["status"] == "done"

    other = client.get("/api/zones", params={"camera_key": "browser-1a2b3c4d"}).json()
    assert other == fixture("rest/zones.uncalibrated.json")
    # Zones of another camera are stored without touching the active one.
    client.put("/api/zones", json=fixture("rest/zones.uncalibrated.json"))
    assert client.get("/api/zones").json() == saved


def test_zones_errors(client: TestClient) -> None:
    body = fixture("rest/zones.json")
    for zones in (body["zones"][:2], [*body["zones"][:2], body["zones"][0]]):
        expect_error(client.put("/api/zones", json={**body, "zones": zones}), 422, "zones_invalid")
    expect_error(client.put("/api/zones", json={**body, "camera_key": ""}), 422, "zones_invalid")
    for name in ("polygon-self-intersecting", "polygon-too-few-points"):
        zone = {**body["zones"][0], "shape": fixture(f"invalid/{name}.json")}
        bad = {**body, "zones": [zone, *body["zones"][1:]]}
        expect_error(client.put("/api/zones", json=bad), 422, "validation_error")
    client.post("/api/session/start")
    expect_error(client.put("/api/zones", json=body), 409, "session_running")


# --------------------------------------------------------------------------- settings


def test_settings_defaults_and_patch(make_client: ClientFactory) -> None:
    client = make_client()
    assert client.get("/api/settings").json() == fixture("rest/settings.json")
    response = client.patch("/api/settings", json=fixture("rest/settings.patch.json"))
    assert response.status_code == 200
    settings = Settings.model_validate(response.json())
    assert settings.recipe_params["pan-seared-steak"] == {"sear_per_side_s": 180, "baste_s": 60}
    client.patch("/api/settings", json={"audio": {"pre_alert_s": 30}})
    assert make_client().get("/api/settings").json()["audio"]["pre_alert_s"] == 30  # persisted
    reset = client.patch("/api/settings", json={"audio": None, "recipe_params": {"pan-seared-steak": None}})
    assert reset.json() == fixture("rest/settings.json")


@pytest.mark.parametrize(
    "patch",
    [
        fixture("invalid/settings.unknown-key.json"),
        {"recipe_id": "soup"},
        {"recipe_params": {"soup": {}}},
        {"recipe_params": {"pan-seared-steak": {"sear_per_side_s": 5}}},
        {"recipe_params": {"pan-seared-steak": {"nope": 60}}},
        {"audio": {"reminder_max": 99}},
        {"camera": {"mode": "test"}},
    ],
)
def test_invalid_settings_change_nothing(client: TestClient, patch: dict[str, Any]) -> None:
    error = expect_error(client.patch("/api/settings", json=patch), 422, "validation_error")
    assert error.error.details["errors"][0].keys() == {"loc", "msg", "type"}
    assert client.get("/api/settings").json() == fixture("rest/settings.json")


def test_sending_the_whole_settings_object_back_is_fine(client: TestClient) -> None:
    settings = client.get("/api/settings").json()
    assert client.patch("/api/settings", json=settings).json() == settings


def test_saved_settings_for_missing_recipes_are_repaired(make_client: ClientFactory, tmp_path: Path) -> None:
    client = make_client()
    ctx = context(client)
    ctx.storage.save_settings(
        ctx.settings.model_copy(
            update={"recipe_id": "gone", "recipe_params": {"gone": {}, "pan-seared-steak": {"baste_s": 1}}}
        )
    )
    assert make_client().get("/api/settings").json() == fixture("rest/settings.json")


# --------------------------------------------------------------------------- camera


SELECTIONS = ["browser", "device-index", "device-key", "url-http", "url-rtsp", "file", "test"]


def add_recording(tmp_path: Path) -> None:
    (tmp_path / "data" / "recordings").mkdir(parents=True)
    (tmp_path / "data" / "recordings" / "rehearsal.mp4").touch()


@pytest.mark.parametrize("name", SELECTIONS)
def test_every_camera_selection_is_accepted(client: TestClient, tmp_path: Path, name: str) -> None:
    add_recording(tmp_path)
    body = fixture(f"rest/camera-selection.{name}.json")
    response = client.put("/api/camera", json=body)
    assert response.status_code == 202, response.text
    state = CameraState.model_validate(response.json())
    chosen = state.selection.model_dump()
    assert {k: chosen[k] for k in body} == body
    assert client.get("/api/camera").json()["selection"] == chosen
    assert client.get("/api/settings").json()["camera"] == chosen
    assert client.get("/api/zones").json()["camera_key"] == state.zone_key


@pytest.mark.parametrize("name", ["device-both", "device-none", "file-bad-ext", "url-bad-scheme"])
def test_invalid_camera_selections(client: TestClient, name: str) -> None:
    body = fixture(f"invalid/camera-selection.{name}.json")
    expect_error(client.put("/api/camera", json=body), 422, "validation_error")


def test_unusable_sources(make_client: ClientFactory, tmp_path: Path) -> None:
    client = make_client()
    (tmp_path / "outside.mp4").touch()
    for body in (
        {"mode": "file", "path": "missing.mp4"},
        {"mode": "file", "path": "../outside.mp4"},
        {"mode": "device", "camera_key": "unknown-cam"},
    ):
        expect_error(client.put("/api/camera", json=body), 422, "source_invalid")
    assert client.get("/api/settings").json() == fixture("rest/settings.json")
    absolute = {"mode": "file", "path": str(tmp_path / "outside.mp4")}
    assert client.put("/api/camera", json=absolute).status_code == 202
    exposed = make_client(host="0.0.0.0")
    expect_error(exposed.put("/api/camera", json=absolute), 422, "source_invalid")


def test_camera_credentials_never_leave_the_server(client: TestClient) -> None:
    url = "rtsp://chef:s3cret@10.0.0.5:554/live"
    response = client.put("/api/camera", json={"mode": "url", "url": url})
    masked = "rtsp://***@10.0.0.5:554/live"
    assert response.json()["selection"]["url"] == response.json()["status"]["source_label"] == masked
    ctx = context(client)
    texts = [
        response.text,
        client.get("/api/settings").text,
        client.put("/api/camera", json={"mode": "url", "url": f"ftp{url[4:]}"}).text,
        client.put("/api/camera", json={"mode": "url", "url": url, "rotation": 45}).text,
        ctx.status().model_dump_json(),
    ]
    assert all("s3cret" not in t for t in texts)
    # Sending the masked URL back keeps the working one.
    client.put("/api/camera", json={"mode": "url", "url": masked, "rotation": 90})
    assert ctx.selection.url == url and ctx.selection.rotation == 90


def test_cameras(make_client: ClientFactory) -> None:
    listed = CameraList.model_validate(make_client().get("/api/cameras").json())
    assert listed.hint is None and [c.camera_key for c in listed.cameras] == ["c920-3f2a"]
    assert make_client(vision="none").get("/api/cameras").json() == fixture("rest/cameras.wsl2.json")


def test_switching_to_an_uncalibrated_camera_mid_session_keeps_the_zones(client: TestClient) -> None:
    client.post("/api/session/start")
    client.put("/api/camera", json={"mode": "url", "url": "http://phone/video"})
    assert client.get("/api/session").json()["checklist"][0]["status"] == "done"


# --------------------------------------------------------------------------- video & audio


def test_frame_jpg(make_client: ClientFactory) -> None:
    client = make_client()
    wait_for(lambda: client.get("/api/frame.jpg").status_code == 200)
    response = client.get("/api/frame.jpg")
    assert response.headers["content-type"] == "image/jpeg" and response.content[:2] == b"\xff\xd8"
    expect_error(make_client(vision="none").get("/api/frame.jpg"), 503, "no_frame")


def test_stream_errors(make_client: ClientFactory) -> None:
    client = make_client()
    context(client).stream_count = 4
    expect_error(client.get("/api/stream.mjpg"), 503, "vision_unavailable")
    client.put("/api/camera", json={"mode": "browser"})
    expect_error(client.get("/api/stream.mjpg"), 409, "mode_mismatch")
    no_vision = make_client(vision="none")
    no_vision.put("/api/camera", json={"mode": "test"})
    expect_error(no_vision.get("/api/stream.mjpg"), 503, "vision_unavailable")


def test_audio_test_validates_the_locale(client: TestClient) -> None:
    response = client.post("/api/audio/test", json=fixture("rest/audio-test.json"))
    assert response.status_code == 204 and response.content == b""
    expect_error(client.post("/api/audio/test", json={"locale": "nope!"}), 422, "validation_error")


@pytest.mark.parametrize("error", [RuntimeError, ImportError])  # no vision extra, broken native library
def test_real_vision_unavailable_degrades_instead_of_crashing(
    make_client: ClientFactory, monkeypatch: pytest.MonkeyPatch, error: type[Exception]
) -> None:
    def unavailable(*_: object) -> None:
        raise error("Install it with: uv sync --extra vision")

    monkeypatch.setattr("backend.vision.create_pipeline", unavailable)
    client = make_client(vision="real")
    health = client.get("/api/health").json()
    assert (health["status"], health["vision"]) == ("degraded", "none")
    assert "uv sync --extra vision" in (context(client).status().inference.error or "")

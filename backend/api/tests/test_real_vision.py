"""The real vision pipeline behind the real API. The oracle detector stands in for the model."""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from backend.api.tests.conftest import ClientFactory, context, fixture
from backend.api.tests.test_units import HEADER, pack

cv2 = pytest.importorskip("cv2", reason="needs the vision extra")
np = pytest.importorskip("numpy")

#: Around the board, the griddle and the pan of the synthetic kitchen (``mode: test``).
SHAPES = {
    "prep": (0.02, 0.50, 0.30, 0.95),
    "sear": (0.34, 0.08, 0.63, 0.92),
    "baste": (0.67, 0.40, 0.97, 0.92),
}


def zones(camera_key: str) -> dict[str, Any]:
    body: dict[str, Any] = {**fixture("rest/zones.json"), "camera_key": camera_key}
    for zone in body["zones"]:
        x1, y1, x2, y2 = SHAPES[zone["id"]]
        zone["shape"] = {"type": "polygon", "points": [[x1, y1], [x2, y1], [x2, y2], [x1, y2]]}
    return body


def wait_for(condition: Callable[[], object], timeout_s: float) -> None:
    deadline = time.monotonic() + timeout_s
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.05)


def jpeg(width: int = 320, height: int = 180) -> bytes:
    return bytes(cv2.imencode(".jpg", np.full((height, width, 3), 90, np.uint8))[1])


@pytest.fixture
def real(make_client: ClientFactory, monkeypatch: pytest.MonkeyPatch) -> Callable[[], TestClient]:
    monkeypatch.setenv("KC_DETECTOR", "fake-oracle")
    return lambda: make_client(vision="real")


def test_frames_become_steaks_and_timers_survive_a_hand(real: Callable[[], TestClient]) -> None:
    client = real()
    assert client.put("/api/camera", json={"mode": "test"}).status_code == 202
    assert client.put("/api/zones", json=zones("test")).status_code == 200
    assert client.post("/api/session/start").status_code == 200

    def steaks() -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = client.get("/api/session").json()["steaks"]
        return found

    # One on the board and two on the griddle at first.
    wait_for(lambda: sorted(str(s["zone_id"]) for s in steaks()) == ["prep", "sear", "sear"], 5)
    covered = next(s for s in steaks() if s["zone_id"] == "sear" and s["bbox"]["y"] < 0.4)

    def now() -> dict[str, Any]:
        return next(s for s in steaks() if s["id"] == covered["id"])

    wait_for(lambda: now()["presence"] == "occluded", 10)  # the hand covers it from 6 s to 8 s
    hidden = now()["timer"]
    wait_for(lambda: now()["presence"] == "visible", 5)
    after = now()
    assert hidden["running"] and after["timer"]["running"] and after["step"]["id"] == "sear_side_1"
    assert after["timer"]["elapsed_ms"] > hidden["elapsed_ms"] > 0
    assert len(steaks()) == 3  # nobody was counted twice

    health = client.get("/api/health").json()
    status = context(client).status()
    assert (health["status"], health["vision"]) == ("ok", "real")
    assert status.camera.state == "live" and status.inference.model == "fake-oracle"
    assert client.get("/api/frame.jpg").content[:2] == b"\xff\xd8"


def test_browser_frames_reach_the_pipeline_and_zones_follow_the_camera(
    real: Callable[[], TestClient],
) -> None:
    client = real()
    assert client.get("/api/zones").json()["camera_key"] == "browser-default"  # no camera connected yet
    with client.websocket_connect("/ws/ingest?device_hash=1a2b3c4d") as ws:
        ws.send_bytes(pack({**HEADER, "seq": 1}, jpeg()))
        assert ws.receive_json() == {"type": "ack", "seq": 1, "accepted": True}
        ws.send_bytes(pack({**HEADER, "seq": 2}, b"\xff\xd8 broken"))
        assert ws.receive_json()["reason"] == "decode_failed"
        wait_for(lambda: context(client).status().camera.state == "live", 3)
        assert client.get("/api/zones").json()["camera_key"] == "browser-1a2b3c4d"
        saved = client.put("/api/zones", json=zones("browser-1a2b3c4d")).json()
        assert saved["reference_frame_id"] is not None
    with client.websocket_connect("/ws/ingest?device_hash=99999999"):  # another webcam
        wait_for(lambda: client.get("/api/camera").json()["zone_key"] == "browser-99999999", 2)
        assert all(z["shape"] is None for z in client.get("/api/zones").json()["zones"])

    restarted = real()
    with restarted.websocket_connect("/ws/ingest?device_hash=1a2b3c4d"):
        wait_for(lambda: restarted.get("/api/zones").json() == saved, 2)
        assert restarted.get("/api/session").json()["checklist"][0]["status"] == "done"


def test_a_failed_detector_shows_up_as_degraded(
    real: Callable[[], TestClient], monkeypatch: pytest.MonkeyPatch
) -> None:
    from backend.vision.detectors.base import DetectorError

    def broken(_: object) -> None:
        raise DetectorError("Could not download the model.", retriable=False)

    monkeypatch.setattr("backend.vision.detectors.registry.oracle_factory", broken)
    client = real()
    wait_for(lambda: context(client).status().inference.error, 3)
    assert context(client).status().camera.error is None
    assert client.get("/api/health").json()["status"] == "degraded"


def test_the_video_stream_ends_when_the_pipeline_stops(real: Callable[[], TestClient]) -> None:
    import asyncio

    from backend.api.routers.stream import mjpeg

    class Connected:
        async def is_disconnected(self) -> bool:
            return False

    client = real()
    client.put("/api/camera", json={"mode": "test"})
    ctx = context(client)

    async def watch() -> int:
        parts = 0
        async for part in mjpeg(ctx, Connected()):  # type: ignore[arg-type]
            assert part.startswith(b"--frame")
            assert ctx.status().stream.clients == 1
            parts += 1
            if parts == 2:
                await ctx.pipeline.stop()
        return parts

    async def bounded() -> int:
        return await asyncio.wait_for(watch(), 5)

    assert client.portal is not None
    assert client.portal.call(bounded) >= 2
    assert ctx.stream_count == 0


def test_recordings_play_from_the_data_dir(real: Callable[[], TestClient], tmp_path: Path) -> None:
    clip = tmp_path / "data" / "recordings" / "clip.avi"
    clip.parent.mkdir(parents=True)
    writer = cv2.VideoWriter(str(clip), cv2.VideoWriter.fourcc(*"MJPG"), 10, (320, 180))
    for shade in range(20):
        writer.write(np.full((180, 320, 3), 60 + shade, np.uint8))
    writer.release()
    client = real()
    body = {"mode": "file", "path": "data/recordings/clip.avi"}
    assert client.put("/api/camera", json=body).status_code == 202
    wait_for(lambda: context(client).status().camera.state == "live", 5)
    assert client.get("/api/zones").json()["camera_key"].startswith("file-")

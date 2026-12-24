"""``POST /api/tts`` and ``GET /api/tts/status`` (CONTRACT §2.3 #22 and #23)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from backend.api.tests.conftest import context, fixture
from backend.api.tests.test_rest import expect_error
from backend.shared.schemas import TtsStatus
from backend.tts import service as service_module
from backend.tts.tests.fakes import FakeSynthesizer, fake_service


@pytest.fixture
def fake(client: TestClient) -> FakeSynthesizer:
    synthesizer = FakeSynthesizer()
    context(client).tts = fake_service(synthesizer)
    return synthesizer


def test_speaks_wav_with_the_default_voice(client: TestClient, fake: FakeSynthesizer) -> None:
    response = client.post("/api/tts", json={"text": "  Flip steak #1 ", "lang": "en-US"})
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "audio/wav"
    assert response.content.startswith(b"RIFF")
    assert fake.calls == [("Flip steak #1", "en-US", "af_heart", 1.0)]
    client.post("/api/tts", json={"text": "Vire o bife #1", "lang": "pt-BR", "voice": None})
    assert fake.calls[-1] == ("Vire o bife #1", "pt-BR", "pf_dora", 1.0)


def test_repeats_are_cached(client: TestClient, fake: FakeSynthesizer) -> None:
    body = fixture("rest/tts.json")
    assert client.post("/api/tts", json=body).content == client.post("/api/tts", json=body).content
    assert len(fake.calls) == 1


@pytest.mark.parametrize(
    "change",
    [
        {"text": "   "},
        {"text": "a" * 501},
        {"lang": "es-ES"},
        {"voice": "af_heart"},  # doesn't speak pt-BR
        {"voice": "nobody"},
        {"speed": 0.4},
        {"speed": 2.5},
        {"pitch": 2},
    ],
)
def test_rejects_bad_requests(client: TestClient, fake: FakeSynthesizer, change: dict[str, Any]) -> None:
    response = client.post("/api/tts", json={**fixture("rest/tts.json"), **change})
    expect_error(response, 422, "validation_error")
    assert fake.calls == []


def test_status_and_hello_with_an_engine(client: TestClient, fake: FakeSynthesizer) -> None:
    assert client.get("/api/tts/status").json() == fixture("rest/tts-status.json")
    with client.websocket_connect("/ws") as ws:
        assert ws.receive_json()["payload"]["capabilities"]["tts_engines"] == ["browser", "server"]


@pytest.mark.parametrize(
    ("missing", "reason"),
    [(["kokoro_onnx", "soundfile"], "tts extra is not installed"), ([], "model files are missing")],
)
def test_without_an_engine(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, missing: list[str], reason: str, tmp_path: Path
) -> None:
    monkeypatch.setattr(service_module, "missing_packages", lambda: missing)
    assert context(client).tts.model_dir == tmp_path / "tts"
    error = expect_error(
        client.post("/api/tts", json={"text": "Flip", "lang": "en-US"}), 503, "tts_unavailable"
    )
    assert reason in error.error.message and "make install-tts" in error.error.message
    status = TtsStatus.model_validate(client.get("/api/tts/status").json())
    assert (status.available, status.engine, status.voices) == (False, "none", {"en-US": [], "pt-BR": []})
    with client.websocket_connect("/ws") as ws:
        assert ws.receive_json()["payload"]["capabilities"]["tts_engines"] == ["browser"]

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from backend.api.app import create_app
from backend.api.config import AppConfig
from backend.api.deps import AppContext

FIXTURES = Path(__file__).resolve().parents[3] / "contract" / "fixtures"

ClientFactory = Callable[..., TestClient]


def fixture(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text())


def context(client: TestClient) -> AppContext:
    ctx: AppContext = client.app.state.ctx  # type: ignore[attr-defined]
    return ctx


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in ("HOST", "PORT", "VISION", "SCENARIO", "SPEED", "DATA_DIR", "AUTOSTART"):
        monkeypatch.delenv(f"KC_{name}", raising=False)
    # No model here: a developer's installed voices mustn't be loaded or change what tests see.
    monkeypatch.setenv("KC_TTS_DIR", str(tmp_path / "tts"))


@pytest.fixture
def make_client(tmp_path: Path) -> Iterator[ClientFactory]:
    """Started servers. Default: simulator, no session, data in ``tmp_path/data``."""
    open_clients: list[TestClient] = []

    def make(**overrides: Any) -> TestClient:
        options = {"vision": "sim", "autostart": False, "data_dir": tmp_path / "data", **overrides}
        client = TestClient(create_app(AppConfig(**options)))
        client.__enter__()
        open_clients.append(client)
        return client

    yield make
    for client in open_clients:
        client.__exit__(None, None, None)


@pytest.fixture
def client(make_client: ClientFactory) -> TestClient:
    return make_client()

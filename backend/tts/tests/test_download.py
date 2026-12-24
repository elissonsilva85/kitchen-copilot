"""Model downloads are verified before the server can see them."""

from __future__ import annotations

import hashlib
import io
from pathlib import Path

import pytest

from backend.tts.download import DownloadError, fetch
from backend.tts.files import ModelFile, default_model_dir

DATA = b"model weights"
EXPECTED = ModelFile(len(DATA), hashlib.sha256(DATA).hexdigest())


def test_downloads_once(tmp_path: Path) -> None:
    urls: list[str] = []

    def opener(url: str) -> io.BytesIO:
        urls.append(url)
        return io.BytesIO(DATA)

    directory = tmp_path / "kokoro"
    assert fetch("model.onnx", EXPECTED, directory, opener) is True
    assert fetch("model.onnx", EXPECTED, directory, opener) is False
    assert (directory / "model.onnx").read_bytes() == DATA
    assert len(urls) == 1 and urls[0].endswith("/model.onnx")


@pytest.mark.parametrize("body", [b"model wei", b"something else"])
def test_a_wrong_file_is_discarded(tmp_path: Path, body: bytes) -> None:
    with pytest.raises(DownloadError, match="checksum"):
        fetch("model.onnx", EXPECTED, tmp_path, lambda _: io.BytesIO(body))
    assert list(tmp_path.iterdir()) == []


def test_network_errors_leave_nothing_behind(tmp_path: Path) -> None:
    def offline(_: str) -> io.BytesIO:
        raise OSError("network is unreachable")

    with pytest.raises(DownloadError, match="unreachable"):
        fetch("model.onnx", EXPECTED, tmp_path, offline)
    assert list(tmp_path.iterdir()) == []


def test_model_dir(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("KC_TTS_DIR", raising=False)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    assert default_model_dir() == tmp_path / "kitchen-copilot" / "kokoro"
    monkeypatch.setenv("KC_TTS_DIR", str(tmp_path / "mine"))
    assert default_model_dir() == tmp_path / "mine"

"""Where the Kokoro model files live, and what they must contain."""

from __future__ import annotations

import os
from pathlib import Path
from typing import NamedTuple

MODEL_FILE = "kokoro-v1.0.onnx"
VOICES_FILE = "voices-v1.0.bin"

RELEASE_URL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"


class ModelFile(NamedTuple):
    size: int
    sha256: str


MODEL_FILES: dict[str, ModelFile] = {
    MODEL_FILE: ModelFile(325_532_387, "7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5"),
    VOICES_FILE: ModelFile(28_214_398, "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d"),
}


def default_model_dir() -> Path:
    """``KC_TTS_DIR``, else ``~/.cache/kitchen-copilot/kokoro`` (honouring ``XDG_CACHE_HOME``)."""
    if override := os.environ.get("KC_TTS_DIR"):
        return Path(override).expanduser()
    cache = os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache"
    return Path(cache) / "kitchen-copilot" / "kokoro"

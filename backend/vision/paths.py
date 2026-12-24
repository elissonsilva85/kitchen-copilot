"""Runtime directories. Vision writes only to ``models/`` and ``data/recordings/`` (both git-ignored)."""

from __future__ import annotations

import os
from pathlib import Path


def data_dir() -> Path:
    """Base for relative ``file`` sources (``KC_DATA_DIR``, default ``./data``)."""
    return Path(os.environ.get("KC_DATA_DIR") or "data")


def models_dir() -> Path:
    """Weights and cached prompt embeddings (``KC_MODELS_DIR``, default ``./models``)."""
    return Path(os.environ.get("KC_MODELS_DIR") or "models")


def resolve_media_path(path: str) -> Path | None:
    """Resolve a ``file`` source path; ``None`` if it doesn't exist or a relative path escapes the data dir.

    Relative paths resolve against the data dir. The contract's own example is
    ``data/recordings/x.mp4``, so a leading component equal to the data dir's name is accepted too.
    Whether *absolute* paths are allowed depends on the bind address, which only the API knows.
    """
    p = Path(path).expanduser()
    if p.is_absolute():
        return p if p.is_file() else None
    root = data_dir().resolve()
    candidates = [root / p]
    if p.parts and p.parts[0] == root.name:
        candidates.append(root.parent / p)
    for candidate in candidates:
        resolved = candidate.resolve()
        if resolved.is_relative_to(root) and resolved.is_file():
            return resolved
    return None

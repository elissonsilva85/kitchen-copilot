"""Without the ``vision`` extra (as in CI) only the pure-Python tests are collected."""

from __future__ import annotations

from importlib.util import find_spec
from pathlib import Path

PURE = {
    "test_embeddings.py",
    "test_filters.py",
    "test_frame_buffer.py",
    "test_loader.py",
    "test_metrics.py",
    "test_package.py",
    "test_threads.py",
    "test_tracking.py",
}

collect_ignore = (
    []
    if find_spec("cv2")
    else [p.name for p in Path(__file__).parent.glob("test_*.py") if p.name not in PURE]
)

"""Package-level guarantees: import boundaries and behaviour without the ``vision`` extra."""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1]


def _imports(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            names |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return names


def test_vision_never_imports_core_or_api() -> None:
    for path in PACKAGE.rglob("*.py"):
        bad = {n for n in _imports(path) if n.startswith(("backend.core", "backend.api"))}
        assert not bad, f"{path}: {bad}"


def test_ultralytics_is_only_imported_through_the_wrapper() -> None:
    """A direct import would switch its analytics and automatic pip installs back on."""
    for path in PACKAGE.rglob("*.py"):
        bad = {n for n in _imports(path) if n.split(".")[0] in ("ultralytics", "torch", "clip")}
        assert not bad, f"{path}: {bad}"


def test_the_package_imports_without_opencv_and_explains_what_is_missing() -> None:
    code = """
import sys
sys.modules["cv2"] = None
from backend.shared.schemas import DetectionSettings
from backend.shared.types import VisionConfig
import backend.vision
try:
    backend.vision.create_pipeline(VisionConfig(DetectionSettings()), None)
except RuntimeError as exc:
    print(exc)
"""
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True, cwd=PACKAGE.parents[1]
    )
    assert "uv sync --extra vision" in result.stdout

"""Imports Ultralytics so that it stays local: no analytics, no automatic ``pip install``, no home-dir files.

By default the library posts usage events to Google Analytics and installs missing packages at
runtime. Both are controlled by environment variables it reads at import time, so nothing else in
this project may import ``ultralytics`` or ``torch`` directly.
"""

from __future__ import annotations

import hashlib
import importlib
import logging
import os
import threading
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

from backend.shared.schemas import InferenceDevice
from backend.vision.detectors.base import DetectorError
from backend.vision.paths import models_dir

log = logging.getLogger(__name__)

INSTALL_HINT = "Install the vision extra: uv sync --extra vision"
#: Not a declared dependency (CCR 001). Pinned to the commit the vision lane tested.
CLIP_INSTALL = (
    "uv pip install git+https://github.com/ultralytics/CLIP.git@25968bb5a14158f9f76beef10621946a54195a18"
)

_RELEASE = "https://github.com/ultralytics/assets/releases/download/v8.4.0"
#: Checkpoints are Python pickles (loading one can run code), so the default downloads are pinned.
_SHA256 = {
    "yolov8s-worldv2.pt": "9b2c17ab6124a913e9b3a5c170617920d91b0f01111a8479da69f00e2cf27792",
    "yoloe-11s-seg.pt": "8e439445c87338b79d9ce21dec109f4621e26df67e94d26ea1a98c1e64dce3e3",
}
_import_lock = threading.Lock()
_CALIBRATION_ROUNDS = 5


def import_ultralytics() -> Any:
    with _import_lock:
        root = models_dir().resolve()
        config = root / ".ultralytics"
        config.mkdir(parents=True, exist_ok=True)
        os.environ.setdefault("YOLO_CONFIG_DIR", str(config))
        os.environ["YOLO_OFFLINE"] = "true"  # disables analytics; we download weights ourselves
        os.environ["YOLO_AUTOINSTALL"] = "false"
        os.environ.setdefault("YOLO_VERBOSE", "false")
        try:
            ultralytics = importlib.import_module("ultralytics")
        except ImportError as exc:
            raise DetectorError(f"Ultralytics isn't installed. {INSTALL_HINT}", retriable=False) from exc
        settings = ultralytics.settings
        wanted = {"sync": False, "weights_dir": str(root)}
        if any(str(settings.get(k)) != str(v) for k, v in wanted.items()):
            settings.update(wanted)
        return ultralytics


def torch() -> Any:
    return importlib.import_module("torch")


def pick_device() -> InferenceDevice:
    t = torch()
    if t.cuda.is_available():
        return "cuda"
    if t.backends.mps.is_available():
        return "mps"
    return "cpu"


def thread_candidates(cpus: int | None = None) -> tuple[int, ...]:
    """CPU thread counts worth trying, ascending (``KC_TORCH_THREADS`` forces one).

    Half the logical CPUs is the useful maximum: convolutions gain little from hyper-threading, and
    capture, encoding, the server and the browser need room too.
    """
    override = os.environ.get("KC_TORCH_THREADS", "")
    if override.isdigit() and int(override) > 0:
        return (int(override),)
    most = max(1, (cpus or os.cpu_count() or 2) // 2)
    return tuple(sorted({min(2, most), min(4, most), most}))


def fewest_good_threads(candidates: tuple[int, ...], measure: Callable[[int], float]) -> int:
    """The smallest thread count within 15% of the fastest one.

    More isn't always faster: on laptop CPUs with a few fast and many slow cores, 2 threads can match 6
    at a third of the CPU load (and heat).
    """
    if len(candidates) == 1:
        return candidates[0]
    # Interleaved, and best of several: other programs then disturb every option about equally.
    rounds = [{n: measure(n) for n in candidates} for _ in range(_CALIBRATION_ROUNDS)]
    times = {n: min(r[n] for r in rounds) for n in candidates}
    best = min(times.values())
    chosen = next(n for n in candidates if times[n] <= best * 1.15)
    log.info("Inference threads: %d (%s)", chosen, ", ".join(f"{n}: {t:.0f} ms" for n, t in times.items()))
    return chosen


def ensure_weights(name: str) -> Path:
    """Path of a checkpoint in the models dir, downloading it on first use."""
    path = models_dir().resolve() / name
    if path.is_file():
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    log.info("Downloading %s (first run only)", name)
    partial = path.with_name(f"{path.name}.{os.getpid()}.part")
    digest = hashlib.sha256()
    try:
        with urllib.request.urlopen(f"{_RELEASE}/{name}", timeout=30) as response, partial.open("wb") as out:
            while chunk := response.read(1 << 20):
                digest.update(chunk)
                out.write(chunk)
        expected = _SHA256.get(name)
        if expected is not None and digest.hexdigest() != expected:
            raise DetectorError(f"The download of {name} is corrupt (checksum mismatch).")
        partial.replace(path)
    except OSError as exc:
        raise DetectorError(
            f"Could not download {name}: {exc}. Connect to the internet once, or copy it to {path.parent}."
        ) from exc
    finally:
        partial.unlink(missing_ok=True)
    return path


def require_clip() -> None:
    try:
        importlib.import_module("clip")
    except ImportError as exc:
        raise DetectorError(
            f"New prompts need the CLIP text encoder once. Run: {CLIP_INSTALL}", retriable=False
        ) from exc

"""Server-side camera enumeration with keys that survive index changes."""

from __future__ import annotations

import hashlib
import logging
import re
import sys
import threading
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

import cv2

from backend.shared.types import CameraInfo

log = logging.getLogger(__name__)

WSL_HINT = "No cameras visible in WSL2; use browser camera mode or a stream URL."

_BACKEND_NAMES = {
    cv2.CAP_V4L2: "V4L2",
    cv2.CAP_MSMF: "MSMF",
    cv2.CAP_DSHOW: "DSHOW",
    cv2.CAP_AVFOUNDATION: "AVFOUNDATION",
}
_PROBE_INDICES = range(6)
_PROBE_TIMEOUT_S = 1.5
_hinted = False


@dataclass(frozen=True, slots=True)
class FoundCamera:
    """What the OS reports about one camera."""

    index: int
    name: str
    path: str | None = None  # how to open or address it; index-based on Linux
    usb_id: str | None = None  # "vid:pid"
    location: str | None = None  # stable physical/driver location, if known
    backend: int = 0


def is_wsl() -> bool:
    try:
        return "microsoft" in Path("/proc/sys/kernel/osrelease").read_text().lower()
    except OSError:
        return False


def _slug(name: str) -> str:
    """The most telling word of a camera name: "HD Pro Webcam C920" → "c920"."""
    words: list[str] = re.findall(r"[a-z0-9]+", name.lower())
    with_digits = [w for w in words if any(c.isdigit() for c in w) and any(c.isalpha() for c in w)]
    return (with_digits or words or ["camera"])[0][:16]


def _identity(cam: FoundCamera) -> str:
    # Never the index, and never /dev/videoN: those are exactly what changes.
    path = None if cam.path and re.fullmatch(r"/dev/video\d+", cam.path) else cam.path
    return cam.usb_id or cam.location or path or ""


def assign_keys(found: Iterable[FoundCamera]) -> list[CameraInfo]:
    """Build ``CameraInfo``s with unique, stable keys, sorted by index."""
    keys: dict[int, str] = {}
    used: set[str] = set()
    # Identical twins (same model, no serial) are told apart by where they're plugged in.
    ordered = sorted(found, key=lambda c: (c.location or c.path or "", c.index))
    for cam in ordered:
        digest = hashlib.sha1(f"{cam.name}|{_identity(cam)}".encode(), usedforsecurity=False).hexdigest()
        base = f"{_slug(cam.name)}-{digest[:4]}"
        key, n = base, 2
        while key in used:
            key, n = f"{base}-{n}", n + 1
        used.add(key)
        keys[cam.index] = key
    return [
        CameraInfo(keys[c.index], c.index, c.name, c.path, _BACKEND_NAMES.get(c.backend, "ANY"))
        for c in sorted(ordered, key=lambda c: c.index)
    ]


def _usb_id(vid: object, pid: object) -> str | None:
    return f"{vid:04x}:{pid:04x}" if isinstance(vid, int) and isinstance(pid, int) else None


def _from_library(backends: tuple[int, ...]) -> list[FoundCamera]:
    from cv2_enumerate_cameras import enumerate_cameras as enumerate_with_library

    for backend in backends:
        found: dict[int, FoundCamera] = {}
        for c in enumerate_with_library(backend):
            index = int(c.index)
            path = str(c.path) if c.path else None
            found[index] = FoundCamera(
                index, str(c.name), path, _usb_id(c.vid, c.pid), _linux_location(path), backend
            )
        if found:
            return list(found.values())
    return []


def _linux_location(path: str | None) -> str | None:
    """The device's place in sysfs (USB port or virtual driver), independent of ``/dev/videoN``."""
    if not path or not path.startswith("/dev/video"):
        return None
    device = Path("/sys/class/video4linux") / Path(path).name / "device"
    return str(device.resolve()) if device.exists() else None


def _from_sysfs() -> list[FoundCamera]:
    found = []
    for node in Path("/sys/class/video4linux").glob("video*"):
        if node.name[5:].isdigit() and Path("/dev", node.name).exists():
            try:
                name = (node / "name").read_text().strip()
            except OSError:
                name = node.name
            path = f"/dev/{node.name}"
            found.append(
                FoundCamera(int(node.name[5:]), name, path, None, _linux_location(path), cv2.CAP_V4L2)
            )
    return found


def _probe() -> list[FoundCamera]:
    """Last resort: try to open indices 0–5, in parallel because a dead index can block for seconds."""
    hits: list[int] = []

    def try_index(index: int) -> None:
        cap = cv2.VideoCapture(index)
        try:
            if cap.isOpened():
                hits.append(index)
        finally:
            cap.release()

    threads = [threading.Thread(target=try_index, args=(i,), daemon=True) for i in _PROBE_INDICES]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(_PROBE_TIMEOUT_S)
    return [FoundCamera(i, f"Camera {i}") for i in sorted(hits)]


def enumerate_cameras(platform: str = sys.platform) -> list[CameraInfo]:
    """List cameras this machine can open. Never raises. Fast, except on systems that need probing."""
    global _hinted
    linux = platform.startswith("linux")
    if linux and not any(Path("/dev").glob("video*")):
        if is_wsl() and not _hinted:
            _hinted = True
            log.info(WSL_HINT)
        return []
    backends = {"win32": (cv2.CAP_MSMF, cv2.CAP_DSHOW), "darwin": (cv2.CAP_AVFOUNDATION,)}.get(
        platform, (cv2.CAP_V4L2,)
    )
    try:
        return assign_keys(_from_library(backends))
    except Exception:
        log.warning("Camera enumeration library failed, falling back", exc_info=True)
    try:
        return assign_keys(_from_sysfs() if linux else _probe())
    except Exception:
        log.exception("Camera enumeration failed")
        return []

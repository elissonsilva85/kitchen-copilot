"""Camera selection helpers: credential masking, zone keys, source resolution (CONTRACT §2.3)."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from pathlib import Path
from urllib.parse import urlsplit

from backend.shared.schemas import CameraSelection, CameraSelectionRequest
from backend.shared.types import CameraInfo, SourceError, SourceSpec

_USERINFO = re.compile(r"(?i)\b(https?|rtsps?)://[^/?#\s@]*@")
# A raw "/", "?" or "#" in the password hides the "@" from the rule above. "user:pass" can be told
# from "host:port" because a port is numeric.
_ODD_USERINFO = re.compile(r"(?i)\b(https?|rtsps?)://[^/?#\s@:]+:(?!\d+(?:[/?#\s]|$))[^\s@]*@")


def mask_credentials(text: str) -> str:
    """``rtsp://user:pass@host`` → ``rtsp://***@host``, anywhere in ``text``."""
    # A raw "@" in the password leaves a tail after the first pass: repeat until stable.
    previous = None
    while previous != text:
        previous = text
        text = _USERINFO.sub(r"\1://\0", text)
        text = _ODD_USERINFO.sub(r"\1://\0", text)
    return text.replace("\0", "***@")


def mask_selection(selection: CameraSelection) -> CameraSelection:
    if selection.url is None:
        return selection
    return selection.model_copy(update={"url": mask_credentials(selection.url)})


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:8]


def zone_key(selection: CameraSelection, device_hash: str | None, cameras: Sequence[CameraInfo]) -> str:
    """The key zones are stored under for this source."""
    match selection.mode:
        case "browser":
            return f"browser-{device_hash or 'default'}"
        case "device":
            if selection.camera_key is not None:
                return selection.camera_key
            by_index = next((c.camera_key for c in cameras if c.index == selection.device_index), None)
            return by_index or f"device-{selection.device_index}"
        case "url":
            parts = urlsplit(selection.url or "")
            return f"url-{_hash(parts.netloc.rpartition('@')[2].lower() + parts.path)}"
        case "file":
            return f"file-{_hash(re.split(r'[\\/]', selection.path or '')[-1])}"
        case "test":
            return "test"


def resolve_request(request: CameraSelectionRequest, current: CameraSelection) -> CameraSelection:
    """Request → full selection. Omitted fields take the contract defaults."""
    selection = CameraSelection.model_validate(request.root.model_dump())
    # A client that sends back the masked URL it was given means "the same camera".
    if selection.url and current.url and selection.url == mask_credentials(current.url):
        selection = selection.model_copy(update={"url": current.url})
    return selection


def resolve_file(path: str, data_dir: Path, allow_absolute: bool) -> Path:
    given = Path(path)
    if given.is_absolute():
        if not allow_absolute:
            raise SourceError(
                "source_invalid", "Absolute paths are only allowed when the server is bound to localhost."
            )
        candidates = [given]
    else:
        root = data_dir.resolve()
        # "data/recordings/x.mp4" is also accepted when the data directory itself is called "data".
        candidates = [
            c for c in ((root / given).resolve(), (root.parent / given).resolve()) if c.is_relative_to(root)
        ]
        if not candidates:
            raise SourceError("source_invalid", "The file must be inside the data directory.")
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise SourceError("source_invalid", f"File not found: {path}")


def to_spec(
    selection: CameraSelection, data_dir: Path, allow_absolute: bool, cameras: Sequence[CameraInfo]
) -> SourceSpec:
    path = selection.path
    if selection.mode == "file":
        path = str(resolve_file(path or "", data_dir, allow_absolute))
    if (
        selection.mode == "device"
        and selection.camera_key is not None
        and all(c.camera_key != selection.camera_key for c in cameras)
    ):
        raise SourceError("source_invalid", f"Unknown camera '{selection.camera_key}'.")
    return SourceSpec(**{**selection.model_dump(), "path": path})

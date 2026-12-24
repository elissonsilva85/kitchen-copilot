"""``SourceSpec`` → ``FrameSource``: the one place that switches on the camera mode."""

from __future__ import annotations

from urllib.parse import urlsplit

from backend.shared.protocols import Clock
from backend.shared.schemas import FILE_EXTENSIONS, URL_SCHEMES
from backend.shared.types import SourceError, SourceSpec
from backend.vision import cameras
from backend.vision.paths import resolve_media_path
from backend.vision.sources.base import FrameSource
from backend.vision.sources.device_source import DeviceSource
from backend.vision.sources.file_source import FileSource
from backend.vision.sources.ingest_source import IngestSource
from backend.vision.sources.pattern_source import PatternSource
from backend.vision.sources.url_source import UrlSource


def _invalid(message: str) -> SourceError:
    return SourceError("source_invalid", message)


def create_source(spec: SourceSpec, clock: Clock) -> FrameSource:
    """Validate ``spec`` and build its source without opening it. Raises ``SourceError("source_invalid")``."""
    if spec.rotation not in (0, 90, 180, 270):
        raise _invalid(f"Rotation must be 0, 90, 180 or 270, not {spec.rotation}.")
    match spec.mode:
        case "browser":
            return IngestSource(clock)
        case "test":
            return PatternSource(spec.width, spec.height, spec.fps)
        case "device":
            return _device(spec)
        case "url":
            return _url(spec)
        case "file":
            return _file(spec)
    raise _invalid(f"Unknown camera mode '{spec.mode}'.")


def _device(spec: SourceSpec) -> FrameSource:
    if (spec.device_index is None) == (spec.camera_key is None):
        raise _invalid("Device mode needs exactly one of device_index or camera_key.")
    if spec.device_index is not None and not 0 <= spec.device_index <= 63:
        raise _invalid("device_index must be between 0 and 63.")
    if spec.camera_key is not None:
        known = [c.camera_key for c in cameras.enumerate_cameras()]
        if spec.camera_key not in known:
            raise _invalid(f"Unknown camera '{spec.camera_key}'. Connected: {', '.join(known) or 'none'}.")
    return DeviceSource(
        device_index=spec.device_index,
        camera_key=spec.camera_key,
        width=spec.width,
        height=spec.height,
        fps=spec.fps,
    )


def _url(spec: SourceSpec) -> FrameSource:
    if not spec.url:
        raise _invalid("URL mode needs a url.")
    if len(spec.url) > 2048 or not spec.url.lower().startswith(URL_SCHEMES):
        raise _invalid(f"The URL must start with one of {', '.join(URL_SCHEMES)}.")
    try:
        parts = urlsplit(spec.url)
        valid = bool(parts.hostname) and parts.port != 0  # .port raises when it isn't a number
    except ValueError:
        valid = False
    if not valid:
        raise _invalid("The URL has no valid host.")
    return UrlSource(spec.url)


def _file(spec: SourceSpec) -> FrameSource:
    if not spec.path:
        raise _invalid("File mode needs a path.")
    if not spec.path.lower().endswith(FILE_EXTENSIONS):
        raise _invalid(f"The file must be one of {', '.join(FILE_EXTENSIONS)}.")
    path = resolve_media_path(spec.path)
    if path is None:
        raise _invalid(f"Video file not found: {spec.path}")
    return FileSource(path, loop=spec.loop, realtime=spec.realtime)

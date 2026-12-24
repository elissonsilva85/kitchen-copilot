"""``FrameSource``: the blocking interface the capture thread reads from."""

from __future__ import annotations

import threading
from abc import ABC, abstractmethod
from dataclasses import dataclass

from backend.vision.detectors.base import RawDetection
from backend.vision.frame_buffer import Image


@dataclass(frozen=True, slots=True)
class SourceFrame:
    """A captured frame, before orientation. Timestamps default to "now" in the capture thread."""

    image: Image
    mono_ms: int | None = None
    wall_ms: int | None = None
    media_ms: int | None = None
    truth: tuple[RawDetection, ...] = ()


class SourceOpenError(Exception):
    """``open()`` failed. The message reaches the UI, so it must never contain credentials."""

    def __init__(self, message: str, *, retriable: bool = True) -> None:
        super().__init__(message)
        self.retriable = retriable


class SourceReadError(Exception):
    """The connection was lost; the capture thread reopens the source with backoff."""


class EndOfStream(Exception):
    """A non-looping file ended."""


class FrameSource(ABC):
    """Used by one capture thread. Only :meth:`cancel` may be called from another thread."""

    #: Shown in the UI. Never contains credentials.
    label: str = ""
    #: Stable key of a physical camera (device mode only), known at the latest after ``open()``.
    camera_key: str | None = None
    #: The source waits for each frame to be processed, so silence isn't a lost signal.
    lossless: bool = False
    #: Without a frame for this long the camera counts as ``no_signal``.
    stall_timeout_s: float = 2.0
    #: What to tell the user in that case.
    stall_message: str = "No frames received from the camera."

    def __init__(self) -> None:
        self.cancelled = threading.Event()

    @abstractmethod
    def open(self) -> None:
        """Connect. Raises :class:`SourceOpenError`."""

    @abstractmethod
    def read(self) -> SourceFrame | None:
        """Next frame, or ``None`` if none arrived yet.

        Raises :class:`SourceReadError` when the source must be reopened, :class:`EndOfStream` at the end.
        """

    def close(self) -> None:  # noqa: B027 - optional hook
        """Release resources. Must be safe to call twice and after a failed ``open()``."""

    def cancel(self) -> None:
        """Make a blocked ``read()`` return soon (thread-safe)."""
        self.cancelled.set()

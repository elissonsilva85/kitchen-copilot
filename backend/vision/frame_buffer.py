"""``LatestFrame``: a one-slot, latest-wins frame buffer between capture and its consumers.

Capture never queues. Each consumer remembers the last ``frame_id`` it saw and asks for something
newer, so a slow consumer skips frames instead of building up latency.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

from backend.vision.detectors.base import RawDetection

Image = npt.NDArray[np.uint8]  # H x W x 3, BGR, treated as read-only once published


@dataclass(frozen=True, slots=True)
class Frame:
    """One oriented frame."""

    frame_id: int  # strictly increasing for the lifetime of the pipeline, across source changes
    generation: int  # which ``select_source`` call it belongs to
    image: Image
    mono_ms: int
    wall_ms: int
    media_ms: int | None = None  # video time; set only when replaying faster/slower than real time
    truth: tuple[RawDetection, ...] = ()  # ground truth from the synthetic source

    @property
    def width(self) -> int:
        return int(self.image.shape[1])

    @property
    def height(self) -> int:
        return int(self.image.shape[0])

    @property
    def track_ms(self) -> int:
        """Time base for tracking: video time when replaying, capture time otherwise."""
        return self.mono_ms if self.media_ms is None else self.media_ms


class LatestFrame:
    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._frame: Frame | None = None
        self._last_id = 0
        self._consumed_id = 0
        self._generation = 0

    @property
    def generation(self) -> int:
        return self._generation

    def begin_generation(self) -> int:
        """Start a new source: drops the current frame and rejects late frames of older sources."""
        with self._cond:
            self._generation += 1
            self._frame = None
            self._cond.notify_all()
            return self._generation

    def put(
        self,
        image: Image,
        *,
        generation: int,
        mono_ms: int,
        wall_ms: int,
        media_ms: int | None = None,
        truth: tuple[RawDetection, ...] = (),
    ) -> Frame | None:
        """Publish a frame, overwriting the previous one. ``None`` if the source was replaced."""
        with self._cond:
            if generation != self._generation:
                return None
            self._last_id += 1
            self._frame = Frame(self._last_id, generation, image, mono_ms, wall_ms, media_ms, truth)
            self._cond.notify_all()
            return self._frame

    def latest(self) -> Frame | None:
        with self._cond:
            return self._frame

    def get_newer_than(self, frame_id: int, timeout: float) -> Frame | None:
        """Block until a frame newer than ``frame_id`` exists, or return ``None`` on timeout/``wake``."""
        with self._cond:
            if self._frame is None or self._frame.frame_id <= frame_id:
                self._cond.wait(timeout)
            if self._frame is not None and self._frame.frame_id > frame_id:
                return self._frame
            return None

    def mark_consumed(self, frame_id: int) -> None:
        with self._cond:
            self._consumed_id = max(self._consumed_id, frame_id)
            self._cond.notify_all()

    def wait_consumed(self, frame_id: int, cancelled: threading.Event, timeout: float = 60.0) -> bool:
        """Back-pressure for lossless replay: wait until inference has processed ``frame_id``."""
        deadline = time.monotonic() + timeout
        with self._cond:
            while self._consumed_id < frame_id:
                left = deadline - time.monotonic()
                if cancelled.is_set() or left <= 0:
                    return False
                self._cond.wait(min(left, 0.1))
            return True

    def wake(self) -> None:
        """Release blocked readers (used on shutdown)."""
        with self._cond:
            self._cond.notify_all()

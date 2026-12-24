"""``mode=browser`` (the primary mode): JPEG frames pushed by the frontend over ``/ws/ingest``.

``push`` runs on the event loop, so it only validates the header and drops the bytes into a one-slot
mailbox. The full decode happens on the capture thread.
"""

from __future__ import annotations

import logging
import threading
from typing import cast

import cv2
import numpy as np

from backend.shared.protocols import Clock
from backend.vision.frame_buffer import Image
from backend.vision.sources.base import FrameSource, SourceFrame

log = logging.getLogger(__name__)

MAX_JPEG_BYTES = 4 * 1024 * 1024
MAX_PIXELS = 4096 * 4096
_READ_TIMEOUT_S = 0.25


def jpeg_size(data: bytes) -> tuple[int, int] | None:
    """``(width, height)`` from the JPEG header, or ``None`` if this isn't a complete JPEG.

    Takes microseconds. Catches the realistic failures (truncated upload, wrong format, absurd
    dimensions) without decoding.
    """
    if len(data) < 4 or data[:2] != b"\xff\xd8" or b"\xff\xd9" not in data[-64:]:
        return None
    pos = 2
    while pos + 4 <= len(data):
        if data[pos] != 0xFF:
            return None
        marker = data[pos + 1]
        if marker == 0xFF:  # fill byte
            pos += 1
            continue
        if marker in (0x01, *range(0xD0, 0xD9)):  # markers without a payload
            pos += 2
            continue
        length = int.from_bytes(data[pos + 2 : pos + 4], "big")
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):  # start of frame
            if pos + 9 > len(data):
                return None
            height = int.from_bytes(data[pos + 5 : pos + 7], "big")
            width = int.from_bytes(data[pos + 7 : pos + 9], "big")
            return (width, height) if width and height else None
        if marker == 0xDA or length < 2:  # scan data before any frame header
            return None
        pos += 2 + length
    return None


class IngestSource(FrameSource):
    label = "Browser camera"
    stall_message = "No frames from the browser (is the tab hidden or closed?)."

    def __init__(self, clock: Clock) -> None:
        super().__init__()
        self._clock = clock
        self._cond = threading.Condition()
        self._mailbox: tuple[bytes, int, int] | None = None  # jpeg, arrival mono/wall ms
        self.decode_errors = 0

    def open(self) -> None:
        """Nothing to connect: the browser comes to us."""

    def push(self, jpeg: bytes) -> bool:
        """Latest wins: an unread frame is overwritten. ``False`` if the frame is unusable."""
        if len(jpeg) > MAX_JPEG_BYTES or self.cancelled.is_set():
            return False
        size = jpeg_size(jpeg)
        if size is None or size[0] * size[1] > MAX_PIXELS:
            return False
        with self._cond:
            # Arrival time, because the client's clock may be off by any amount.
            self._mailbox = (bytes(jpeg), self._clock.mono_ms(), self._clock.wall_ms())
            self._cond.notify()
        return True

    def read(self) -> SourceFrame | None:
        with self._cond:
            if self._mailbox is None and not self.cancelled.is_set():
                self._cond.wait(_READ_TIMEOUT_S)
            item, self._mailbox = self._mailbox, None
        if item is None:
            return None
        jpeg, mono_ms, wall_ms = item
        # The browser already applied its own orientation; ours comes from the camera selection.
        flags = cv2.IMREAD_COLOR | cv2.IMREAD_IGNORE_ORIENTATION
        try:
            image = cv2.imdecode(np.frombuffer(jpeg, dtype=np.uint8), flags)
        except cv2.error:
            image = None
        if image is None:
            self.decode_errors += 1
            if self.decode_errors in (1, 10) or self.decode_errors % 100 == 0:
                log.warning("Discarded an undecodable browser frame (%d so far)", self.decode_errors)
            return None
        return SourceFrame(cast(Image, image), mono_ms=mono_ms, wall_ms=wall_ms)

    def cancel(self) -> None:
        super().cancel()
        with self._cond:
            self._cond.notify_all()

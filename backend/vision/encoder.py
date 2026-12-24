"""JPEG encoding for the MJPEG stream: lazy (only while someone watches) and shared by all clients."""

from __future__ import annotations

import asyncio
import threading
import time
from collections import deque

import cv2

from backend.shared.types import SourceError
from backend.vision.frame_buffer import Frame, LatestFrame
from backend.vision.metrics import FpsMeter

IDLE_AFTER_S = 2.0


class JpegEncoder:
    """``offer`` runs on the capture thread. The other public methods run on the event loop."""

    def __init__(self, buffer: LatestFrame, *, quality: int, max_side: int) -> None:
        self._buffer = buffer
        self._quality, self._max_side = quality, max_side
        self._encode_lock = threading.Lock()
        self._cached: tuple[int, bytes] | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._waiters: set[asyncio.Future[None]] = set()
        self._last_request = -IDLE_AFTER_S
        self._fps = FpsMeter()
        self._deliveries: deque[tuple[float, int]] = deque()  # (time, frame_id)
        self.encoded_count = 0

    def configure(self, *, quality: int, max_side: int) -> None:
        self._quality, self._max_side = quality, max_side

    def attach(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def detach(self) -> None:
        """Stop serving: pending ``next`` calls fail with ``SourceError`` instead of hanging."""
        self._loop = None
        self._wake()

    # ------------------------------------------------------------------ capture thread

    def offer(self, frame: Frame) -> None:
        """Encode a new frame if anyone wants it, and wake the waiting clients."""
        if not self._waiters and time.monotonic() - self._last_request > IDLE_AFTER_S:
            return
        self._encode(frame)
        self._fps.tick()
        loop = self._loop
        if loop is not None:
            try:
                loop.call_soon_threadsafe(self._wake)
            except RuntimeError:  # the loop closed while we were encoding
                self._loop = None

    # ------------------------------------------------------------------ event loop

    def latest(self) -> tuple[int, bytes] | None:
        """The newest frame as JPEG. Encodes inline (a few ms) if the stream hasn't done so already."""
        self._last_request = time.monotonic()
        frame = self._buffer.latest()
        return self._encode(frame) if frame is not None else None

    async def next(self, after_frame_id: int) -> tuple[int, bytes]:
        loop = asyncio.get_running_loop()
        while True:
            if self._loop is None:
                raise SourceError("vision_unavailable", "The vision pipeline is stopped.")
            self._last_request = time.monotonic()
            frame = self._buffer.latest()
            if frame is not None and frame.frame_id > after_frame_id:
                encoded = self._current(frame) or await asyncio.to_thread(self._encode, frame)
                self._deliveries.append((time.monotonic(), encoded[0]))
                return encoded
            # A frame published after latest() above is offered after our request time was set, so it's
            # encoded, and its wake-up can only run on this loop once we await.
            waiter: asyncio.Future[None] = loop.create_future()
            self._waiters.add(waiter)
            try:
                await waiter
            finally:
                self._waiters.discard(waiter)

    def _wake(self) -> None:
        for waiter in list(self._waiters):
            if not waiter.done():
                waiter.set_result(None)

    def stats(self) -> tuple[float, int]:
        """``(fps, clients)``. The protocol doesn't identify clients, but each one receives a frame at
        most once, so the most deliveries of any recent frame is the number of clients."""
        now = time.monotonic()
        while self._deliveries and now - self._deliveries[0][0] > IDLE_AFTER_S:
            self._deliveries.popleft()
        counts: dict[int, int] = {}
        for _, frame_id in self._deliveries:
            counts[frame_id] = counts.get(frame_id, 0) + 1
        return round(self._fps.fps(now), 1), max(counts.values(), default=0)

    # ------------------------------------------------------------------ shared

    def _current(self, frame: Frame) -> tuple[int, bytes] | None:
        cached = self._cached
        return cached if cached is not None and cached[0] == frame.frame_id else None

    def _encode(self, frame: Frame) -> tuple[int, bytes]:
        with self._encode_lock:
            cached = self._current(frame)
            if cached is not None:
                return cached
            image = frame.image
            scale = self._max_side / max(frame.width, frame.height)
            if scale < 1:
                size = (max(1, round(frame.width * scale)), max(1, round(frame.height * scale)))
                resized = cv2.resize(image, size, interpolation=cv2.INTER_AREA)
                ok, data = cv2.imencode(".jpg", resized, [cv2.IMWRITE_JPEG_QUALITY, self._quality])
            else:
                ok, data = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, self._quality])
            if not ok:
                raise RuntimeError("JPEG encoding failed")
            encoded = (frame.frame_id, data.tobytes())
            if self._cached is None or self._cached[0] < frame.frame_id:
                self._cached = encoded
            self.encoded_count += 1
            return encoded

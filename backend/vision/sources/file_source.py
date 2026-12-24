"""``mode=file``: replay a recorded video, either live-like or losslessly."""

from __future__ import annotations

import time
from pathlib import Path

import cv2

from backend.vision.sources.base import EndOfStream, SourceFrame, SourceOpenError
from backend.vision.sources.opencv import OpenCvSource

_MAX_LAG_S = 0.5


class FileSource(OpenCvSource):
    """``realtime=True`` paces frames by their timestamps, dropping none but resyncing when it falls behind.

    ``realtime=False`` is for evaluation: every frame is processed, however long that takes, and
    tracking runs on video time (``media_ms``).
    """

    def __init__(self, path: Path, *, loop: bool, realtime: bool) -> None:
        super().__init__()
        self._path, self._loop, self._realtime = path, loop, realtime
        self.lossless = not realtime
        self.label = path.name
        self._period_s = 1 / 30
        self._index = 0  # frames read in this pass
        self._pts_s = 0.0
        self._loop_offset_s = 0.0  # keeps media time monotonic across loops
        self._epoch = 0.0  # monotonic time of media time 0

    def open(self) -> None:
        self._open_capture()
        self._loop_offset_s = 0.0
        self._epoch = time.monotonic()

    def _open_capture(self) -> None:
        self.close()
        cap = cv2.VideoCapture(str(self._path), cv2.CAP_FFMPEG)
        self._cap = cap
        if not cap.isOpened():
            self.close()
            raise SourceOpenError(f"Could not read video file {self.label}", retriable=False)
        fps = cap.get(cv2.CAP_PROP_FPS)
        self._period_s = 1 / fps if 1 <= fps <= 240 else 1 / 30
        self._index = 0

    def read(self) -> SourceFrame | None:
        image = self._grab()
        if image is None:
            if self._index == 0:
                raise SourceOpenError(f"No video frames in {self.label}", retriable=False)
            if not self._loop:
                raise EndOfStream
            self._loop_offset_s += self._pts_s + self._period_s
            self._open_capture()
            image = self._grab()
            if image is None:
                raise EndOfStream
        self._pts_s = self._timestamp()
        self._index += 1
        media_s = self._loop_offset_s + self._pts_s
        if not self._realtime:
            return SourceFrame(image, media_ms=round(media_s * 1000))
        delay = self._epoch + media_s - time.monotonic()
        if delay > 0:
            if self.cancelled.wait(delay):
                return None
        elif delay < -_MAX_LAG_S:
            self._epoch -= delay  # decoding can't keep up: slow down instead of racing to catch up
        return SourceFrame(image)

    def _timestamp(self) -> float:
        """Seconds into the file. Variable-rate phone videos need the real PTS; it's 0 when unknown."""
        assert self._cap is not None
        pts = self._cap.get(cv2.CAP_PROP_POS_MSEC) / 1000
        if self._index == 0:
            return max(0.0, pts)
        return pts if pts > self._pts_s else self._pts_s + self._period_s

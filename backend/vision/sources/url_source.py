"""``mode=url``: network streams (HTTP MJPEG or RTSP) through OpenCV's FFmpeg backend.

The capture thread reads as fast as frames arrive and publishes into the one-slot ``LatestFrame``,
so stream buffering can't build up latency.
"""

from __future__ import annotations

import os
import re
from urllib.parse import urlsplit

import cv2

from backend.vision.sources.base import SourceFrame, SourceOpenError, SourceReadError
from backend.vision.sources.opencv import OpenCvSource

OPEN_TIMEOUT_MS = 5000
READ_TIMEOUT_MS = 5000
_FFMPEG_OPTIONS = "OPENCV_FFMPEG_CAPTURE_OPTIONS"

_USERINFO = re.compile(r"(?<=://)[^/?#]*@")
_SECRET_QUERY = re.compile(
    r"(?i)([?&;][^=&;#]*(?:pass|pwd|token|secret|auth|key|user|login)[^=&;#]*=)[^&;#]*"
)


def mask_url(url: str) -> str:
    """Hide credentials: ``rtsp://user:pass@host`` → ``rtsp://***@host``, ``?token=x`` → ``?token=***``."""
    return _SECRET_QUERY.sub(r"\1***", _USERINFO.sub("***@", url))


class UrlSource(OpenCvSource):
    def __init__(self, url: str) -> None:
        super().__init__()
        self._url = url
        self.label = mask_url(url)

    def open(self) -> None:
        if urlsplit(self._url).scheme.lower() in ("rtsp", "rtsps"):
            # TCP avoids the smeared frames that UDP packet loss causes over Wi-Fi. The variable is read by
            # OpenCV when a capture opens; an existing value (set by the user) wins.
            os.environ.setdefault(_FFMPEG_OPTIONS, "rtsp_transport;tcp")
        cap = cv2.VideoCapture(
            self._url,
            cv2.CAP_FFMPEG,
            [
                cv2.CAP_PROP_OPEN_TIMEOUT_MSEC,
                OPEN_TIMEOUT_MS,
                cv2.CAP_PROP_READ_TIMEOUT_MSEC,
                READ_TIMEOUT_MS,
            ],
        )
        self._cap = cap
        if not cap.isOpened():
            self.close()
            raise SourceOpenError(f"Could not open {self.label}")
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)

    def read(self) -> SourceFrame | None:
        image = self._grab()
        if image is None:
            raise SourceReadError(f"The stream stopped: {self.label}")
        return SourceFrame(image)

"""Shared ``cv2.VideoCapture`` plumbing for the device, URL and file sources."""

from __future__ import annotations

from typing import cast

import cv2

from backend.vision.frame_buffer import Image
from backend.vision.sources.base import FrameSource


class OpenCvSource(FrameSource):
    def __init__(self) -> None:
        super().__init__()
        self._cap: cv2.VideoCapture | None = None

    def _grab(self) -> Image | None:
        """Read one frame; ``None`` on failure."""
        if self._cap is None:
            return None
        ok, image = self._cap.read()
        if not ok or image is None or image.size == 0:
            return None
        if image.ndim == 2:  # some infrared/mono cameras
            image = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
        return cast(Image, image)

    def close(self) -> None:
        cap, self._cap = self._cap, None
        if cap is not None:
            cap.release()  # matters on Windows, where the camera stays locked otherwise

"""``mode=device``: a camera attached to the backend's machine, by index or stable key."""

from __future__ import annotations

import sys

import cv2

from backend.shared.types import CameraInfo
from backend.vision import cameras
from backend.vision.frame_buffer import Image
from backend.vision.sources.base import SourceFrame, SourceOpenError, SourceReadError
from backend.vision.sources.opencv import OpenCvSource


def capture_backends(platform: str = sys.platform) -> tuple[int, ...]:
    """OpenCV backends to try, best first."""
    if platform.startswith("linux"):
        return (cv2.CAP_V4L2,)
    if platform == "win32":
        return (cv2.CAP_MSMF, cv2.CAP_DSHOW)
    if platform == "darwin":
        return (cv2.CAP_AVFOUNDATION,)
    return (cv2.CAP_ANY,)


class DeviceSource(OpenCvSource):
    def __init__(
        self, *, device_index: int | None, camera_key: str | None, width: int, height: int, fps: int
    ) -> None:
        super().__init__()
        self._index, self.camera_key = device_index, camera_key
        self._wanted = (width, height, fps)
        self._first: Image | None = None
        self.label = f"Camera {device_index}" if camera_key is None else camera_key

    def open(self) -> None:
        # Resolved on every (re)open: indices reshuffle when cameras come and go, keys don't.
        info = self._resolve()
        index = info.index if info is not None and info.index is not None else self._index
        if index is None:
            raise SourceOpenError(f"Camera '{self.camera_key}' is not connected.")
        if info is not None:
            self.camera_key, self.label = info.camera_key, info.name
        for backend in capture_backends():
            if self.cancelled.is_set():
                return
            if self._try_open(index, backend):
                return
        hint = f" {cameras.WSL_HINT}" if cameras.is_wsl() else ""
        raise SourceOpenError(f"Could not open camera {index}.{hint}")

    def _resolve(self) -> CameraInfo | None:
        found = cameras.enumerate_cameras()
        if self._index is not None:
            return next((c for c in found if c.index == self._index), None)
        return next((c for c in found if c.camera_key == self.camera_key), None)

    def _try_open(self, index: int, backend: int) -> bool:
        cap = cv2.VideoCapture(index, backend)
        self._cap = cap
        if not cap.isOpened():
            self.close()
            return False
        width, height, fps = self._wanted
        # MJPG must come before the size: many USB cameras only offer 720p30 compressed, and drop to
        # 5–10 FPS with raw YUYV.
        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter.fourcc(*"MJPG"))
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
        cap.set(cv2.CAP_PROP_FPS, fps)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        self._first = self._grab()  # "opened" means nothing until a frame arrives
        if self._first is None:
            self.close()
            return False
        return True

    def read(self) -> SourceFrame | None:
        image, self._first = self._first, None
        if image is None:
            image = self._grab()
        if image is None:
            raise SourceReadError("The camera stopped sending frames (unplugged or asleep?).")
        return SourceFrame(image)

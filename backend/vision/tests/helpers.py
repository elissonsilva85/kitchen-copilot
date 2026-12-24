"""Test doubles and builders."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Iterable

import numpy as np

from backend.shared.schemas import DetectionSettings
from backend.shared.types import BBox, Role, VisionConfig
from backend.vision.detectors.base import RawDetection
from backend.vision.frame_buffer import Image
from backend.vision.sources.base import FrameSource, SourceFrame


class SystemClock:
    def mono_ms(self) -> int:
        return time.monotonic_ns() // 1_000_000

    def wall_ms(self) -> int:
        return time.time_ns() // 1_000_000


def raw(
    x: float,
    y: float,
    w: float = 0.1,
    h: float = 0.1,
    score: float = 0.8,
    label: str = "steak",
    role: Role = "target",
) -> RawDetection:
    return RawDetection(BBox(x, y, w, h), score, label, role)


def blank(width: int = 64, height: int = 48, value: int = 90) -> Image:
    return np.full((height, width, 3), value, np.uint8)


def config(**detection: object) -> VisionConfig:
    return VisionConfig(detection=DetectionSettings.model_validate(detection))


class ScriptedSource(FrameSource):
    """Runs one list of steps per ``open()``. A step is an exception to raise or a frame/None to return."""

    label = "scripted"

    def __init__(self, *sessions: Iterable[object], open_errors: Iterable[Exception | None] = ()) -> None:
        super().__init__()
        self._sessions = [list(s) for s in sessions]
        self._open_errors = list(open_errors)
        self._steps: list[object] = []
        self.opened = 0
        self.closed = 0

    def open(self) -> None:
        self.opened += 1
        error = self._open_errors.pop(0) if self._open_errors else None
        if error is not None:
            raise error
        self._steps = self._sessions.pop(0) if self._sessions else []

    def read(self) -> SourceFrame | None:
        step = self._steps.pop(0) if self._steps else None
        if isinstance(step, Exception):
            raise step
        if step is None:
            self.cancelled.wait(0.01)
            return None
        assert isinstance(step, SourceFrame)
        return step

    def close(self) -> None:
        self.closed += 1


def wait_until(condition: Callable[[], object], timeout: float = 3.0) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "condition not met in time"
        time.sleep(0.005)


async def eventually(condition: Callable[[], object], within: float = 3.0) -> None:
    deadline = time.monotonic() + within
    while not condition():
        assert time.monotonic() < deadline, "condition not met in time"
        await asyncio.sleep(0.005)

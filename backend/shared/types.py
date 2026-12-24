"""Internal (in-process) types shared by ``backend.vision`` and ``backend.core``.

These lock the vision ↔ core boundary (CONTRACT §4.1). FROZEN after Phase 1.
All geometry is normalized to [0, 1] in the oriented frame, using the same x/y/w/h
convention as the wire ``BBox``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from backend.shared.schemas import CameraMode, CameraStatus, DetectionSettings, InferenceStatus, StreamStatus

Role = Literal["target", "occluder", "distractor"]


@dataclass(frozen=True, slots=True)
class BBox:
    """Normalized box: top-left (x, y) + size (w, h)."""

    x: float
    y: float
    w: float
    h: float

    @property
    def x2(self) -> float:
        return self.x + self.w

    @property
    def y2(self) -> float:
        return self.y + self.h

    @property
    def center(self) -> tuple[float, float]:
        return (self.x + self.w / 2.0, self.y + self.h / 2.0)

    @property
    def area(self) -> float:
        return max(0.0, self.w) * max(0.0, self.h)

    @property
    def xyxy(self) -> tuple[float, float, float, float]:
        return (self.x, self.y, self.x2, self.y2)

    def intersection(self, other: BBox) -> float:
        iw = min(self.x2, other.x2) - max(self.x, other.x)
        ih = min(self.y2, other.y2) - max(self.y, other.y)
        return iw * ih if iw > 0 and ih > 0 else 0.0

    def iou(self, other: BBox) -> float:
        inter = self.intersection(other)
        union = self.area + other.area - inter
        return inter / union if union > 0 else 0.0

    def clamp(self) -> BBox:
        """Clip into [0, 1]; keeps a tiny positive size so the box stays valid."""
        x1, y1 = min(max(self.x, 0.0), 1.0), min(max(self.y, 0.0), 1.0)
        x2, y2 = min(max(self.x2, 0.0), 1.0), min(max(self.y2, 0.0), 1.0)
        return BBox(x1, y1, max(x2 - x1, 1e-6), max(y2 - y1, 1e-6))

    @classmethod
    def from_xyxy(cls, x1: float, y1: float, x2: float, y2: float) -> BBox:
        return cls(x1, y1, x2 - x1, y2 - y1)


@dataclass(frozen=True, slots=True)
class Appearance:
    """Cheap appearance descriptor of a box's inner 60%."""

    mean_lab: tuple[float, float, float]  # OpenCV L*a*b* scale (0..255)
    brown_score: float  # 0..1 heuristic "seared-ness"


@dataclass(frozen=True, slots=True)
class Detection:
    bbox: BBox
    score: float
    label: str  # the prompt text that matched
    role: Role
    track_id: int | None  # set for tracked targets; None for occluders/distractors
    appearance: Appearance | None


@dataclass(frozen=True, slots=True)
class FrameQuality:
    blur: float  # Laplacian variance at 320 px (higher = sharper)
    brightness: float  # mean gray 0..255
    global_motion: float  # mean abs diff vs previous inference frame, 0..255
    degraded: bool
    reasons: tuple[str, ...]  # subset of schemas.SceneReason


@dataclass(frozen=True, slots=True)
class DetectionFrame:
    frame_id: int
    captured_mono_ms: int
    captured_wall_ms: int
    width: int  # informational only
    height: int  # informational only
    targets: tuple[Detection, ...]  # filtered + tracked (confirmed tracks only)
    occluders: tuple[Detection, ...]
    quality: FrameQuality
    inference_ms: int


@dataclass(frozen=True, slots=True)
class CameraInfo:
    camera_key: str
    index: int | None
    name: str
    path: str | None
    backend: str


@dataclass(frozen=True, slots=True)
class SourceSpec:
    """A ``CameraSelection`` with defaults resolved (what vision actually opens)."""

    mode: CameraMode
    device_index: int | None = None
    camera_key: str | None = None
    url: str | None = None
    path: str | None = None
    width: int = 1280
    height: int = 720
    fps: int = 30
    rotation: Literal[0, 90, 180, 270] = 0
    mirror: bool = False
    loop: bool = True
    realtime: bool = True


@dataclass(frozen=True, slots=True)
class VisionConfig:
    detection: DetectionSettings
    tracker_buffer_s: float = 5.0
    jpeg_quality: int = 75
    stream_max_side: int = 1280


@dataclass(frozen=True, slots=True)
class VisionStatus:
    camera: CameraStatus
    inference: InferenceStatus
    stream: StreamStatus


class SourceError(Exception):
    """Raised by ``VisionPipeline.select_source`` for an invalid or unopenable source."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message

"""Detector interface and prompt handling (no OpenCV/torch imports here)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from backend.shared.schemas import DetectionSettings, InferenceDevice
from backend.shared.types import BBox, Role

if TYPE_CHECKING:
    from backend.vision.frame_buffer import Frame


@dataclass(frozen=True, slots=True)
class RawDetection:
    """An unfiltered, untracked detector output (normalized box)."""

    bbox: BBox
    score: float
    label: str
    role: Role


class DetectorError(Exception):
    """A detector can't be built or run. ``retriable`` = may heal by itself (e.g. a failed download)."""

    def __init__(self, message: str, *, retriable: bool = True) -> None:
        super().__init__(message)
        self.retriable = retriable


@dataclass(frozen=True, slots=True)
class PromptSet:
    """Prompts in class-index order, each with its role."""

    texts: tuple[str, ...]
    roles: tuple[Role, ...]

    @classmethod
    def from_settings(cls, detection: DetectionSettings) -> PromptSet:
        """Strip and de-duplicate prompts (first role wins). Raises ``DetectorError`` with no target left."""
        groups: tuple[tuple[Role, list[str]], ...] = (
            ("target", detection.target_prompts),
            ("occluder", detection.occluder_prompts),
            ("distractor", detection.distractor_prompts),
        )
        seen: dict[str, tuple[str, Role]] = {}
        for role, prompts in groups:
            for prompt in prompts:
                text = " ".join(prompt.split())
                if text:
                    seen.setdefault(text.lower(), (text, role))
        if not any(role == "target" for _, role in seen.values()):
            raise DetectorError("No valid target prompt (all are blank).", retriable=False)
        return cls(tuple(t for t, _ in seen.values()), tuple(r for _, r in seen.values()))

    def of_role(self, role: Role) -> tuple[str, ...]:
        return tuple(t for t, r in zip(self.texts, self.roles, strict=True) if r == role)


class Detector(Protocol):
    """A ready-to-run detector for one fixed prompt set. Called from the inference thread only."""

    @property
    def name(self) -> str: ...

    @property
    def device(self) -> InferenceDevice: ...

    def detect(self, frame: Frame, *, imgsz: int, conf: float) -> list[RawDetection]: ...


#: Builds a detector for a prompt set. May take long (weights, embeddings); runs on a background thread.
DetectorFactory = Callable[[PromptSet], Detector]

"""Model-free detectors for tests, CI and the ``test`` source."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING

from backend.shared.schemas import InferenceDevice
from backend.vision.detectors.base import DetectorFactory, PromptSet, RawDetection

if TYPE_CHECKING:
    from backend.vision.frame_buffer import Frame

Script = Sequence[Sequence[RawDetection]] | Callable[["Frame"], Sequence[RawDetection]]


class _Fake:
    name = "fake"
    device: InferenceDevice = "cpu"


class EmptyDetector(_Fake):
    """Never detects anything."""

    name = "fake-empty"

    def detect(self, frame: Frame, *, imgsz: int, conf: float) -> list[RawDetection]:
        return []


class ScriptedDetector(_Fake):
    """Plays back a list (one entry per call, the last one repeats) or calls a function."""

    name = "fake-scripted"

    def __init__(self, script: Script) -> None:
        self._script = script
        self._calls = 0

    def detect(self, frame: Frame, *, imgsz: int, conf: float) -> list[RawDetection]:
        if callable(self._script):
            dets = self._script(frame)
        else:
            dets = self._script[min(self._calls, len(self._script) - 1)] if self._script else ()
        self._calls += 1
        return [d for d in dets if d.score >= conf]


class OracleDetector(_Fake):
    """Returns the synthetic source's ground truth, labelled with the configured prompts."""

    name = "fake-oracle"

    def __init__(self, prompts: PromptSet) -> None:
        self._labels = {role: prompts.of_role(role) for role in prompts.roles}

    def detect(self, frame: Frame, *, imgsz: int, conf: float) -> list[RawDetection]:
        out = []
        for truth in frame.truth:
            labels = self._labels.get(truth.role)
            if labels and truth.score >= conf:
                label = truth.label if truth.label in labels else labels[0]
                out.append(RawDetection(truth.bbox, truth.score, label, truth.role))
        return out


def empty_factory(prompts: PromptSet) -> EmptyDetector:
    return EmptyDetector()


def oracle_factory(prompts: PromptSet) -> OracleDetector:
    return OracleDetector(prompts)


def scripted_factory(script: Script) -> DetectorFactory:
    return lambda prompts: ScriptedDetector(script)

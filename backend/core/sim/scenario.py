"""Scenario DSL (YAML) → timeline of ``DetectionFrame``s.

A scenario is a pure function of time: the same file and frame rate always produce the same frames.
Times are seconds from the start, boxes are normalized ``[x, y, w, h]``.
"""

from __future__ import annotations

import random
from itertools import pairwise
from pathlib import Path
from typing import Annotated

import yaml
from pydantic import BaseModel, ConfigDict, Field

from backend.shared.schemas import OccluderKind, PolygonShape, SceneReason, Zone, ZoneConfig
from backend.shared.types import Appearance, BBox, Detection, DetectionFrame, FrameQuality

SCENARIOS_DIR = Path(__file__).parent / "scenarios"
WIDTH, HEIGHT = 1280, 720
#: The simulated tracker forgets an object after this gap and gives it a new ID, like ByteTrack.
TRACKER_BUFFER_S = 5.0

Box = tuple[float, float, float, float]
_RAW_LAB, _SEARED_LAB = (120.0, 165.0, 145.0), (70.0, 145.0, 150.0)


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Keyframe(_Model):
    t: float
    bbox: Box


class Span(_Model):
    t: float
    dur: float

    def active(self, t: float) -> bool:
        return self.t <= t < self.t + self.dur


class Dropout(Span):
    """The object isn't detected. With a ``cause``, that occluder is detected over it."""

    cause: OccluderKind | None = None
    keep_track: bool = False  # the tracker keeps the ID, however long the gap


class Look(_Model):
    t: float
    brown: Annotated[float, Field(ge=0, le=1)]


class SimObject(_Model):
    id: str
    keyframes: Annotated[list[Keyframe], Field(min_length=1)]
    until: float | None = None  # leaves the frame
    dropouts: list[Dropout] = []
    appearance: list[Look] = []
    id_switch_at: list[float] = []

    def bbox(self, t: float) -> BBox | None:
        frames = self.keyframes
        if t < frames[0].t or (self.until is not None and t >= self.until):
            return None
        for a, b in pairwise(frames):
            if a.t <= t < b.t:
                k = (t - a.t) / (b.t - a.t)
                return BBox(*(p + (q - p) * k for p, q in zip(a.bbox, b.bbox, strict=True)))
        return BBox(*frames[-1].bbox)

    def dropout(self, t: float) -> Dropout | None:
        return next((d for d in self.dropouts if d.active(t)), None)

    def track_generation(self, t: float) -> int:
        """How many times the tracker has given this object a new ID so far."""
        lost = [d.t + d.dur for d in self.dropouts if d.dur > TRACKER_BUFFER_S and not d.keep_track]
        return sum(1 for switch in [*self.id_switch_at, *lost] if switch <= t)

    def brown(self, t: float) -> float:
        return next((look.brown for look in reversed(self.appearance) if look.t <= t), 0.1)


class Degraded(Span):
    reasons: list[SceneReason] = ["blur"]


class IdSwap(_Model):
    t: float
    objects: tuple[str, str]


class Noise(_Model):
    seed: int = 1
    jitter: float = 0.0
    miss_rate: float = 0.0
    false_positive_rate: float = 0.0
    id_switch_at: list[float] = []  # every object


class SimZone(_Model):
    id: str
    points: list[tuple[float, float]]


def _rect(x1: float, y1: float, x2: float, y2: float) -> list[tuple[float, float]]:
    return [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]


DEFAULT_ZONES = [
    SimZone(id="prep", points=_rect(0.02, 0.55, 0.30, 0.95)),
    SimZone(id="sear", points=_rect(0.33, 0.10, 0.66, 0.90)),
    SimZone(id="baste", points=_rect(0.70, 0.20, 0.98, 0.80)),
]


class Scenario(_Model):
    name: str
    description: str = ""
    duration_s: float
    objects: list[SimObject]
    camera_loss: list[Span] = []
    degraded: list[Degraded] = []
    id_swaps: list[IdSwap] = []
    noise: Noise = Noise()
    zones: list[SimZone] = DEFAULT_ZONES

    def zone_config(self, camera_key: str, labels: dict[str, tuple[str, str]]) -> ZoneConfig:
        """``labels``: zone id → (label, color) from the recipe."""
        shapes = {z.id: PolygonShape(points=z.points) for z in self.zones}
        return ZoneConfig(
            camera_key=camera_key,
            zones=[Zone(id=i, label=la, color=c, shape=shapes.get(i)) for i, (la, c) in labels.items()],
            reference_frame_id=None,
            updated_at=0,
        )

    def camera_up(self, t: float) -> bool:
        return not any(span.active(t) for span in self.camera_loss)

    def frame_at(self, t: float, frame_id: int, mono_ms: int, wall_ms: int) -> DetectionFrame:
        rng = random.Random(self.noise.seed * 1_000_003 + frame_id)
        targets: list[Detection] = []
        occluders: list[Detection] = []
        for index, obj in enumerate(self.objects):
            box = obj.bbox(t)
            if box is None:
                continue
            dropout = obj.dropout(t)
            if dropout is not None:
                if dropout.cause is not None:
                    occluders.append(
                        Detection(_hand_over(box).clamp(), 0.6, dropout.cause, "occluder", None, None)
                    )
                continue
            if rng.random() < self.noise.miss_rate:
                continue
            targets.append(
                Detection(
                    self._jitter(box, rng),
                    0.7,
                    "steak",
                    "target",
                    self._track_id(index, t),
                    _look(obj.brown(t)),
                )
            )
        if rng.random() < self.noise.false_positive_rate:
            box = BBox(rng.uniform(0.05, 0.8), rng.uniform(0.1, 0.8), 0.1, 0.08)
            targets.append(Detection(box, 0.35, "steak", "target", 90_000 + frame_id, None))
        degraded = next((d for d in self.degraded if d.active(t)), None)
        quality = FrameQuality(
            blur=20.0 if degraded else 300.0,
            brightness=120.0,
            global_motion=2.0,
            degraded=degraded is not None,
            reasons=tuple(degraded.reasons) if degraded else (),
        )
        return DetectionFrame(
            frame_id, mono_ms, wall_ms, WIDTH, HEIGHT, tuple(targets), tuple(occluders), quality, 40
        )

    def _track_id(self, index: int, t: float) -> int:
        obj = self.objects[index]
        for swap in self.id_swaps:
            if swap.t <= t and obj.id in swap.objects:
                other = swap.objects[1] if obj.id == swap.objects[0] else swap.objects[0]
                index = next(i for i, o in enumerate(self.objects) if o.id == other)
                break
        switches = sum(1 for s in self.noise.id_switch_at if s <= t)
        return (index + 1) * 100 + self.objects[index].track_generation(t) + switches

    def _jitter(self, box: BBox, rng: random.Random) -> BBox:
        j = self.noise.jitter
        return BBox(box.x + rng.uniform(-j, j), box.y + rng.uniform(-j, j), box.w, box.h).clamp()


def _hand_over(box: BBox) -> BBox:
    """Covers the box and reaches in from above, without touching side neighbors."""
    return BBox(box.x, box.y - box.h * 0.5, box.w, box.h * 1.4)


def _look(brown: float) -> Appearance:
    lab = [raw + (seared - raw) * brown for raw, seared in zip(_RAW_LAB, _SEARED_LAB, strict=True)]
    return Appearance((lab[0], lab[1], lab[2]), brown)


def scenario_names() -> list[str]:
    return sorted(p.stem for p in SCENARIOS_DIR.glob("*.yaml"))


def load_scenario(name_or_path: str) -> Scenario:
    path = (
        Path(name_or_path)
        if name_or_path.endswith((".yaml", ".yml"))
        else SCENARIOS_DIR / f"{name_or_path}.yaml"
    )
    if not path.is_file():
        raise ValueError(f"unknown scenario '{name_or_path}' (available: {', '.join(scenario_names())})")
    return Scenario.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))

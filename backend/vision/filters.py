"""Geometry and confidence filters: the first layers of false-positive defense.

Order: role split → confidence per role → class-agnostic NMS among targets → area/aspect →
distractor suppression → cap. Whether a target may start a *new* track (``conf_new``) is the
tracker's decision, so low scores (≥ ``conf_keep``) deliberately pass through here.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace

from backend.shared.schemas import DetectionSettings
from backend.vision.detectors.base import RawDetection


@dataclass(frozen=True, slots=True)
class FilterParams:
    conf_keep: float = 0.05
    min_area: float = 0.002
    max_area: float = 0.20
    # Not in the contract's settings. Occluders and distractors aren't tracked, so nothing downstream
    # would remove a 0.05-score "hand" that keeps marking a steak as occluded.
    conf_occluder: float = 0.15
    conf_distractor: float = 0.20
    nms_iou: float = 0.60
    min_aspect: float = 0.30
    max_aspect: float = 3.30
    distractor_iou: float = 0.70
    max_targets: int = 16
    max_occluders: int = 16

    @classmethod
    def from_settings(cls, d: DetectionSettings) -> FilterParams:
        return cls(conf_keep=d.conf_keep, min_area=d.min_area, max_area=d.max_area)


@dataclass(frozen=True, slots=True)
class FilteredDetections:
    targets: tuple[RawDetection, ...]
    occluders: tuple[RawDetection, ...]


def nms(dets: Iterable[RawDetection], iou: float) -> list[RawDetection]:
    """Class-agnostic greedy NMS: the best score wins and keeps its label. Sorted by score."""
    kept: list[RawDetection] = []
    for det in sorted(dets, key=lambda d: d.score, reverse=True):
        if all(det.bbox.iou(k.bbox) <= iou for k in kept):
            kept.append(det)
    return kept


def filter_detections(
    raw: Iterable[RawDetection], params: FilterParams, *, frame_aspect: float = 1.0
) -> FilteredDetections:
    """``frame_aspect`` = frame width / height, needed to turn normalized sizes into a real aspect ratio."""
    targets: list[RawDetection] = []
    occluders: list[RawDetection] = []
    distractors: list[RawDetection] = []
    for det in raw:
        det = replace(det, bbox=det.bbox.clamp())
        if det.bbox.w <= 1e-3 or det.bbox.h <= 1e-3:
            continue
        if det.role == "target" and det.score >= params.conf_keep:
            targets.append(det)
        elif det.role == "occluder" and det.score >= params.conf_occluder:
            occluders.append(det)
        elif det.role == "distractor" and det.score >= params.conf_distractor:
            distractors.append(det)

    def plausible(det: RawDetection) -> bool:
        aspect = det.bbox.w / det.bbox.h * frame_aspect
        return (
            params.min_area <= det.bbox.area <= params.max_area
            and params.min_aspect <= aspect <= params.max_aspect
            and all(det.bbox.iou(d.bbox) <= params.distractor_iou for d in distractors)
        )

    kept = [d for d in nms(targets, params.nms_iou) if plausible(d)]
    return FilteredDetections(
        targets=tuple(kept[: params.max_targets]),
        occluders=tuple(nms(occluders, 0.8)[: params.max_occluders]),
    )

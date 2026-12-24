"""Two-layer identity: ephemeral tracker IDs → stable steak IDs (CONTRACT §5.5, §5.7).

Each frame: bound tracks keep their steak, swapped pairs are rebound, new tracks are first matched
to hidden steaks (re-identification), and only a track no hidden steak could explain may create one.
"""

from __future__ import annotations

import math
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

import numpy as np
from scipy.optimize import linear_sum_assignment

from backend.core.flip import center_distance
from backend.core.models import SteakEntity
from backend.core.recipes import RecipeDef
from backend.shared.schemas import TrackingSettings
from backend.shared.types import BBox, Detection

MAX_COST = 1.5
SWAP_MARGIN = 0.5
IGNORE_IOU = 0.5
DUPLICATE_IOU = 0.5
TRACK_TTL_MS = 2000
_IMPOSSIBLE = 1e6


@dataclass(slots=True)
class Track:
    """A tracker ID that isn't bound to a steak (yet)."""

    track_id: int
    first_seen_ms: int
    last_seen_ms: int
    detection: Detection
    zone: str | None
    hits: deque[int] = field(default_factory=deque)  # times it was seen inside a zone

    def confirmed(self, min_hits: int) -> bool:
        return len(self.hits) >= min_hits


@dataclass(frozen=True, slots=True)
class Rebind:
    steak: SteakEntity
    old_track_id: int | None
    new_track_id: int
    reason: str  # reid_same_zone | reid_expected_zone | swap_detected
    gap_ms: int
    zone: str | None = None  # where the new track is
    track_since: int = 0  # first sighting of the new track


@dataclass(slots=True)
class RegistryUpdate:
    observed: dict[str, Detection] = field(default_factory=dict)  # steak id → detection
    rebinds: list[Rebind] = field(default_factory=list)
    ready: list[Track] = field(default_factory=list)  # may become new steaks


@dataclass(frozen=True, slots=True)
class _Match:
    cost: float
    reason: str
    needs_hits: bool


def _area_term(a: BBox, b: BBox) -> float:
    return abs(math.log(max(a.area, 1e-9) / max(b.area, 1e-9)))


class SteakRegistry:
    def __init__(self) -> None:
        self.tracks: dict[int, Track] = {}
        self._ignored_regions: list[BBox] = []
        self._ignored_tracks: set[int] = set()

    def clear(self) -> None:
        self.tracks.clear()
        self._ignored_regions.clear()
        self._ignored_tracks.clear()

    def ignore(self, bbox: BBox, track_id: int | None) -> None:
        """Dismissed by the user: neither this box nor this track comes back in the session."""
        self._ignored_regions.append(bbox)
        if track_id is not None:
            self._ignored_tracks.add(track_id)

    def update(
        self,
        targets: Sequence[Detection],
        at: int,
        steaks: Sequence[SteakEntity],
        recipe: RecipeDef,
        best_zone: Callable[[BBox], str | None],
        cfg: TrackingSettings,
        fps: float,
    ) -> RegistryUpdate:
        result = RegistryUpdate()
        by_track = {s.sighting.track_id: s for s in steaks if s.sighting.track_id is not None}
        fresh: list[Track] = []
        for track_id, det in _by_track_id(targets).items():
            if (steak := by_track.get(track_id)) is not None:
                result.observed[steak.id] = det
            elif track_id in self._ignored_tracks or self._in_ignored_region(det.bbox):
                self.tracks.pop(track_id, None)
            else:
                fresh.append(self._see(track_id, det, best_zone(det.bbox), at, cfg.min_hits, fps))
        self._prune(at)
        self._fix_swaps(steaks, at, cfg, result)

        hidden = [s for s in steaks if s.id not in result.observed]
        explained = self._reidentify(fresh, hidden, at, recipe, best_zone, cfg, result)
        seen_boxes = [d.bbox for d in result.observed.values()]
        for track in fresh:
            if (
                track.track_id not in explained
                and track.zone is not None
                and track.confirmed(cfg.min_hits)
                and all(b.iou(track.detection.bbox) <= DUPLICATE_IOU for b in seen_boxes)
            ):
                result.ready.append(track)
                seen_boxes.append(track.detection.bbox)
        return result

    def adopt(self, track: Track) -> None:
        """The track became a steak."""
        self.tracks.pop(track.track_id, None)

    # ------------------------------------------------------------------ steps

    def _in_ignored_region(self, bbox: BBox) -> bool:
        return any(region.iou(bbox) > IGNORE_IOU for region in self._ignored_regions)

    def _see(
        self, track_id: int, det: Detection, zone: str | None, at: int, min_hits: int, fps: float
    ) -> Track:
        track = self.tracks.get(track_id)
        if track is None:
            track = self.tracks[track_id] = Track(track_id, at, at, det, zone)
        track.last_seen_ms, track.detection, track.zone = at, det, zone
        if zone is not None:
            track.hits.append(at)
        window_ms = 1500 * min_hits / fps
        while track.hits and at - track.hits[0] > window_ms:
            track.hits.popleft()
        return track

    def _prune(self, at: int) -> None:
        for track_id in [t.track_id for t in self.tracks.values() if at - t.last_seen_ms > TRACK_TTL_MS]:
            del self.tracks[track_id]

    def _fix_swaps(
        self, steaks: Sequence[SteakEntity], at: int, cfg: TrackingSettings, result: RegistryUpdate
    ) -> None:
        """Two bound steaks that jumped onto each other's position swapped tracker IDs."""

        def cost(steak: SteakEntity, det: Detection) -> float:
            box = steak.sighting.bbox
            return center_distance(box, det.bbox) / max(cfg.reid_max_dist, 1e-6) + _area_term(box, det.bbox)

        seen = [s for s in steaks if s.id in result.observed]
        for i, a in enumerate(seen):
            for b in seen[i + 1 :]:
                det_a, det_b = result.observed[a.id], result.observed[b.id]
                if cost(a, det_b) + cost(b, det_a) + SWAP_MARGIN >= cost(a, det_a) + cost(b, det_b):
                    continue
                result.observed[a.id], result.observed[b.id] = det_b, det_a
                for steak, det in ((a, det_b), (b, det_a)):
                    old, new = steak.sighting.track_id, det.track_id
                    assert new is not None  # observed detections are always tracked
                    gap = at - steak.sighting.last_seen_ms
                    result.rebinds.append(Rebind(steak, old, new, "swap_detected", gap))
                    steak.sighting.track_id = new

    def _reidentify(
        self,
        fresh: list[Track],
        hidden: list[SteakEntity],
        at: int,
        recipe: RecipeDef,
        best_zone: Callable[[BBox], str | None],
        cfg: TrackingSettings,
        result: RegistryUpdate,
    ) -> set[int]:
        """Bind new tracks to hidden steaks. Returns every track a hidden steak could explain."""
        if not fresh or not hidden:
            return set()
        waiting_to_move = sorted(
            (s for s in hidden if s.phase == "action_due" and s.progress.due_since is not None),
            key=lambda s: (s.progress.due_since or 0, s.number),
        )
        rank = {s.id: i for i, s in enumerate(waiting_to_move)}
        costs = np.full((len(fresh), len(hidden)), _IMPOSSIBLE)
        reasons: dict[tuple[int, int], str] = {}
        explained: set[int] = set()
        for i, track in enumerate(fresh):
            for j, steak in enumerate(hidden):
                match = _match(track, steak, at, recipe, best_zone, cfg, rank.get(steak.id))
                if match is None or match.cost >= MAX_COST:
                    continue
                explained.add(track.track_id)
                if not match.needs_hits or track.confirmed(cfg.min_hits):
                    costs[i, j] = match.cost
                    reasons[i, j] = match.reason
        for row, col in zip(*linear_sum_assignment(costs), strict=True):
            i, j = int(row), int(col)
            if (i, j) not in reasons:
                continue
            track, steak = fresh[i], hidden[j]
            sighting = steak.sighting
            gap = at - sighting.last_seen_ms
            result.rebinds.append(
                Rebind(
                    steak,
                    sighting.track_id,
                    track.track_id,
                    reasons[i, j],
                    gap,
                    track.zone,
                    track.hits[0] if track.hits else at,
                )
            )
            sighting.track_id = track.track_id
            result.observed[steak.id] = track.detection
            self.tracks.pop(track.track_id, None)
        return explained


def _by_track_id(targets: Sequence[Detection]) -> dict[int, Detection]:
    best: dict[int, Detection] = {}
    for det in targets:
        if det.track_id is not None and (det.track_id not in best or det.score > best[det.track_id].score):
            best[det.track_id] = det
    return best


def _expected_zone(steak: SteakEntity, recipe: RecipeDef) -> str | None:
    """Where the recipe sends this steak next (``None`` when it stays or is finished)."""
    if not steak.active:
        return None
    step = recipe.recipe.steps[steak.progress.step_index]
    if step.kind == "hold":
        nxt = recipe.next_timed(steak.progress.step_index)
        return recipe.recipe.steps[nxt].zone_id if nxt is not None else None
    return step.on_complete.to_zone_id if step.on_complete else None


def _match(
    track: Track,
    steak: SteakEntity,
    at: int,
    recipe: RecipeDef,
    best_zone: Callable[[BBox], str | None],
    cfg: TrackingSettings,
    fifo_rank: int | None,
) -> _Match | None:
    """Cost of explaining a new track as a hidden steak. Binds when below ``MAX_COST``."""
    old, new = steak.sighting.bbox, track.detection.bbox
    dist = center_distance(old, new) / max(cfg.reid_max_dist, 1e-6)
    area = _area_term(old, new)
    step_zone = recipe.recipe.steps[steak.progress.step_index].zone_id
    expected = _expected_zone(steak, recipe)
    if (
        steak.active
        and track.zone is not None
        and track.zone in (expected, step_zone)
        and track.zone != best_zone(old)
        # A steak still seen in its old place after this track appeared is a different object.
        and steak.sighting.last_seen_ms < track.first_seen_ms
        and area < math.log(3)
    ):
        # Carried to where the recipe wants it: the distance says nothing.
        if fifo_rank is not None and track.zone == expected:  # due to move: oldest first
            return _Match(0.1 * fifo_rank, "reid_expected_zone", True)
        return _Match(1.0 + 0.1 * min(dist, 1.0) + 0.1 * area, "reid_expected_zone", True)
    # Weights keep every same-zone track within reid_max_dist below MAX_COST (CONTRACT §5.5).
    cost = dist + min(0.3 * area, 0.4)
    cost += 0.09 * min((at - steak.sighting.last_seen_ms) / max(cfg.removed_timeout_ms, 1), 1.0)
    if not steak.active:
        cost += 0.25
    if track.zone not in (steak.zone_id, step_zone):
        return _Match(cost + 1.0, "reid_nearby", False)
    return _Match(cost, "reid_same_zone", False)

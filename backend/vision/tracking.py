"""ByteTrack association on a real-time base.

``supervision`` no longer ships ``ByteTrack`` (checked with 0.34), so this is a small implementation of
the same algorithm (Zhang et al., 2022) on NumPy and SciPy, which are base dependencies. Differences,
all chosen for 3–5 FPS on nearly static objects:

* **Seconds, not frames.** Motion and the lost-track buffer use capture timestamps, so a varying
  inference rate needs no re-tuning and never forces a tracker rebuild (which would drop every ID).
* **Plain IoU cost.** ByteTrack can multiply IoU by the score, but open-vocabulary scores of 0.1–0.4
  would then reject good matches.
* **Damped velocity.** A lost track coasts for about half a second of motion and then stays put: a
  steak that disappears is normally under a hand, not flying away.
* A low-score detection keeps a not-yet-confirmed track alive, but doesn't count towards confirming it.

Known limit: when two similar boxes cross with near-total overlap the IDs may swap. Core detects and
repairs that (CONTRACT §5.5).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt
from scipy.optimize import linear_sum_assignment

from backend.shared.types import BBox
from backend.vision.detectors.base import RawDetection

Floats = npt.NDArray[np.float64]

_VELOCITY_TAU_S = 0.5
_MEASUREMENT_STD = 0.08  # all standard deviations are relative to the box size
_POSITION_STD = 0.15  # per sqrt(second)
_VELOCITY_STD = 0.60  # per sqrt(second)


@dataclass(frozen=True, slots=True)
class TrackerParams:
    # High/low split, and the score needed to start a track. At the default it equals the filters'
    # conf_keep, so nothing is "low" until it's raised.
    conf_new: float = 0.05
    buffer_s: float = 5.0  # how long a lost track can be recovered under the same ID
    min_hits: int = 3  # consecutive frames before a track is confirmed (and emitted)
    match_iou: float = 0.20  # first association, high scores
    match_iou_low: float = 0.50  # second association, low scores


@dataclass(frozen=True, slots=True)
class TrackedDetection:
    detection: RawDetection
    track_id: int


def _cxcywh(box: BBox) -> Floats:
    cx, cy = box.center
    return np.array([cx, cy, box.w, box.h], dtype=np.float64)


class _Track:
    """Four independent constant-velocity Kalman filters (cx, cy, w, h)."""

    __slots__ = ("cov", "hits", "last_seen_ms", "pos", "pos_var", "track_id", "vel", "vel_var")

    def __init__(self, box: BBox, now_ms: int) -> None:
        self.pos = _cxcywh(box)
        self.vel: Floats = np.zeros(4)
        size = self._size()
        self.pos_var = (_MEASUREMENT_STD * size) ** 2
        self.vel_var = (_VELOCITY_STD * size) ** 2
        self.cov: Floats = np.zeros(4)
        self.hits = 1
        self.track_id: int | None = None  # assigned on confirmation, so IDs have no gaps
        self.last_seen_ms = now_ms

    def _size(self) -> Floats:
        w, h = np.maximum(self.pos[2:], 1e-3)
        return np.array([w, h, w, h])

    def predict(self, dt: float) -> None:
        if dt <= 0:
            return
        decay = math.exp(-dt / _VELOCITY_TAU_S)
        step = _VELOCITY_TAU_S * (1 - decay)
        size = self._size()
        self.pos = self.pos + step * self.vel
        self.pos[2:] = np.maximum(self.pos[2:], 1e-3)
        self.vel = decay * self.vel
        self.pos_var = (
            self.pos_var + 2 * step * self.cov + step**2 * self.vel_var + (_POSITION_STD * size) ** 2 * dt
        )
        self.cov = decay * (self.cov + step * self.vel_var)
        self.vel_var = decay**2 * self.vel_var + (_VELOCITY_STD * size) ** 2 * dt

    def update(self, box: BBox, now_ms: int) -> None:
        innovation = _cxcywh(box) - self.pos
        total = self.pos_var + (_MEASUREMENT_STD * self._size()) ** 2
        gain_pos, gain_vel = self.pos_var / total, self.cov / total
        self.pos = self.pos + gain_pos * innovation
        self.vel = self.vel + gain_vel * innovation
        self.vel_var = self.vel_var - gain_vel * self.cov
        self.cov = (1 - gain_pos) * self.cov
        self.pos_var = (1 - gain_pos) * self.pos_var
        self.last_seen_ms = now_ms

    def xyxy(self) -> Floats:
        half = self.pos[2:] / 2
        return np.concatenate([self.pos[:2] - half, self.pos[:2] + half])


def _iou_matrix(a: Floats, b: Floats) -> Floats:
    top_left = np.maximum(a[:, None, :2], b[None, :, :2])
    bottom_right = np.minimum(a[:, None, 2:], b[None, :, 2:])
    inter = np.prod(np.clip(bottom_right - top_left, 0, None), axis=2)
    area_a, area_b = np.prod(a[:, 2:] - a[:, :2], axis=1), np.prod(b[:, 2:] - b[:, :2], axis=1)
    result: Floats = inter / np.maximum(area_a[:, None] + area_b[None, :] - inter, 1e-12)
    return result


def _associate(
    tracks: list[_Track], dets: list[RawDetection], min_iou: float
) -> tuple[list[tuple[_Track, RawDetection]], list[_Track], list[RawDetection]]:
    """Optimal one-to-one IoU matching → (matches, unmatched tracks, unmatched detections)."""
    if not tracks or not dets:
        return [], tracks, dets
    iou = _iou_matrix(np.array([t.xyxy() for t in tracks]), np.array([d.bbox.xyxy for d in dets]))
    limit = 1.0 - min_iou
    # Clipping makes every impossible pair cost the same, so it can't distort the possible ones.
    rows, cols = linear_sum_assignment(np.minimum(1.0 - iou, limit))
    pairs = [(int(r), int(c)) for r, c in zip(rows, cols, strict=True) if iou[r, c] >= min_iou]
    used_t, used_d = {r for r, _ in pairs}, {c for _, c in pairs}
    return (
        [(tracks[r], dets[c]) for r, c in pairs],
        [t for i, t in enumerate(tracks) if i not in used_t],
        [d for i, d in enumerate(dets) if i not in used_d],
    )


class ByteTracker:
    def __init__(self, params: TrackerParams | None = None) -> None:
        self.params = params or TrackerParams()
        self._confirmed: list[_Track] = []  # tracked or lost (see last_seen_ms)
        self._tentative: list[_Track] = []
        self._next_id = 1
        self._now_ms: int | None = None

    def reset(self) -> None:
        """Forget all tracks (source changed). IDs keep counting up and are never reused."""
        self._confirmed, self._tentative, self._now_ms = [], [], None

    def update(self, dets: Sequence[RawDetection], now_ms: int) -> list[TrackedDetection]:
        """Advance to ``now_ms``. Returns the confirmed tracks detected in this frame, with raw boxes."""
        p = self.params
        previous_ms = now_ms if self._now_ms is None else self._now_ms
        dt = (now_ms - previous_ms) / 1000
        self._now_ms = now_ms
        for track in (*self._confirmed, *self._tentative):
            track.predict(dt)

        high = [d for d in dets if d.score >= p.conf_new]
        low = [d for d in dets if d.score < p.conf_new]
        matches, rest, high = _associate(self._confirmed, high, p.match_iou)
        # As in the paper, low scores only continue tracks seen in the previous frame: a lost track
        # needs a confident detection to come back.
        active = [t for t in rest if t.last_seen_ms >= previous_ms]
        low_matches, _, low = _associate(active, low, p.match_iou_low)
        matches += low_matches

        new_hits, unseen, high = _associate(self._tentative, high, p.match_iou)
        kept_alive, _, _ = _associate(unseen, low, p.match_iou_low)

        for track, det in (*matches, *new_hits, *kept_alive):
            track.update(det.bbox, now_ms)
        for track, _ in new_hits:
            track.hits += 1

        newborn = [_Track(d.bbox, now_ms) for d in high]
        candidates = [t for t, _ in (*new_hits, *kept_alive)] + newborn
        self._tentative = [t for t in candidates if t.hits < p.min_hits]
        for track in candidates:
            if track.hits >= p.min_hits:
                track.track_id = self._next_id
                self._next_id += 1
                self._confirmed.append(track)
        self._confirmed = [t for t in self._confirmed if now_ms - t.last_seen_ms <= p.buffer_s * 1000]

        detection_of = {id(t): d for t, d in (*matches, *new_hits)}
        detection_of |= {id(t): d for t, d in zip(newborn, high, strict=True)}
        return [
            TrackedDetection(detection_of[id(t)], t.track_id)
            for t in self._confirmed
            if t.track_id is not None and id(t) in detection_of
        ]

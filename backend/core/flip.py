"""Flip detection: a disturbance that ends with the item back in place (CONTRACT §5.6).

Whether a disturbance may advance the step (is the flip due? is early flip allowed?) is decided by
the engine. This module only answers "did something happen to it, and does it look different?".
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from backend.shared.types import Appearance, BBox


@dataclass(frozen=True, slots=True)
class FlipConfig:
    """Tuned on recordings in Phase 4 (not user settings in contract v1)."""

    #: Shortest disturbance that can be a flip. One missed detection at 4 FPS is a 500 ms gap, so
    #: an unexplained gap must be longer than one where a hand or tool was seen.
    min_covered_ms: int = 700
    min_uncovered_ms: int = 1000
    same_look_delta: float = 3.0  # Lab distance below which the top side did not change
    strong_look_delta: float = 25.0  # Lab distance required for an early flip
    min_look_score: float = 0.4  # appearance is only trusted above this confidence
    early_min_progress: float = 0.5


@dataclass(frozen=True, slots=True)
class View:
    """An unobstructed look at the item."""

    at: int
    bbox: BBox
    score: float
    appearance: Appearance | None


def center_distance(a: BBox, b: BBox) -> float:
    return math.dist(a.center, b.center)


@dataclass(frozen=True, slots=True)
class Disturbance:
    before: View
    after: View
    covered: bool  # a hand, tongs or spatula was seen over the item

    @property
    def duration_ms(self) -> int:
        return self.after.at - self.before.at

    def look_delta(self, cfg: FlipConfig) -> float | None:
        """Lab distance between both looks, or ``None`` when it can't be trusted."""
        a, b = self.before, self.after
        if a.appearance is None or b.appearance is None or min(a.score, b.score) < cfg.min_look_score:
            return None
        return math.dist(a.appearance.mean_lab, b.appearance.mean_lab)

    def is_flip(self, cfg: FlipConfig) -> bool:
        """Once due, accept unless it clearly looks the same (pressed, not flipped)."""
        if self.duration_ms < (cfg.min_covered_ms if self.covered else cfg.min_uncovered_ms):
            return False
        delta = self.look_delta(cfg)
        return delta is None or delta >= cfg.same_look_delta

    def is_early_flip(self, cfg: FlipConfig, step_progress: float) -> bool:
        delta = self.look_delta(cfg)
        return (
            self.is_flip(cfg)
            and delta is not None
            and delta > cfg.strong_look_delta
            and step_progress > cfg.early_min_progress
        )


@dataclass(slots=True)
class DisturbanceTracker:
    _baseline: View | None = None
    _open: bool = False
    _covered: bool = False

    def obstructed(self, covered: bool) -> None:
        """The item is covered or not detected in this frame."""
        if self._baseline is not None:
            self._open = True
            self._covered = self._covered or covered

    def clear(self, view: View, max_dist: float, window_ms: int) -> Disturbance | None:
        """The item is in plain view. Returns the disturbance that just ended, if any."""
        before = self._baseline
        if before is None or not self._open:
            self._baseline = view
            return None
        if view.at - before.at > window_ms:
            self._restart(view)
            return None
        if center_distance(view.bbox, before.bbox) > max_dist:
            return None  # still being handled (e.g. held in tongs): wait until it is back
        ended = Disturbance(before, view, self._covered)
        self._restart(view)
        return ended

    def reset(self) -> None:
        self._baseline, self._open, self._covered = None, False, False

    def _restart(self, view: View) -> None:
        self._baseline, self._open, self._covered = view, False, False

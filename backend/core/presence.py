"""Per-item presence: zone hysteresis and the visible → occluded → lost ladder (CONTRACT §5.1–5.2).

Both trackers advance on *evidence*. A frame without the item never counts toward leaving a zone,
and time without frames (camera down) never counts toward losing the item.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from backend.shared.schemas import Presence, TrackingSettings
from backend.shared.types import BBox

COVER_IOU = 0.1
COVER_RATIO = 0.3


def covers(cover: BBox, target: BBox) -> bool:
    """True when ``cover`` hides a meaningful part of ``target``."""
    return cover.iou(target) > COVER_IOU or cover.intersection(target) > COVER_RATIO * target.area


def any_covers(boxes: Iterable[BBox], target: BBox) -> bool:
    return any(covers(b, target) for b in boxes)


@dataclass(frozen=True, slots=True)
class ZoneChange:
    from_zone: str | None
    to_zone: str | None
    at_ms: int  # first evidence of the new zone (used to backdate timers)


@dataclass(slots=True)
class ZoneTracker:
    """Confirmed zone + accumulated positive evidence of being elsewhere."""

    zone_id: str | None = None
    _candidate: str | None = None
    _candidate_since: int = 0
    _candidate_ms: int = 0
    _away_since: int | None = None
    _away_ms: int = 0
    _last_away: int = 0
    _prev_at: int | None = None  # time of the previous frame, if the item was seen in it
    _stale_zone: str | None = None  # zone the user said the item has left

    def observe(self, zone: str | None, at: int, cfg: TrackingSettings) -> ZoneChange | None:
        """The item was detected in ``zone`` (``None`` = in transit)."""
        dt = at - self._prev_at if self._prev_at is not None else 0
        self._prev_at = at
        if self._stale_zone is not None:
            if zone == self._stale_zone:
                self._reset_evidence()
                return None
            self._stale_zone = None
        if zone == self.zone_id:
            self._reset_evidence()
            return None
        if self._away_since is not None and at - self._last_away > cfg.occlusion_grace_ms:
            self._reset_evidence()  # not continuous any more: start over
        self._last_away = at
        if self._away_since is None:
            self._away_since, self._away_ms = at, 0
            self._candidate, self._candidate_since, self._candidate_ms = zone, at, 0
        else:
            self._away_ms += dt
            if zone == self._candidate:
                self._candidate_ms += dt
            else:
                self._candidate, self._candidate_since, self._candidate_ms = zone, at, 0
        if self.zone_id is not None and self._away_ms < cfg.exit_confirm_ms:
            return None
        if self._candidate is None:
            return self._change(None, self._away_since)
        if self._candidate_ms >= cfg.enter_confirm_ms:
            return self._change(self._candidate, self._candidate_since)
        return None

    def miss(self) -> None:
        """Not detected, or the frame can't be trusted: contributes nothing."""
        self._prev_at = None

    def seed(self, zone: str, since: int, at: int) -> None:
        """Credit evidence gathered before the track was bound to this item."""
        if zone == self.zone_id:
            return
        self._away_since = self._candidate_since = since
        self._away_ms = self._candidate_ms = max(0, at - since)
        self._candidate = zone
        self._last_away = self._prev_at = at

    def force(self, zone: str) -> None:
        """Manual move. Until the item is seen elsewhere, seeing it in the old zone is stale."""
        if zone != self.zone_id:
            self._stale_zone = self.zone_id
        self.zone_id = zone
        self._reset_evidence()

    def _change(self, to_zone: str | None, at: int) -> ZoneChange:
        change = ZoneChange(self.zone_id, to_zone, at)
        self.zone_id = to_zone
        self._reset_evidence()
        return change

    def _reset_evidence(self) -> None:
        self._candidate, self._candidate_ms = None, 0
        self._away_since, self._away_ms = None, 0


@dataclass(slots=True)
class VisibilityTracker:
    state: Presence = "visible"
    unseen_ms: int = 0  # uncovered time without a detection, counted over usable frames only

    def seen(self, covered: bool) -> None:
        self.unseen_ms = 0
        self.state = "occluded" if covered else "visible"

    def missed(self, dt: int, frozen: bool, cfg: TrackingSettings) -> None:
        """``frozen``: something covers the item, or the frame is degraded."""
        if not frozen:
            self.unseen_ms += dt
        if self.state != "lost":
            self.state = "lost" if self.unseen_ms > cfg.lost_timeout_ms else "occluded"

    def expired(self, cfg: TrackingSettings) -> bool:
        return self.state == "lost" and self.unseen_ms > cfg.lost_timeout_ms + cfg.removed_timeout_ms

"""Domain state (monotonic timestamps; converted to contract models by ``projection``)."""

from __future__ import annotations

from dataclasses import dataclass, field

from backend.core.flip import DisturbanceTracker
from backend.core.presence import VisibilityTracker, ZoneTracker
from backend.core.timers import StepTimer
from backend.shared.schemas import AttentionReason, EndedBy, Phase
from backend.shared.types import Appearance, BBox

MAX_ACTIVE_STEAKS = 10


class ActionError(Exception):
    """A manual action that can't be applied (``code`` is a contract §2.1 error code)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True, slots=True)
class HistoryEntry:
    step_id: str
    started_ms: int
    ended_ms: int
    duration_ms: int
    ended_by: EndedBy


@dataclass(slots=True)
class StepProgress:
    """Everything a step transition changes, i.e. what undo restores."""

    step_index: int = 0
    phase: Phase = "waiting"
    timer: StepTimer | None = None
    due_since: int | None = None
    pre_alerted: bool = False
    reminders_sent: int = 0
    history: list[HistoryEntry] = field(default_factory=list)
    skipped: set[str] = field(default_factory=set)
    attention: dict[AttentionReason, str] = field(default_factory=dict)

    def copy(self) -> StepProgress:
        return StepProgress(
            self.step_index,
            self.phase,
            self.timer.copy() if self.timer else None,
            self.due_since,
            self.pre_alerted,
            self.reminders_sent,
            list(self.history),
            set(self.skipped),
            dict(self.attention),
        )


@dataclass(slots=True)
class UndoPoint:
    progress: StepProgress
    seq: int  # orders transitions across steaks for the session-level undo


@dataclass(slots=True)
class Sighting:
    """The physical object a steak is bound to. ``swap_with`` exchanges exactly this."""

    track_id: int | None
    bbox: BBox
    score: float
    last_seen_ms: int
    appearance: Appearance | None = None
    zones: ZoneTracker = field(default_factory=ZoneTracker)
    visibility: VisibilityTracker = field(default_factory=VisibilityTracker)
    disturbance: DisturbanceTracker = field(default_factory=DisturbanceTracker)


@dataclass(slots=True)
class SteakEntity:
    number: int
    sighting: Sighting
    progress: StepProgress = field(default_factory=StepProgress)
    undo_point: UndoPoint | None = None
    phase_before_removal: Phase | None = None

    @property
    def id(self) -> str:
        return f"steak-{self.number}"

    @property
    def label(self) -> str:
        return f"Steak #{self.number}"

    @property
    def zone_id(self) -> str | None:
        return self.sighting.zones.zone_id

    @property
    def phase(self) -> Phase:
        return self.progress.phase

    @property
    def active(self) -> bool:
        return self.progress.phase not in ("done", "removed")

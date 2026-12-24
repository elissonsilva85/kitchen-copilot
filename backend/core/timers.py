"""Pausable step timer on the monotonic clock."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

#: Why a timer is held. It runs only while nothing holds it.
Hold = Literal["zone", "session", "removed", "finished"]


@dataclass(slots=True)
class StepTimer:
    duration_ms: int
    started_ms: int  # may be backdated
    _accumulated_ms: int = 0
    _running_since: int | None = None
    _held_since: int = 0
    _holds: set[Hold] = field(default_factory=set)

    @classmethod
    def start(cls, duration_ms: int, at: int) -> StepTimer:
        return cls(duration_ms=duration_ms, started_ms=at, _running_since=at)

    @property
    def running(self) -> bool:
        return self._running_since is not None

    def elapsed(self, now: int) -> int:
        live = max(0, now - self._running_since) if self._running_since is not None else 0
        return self._accumulated_ms + live

    def remaining(self, now: int) -> int:
        return max(0, self.duration_ms - self.elapsed(now))

    def overdue(self, now: int) -> int:
        return max(0, self.elapsed(now) - self.duration_ms)

    def hold(self, reason: Hold, at: int) -> None:
        if self._running_since is not None:
            self._accumulated_ms = self.elapsed(at)
            self._running_since = None
            self._held_since = at
        self._holds.add(reason)

    def release(self, reason: Hold, at: int) -> None:
        """Drop one hold. ``at`` may be backdated, but never to before the hold began."""
        if reason not in self._holds:
            return
        self._holds.discard(reason)
        if not self._holds:
            self._running_since = max(at, self._held_since)

    def adjust(self, delta_ms: int) -> None:
        self.duration_ms += delta_ms

    def copy(self) -> StepTimer:
        return StepTimer(
            self.duration_ms,
            self.started_ms,
            self._accumulated_ms,
            self._running_since,
            self._held_since,
            set(self._holds),
        )

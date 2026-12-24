"""Clock implementations. The only module that reads the system time."""

from __future__ import annotations

import time

from backend.shared.protocols import Clock


class SystemClock:
    def mono_ms(self) -> int:
        return time.monotonic_ns() // 1_000_000

    def wall_ms(self) -> int:
        return time.time_ns() // 1_000_000


class ScaledClock:
    """Runs ``speed`` times faster than real time (simulator).

    Wall time is scaled too, so the client-side timer rule (CONTRACT §1.5) stays consistent.
    """

    def __init__(self, speed: float, base: Clock | None = None) -> None:
        if speed <= 0:
            raise ValueError("speed must be > 0")
        self._base = base or SystemClock()
        self._speed = speed
        self._mono0 = self._base.mono_ms()
        self._wall0 = self._base.wall_ms()

    def _elapsed(self) -> int:
        return round((self._base.mono_ms() - self._mono0) * self._speed)

    def mono_ms(self) -> int:
        return self._mono0 + self._elapsed()

    def wall_ms(self) -> int:
        return self._wall0 + self._elapsed()


class FakeClock:
    """Manual clock for tests and offline scenario runs."""

    def __init__(self, mono: int = 1_000_000, wall: int = 1_766_595_800_000) -> None:
        self._mono = mono
        self._wall = wall

    def mono_ms(self) -> int:
        return self._mono

    def wall_ms(self) -> int:
        return self._wall

    def advance(self, ms: int) -> None:
        if ms < 0:
            raise ValueError("monotonic time cannot go backwards")
        self._mono += ms
        self._wall += ms

    def jump_wall(self, ms: int) -> None:
        """Simulate an NTP correction: only the wall clock moves."""
        self._wall += ms


class WallMapper:
    """Converts monotonic timestamps to wall-clock ones at serialization.

    The offset is only refreshed on a real clock change. Reading both clocks truncates each to a
    whole millisecond, so a fresh offset every time would make past timestamps jitter by 1 ms.
    """

    _TOLERANCE_MS = 20

    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self._offset = clock.wall_ms() - clock.mono_ms()

    def __call__(self, mono_ms: int) -> int:
        offset = self._clock.wall_ms() - self._clock.mono_ms()
        if abs(offset - self._offset) > self._TOLERANCE_MS:
            self._offset = offset
        return max(0, mono_ms + self._offset)

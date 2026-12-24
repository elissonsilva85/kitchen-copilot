"""Thread-safe runtime metrics: windowed FPS and latency percentiles."""

from __future__ import annotations

import threading
import time
from collections import deque


class FpsMeter:
    """Rate over a sliding window. Falls back to 0 once events stop."""

    def __init__(self, window_s: float = 3.0) -> None:
        self._window_s = window_s
        self._ticks: deque[float] = deque()
        self._lock = threading.Lock()

    def tick(self, now: float | None = None) -> None:
        now = time.monotonic() if now is None else now
        with self._lock:
            self._ticks.append(now)
            self._trim(now)

    def fps(self, now: float | None = None) -> float:
        now = time.monotonic() if now is None else now
        with self._lock:
            self._trim(now)
            n = len(self._ticks)
            if n < 2:
                return 0.0
            span = self._ticks[-1] - self._ticks[0]
            if span <= 0:
                return 0.0
            # A gap since the last tick longer than the usual period lowers the reading right away.
            period = span / (n - 1)
            idle = now - self._ticks[-1]
            return (n - 1) / (span + max(0.0, idle - period))

    def reset(self) -> None:
        with self._lock:
            self._ticks.clear()

    def _trim(self, now: float) -> None:
        while self._ticks and now - self._ticks[0] > self._window_s:
            self._ticks.popleft()


class LatencyWindow:
    """p50/p95 over the last ``size`` samples (milliseconds)."""

    def __init__(self, size: int = 100) -> None:
        self._samples: deque[float] = deque(maxlen=size)
        self._lock = threading.Lock()

    def add(self, ms: float) -> None:
        with self._lock:
            self._samples.append(ms)

    def percentile(self, q: float) -> float:
        """Nearest-rank percentile, ``q`` in [0, 100]. 0 with no samples."""
        with self._lock:
            data = sorted(self._samples)
        if not data:
            return 0.0
        return data[min(len(data) - 1, max(0, round(q / 100 * (len(data) - 1))))]

    def reset(self) -> None:
        with self._lock:
            self._samples.clear()

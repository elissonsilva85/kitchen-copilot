"""Capture thread: one per selected source. Reads, orients, publishes, and reconnects with backoff."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace

from backend.shared.protocols import Clock
from backend.shared.schemas import CameraRunState
from backend.shared.types import SourceSpec
from backend.vision.frame_buffer import Frame, LatestFrame
from backend.vision.metrics import FpsMeter
from backend.vision.orientation import orient_bbox, orient_image
from backend.vision.sources.base import (
    EndOfStream,
    FrameSource,
    SourceFrame,
    SourceOpenError,
    SourceReadError,
)

log = logging.getLogger(__name__)

BACKOFF_MIN_S = 0.5
BACKOFF_MAX_S = 8.0
_HANDOVER_TIMEOUT_S = 8.0


@dataclass(frozen=True, slots=True)
class CaptureState:
    state: CameraRunState
    width: int | None = None
    height: int | None = None
    fps: float | None = None
    error: str | None = None


class CaptureWorker(threading.Thread):
    """Daemon thread, because a network open can block for seconds and must never hold up shutdown."""

    def __init__(
        self,
        source: FrameSource,
        spec: SourceSpec,
        *,
        generation: int,
        buffer: LatestFrame,
        clock: Clock,
        on_frame: Callable[[Frame], None] | None = None,
        predecessor: CaptureWorker | None = None,
        backoff_min_s: float = BACKOFF_MIN_S,
        backoff_max_s: float = BACKOFF_MAX_S,
    ) -> None:
        super().__init__(name=f"kc-capture-{generation}", daemon=True)
        self.source, self.spec = source, spec
        self._generation = generation
        self._buffer = buffer
        self._clock = clock
        self._on_frame = on_frame
        self._predecessor = predecessor
        self._backoff_min_s, self._backoff_max_s = backoff_min_s, backoff_max_s
        self._backoff_s = backoff_min_s
        self._fps = FpsMeter()
        self._lock = threading.Lock()
        self._state = CaptureState("connecting")
        self._waiting_since: float | None = None  # when we last got a frame, or opened

    # ------------------------------------------------------------------ any thread

    def request_stop(self) -> None:
        self.source.cancel()
        self._buffer.wake()

    def snapshot(self) -> CaptureState:
        """Current state. A stalled source (one that blocks without failing) shows up as ``no_signal``."""
        with self._lock:
            state, since = self._state, self._waiting_since
        watched = state.state in ("connecting", "live") and not self.source.lossless
        if watched and since is not None and time.monotonic() - since > self.source.stall_timeout_s:
            return replace(state, state="no_signal", fps=0.0, error=self.source.stall_message)
        if state.state == "live":
            return replace(state, fps=round(self._fps.fps(), 1))
        return state

    # ------------------------------------------------------------------ capture thread

    def run(self) -> None:
        if self._predecessor is not None:
            # The same physical camera can't be opened twice: wait until the old owner lets go.
            self._predecessor.join(_HANDOVER_TIMEOUT_S)
            self._predecessor = None
        stopped = self.source.cancelled
        while not stopped.is_set():
            try:
                self.source.open()
                self._mark_waiting()
                self._pump()
            except EndOfStream:
                self._set(state="idle", fps=None, error=None)
                return
            except SourceOpenError as exc:
                log.warning("Camera: %s", exc)
                # A camera that was live and is being reconnected stays "no_signal".
                failed: CameraRunState = "no_signal" if self._was_live() and exc.retriable else "error"
                self._set(state=failed, fps=None, error=str(exc))
                if not exc.retriable:
                    return
            except SourceReadError as exc:
                log.warning("Camera: %s Reconnecting.", exc)
                self._set(state="no_signal", fps=0.0, error=str(exc))
            except Exception:
                log.exception("Unexpected capture failure")
                self._set(state="error", fps=None, error="Unexpected camera failure (see the server log).")
            finally:
                with self._lock:
                    self._waiting_since = None
                self.source.close()
            stopped.wait(self._backoff_s)
            self._backoff_s = min(self._backoff_s * 2, self._backoff_max_s)

    def _pump(self) -> None:
        stopped = self.source.cancelled
        while not stopped.is_set():
            captured = self.source.read()
            if captured is None or stopped.is_set():
                continue
            frame = self._publish(captured)
            if frame is None:  # another source was selected
                return
            if self._on_frame is not None:
                self._on_frame(frame)
            if self.source.lossless:
                self._buffer.wait_consumed(frame.frame_id, stopped)

    def _publish(self, captured: SourceFrame) -> Frame | None:
        spec = self.spec
        frame = self._buffer.put(
            orient_image(captured.image, spec.rotation, spec.mirror),
            generation=self._generation,
            mono_ms=self._clock.mono_ms() if captured.mono_ms is None else captured.mono_ms,
            wall_ms=self._clock.wall_ms() if captured.wall_ms is None else captured.wall_ms,
            media_ms=captured.media_ms,
            truth=tuple(
                replace(t, bbox=orient_bbox(t.bbox, spec.rotation, spec.mirror)) for t in captured.truth
            ),
        )
        if frame is not None:
            self._fps.tick()
            self._backoff_s = self._backoff_min_s
            self._mark_waiting()
            self._set(state="live", width=frame.width, height=frame.height, error=None)
        return frame

    def _mark_waiting(self) -> None:
        with self._lock:
            self._waiting_since = time.monotonic()

    def _was_live(self) -> bool:
        with self._lock:
            return self._state.width is not None

    def _set(self, **changes: object) -> None:
        with self._lock:
            self._state = replace(self._state, **changes)  # type: ignore[arg-type]

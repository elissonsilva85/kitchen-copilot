"""Builds detectors in the background, so a prompt change never interrupts inference."""

from __future__ import annotations

import logging
import threading

from backend.vision.detectors.base import Detector, DetectorError, DetectorFactory, PromptSet

log = logging.getLogger(__name__)

RETRY_MIN_S = 5.0
RETRY_MAX_S = 60.0


class DetectorLoader:
    """Keeps serving the last good detector until the next one is ready."""

    def __init__(self, factory: DetectorFactory, *, retry_min_s: float = RETRY_MIN_S) -> None:
        self._factory = factory
        self._retry_min_s = retry_min_s
        self._cond = threading.Condition()
        self._wanted: PromptSet | None = None
        self._loaded: PromptSet | None = None
        self._failed: PromptSet | None = None  # gave up on this one
        self._detector: Detector | None = None
        self._error: str | None = None
        self._stopping = False
        self._thread: threading.Thread | None = None

    @property
    def detector(self) -> Detector | None:
        with self._cond:
            return self._detector

    @property
    def error(self) -> str | None:
        with self._cond:
            return self._error

    def request(self, prompts: PromptSet) -> None:
        """Ask for a detector for ``prompts`` (non-blocking)."""
        with self._cond:
            self._wanted, self._failed, self._error = prompts, None, None
            self._cond.notify_all()

    def reject(self, message: str) -> None:
        """Report prompts that can't be used. The current detector stays."""
        with self._cond:
            self._wanted, self._error = self._loaded, message

    def start(self) -> None:
        with self._cond:
            self._stopping = False
            self._failed = None
        # Daemon: a download or model build can't be interrupted, and must not block shutdown.
        self._thread = threading.Thread(target=self._run, name="kc-detector-loader", daemon=True)
        self._thread.start()

    def stop(self, timeout: float) -> None:
        with self._cond:
            self._stopping = True
            self._cond.notify_all()
        if self._thread is not None:
            self._thread.join(timeout)

    def _pending(self) -> PromptSet | None:
        wanted = self._wanted
        return wanted if wanted is not None and wanted not in (self._loaded, self._failed) else None

    def _run(self) -> None:
        delay = self._retry_min_s
        me = threading.current_thread()
        while True:
            with self._cond:
                self._cond.wait_for(lambda: self._stopping or self._pending() is not None)
                prompts = self._pending()
                if self._stopping or self._thread is not me or prompts is None:
                    return
            detector: Detector | None = None
            error, retriable = "", True
            try:
                detector = self._factory(prompts)
            except DetectorError as exc:
                error, retriable = str(exc), exc.retriable
                log.warning("Detector: %s", exc)
            except Exception as exc:
                error = f"The detector failed to load: {type(exc).__name__}: {exc}"
                log.exception("Detector failed to load")
            with self._cond:
                if self._stopping or self._thread is not me:
                    return
                if detector is not None:
                    self._detector, self._loaded = detector, prompts
                    if self._wanted == prompts:
                        self._error = None
                    delay = self._retry_min_s
                    log.info("Detector ready: %s (%s)", detector.name, ", ".join(prompts.texts))
                elif self._wanted == prompts:
                    self._error = error
                    if not retriable:
                        self._failed = prompts
                    else:
                        self._wait_before_retry(prompts, delay)
                        delay = min(delay * 2, RETRY_MAX_S)

    def _wait_before_retry(self, failed: PromptSet, delay: float) -> None:
        """Called with the lock held. Other prompts or a stop end the wait early."""
        self._cond.wait_for(lambda: self._stopping or self._wanted != failed, delay)

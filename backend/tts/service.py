"""Availability, lazy loading, one-at-a-time synthesis and an LRU cache around the synthesizer."""

from __future__ import annotations

import asyncio
import contextlib
import importlib.util
import logging
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Protocol

from backend.shared.schemas import TtsLang, TtsStatus
from backend.tts.files import MODEL_FILES
from backend.tts.voices import ENGINE, VOICES

log = logging.getLogger(__name__)

#: A few hundred kB per line: a cook's worth of prompts fits in some tens of MB.
CACHE_SIZE = 128
PACKAGES = ("kokoro_onnx", "soundfile")

CacheKey = tuple[str, TtsLang, str, float]  # text, lang, voice, speed


class Synthesizer(Protocol):
    def synthesize(self, text: str, lang: TtsLang, voice: str, speed: float) -> bytes: ...


class TtsUnavailable(Exception):
    """There is no engine to speak with. The message says why, for the user."""


class BadText(Exception):
    """The engine can't pronounce this text."""


def missing_packages() -> list[str]:
    return [name for name in PACKAGES if importlib.util.find_spec(name) is None]


def load_kokoro(model_dir: Path) -> Synthesizer:
    from backend.tts.kokoro import KokoroSynthesizer

    return KokoroSynthesizer(model_dir)


class TtsService:
    """Synthesis runs on its own thread, so timers and video never wait for it."""

    def __init__(
        self,
        model_dir: Path,
        factory: Callable[[Path], Synthesizer] | None = None,
        cache_size: int = CACHE_SIZE,
    ) -> None:
        """``factory`` replaces Kokoro (tests): the extra and the model files aren't needed then."""
        self.model_dir = model_dir
        self._factory = factory or load_kokoro
        self._check_install = factory is None
        self._cache: OrderedDict[CacheKey, bytes] = OrderedDict()
        self._cache_size = cache_size
        self._cache_lock = threading.Lock()
        # One worker: loading and synthesis are serialized, and both already use several cores.
        self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="kc-tts")
        self._synthesizer: Synthesizer | None = None  # only touched by the worker
        self._load_error: str | None = None

    # ------------------------------------------------------------------ availability

    def unavailable_reason(self) -> str | None:
        if self._load_error:
            return self._load_error
        if not self._check_install:
            return None
        if missing := missing_packages():
            return f"The tts extra is not installed ({', '.join(missing)}): run `make install-tts`."
        if absent := [name for name in MODEL_FILES if not (self.model_dir / name).is_file()]:
            return f"Kokoro model files are missing ({', '.join(absent)}): run `make install-tts`."
        return None

    @property
    def available(self) -> bool:
        return self.unavailable_reason() is None

    def status(self) -> TtsStatus:
        available = self.available
        return TtsStatus(
            available=available,
            engine=ENGINE if available else "none",
            voices={lang: list(voices) if available else [] for lang, voices in VOICES.items()},
        )

    # ------------------------------------------------------------------ synthesis

    def warm_up(self) -> None:
        """Load the model in the background, so the first prompt doesn't wait for it."""
        if self.available:
            self._worker.submit(self._warm_up)

    async def synthesize(self, text: str, lang: TtsLang, voice: str, speed: float) -> bytes:
        """WAV bytes. A repeated line comes from the cache without waiting for the worker."""
        key = (text, lang, voice, speed)
        if (wav := self._cached(key)) is not None:
            return wav
        if reason := self.unavailable_reason():
            raise TtsUnavailable(reason)
        return await asyncio.get_running_loop().run_in_executor(self._worker, self._synthesize, key)

    def close(self) -> None:
        self._worker.shutdown(wait=False, cancel_futures=True)

    def _cached(self, key: CacheKey) -> bytes | None:
        with self._cache_lock:
            wav = self._cache.get(key)
            if wav is not None:
                self._cache.move_to_end(key)
            return wav

    def _warm_up(self) -> None:
        with contextlib.suppress(TtsUnavailable):  # logged, and reported by status()
            self._load()

    def _load(self) -> Synthesizer:
        """On the worker thread. A broken install is remembered: reloading 300 MB per line helps nobody."""
        if self._load_error:
            raise TtsUnavailable(self._load_error)
        if self._synthesizer is None:
            started = time.perf_counter()
            try:
                self._synthesizer = self._factory(self.model_dir)
            except Exception as exc:
                log.exception("Kokoro failed to load")
                self._load_error = f"Kokoro failed to load ({type(exc).__name__}). See the server log."
                raise TtsUnavailable(self._load_error) from exc
            log.info("TTS model loaded in %.1f s", time.perf_counter() - started)
        return self._synthesizer

    def _synthesize(self, key: CacheKey) -> bytes:
        # Again: an identical request may have been ahead of this one in the worker's queue.
        if (wav := self._cached(key)) is not None:
            return wav
        synthesizer = self._load()
        started = time.perf_counter()
        wav = synthesizer.synthesize(*key)
        log.debug("Synthesized %d characters in %.2f s", len(key[0]), time.perf_counter() - started)
        with self._cache_lock:
            self._cache[key] = wav
            while len(self._cache) > self._cache_size:
                self._cache.popitem(last=False)
        return wav

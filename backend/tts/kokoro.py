"""The only module that imports the ``tts`` extra."""

from __future__ import annotations

import io
import logging
from pathlib import Path

from backend.shared.schemas import TtsLang
from backend.tts.files import MODEL_FILE, VOICES_FILE
from backend.tts.service import BadText
from backend.tts.text import speakable
from backend.tts.voices import PHONEMIZER_LANG


class KokoroSynthesizer:
    def __init__(self, model_dir: Path) -> None:
        import soundfile
        from kokoro_onnx import Kokoro

        # It warns about "words count mismatch" for every line with a number. Set after its import.
        logging.getLogger("phonemizer").setLevel(logging.ERROR)
        self._soundfile = soundfile
        self._kokoro = Kokoro(str(model_dir / MODEL_FILE), str(model_dir / VOICES_FILE))

    def synthesize(self, text: str, lang: TtsLang, voice: str, speed: float) -> bytes:
        """A complete mono 16-bit WAV file."""
        try:
            samples, sample_rate = self._kokoro.create(
                speakable(text, lang), voice=voice, speed=speed, lang=PHONEMIZER_LANG[lang]
            )
        except ValueError as exc:  # e.g. nothing but punctuation: no phonemes
            raise BadText(str(exc)) from exc
        buffer = io.BytesIO()
        self._soundfile.write(buffer, samples, sample_rate, format="WAV", subtype="PCM_16")
        return buffer.getvalue()

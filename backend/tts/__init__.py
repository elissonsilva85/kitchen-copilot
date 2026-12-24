"""Local neural text-to-speech (Kokoro-82M on ONNX Runtime).

Importable without the ``tts`` extra: the heavy packages are only imported when the model is loaded.
"""

from backend.tts.files import default_model_dir
from backend.tts.service import BadText, Synthesizer, TtsService, TtsUnavailable
from backend.tts.voices import ENGINE, VOICES, default_voice

__all__ = [
    "ENGINE",
    "VOICES",
    "BadText",
    "Synthesizer",
    "TtsService",
    "TtsUnavailable",
    "default_model_dir",
    "default_voice",
]

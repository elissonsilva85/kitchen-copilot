"""The real Kokoro-82M. Run with ``-m model`` after ``make install-tts``."""

from __future__ import annotations

import io

import pytest

from backend.shared.schemas import TtsLang
from backend.tts.files import MODEL_FILES, default_model_dir
from backend.tts.kokoro import KokoroSynthesizer  # imports the extra only when constructed
from backend.tts.voices import VOICES, default_voice

pytest.importorskip("kokoro_onnx", reason="needs the tts extra")
sf = pytest.importorskip("soundfile", reason="needs the tts extra")

pytestmark = [
    pytest.mark.model,
    pytest.mark.skipif(
        not all((default_model_dir() / name).is_file() for name in MODEL_FILES),
        reason="model not downloaded",
    ),
]


@pytest.fixture(scope="module")
def synthesizer() -> KokoroSynthesizer:
    return KokoroSynthesizer(default_model_dir())


@pytest.mark.parametrize(
    ("lang", "text"), [("en-US", "Flip steak #1 now."), ("pt-BR", "Vire o bife #1 agora.")]
)
def test_speaks_both_languages(synthesizer: KokoroSynthesizer, lang: TtsLang, text: str) -> None:
    samples, rate = sf.read(io.BytesIO(synthesizer.synthesize(text, lang, default_voice(lang), 1.0)))
    assert rate == 24000
    assert 0.5 < len(samples) / rate < 6
    assert abs(samples).max() > 0.1


def test_the_voice_pack_has_every_listed_voice(synthesizer: KokoroSynthesizer) -> None:
    listed = {voice for voices in VOICES.values() for voice in voices}
    assert listed <= set(synthesizer._kokoro.get_voices())

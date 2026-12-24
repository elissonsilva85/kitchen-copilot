"""The voices offered per language. The first one of each list is the default."""

from __future__ import annotations

from backend.shared.schemas import TtsLang

ENGINE = "kokoro-82m"

#: A selection of the voice pack: American English and Brazilian Portuguese.
VOICES: dict[TtsLang, tuple[str, ...]] = {
    "en-US": ("af_heart", "af_bella", "af_nicole", "af_sarah", "am_michael", "am_fenrir", "am_puck"),
    "pt-BR": ("pf_dora", "pm_alex", "pm_santa"),
}

#: espeak-ng language codes, which turn text into the phonemes the model reads.
PHONEMIZER_LANG: dict[TtsLang, str] = {"en-US": "en-us", "pt-BR": "pt-br"}


def default_voice(lang: TtsLang) -> str:
    return VOICES[lang][0]

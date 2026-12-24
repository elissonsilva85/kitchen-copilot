"""Spelling fixes for what the phonemizer would otherwise read wrong."""

from __future__ import annotations

import re

from backend.shared.schemas import TtsLang

#: "Steak #1". espeak-ng reads "#" as "hash" in English; in Portuguese it skips it, which sounds right.
_NUMBER_SIGN = re.compile(r"#(?=\d)")


def speakable(text: str, lang: TtsLang) -> str:
    return _NUMBER_SIGN.sub("number ", text) if lang == "en-US" else text

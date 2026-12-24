"""A synthesizer that needs neither the extra nor the model."""

from __future__ import annotations

import threading
from pathlib import Path

from backend.shared.schemas import TtsLang
from backend.tts.service import TtsService

Call = tuple[str, TtsLang, str, float]


class FakeSynthesizer:
    def __init__(self) -> None:
        self.calls: list[Call] = []
        self.loads = 0
        self.gate = threading.Event()  # clear it to hold synthesis back
        self.gate.set()

    def synthesize(self, text: str, lang: TtsLang, voice: str, speed: float) -> bytes:
        assert self.gate.wait(5)
        self.calls.append((text, lang, voice, speed))
        return f"RIFF|{text}|{lang}|{voice}|{speed}".encode()


def fake_service(fake: FakeSynthesizer, cache_size: int = 128) -> TtsService:
    def load(_: Path) -> FakeSynthesizer:
        fake.loads += 1
        return fake

    return TtsService(Path("unused"), factory=load, cache_size=cache_size)

"""Caching, lazy loading and availability, with a fake synthesizer."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from pathlib import Path

import pytest

from backend.shared.schemas import TtsLang
from backend.tts import service as service_module
from backend.tts.files import MODEL_FILES
from backend.tts.service import TtsService, TtsUnavailable
from backend.tts.tests.fakes import FakeSynthesizer, fake_service
from backend.tts.text import speakable
from backend.tts.voices import VOICES


@pytest.fixture
def fake() -> FakeSynthesizer:
    return FakeSynthesizer()


@pytest.fixture
def service(fake: FakeSynthesizer) -> Iterator[TtsService]:
    service = fake_service(fake, cache_size=2)
    yield service
    service.close()


async def test_loads_lazily_and_answers_repeats_from_the_cache(
    service: TtsService, fake: FakeSynthesizer
) -> None:
    assert fake.loads == 0
    first = await service.synthesize("Flip steak #1", "en-US", "af_heart", 1.0)
    assert await service.synthesize("Flip steak #1", "en-US", "af_heart", 1.0) == first
    assert fake.loads == 1
    assert len(fake.calls) == 1


async def test_every_part_of_the_key_matters(fake: FakeSynthesizer) -> None:
    service = fake_service(fake)
    keys: list[tuple[str, TtsLang, str, float]] = [
        ("Oi", "pt-BR", "pf_dora", 1.0),
        ("Oi!", "pt-BR", "pf_dora", 1.0),
        ("Oi", "en-US", "pf_dora", 1.0),
        ("Oi", "pt-BR", "pm_alex", 1.0),
        ("Oi", "pt-BR", "pf_dora", 1.2),
    ]
    for key in keys:
        await service.synthesize(*key)
    assert len(fake.calls) == 5
    service.close()


async def test_the_least_recently_used_line_is_evicted(service: TtsService, fake: FakeSynthesizer) -> None:
    async def say(text: str) -> None:
        await service.synthesize(text, "en-US", "af_heart", 1.0)

    for text in ("a", "b", "a", "c"):  # "a" was used after "b", so "c" pushes "b" out
        await say(text)
    await say("a")
    assert [c[0] for c in fake.calls] == ["a", "b", "c"]
    await say("b")
    assert [c[0] for c in fake.calls] == ["a", "b", "c", "b"]


async def test_concurrent_identical_requests_synthesize_once(
    service: TtsService, fake: FakeSynthesizer
) -> None:
    fake.gate.clear()
    pending = [asyncio.create_task(service.synthesize("Flip", "en-US", "af_heart", 1.0)) for _ in range(3)]
    await asyncio.sleep(0.05)
    fake.gate.set()
    assert len(set(await asyncio.gather(*pending))) == 1
    assert len(fake.calls) == 1


async def test_a_cached_line_does_not_wait_for_a_running_synthesis(
    service: TtsService, fake: FakeSynthesizer
) -> None:
    await service.synthesize("ready", "en-US", "af_heart", 1.0)
    fake.gate.clear()
    slow = asyncio.create_task(service.synthesize("slow", "en-US", "af_heart", 1.0))
    async with asyncio.timeout(1):
        await service.synthesize("ready", "en-US", "af_heart", 1.0)
    assert not slow.done()
    fake.gate.set()
    await slow


async def test_warm_up_loads_the_model_in_the_background(service: TtsService, fake: FakeSynthesizer) -> None:
    service.warm_up()
    await service.synthesize("hi", "en-US", "af_heart", 1.0)
    assert fake.loads == 1


async def test_a_broken_install_is_reported_once_and_remembered() -> None:
    attempts: list[Path] = []

    def broken(model_dir: Path) -> FakeSynthesizer:
        attempts.append(model_dir)
        raise OSError("corrupt model")

    service = TtsService(Path("unused"), factory=broken)
    for text in ("one", "two"):
        with pytest.raises(TtsUnavailable, match="failed to load"):
            await service.synthesize(text, "en-US", "af_heart", 1.0)
    assert len(attempts) == 1
    assert service.status().model_dump() == {
        "available": False,
        "engine": "none",
        "voices": {"en-US": [], "pt-BR": []},
    }
    service.close()


async def test_missing_extra(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(service_module, "missing_packages", lambda: ["kokoro_onnx"])
    service = TtsService(tmp_path)
    assert not service.available
    service.warm_up()  # does nothing
    with pytest.raises(TtsUnavailable, match="tts extra is not installed"):
        await service.synthesize("hi", "en-US", "af_heart", 1.0)
    service.close()


def test_missing_model_files_then_present(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(service_module, "missing_packages", lambda: [])
    service = TtsService(tmp_path)
    reason = service.unavailable_reason()
    assert reason is not None and "model files are missing" in reason and "make install-tts" in reason
    for name in MODEL_FILES:
        (tmp_path / name).write_bytes(b"x")
    status = service.status()
    assert (status.available, status.engine) == (True, "kokoro-82m")
    assert status.voices == {lang: list(voices) for lang, voices in VOICES.items()}
    assert status.voices["en-US"][0] == "af_heart" and status.voices["pt-BR"][0] == "pf_dora"
    service.close()


def test_the_number_sign_is_read_as_number_in_english() -> None:
    assert speakable("Flip Steak #1 and #12 now.", "en-US") == "Flip Steak number 1 and number 12 now."
    assert speakable("Vire o Bife #1 agora.", "pt-BR") == "Vire o Bife #1 agora."
    assert speakable("The # key", "en-US") == "The # key"

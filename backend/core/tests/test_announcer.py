"""Voice prompts: coalescing, reminders, rate limits, expiry and localization."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from backend.core.announcer import LocaleData, load_locales
from backend.core.recipes import RecipeDef
from backend.core.tests.harness import (
    BASTE,
    PREP,
    PREP_2,
    RECIPE,
    SEAR,
    SEAR_2,
    Kitchen,
    flip_due,
    make_settings,
    on_griddle,
    steak,
)

FIXTURES = Path(__file__).resolve().parents[3] / "contract" / "fixtures" / "messages"

#: Deliberately incomplete: shows the en-US fallback, and that a locale needs no code.
PARTIAL = LocaleData.model_validate(
    {
        "format": {
            "pair": " e ",
            "separator": ", ",
            "last": " e ",
            "article": "o ",
            "minute": {"one": "{n} minuto", "other": "{n} minutos"},
            "second": {"one": "{n} segundo", "other": "{n} segundos"},
            "duration_join": " e ",
        },
        "messages": {"test": "Teste de voz.", "session_started": "Sessão iniciada."},
    }
)
PARTIAL_RECIPE = RecipeDef(
    RECIPE.recipe,
    {
        **RECIPE.prompts,
        "pt-BR": {
            "object_label": "Bife",
            "zone.baste": "frigideira",
            "flip_now": "Vire {the_steaks} agora.",
            "step_started.sear_side_1": "{steak} na chapa: {duration}.",
        },
    },
)


def two_on_griddle(offset_s: float, **kwargs: object) -> Kitchen:
    k = Kitchen(**kwargs)  # type: ignore[arg-type]
    k.run(offset_s, steak(SEAR, 1))
    k.run(5, steak(SEAR, 1), steak(SEAR_2, 2))
    return k


def test_flips_due_within_two_seconds_are_merged() -> None:
    k = two_on_griddle(1.5)
    k.run(148, steak(SEAR, 1), steak(SEAR_2, 2))
    flips = [a for a in k.audio if a.key == "flip_now"]
    expected = json.loads((FIXTURES / "audio.flip-now.json").read_text())["payload"]
    assert len(flips) == 1
    got = flips[0].model_dump()
    for field in ("key", "params", "text", "locale", "priority", "chime", "steak_ids", "dedupe_key"):
        assert got[field] == expected[field]
    assert flips[0].expires_at - flips[0].created_at == 15_000


def test_flips_further_apart_are_separate_and_immediate() -> None:
    k = two_on_griddle(4)
    k.run(150, steak(SEAR, 1), steak(SEAR_2, 2))
    flips = [a for a in k.audio if a.key == "flip_now"]
    due = [e for e in k.events if e.kind == "action_due"]
    assert [f.steak_ids for f in flips] == [["steak-1"], ["steak-2"]]
    assert [f.created_at for f in flips] == [e.at for e in due]


def test_a_merged_alert_drops_steaks_handled_meanwhile() -> None:
    k = two_on_griddle(1.5)
    while k.phase() != "action_due":
        k.run(0.25, steak(SEAR, 1), steak(SEAR_2, 2))
    k.act("mark_flipped")
    k.run(3, steak(SEAR, 1), steak(SEAR_2, 2))
    assert [a.steak_ids for a in k.audio if a.key == "flip_now"] == [["steak-2"]]


def test_pre_alert_then_reminders_up_to_the_maximum() -> None:
    k = flip_due(make_settings(audio={"reminder_interval_s": 20, "reminder_max": 3}))
    due_at = k.last("flip_now").created_at
    assert k.last("pre_alert").text == "Steak #1: flip in 15 seconds."
    assert due_at - k.last("pre_alert").created_at == 15_000
    k.run(120, steak(SEAR))
    reminders = [a for a in k.audio if a.key == "reminder"]
    assert [a.created_at - due_at for a in reminders] == [20_000, 40_000, 60_000]
    assert reminders[0].text == "Reminder: flip Steak #1." and reminders[0].priority == "urgent"
    assert k.state().steaks[0].attention.reason == "action_overdue"  # type: ignore[union-attr]


def test_reminders_and_pre_alerts_can_be_turned_off() -> None:
    k = flip_due(make_settings(audio={"reminder_max": 0, "pre_alert_s": 0}))
    k.run(60, steak(SEAR))
    assert not {"reminder", "pre_alert"} & set(k.said())


def test_detection_chatter_is_rate_limited_and_can_be_silenced() -> None:
    k = Kitchen()
    k.run(4, steak(PREP, 1))
    k.run(4, steak(PREP, 1), steak(PREP_2, 2))
    assert k.said().count("steaks_seen") == 1  # the second came 4 s after the first
    quiet = Kitchen(make_settings(audio={"announce_detections": False}))
    quiet.run(5, steak(PREP, 1))
    assert "steaks_seen" not in quiet.said()


def test_lost_is_announced_once_then_found() -> None:
    k = on_griddle()
    k.run(60)
    assert k.said().count("lost") == 1
    assert k.last("lost").expires_at - k.last("lost").created_at == 8000
    k.run(1, steak(SEAR))
    assert k.said()[-1] == "found"


def test_every_contract_key_has_an_en_us_prompt() -> None:
    contract = Path(__file__).resolve().parents[3] / "docs" / "CONTRACT.md"
    line = next(row for row in contract.read_text().splitlines() if row.startswith("Keys (v1)"))
    keys = line.split("`")[1::2]
    assert len(keys) == 18 and set(keys) <= set(load_locales()["en-US"].messages)


def test_every_locale_is_complete() -> None:
    locales = load_locales()
    assert set(locales) == {"en-US", "pt-BR"} == set(RECIPE.recipe.locales)
    for data in locales.values():
        assert data.messages.keys() == locales["en-US"].messages.keys()
    # A recipe locale may add keys (articles, names), but must cover what the English one says.
    assert RECIPE.prompts["en-US"].keys() <= RECIPE.prompts["pt-BR"].keys()


def test_a_whole_cook_in_pt_br() -> None:
    k = two_on_griddle(1.5, settings=make_settings(audio={"locale": "pt-BR"}))
    first = k.last("step_started").text
    assert first == "Bife #2 na chapa. Selando o primeiro lado por 2 minutos e 30 segundos."
    k.run(148, steak(SEAR, 1), steak(SEAR_2, 2))
    expected = json.loads((FIXTURES / "audio.flip-now.pt-BR.json").read_text())["payload"]
    flip = k.last("flip_now")
    assert (flip.text, flip.locale, flip.params) == (expected["text"], "pt-BR", expected["params"])
    k.act("mark_flipped")
    k.act("mark_moved", to_zone_id="baste")
    k.act("skip_step", "steak-2")
    k.run(160, steak(BASTE, 1), steak(SEAR_2, 2))
    assert {a.locale for a in k.audio} == {"pt-BR"} and k.errors == []
    assert k.last("moved").text == "Bife #1 foi para a frigideira."
    assert k.last("done").text == "Bife #1 pronto. Tire do fogo e deixe descansar."
    assert k.last("move_now").text == "Mova o Bife #2 para a frigideira com manteiga e ervas."


def test_missing_prompt_falls_back_to_en_us_with_one_warning() -> None:
    locales = {**load_locales(), "pt-BR": PARTIAL}
    k = Kitchen(make_settings(audio={"locale": "pt-BR"}), recipe=PARTIAL_RECIPE, locales=locales)
    assert k.audio[0].text == "Sessão iniciada."
    k.run(4, steak(PREP))
    k.run(30, steak(SEAR))
    k.run(25)
    seen, lost = k.last("steaks_seen"), k.last("lost")
    assert seen.locale == lost.locale == "en-US"
    assert "Steak #1" in lost.text  # the name follows the text's language
    assert [e.code for e in k.errors] == ["locale_fallback"]


def test_audio_test_uses_the_requested_locale() -> None:
    k = Kitchen()
    for locale, text in (
        ("pt-BR", "Este é um teste de voz."),
        (None, "This is a voice test."),
        ("fr-FR", "This is a voice test."),
    ):
        k.engine.test_audio(locale)
        assert k.audio[-1].key == "test" and k.audio[-1].text == text


@pytest.mark.parametrize(
    ("ms", "en", "pt"),
    [
        (150_000, "2 minutes 30 seconds", "2 minutos e 30 segundos"),
        (60_000, "1 minute", "1 minuto"),
        (1000, "1 second", "1 segundo"),
        (0, "0 seconds", "0 segundos"),
    ],
)
def test_durations(ms: int, en: str, pt: str) -> None:
    locales = load_locales()
    assert locales["en-US"].format.duration(ms) == en and locales["pt-BR"].format.duration(ms) == pt


def test_lists() -> None:
    en = load_locales()["en-US"].format
    assert [en.join(["#1", "#2", "#3"][:n]) for n in range(4)] == ["", "#1", "#1 and #2", "#1, #2 and #3"]


def test_broken_locale_file_is_reported(tmp_path: Path) -> None:
    text = (Path(__file__).resolve().parents[1] / "locales" / "en-US.yaml").read_text()
    (tmp_path / "xx.yaml").write_text(text.replace("Flip {steaks} now", "Flip {who} now"))
    with pytest.raises(ValueError, match=r"xx.yaml: messages.flip_now: unknown placeholder \{who\}"):
        load_locales(tmp_path)

"""Voice announcements: prompt lookup, localization, coalescing, rate limits (CONTRACT §1.6)."""

from __future__ import annotations

import logging
import string
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple

import yaml
from pydantic import BaseModel, ConfigDict
from ulid import ULID

from backend.core.recipes import DEFAULT_LOCALE, RecipeDef, template_problem
from backend.shared.schemas import AudioEvent, AudioPriority, AudioSettings

log = logging.getLogger(__name__)

LOCALES_DIR = Path(__file__).parent / "locales"
COALESCE_MS = 2000
INFO_INTERVAL_MS = 5000
REPEAT_GUARD_MS = 2000
EXPIRY_MS = 8000
URGENT_EXPIRY_MS = 15000

URGENT = frozenset({"flip_now", "move_now", "done", "reminder"})
INFO = frozenset({"steaks_seen", "moved", "found", "camera_restored", "scene_degraded"})
DETECTION_CHATTER = frozenset({"steaks_seen", "moved", "found"})


# --------------------------------------------------------------------------- locales


class PluralForm(BaseModel):
    model_config = ConfigDict(extra="forbid")
    one: str
    other: str

    def render(self, n: int) -> str:
        return (self.one if n == 1 else self.other).format(n=n)


class LocaleFormat(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pair: str
    separator: str
    last: str
    article: str = ""
    minute: PluralForm
    second: PluralForm
    duration_join: str

    def join(self, items: Sequence[str]) -> str:
        if len(items) <= 1:
            return "".join(items)
        if len(items) == 2:
            return self.pair.join(items)
        return self.separator.join(items[:-1]) + self.last + items[-1]

    def duration(self, ms: int) -> str:
        minutes, seconds = divmod(max(0, round(ms / 1000)), 60)
        parts = [self.minute.render(minutes)] if minutes else []
        if seconds or not minutes:
            parts.append(self.second.render(seconds))
        return self.duration_join.join(parts)


class LocaleData(BaseModel):
    model_config = ConfigDict(extra="forbid")
    format: LocaleFormat
    messages: dict[str, str]


def load_locales(directory: Path = LOCALES_DIR) -> dict[str, LocaleData]:
    """``<locale>.yaml`` files. Adding a locale is adding a file."""
    locales: dict[str, LocaleData] = {}
    for path in sorted(directory.glob("*.yaml")):
        data = LocaleData.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
        for key, text in data.messages.items():
            if problem := template_problem(text):
                raise ValueError(f"{path.name}: messages.{key}: {problem}")
        locales[path.stem] = data
    return locales


# --------------------------------------------------------------------------- rendering


@dataclass(frozen=True, slots=True)
class PromptArgs:
    numbers: tuple[int, ...] = ()
    zone_id: str | None = None
    duration_ms: int = 0
    seconds: int = 0
    count: int = 0


class Rendered(NamedTuple):
    text: str
    params: dict[str, str | int | float]
    locale: str


class PromptRenderer:
    def __init__(self, recipe: RecipeDef, locales: Mapping[str, LocaleData]) -> None:
        self._recipe = recipe
        self._locales = locales

    def render(self, key: str, variants: Sequence[str], args: PromptArgs, locale: str) -> Rendered:
        """Falls back to en-US as a whole, so text, names and ``locale`` always agree."""
        template = self._lookup(key, variants, locale)
        if template is None:
            locale = DEFAULT_LOCALE
            template = self._lookup(key, variants, locale)
        if template is None:
            raise KeyError(f"no prompt for '{key}'")
        values = self._values(args, locale)
        used = {name for _, name, _, _ in string.Formatter().parse(template) if name}
        params: dict[str, str | int | float] = {
            ("steaks" if name == "the_steaks" else name): values["steaks" if name == "the_steaks" else name]
            for name in sorted(used)
        }
        return Rendered(template.format_map(values), params, locale)

    def _lookup(self, key: str, variants: Sequence[str], locale: str) -> str | None:
        data = self._locales.get(locale)
        if data is None:  # without its formatting rules the text would mix languages
            return None
        for texts in (self._recipe.prompts.get(locale, {}), data.messages):
            for name in (*(f"{key}.{v}" for v in variants), key):
                if name in texts:
                    return texts[name]
        return None

    def _values(self, args: PromptArgs, locale: str) -> dict[str, str | int]:
        prompts = self._recipe.prompts.get(locale, {})
        fmt = self._locales[locale].format
        label = prompts.get("object_label", self._recipe.recipe.object.label)
        names = [f"{label} #{n}" if i == 0 else f"#{n}" for i, n in enumerate(args.numbers)]
        zone = args.zone_id or ""
        return {
            "steak": fmt.join(names),
            "steaks": fmt.join(names),
            "the_steaks": fmt.join([fmt.article + name for name in names]),
            "count": args.count,
            "duration": fmt.duration(args.duration_ms),
            "seconds": args.seconds,
            "zone": prompts.get(f"zone.{zone}", self._recipe.zone_label(zone)),
        }


# --------------------------------------------------------------------------- announcer


class Alert(NamedTuple):
    """What makes two steaks' alerts the same announcement."""

    key: str  # pre_alert | flip_now | move_now | done | reminder
    action: str
    step_id: str
    zone_id: str | None


@dataclass(slots=True)
class _Pending:
    alert: Alert
    since: int
    numbers: list[int] = field(default_factory=list)


class Announcer:
    def __init__(
        self,
        renderer: PromptRenderer,
        settings: AudioSettings,
        to_wall: Callable[[int], int],
        emit: Callable[[AudioEvent], None],
        warn: Callable[[str, str], None],
    ) -> None:
        self.renderer = renderer
        self.settings = settings
        self._to_wall = to_wall
        self._emit = emit
        self._warn = warn
        self._warned_locales: set[str] = set()
        self._pending: list[_Pending] = []
        self._last_info: int | None = None
        self._last_said: dict[str, int] = {}

    def clear(self) -> None:
        self._pending.clear()
        self._last_said.clear()
        self._last_info = None

    def say(
        self,
        key: str,
        now: int,
        *,
        variants: Sequence[str] = (),
        args: PromptArgs = PromptArgs(),
        step_id: str | None = None,
        locale: str | None = None,
        priority: AudioPriority | None = None,
    ) -> None:
        if priority is None:
            priority = "urgent" if key in URGENT else "info" if key in INFO else "normal"
        if key in DETECTION_CHATTER:
            if not self.settings.announce_detections:
                return
            if self._last_info is not None and now - self._last_info < INFO_INTERVAL_MS:
                return
            self._last_info = now
        steak_ids = [f"steak-{n}" for n in args.numbers]
        dedupe_key = ":".join(
            [key, *([",".join(steak_ids)] if steak_ids else []), *([step_id] if step_id else [])]
        )
        said = self._last_said.get(dedupe_key)
        if said is not None and now - said < REPEAT_GUARD_MS and key != "test":
            return
        self._last_said[dedupe_key] = now
        wanted = locale or self.settings.locale
        rendered = self.renderer.render(key, variants, args, wanted)
        if rendered.locale != wanted and wanted not in self._warned_locales:
            self._warned_locales.add(wanted)
            log.warning("No '%s' prompt for '%s', falling back to %s", wanted, key, DEFAULT_LOCALE)
            self._warn(
                "locale_fallback", f"Voice prompts for {wanted} are incomplete; using {DEFAULT_LOCALE}."
            )
        created = self._to_wall(now)
        self._emit(
            AudioEvent(
                id=str(ULID.from_timestamp(created / 1000)),
                key=key,
                params=rendered.params,
                text=rendered.text,
                locale=rendered.locale,
                priority=priority,
                chime=priority == "urgent",
                steak_ids=steak_ids,
                dedupe_key=dedupe_key,
                created_at=created,
                expires_at=created + (URGENT_EXPIRY_MS if priority == "urgent" else EXPIRY_MS),
            )
        )

    def queue(self, alert: Alert, number: int, now: int) -> None:
        """Announce at the next flush, merged with the same alert for other steaks."""
        for pending in self._pending:
            if pending.alert == alert:
                if number not in pending.numbers:
                    pending.numbers.append(number)
                return
        self._pending.append(_Pending(alert, now, [number]))

    def flush(
        self,
        now: int,
        still_valid: Callable[[Alert, int], bool],
        joins_within: Callable[[Alert, int], bool],
        seconds_left: Callable[[int], int],
    ) -> None:
        """Speak pending alerts.

        An alert is only held back while another steak is about to raise the same one
        (``joins_within``), at most ``COALESCE_MS``. A lone alert is never delayed.
        """
        waiting: list[_Pending] = []
        for pending in self._pending:
            pending.numbers = [n for n in pending.numbers if still_valid(pending.alert, n)]
            if not pending.numbers:
                continue
            left = pending.since + COALESCE_MS - now
            if left > 0 and joins_within(pending.alert, left):
                waiting.append(pending)
                continue
            alert, numbers = pending.alert, sorted(pending.numbers)
            many = ["many"] if len(numbers) > 1 else []
            self.say(
                alert.key,
                now,
                variants=[*many, alert.step_id, alert.action],
                args=PromptArgs(tuple(numbers), alert.zone_id, seconds=seconds_left(numbers[0])),
                step_id=alert.step_id,
            )
        self._pending = waiting

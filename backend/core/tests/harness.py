"""A scripted kitchen: drives the engine with hand-made frames on a ``FakeClock``."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from backend.core.announcer import LocaleData
from backend.core.clock import FakeClock
from backend.core.engine import EngineListener, SessionEngine
from backend.core.models import SteakEntity
from backend.core.projection import build_state
from backend.core.recipes import RecipeDef, load_recipe
from backend.core.sim.scenario import Scenario
from backend.shared.schemas import (
    AudioEvent,
    DomainEvent,
    ErrorPayload,
    SessionState,
    Settings,
    SteakActionRequest,
)
from backend.shared.types import Appearance, BBox, Detection, DetectionFrame, FrameQuality

RECIPE = load_recipe(Path(__file__).resolve().parents[3] / "recipes" / "pan-seared-steak.yaml")
LABELS = {z.id: (z.label, z.color) for z in RECIPE.recipe.zones}
ZONES = Scenario(name="z", duration_s=1, objects=[]).zone_config("test", LABELS)

PREP = BBox(0.05, 0.62, 0.10, 0.09)
PREP_2 = BBox(0.17, 0.62, 0.10, 0.09)
SEAR = BBox(0.37, 0.25, 0.11, 0.09)
SEAR_2 = BBox(0.52, 0.55, 0.11, 0.09)
BASTE = BBox(0.75, 0.40, 0.11, 0.09)
NOWHERE = BBox(0.05, 0.10, 0.11, 0.09)

RAW = Appearance((120, 165, 145), 0.1)
SEARED = Appearance((70, 145, 150), 0.8)

FRAME_MS = 250
TICK_MS = 50


def steak(box: BBox, track: int | None = 1, score: float = 0.7, look: Appearance | None = None) -> Detection:
    return Detection(box, score, "steak", "target", track, look)


def hand(over: BBox) -> Detection:
    return Detection(over, 0.6, "hand", "occluder", None, None)


def make_settings(**sections: dict[str, object]) -> Settings:
    """The defaults, speaking English: that's what the tests' expected sentences are in."""
    base = Settings().model_dump()
    base["audio"]["locale"] = "en-US"
    for name, values in sections.items():
        base[name] = {**base[name], **values}
    return Settings.model_validate(base)


class Kitchen:
    def __init__(
        self,
        settings: Settings | None = None,
        *,
        recipe: RecipeDef = RECIPE,
        locales: Mapping[str, LocaleData] | None = None,
        zones: bool = True,
        start: bool = True,
    ) -> None:
        self.clock = FakeClock()
        self.events: list[DomainEvent] = []
        self.audio: list[AudioEvent] = []
        self.errors: list[ErrorPayload] = []
        self.engine = SessionEngine(
            recipe,
            settings or make_settings(),
            self.clock,
            EngineListener(self.events.append, self.audio.append, self.errors.append),
            locales,
        )
        if zones:
            self.engine.set_zones(ZONES)
        self._frame_id = 0
        if start:
            self.engine.start()

    def frame(
        self, *targets: Detection, occluders: tuple[Detection, ...] = (), degraded: bool = False
    ) -> None:
        self._frame_id += 1
        now = self.clock.mono_ms()
        quality = FrameQuality(300, 120, 2, degraded, ("blur",) if degraded else ())
        self.engine.on_frame(
            DetectionFrame(
                self._frame_id, now, self.clock.wall_ms(), 1280, 720, targets, occluders, quality, 40
            )
        )

    def run(
        self,
        seconds: float,
        *targets: Detection,
        occluders: tuple[Detection, ...] = (),
        degraded: bool = False,
    ) -> None:
        """The same scene for ``seconds``, at 4 FPS."""
        for i in range(round(seconds * 1000 / TICK_MS)):
            if i % (FRAME_MS // TICK_MS) == 0:
                self.frame(*targets, occluders=occluders, degraded=degraded)
            self.engine.tick()
            self.clock.advance(TICK_MS)

    def idle(self, seconds: float) -> None:
        """Time passes without any frame."""
        for _ in range(round(seconds * 1000 / TICK_MS)):
            self.engine.tick()
            self.clock.advance(TICK_MS)

    def act(self, action: str, steak_id: str = "steak-1", **params: object) -> None:
        self.engine.apply_action(steak_id, SteakActionRequest.model_validate({"action": action, **params}))

    def __getitem__(self, number: int) -> SteakEntity:
        return next(s for s in self.engine.steaks if s.number == number)

    def elapsed(self, number: int = 1) -> int:
        timer = self[number].progress.timer
        assert timer is not None
        return timer.elapsed(self.clock.mono_ms())

    def step(self, number: int = 1) -> str:
        return RECIPE.recipe.steps[self[number].progress.step_index].id

    def state(self) -> SessionState:
        return build_state(self.engine)

    def kinds(self) -> list[str]:
        return [e.kind for e in self.events]

    def phase(self, number: int = 1) -> str:
        return self[number].phase

    def sight(self, number: int = 1) -> str:
        return self[number].sighting.visibility.state

    def said(self) -> list[str]:
        return [a.key for a in self.audio]

    def last(self, key: str) -> AudioEvent:
        return next(a for a in reversed(self.audio) if a.key == key)


def on_griddle(settings: Settings | None = None, look: Appearance | None = None) -> Kitchen:
    """One steak (track 1), 5 s into side one."""
    k = Kitchen(settings)
    k.run(5, steak(SEAR, look=look))
    assert k.step() == "sear_side_1"
    return k


def flip_due(settings: Settings | None = None, look: Appearance | None = None) -> Kitchen:
    k = on_griddle(settings, look)
    k.run(146, steak(SEAR, look=look))
    assert k.phase() == "action_due"
    return k


def move_due() -> Kitchen:
    k = flip_due()
    k.act("mark_flipped")
    k.run(151, steak(SEAR))
    assert k.phase() == "action_due" and k.step() == "sear_side_2"
    return k

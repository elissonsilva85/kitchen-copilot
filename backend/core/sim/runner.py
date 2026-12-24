"""Run a scenario through the engine offline, as fast as possible, on a ``FakeClock``."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from backend.core.clock import FakeClock
from backend.core.engine import EngineListener, SessionEngine
from backend.core.recipes import RecipeDef
from backend.core.sim.scenario import Scenario
from backend.shared.schemas import AudioEvent, DomainEvent, Settings

TICK_MS = 50


@dataclass(slots=True)
class ScenarioRun:
    scenario: Scenario
    engine: SessionEngine
    clock: FakeClock
    fps: float
    events: list[tuple[float, DomainEvent]] = field(default_factory=list)
    audio: list[tuple[float, AudioEvent]] = field(default_factory=list)
    t: float = 0.0
    _frame_id: int = 0
    _next_frame_ms: float = 0.0
    _now_ms: int = 0

    def until(self, t: float) -> ScenarioRun:
        """Advance to ``t`` seconds. Can be called repeatedly, with manual actions in between."""
        while self._now_ms < t * 1000:
            if self._now_ms >= self._next_frame_ms:
                self._next_frame_ms += 1000 / self.fps
                self._frame_id += 1
                if self.scenario.camera_up(self.t):
                    self.engine.on_frame(
                        self.scenario.frame_at(
                            self.t, self._frame_id, self.clock.mono_ms(), self.clock.wall_ms()
                        )
                    )
            self.engine.tick()
            self.clock.advance(TICK_MS)
            self._now_ms += TICK_MS
            self.t = self._now_ms / 1000
        return self

    def finish(self) -> ScenarioRun:
        return self.until(self.scenario.duration_s)

    def event_log(self, *kinds: str) -> list[tuple[str, str | None]]:
        return [(e.kind, e.steak_id) for _, e in self.events if not kinds or e.kind in kinds]

    def audio_keys(self) -> list[str]:
        return [a.key for _, a in self.audio]


def start_scenario(
    scenario: Scenario,
    recipe: RecipeDef,
    settings: Settings | None = None,
    configure: Callable[[SessionEngine], None] | None = None,
) -> ScenarioRun:
    clock = FakeClock()
    settings = settings or Settings()
    engine = SessionEngine(recipe, settings, clock)
    run = ScenarioRun(scenario, engine, clock, settings.detection.inference_fps)
    engine.listener = EngineListener(
        on_event=lambda e: run.events.append((run.t, e)), on_audio=lambda a: run.audio.append((run.t, a))
    )
    labels = {z.id: (z.label, z.color) for z in recipe.recipe.zones}
    engine.set_zones(scenario.zone_config("test", labels))
    if configure:
        configure(engine)
    engine.start()
    return run

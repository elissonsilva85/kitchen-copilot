"""SessionEngine: the recipe-driven state machine that ties the core together.

``on_frame()`` turns detections into identity, presence, flips and zone transitions.
``tick()`` (10 Hz) drives everything that depends on time alone: due actions, alerts, reminders.
Timers live on the injected clock, so they keep going when frames stop.

Single-threaded: call everything from the event-loop thread.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from ulid import ULID

from backend.core.announcer import Alert, Announcer, LocaleData, PromptArgs, PromptRenderer, load_locales
from backend.core.clock import WallMapper
from backend.core.flip import Disturbance, FlipConfig, View
from backend.core.models import (
    MAX_ACTIVE_STEAKS,
    ActionError,
    HistoryEntry,
    Sighting,
    SteakEntity,
    StepProgress,
    UndoPoint,
)
from backend.core.presence import ZoneChange, any_covers
from backend.core.recipes import RecipeDef, resolve_params, step_duration_ms
from backend.core.registry import Rebind, SteakRegistry, Track
from backend.core.timers import StepTimer
from backend.core.zones import ZoneMap
from backend.shared.protocols import Clock
from backend.shared.schemas import (
    AdjustTimeAction,
    AudioEvent,
    DismissAction,
    DomainEvent,
    EndedBy,
    ErrorPayload,
    MarkFlippedAction,
    MarkMovedAction,
    Presence,
    RecipeStep,
    RestartStepAction,
    SessionStatus,
    Settings,
    SkipStepAction,
    SteakActionRequest,
    SwapWithAction,
    UndoAction,
    ZoneConfig,
)
from backend.shared.types import BBox, Detection, DetectionFrame

log = logging.getLogger(__name__)

CAMERA_LOST_MS = 5000
MAX_FRAME_GAP_MS = 2000  # a longer gap between frames is "no information", not absence
SCENE_DEBOUNCE_MS = 2000
SEEN_DEBOUNCE_MS = 3000
TOO_MANY_NOTICE_MS = 5000
MIN_PRE_ALERT_MS = 3000  # a pre-alert closer than this to the alert itself is noise

DUE_KEYS = {"flip": "flip_now", "move": "move_now", "remove": "done", "custom": "reminder"}

EventValue = str | int | float | bool | None


def _ignore(_: object) -> None:
    return None


@dataclass(slots=True)
class EngineListener:
    """Where the engine sends its output. Callbacks run synchronously on the caller's thread."""

    on_event: Callable[[DomainEvent], None] = _ignore
    on_audio: Callable[[AudioEvent], None] = _ignore
    on_error: Callable[[ErrorPayload], None] = _ignore
    on_change: Callable[[], None] = lambda: None


def _valid_box(b: BBox) -> bool:
    return all(math.isfinite(v) for v in b.xyxy) and b.w > 0 and b.h > 0


class SessionEngine:
    def __init__(
        self,
        recipe: RecipeDef,
        settings: Settings,
        clock: Clock,
        listener: EngineListener | None = None,
        locales: Mapping[str, LocaleData] | None = None,
        flip: FlipConfig | None = None,
    ) -> None:
        self.clock = clock
        self.to_wall = WallMapper(clock)
        self.listener = listener or EngineListener()
        self.settings = settings
        self.recipe = recipe
        self.zones = ZoneMap(None, recipe.zone_ids)
        self.session_id = self._ulid()
        self.status: SessionStatus = "idle"
        self.started_ms: int | None = None
        self.paused_ms: int | None = None
        self.steaks: list[SteakEntity] = []
        self.frame: DetectionFrame | None = None
        self.occluders: tuple[Detection, ...] = ()
        self.camera_lost = False

        self._locales = locales if locales is not None else load_locales()
        self._flip = flip or FlipConfig()
        self._registry = SteakRegistry()
        self._announcer = Announcer(
            PromptRenderer(recipe, self._locales),
            settings.audio,
            self.to_wall,
            lambda audio: self.listener.on_audio(audio),
            lambda code, msg: self.listener.on_error(ErrorPayload(code=code, message=msg, recoverable=True)),
        )
        self._next_number = 1
        self._transition_seq = 0
        self._frame_at: int | None = None  # capture time of the last frame
        self._signal_since = clock.mono_ms()  # last frame received (or when we started expecting one)
        self._frame_interval_ms = 0.0
        self._scene_degraded = False  # debounced
        self._scene_flip_since: int | None = None
        self._new_steaks_since: int | None = None
        self._refused_since: int | None = None

    # ------------------------------------------------------------------ configuration

    @property
    def in_session(self) -> bool:
        return self.status in ("running", "paused")

    def set_recipe(self, recipe: RecipeDef) -> None:
        """Only between sessions. Zones must be set again: their IDs belong to the recipe."""
        self.recipe = recipe
        self._announcer.renderer = PromptRenderer(recipe, self._locales)
        self.zones = ZoneMap(None, recipe.zone_ids)
        self._changed()

    def set_zones(self, config: ZoneConfig | None) -> None:
        self.zones = ZoneMap(config, self.recipe.zone_ids)
        self._changed()

    def apply_settings(self, settings: Settings) -> None:
        """New timer params only affect steps that haven't started (use adjust_time for those)."""
        self.settings = settings
        self._announcer.settings = settings.audio
        self._changed()

    # ------------------------------------------------------------------ session lifecycle

    def start(self) -> None:
        if self.in_session:
            raise ActionError("session_running", "A session is already running.")
        if self.status == "finished":
            self.session_id = self._ulid()
        self._clear()
        now = self.clock.mono_ms()
        self.started_ms, self._signal_since = now, now
        self._set_status("running")
        self._announcer.say("session_started" if self.zones.complete else "zones_missing", now)

    def pause(self) -> None:
        self._require_session()
        if self.status == "paused":
            return
        now = self.clock.mono_ms()
        self.paused_ms = now
        for timer in self._all_timers():
            timer.hold("session", now)
        self._set_status("paused")

    def resume(self) -> None:
        self._require_session()
        if self.status == "running":
            return
        now = self.clock.mono_ms()
        self.paused_ms = None
        self._signal_since = max(self._signal_since, now)
        for timer in self._all_timers():
            timer.release("session", now)
        self._set_status("running")

    def stop(self) -> None:
        self._require_session()
        now = self.clock.mono_ms()
        for timer in self._all_timers():
            timer.hold("finished", now)
        self.paused_ms = None
        self._announcer.clear()
        self._set_status("finished")

    def reset(self) -> None:
        self._clear()
        self.session_id = self._ulid()
        self._set_status("idle")

    def undo(self) -> None:
        """Revert the most recent transition of any steak."""
        self._require_session()
        candidates = [s for s in self.steaks if s.undo_point is not None and s.phase != "removed"]
        if not candidates:
            raise ActionError("invalid_action", "Nothing to undo.")
        self._undo(max(candidates, key=lambda s: s.undo_point.seq if s.undo_point else 0))
        self._changed()

    def test_audio(self, locale: str | None) -> None:
        self._announcer.say("test", self.clock.mono_ms(), locale=locale)

    def _clear(self) -> None:
        self.steaks = []
        self.started_ms = self.paused_ms = None
        self.camera_lost = False
        self._next_number = 1
        self._transition_seq = 0
        self._new_steaks_since = self._refused_since = None
        self._registry.clear()
        self._announcer.clear()

    def _set_status(self, status: SessionStatus) -> None:
        self.status = status
        self._event("session_status", None, f"Session {status}", status=status)
        self._changed()

    def _require_session(self) -> None:
        if not self.in_session:
            raise ActionError("session_not_running", "No session is running.")

    def _all_timers(self) -> list[StepTimer]:
        """Including undo points, so undoing after a pause doesn't count the pause as cooking."""
        progresses = [s.progress for s in self.steaks]
        progresses += [s.undo_point.progress for s in self.steaks if s.undo_point]
        return [p.timer for p in progresses if p.timer]

    # ------------------------------------------------------------------ frames

    def on_frame(self, frame: DetectionFrame) -> None:
        """Never raises: one bad frame must not stop a cooking session."""
        try:
            self._process_frame(frame)
        except Exception:
            log.exception("Skipping frame %s", frame.frame_id)
        self._changed()

    def _process_frame(self, frame: DetectionFrame) -> None:
        now = self.clock.mono_ms()
        previous = self._frame_at
        at = min(frame.captured_mono_ms, now)
        if now - at > CAMERA_LOST_MS:  # not on our clock
            at = now
        at = max(at, previous) if previous is not None else at
        gap = at - previous if previous is not None else 0
        self._frame_at, self._signal_since = at, now
        if 0 < gap <= MAX_FRAME_GAP_MS:
            self._frame_interval_ms += (gap - self._frame_interval_ms) * (
                0.2 if self._frame_interval_ms else 1.0
            )
        self.frame = frame
        self.occluders = tuple(d for d in frame.occluders if _valid_box(d.bbox))
        if self.camera_lost:
            self.camera_lost = False
            self._event("scene_ok", None, "Camera signal is back", reason="no_signal")
            self._announcer.say("camera_restored", now)
        if not self.in_session:
            return
        self._watch_scene(frame, now)
        if gap > MAX_FRAME_GAP_MS:
            for steak in self.steaks:
                steak.sighting.zones.miss()

        degraded = frame.quality.degraded
        cfg = self.settings.tracking
        update = self._registry.update(
            [d for d in frame.targets if _valid_box(d.bbox)],
            at,
            self.steaks,
            self.recipe,
            self.zones.best_zone,
            cfg,
            self._effective_fps(),
        )
        for rebind in update.rebinds:
            self._rebound(rebind, at)
        tools = [d.bbox for d in self.occluders]
        dt = min(gap, MAX_FRAME_GAP_MS)
        for steak in list(self.steaks):
            det = update.observed.get(steak.id)
            if det is not None:
                self._seen(steak, det, tools, at, degraded)
            else:
                neighbors = [d.bbox for sid, d in update.observed.items() if sid != steak.id]
                self._unseen(steak, tools, neighbors, dt, at, degraded)
        if not degraded:
            for track in update.ready:
                self._create(track, at)

    def _effective_fps(self) -> float:
        """The configured rate, or the measured one when the machine can't keep up."""
        configured = self.settings.detection.inference_fps
        if self._frame_interval_ms <= 0:
            return configured
        return min(configured, 1000 / self._frame_interval_ms)

    def _watch_scene(self, frame: DetectionFrame, now: int) -> None:
        if frame.quality.degraded == self._scene_degraded:
            self._scene_flip_since = None
            return
        if self._scene_flip_since is None:
            self._scene_flip_since = now
        if now - self._scene_flip_since < SCENE_DEBOUNCE_MS:
            return
        self._scene_flip_since = None
        self._scene_degraded = frame.quality.degraded
        if self._scene_degraded:
            reasons = ",".join(frame.quality.reasons)
            self._event("scene_degraded", None, f"Poor visibility ({reasons})", reason=reasons)
            self._announcer.say("scene_degraded", now)
        else:
            self._event("scene_ok", None, "Visibility is back to normal")

    def _create(self, track: Track, at: int) -> None:
        active = [s for s in self.steaks if s.active]
        if len(active) >= MAX_ACTIVE_STEAKS:
            self._refused_since = at
            active[-1].progress.attention["too_many_steaks"] = (
                f"Only {MAX_ACTIVE_STEAKS} items can be tracked at once."
            )
            return
        det = track.detection
        steak = SteakEntity(
            self._next_number, Sighting(track.track_id, det.bbox, det.score, at, det.appearance)
        )
        self._next_number += 1
        assert track.zone is not None  # only zoned tracks become steaks
        steak.sighting.zones.seed(track.zone, track.hits[0], at)
        steak.sighting.disturbance.clear(View(at, det.bbox, det.score, det.appearance), 1.0, 0)
        self.steaks.append(steak)
        self._registry.adopt(track)
        self._new_steaks_since = at
        self._event(
            "steak_created", steak, f"{steak.label} detected", track_id=track.track_id, zone_id=track.zone
        )

    def _rebound(self, rebind: Rebind, at: int) -> None:
        steak = rebind.steak
        self._event(
            "track_rebound",
            steak,
            f"{steak.label} re-identified after {rebind.gap_ms / 1000:.1f} s",
            old_track_id=rebind.old_track_id,
            new_track_id=rebind.new_track_id,
            reason=rebind.reason,
            gap_ms=rebind.gap_ms,
        )
        if rebind.zone is not None and rebind.reason == "reid_expected_zone":
            steak.sighting.zones.seed(rebind.zone, rebind.track_since, at)

    # ------------------------------------------------------------------ presence

    def _seen(self, steak: SteakEntity, det: Detection, tools: list[BBox], at: int, degraded: bool) -> None:
        sighting, cfg = steak.sighting, self.settings.tracking
        if steak.phase == "removed":
            self._restore(steak, at)
        before = sighting.visibility.state
        covered = any_covers(tools, det.bbox)
        sighting.bbox, sighting.score, sighting.last_seen_ms = det.bbox, det.score, at
        sighting.appearance = det.appearance or sighting.appearance
        sighting.visibility.seen(covered)
        self._presence_changed(steak, before, at)
        if degraded:  # what we see can't be trusted: no zone change, no flip (CONTRACT §5.8)
            sighting.zones.miss()
            return
        if covered:
            sighting.disturbance.obstructed(True)
        else:
            view = View(at, det.bbox, det.score, det.appearance)
            ended = sighting.disturbance.clear(view, cfg.reid_max_dist, cfg.flip_window_ms)
            if ended is not None:
                self._disturbance_ended(steak, ended, at)
        change = sighting.zones.observe(self.zones.best_zone(det.bbox), at, cfg)
        if change is not None:
            self._zone_changed(steak, change, at)

    def _unseen(
        self, steak: SteakEntity, tools: list[BBox], neighbors: list[BBox], dt: int, at: int, degraded: bool
    ) -> None:
        if steak.phase == "removed":
            return
        sighting, cfg = steak.sighting, self.settings.tracking
        before = sighting.visibility.state
        by_tool = any_covers(tools, sighting.bbox)
        frozen = by_tool or degraded or any_covers(neighbors, sighting.bbox)
        sighting.visibility.missed(dt, frozen, cfg)
        sighting.zones.miss()
        if not degraded:
            sighting.disturbance.obstructed(by_tool)
        self._presence_changed(steak, before, at)
        if sighting.visibility.expired(cfg) and steak.phase != "done":
            self._remove(steak, at)

    def _presence_changed(self, steak: SteakEntity, before: Presence, at: int) -> None:
        after = steak.sighting.visibility.state
        if after == before or steak.phase == "done":
            return
        self._event("presence_changed", steak, f"{steak.label} is {after}", from_state=before, to_state=after)
        if after == "lost":
            self._lost(steak, at)
        elif before == "lost":
            steak.progress.attention.pop("lost", None)
            self._event("steak_found", steak, f"{steak.label} found again")
            self._announcer.say("found", at, args=PromptArgs((steak.number,)))

    def _lost(self, steak: SteakEntity, at: int) -> None:
        self._event("steak_lost", steak, f"{steak.label} lost", zone_id=steak.zone_id)
        if self._pending_kind(steak) == "remove":  # it was due to come off: it did
            self._finish(steak, at, "removed")
            return
        steak.progress.attention["lost"] = f"{steak.label} is out of sight."
        if steak.phase in ("cooking", "action_due"):
            self._announcer.say("lost", at, args=PromptArgs((steak.number,)))

    def _remove(self, steak: SteakEntity, at: int) -> None:
        p = steak.progress
        steak.phase_before_removal, p.phase = p.phase, "removed"
        if p.timer:
            p.timer.hold("removed", at)
        p.attention.clear()
        self._event("steak_removed", steak, f"{steak.label} removed: not seen for too long")

    def _restore(self, steak: SteakEntity, at: int) -> None:
        p = steak.progress
        p.phase = steak.phase_before_removal or "waiting"
        steak.phase_before_removal = None
        if p.timer:
            p.timer.release("removed", at)

    # ------------------------------------------------------------------ transitions

    def _step(self, steak: SteakEntity) -> RecipeStep:
        return self.recipe.recipe.steps[steak.progress.step_index]

    def _pending_kind(self, steak: SteakEntity) -> str | None:
        done = self._step(steak).on_complete
        return done.action if steak.phase == "action_due" and done else None

    def _disturbance_ended(self, steak: SteakEntity, disturbance: Disturbance, at: int) -> None:
        done = self._step(steak).on_complete
        timer = steak.progress.timer
        if done is None or done.action != "flip" or timer is None:
            return
        if steak.phase == "action_due":
            early = False
            if not disturbance.is_flip(self._flip):
                return
        elif steak.phase == "cooking" and self.settings.tracking.allow_early_flip:
            early = True
            if not disturbance.is_early_flip(self._flip, timer.elapsed(at) / max(timer.duration_ms, 1)):
                return
        else:  # not due yet: never advances the step (CONTRACT §5.6)
            return
        note = " (early)" if early else ""
        self._event(
            "flip_detected",
            steak,
            f"{steak.label} flipped{note}",
            early=early,
            disturbance_ms=disturbance.duration_ms,
        )
        self._flipped(steak, at, "auto_flip", early)

    def _flipped(self, steak: SteakEntity, at: int, ended_by: EndedBy, early: bool = False) -> None:
        self._advance(steak, self.recipe.next_timed(steak.progress.step_index), at, ended_by)
        if steak.progress.timer:
            step_id = self._step(steak).id
            self._announcer.say(
                "flipped",
                at,
                variants=["early", step_id] if early else [step_id],
                args=PromptArgs((steak.number,), duration_ms=steak.progress.timer.duration_ms),
                step_id=step_id,
            )

    def _zone_changed(self, steak: SteakEntity, change: ZoneChange, now: int) -> None:
        self._zone_events(steak, change.from_zone, change.to_zone, manual=False)
        if not steak.active:
            return
        zone, step = change.to_zone, self._step(steak)
        if self._pending_kind(steak) == "remove" and zone != step.zone_id:
            self._finish(steak, change.at_ms, "removed")
        elif zone is None:
            return  # in transit: only entering another zone means something
        elif zone == step.zone_id:
            self._back_in_step_zone(steak, change.at_ms)
        elif (target := self.recipe.next_timed(steak.progress.step_index, zone)) is not None:
            self._moved(steak, target, change.at_ms, now, "auto_move")
        elif steak.progress.timer is None:
            return
        elif not self.recipe.is_cooking_zone(zone):
            self._off_heat(steak, zone, now)
        else:
            here, expected = self.recipe.zone_label(zone), self.recipe.zone_label(step.zone_id)
            steak.progress.attention["unexpected_zone"] = f"{steak.label} is in {here}, expected {expected}."
            self._announcer.say("unexpected_zone", now, args=PromptArgs((steak.number,), zone))

    def _back_in_step_zone(self, steak: SteakEntity, at: int) -> None:
        p = steak.progress
        p.attention.pop("unexpected_zone", None)
        if p.phase == "paused" and p.timer:
            p.phase = "cooking"  # if the time is already up, the next tick makes it due again
            p.timer.release("zone", at)

    def _off_heat(self, steak: SteakEntity, zone: str, now: int) -> None:
        """Confirmed in a non-cooking zone: the only move that pauses a timer (CONTRACT §5.4)."""
        p = steak.progress
        if p.phase not in ("cooking", "action_due") or p.timer is None:
            return
        p.phase, p.due_since, p.reminders_sent = "paused", None, 0
        p.timer.hold("zone", now)
        p.attention.pop("action_overdue", None)
        p.attention["unexpected_zone"] = f"{steak.label} is off the heat. Timer paused."
        self._announcer.say(
            "unexpected_zone",
            now,
            variants=["paused"],
            args=PromptArgs((steak.number,), zone),
            priority="info",
        )

    def _moved(self, steak: SteakEntity, target: int, at: int, now: int, ended_by: EndedBy) -> None:
        """Entered the zone of a later step. The timer starts at the first evidence (``at``)."""
        had_timer = steak.progress.timer is not None
        skipped = self._advance(steak, target, at, ended_by)
        step = self._step(steak)
        timer = steak.progress.timer
        args = PromptArgs((steak.number,), step.zone_id, timer.duration_ms if timer else 0)
        if skipped:
            steak.progress.attention["skipped_step"] = f"{steak.label} skipped: {', '.join(skipped)}."
            self._announcer.say("unexpected_zone", now, variants=["skipped"], args=args)
        elif had_timer:
            self._announcer.say("moved", now, args=args)
        self._announcer.say("step_started", now, variants=[step.id], args=args, step_id=step.id)

    def _advance(self, steak: SteakEntity, target: int | None, at: int, ended_by: EndedBy) -> list[str]:
        """Close the current step and start ``target`` (``None`` = finished).

        Returns the labels of the timed steps that were jumped over.
        """
        if target is None:
            self._finish(steak, at, ended_by)
            return []
        self._remember(steak)
        self._close_step(steak, at, ended_by)
        p, steps = steak.progress, self.recipe.recipe.steps
        jumped = [s for s in steps[p.step_index + 1 : target] if s.kind == "timed"]
        p.skipped.update(s.id for s in jumped)
        p.step_index = target
        self._begin_timer(steak, at)
        return [s.label for s in jumped]

    def _begin_timer(self, steak: SteakEntity, at: int) -> None:
        p, step = steak.progress, self._step(steak)
        params = resolve_params(self.recipe.recipe, self.settings.recipe_params.get(self.recipe.id, {}))
        p.phase, p.due_since, p.pre_alerted, p.reminders_sent = "cooking", None, False, 0
        p.timer = StepTimer.start(step_duration_ms(step, params), at)
        if self.status == "paused":
            p.timer.hold("session", at)
        lost = p.attention.get("lost")
        p.attention = {"lost": lost} if lost else {}
        steak.sighting.disturbance.reset()
        self._event(
            "step_started",
            steak,
            f"{steak.label}: {step.label}",
            step_id=step.id,
            duration_ms=p.timer.duration_ms,
        )

    def _close_step(self, steak: SteakEntity, at: int, ended_by: EndedBy) -> None:
        p, step = steak.progress, self._step(steak)
        if p.timer is None:
            return
        ended, duration = max(at, p.timer.started_ms), p.timer.elapsed(at)
        p.history.append(HistoryEntry(step.id, p.timer.started_ms, ended, duration, ended_by))
        self._event(
            "step_completed",
            steak,
            f"{steak.label}: {step.label} finished",
            step_id=step.id,
            ended_by=ended_by,
            duration_ms=duration,
        )

    def _finish(self, steak: SteakEntity, at: int, ended_by: EndedBy) -> None:
        self._remember(steak)
        self._close_step(steak, at, ended_by)
        p = steak.progress
        p.phase, p.timer, p.due_since = "done", None, None
        p.attention.clear()

    def _remember(self, steak: SteakEntity) -> None:
        self._transition_seq += 1
        steak.undo_point = UndoPoint(steak.progress.copy(), self._transition_seq)

    def _undo(self, steak: SteakEntity) -> None:
        if steak.undo_point is None or steak.phase == "removed":
            raise ActionError("invalid_action", f"Nothing to undo for {steak.label}.")
        undone = self._step(steak).id
        steak.progress, steak.undo_point = steak.undo_point.progress, None
        p = steak.progress
        # Reminders that came up in the meantime are old news.
        p.reminders_sent = max(p.reminders_sent, self._reminders_due(p))
        if steak.sighting.visibility.state != "lost":
            p.attention.pop("lost", None)
        steak.sighting.disturbance.reset()
        self._event(
            "undo",
            steak,
            f"{steak.label}: back to {self._step(steak).label}",
            from_step=undone,
            to_step=self._step(steak).id,
        )

    # ------------------------------------------------------------------ manual actions

    def apply_action(self, steak_id: str, request: SteakActionRequest) -> None:
        self._require_session()
        steak = self._find(steak_id)
        now = self.clock.mono_ms()
        match request.root:
            case MarkFlippedAction():
                self._mark_flipped(steak, now)
            case MarkMovedAction(to_zone_id=zone):
                self._mark_moved(steak, zone, now)
            case AdjustTimeAction(delta_ms=delta):
                self._adjust_time(steak, delta, now)
            case SkipStepAction():
                self._skip_step(steak, now)
            case RestartStepAction():
                self._restart_step(steak, now)
            case UndoAction():
                self._undo(steak)
            case DismissAction():
                self._registry.ignore(steak.sighting.bbox, steak.sighting.track_id)
                self.steaks.remove(steak)
                self._event("steak_dismissed", steak, f"{steak.label} dismissed")
            case SwapWithAction(other_steak_id=other_id):
                self._swap(steak, self._find(other_id))
        self._changed()

    def _find(self, steak_id: str) -> SteakEntity:
        for steak in self.steaks:
            if steak.id == steak_id:
                return steak
        raise ActionError("steak_not_found", f"There is no '{steak_id}' in this session.")

    def _mark_flipped(self, steak: SteakEntity, now: int) -> None:
        done = self._step(steak).on_complete
        if steak.phase not in ("cooking", "action_due") or done is None or done.action != "flip":
            raise ActionError("invalid_action", f"{steak.label} has nothing to flip right now.")
        self._flipped(steak, now, "manual_flip")

    def _mark_moved(self, steak: SteakEntity, zone: str, now: int) -> None:
        step = self._step(steak)
        if zone not in self.recipe.zone_ids:
            raise ActionError("invalid_action", f"The recipe has no zone '{zone}'.")
        if not steak.active:
            raise ActionError("invalid_action", f"{steak.label} is already {steak.phase}.")
        target = self.recipe.next_timed(steak.progress.step_index, zone)
        resumes = zone == step.zone_id and steak.phase == "paused"
        finishes = self._pending_kind(steak) == "remove" and zone != step.zone_id
        leaves_heat = (
            steak.phase in ("cooking", "action_due")
            and zone != step.zone_id
            and not self.recipe.is_cooking_zone(zone)
        )
        if not (resumes or finishes or leaves_heat or (target is not None and zone != step.zone_id)):
            raise ActionError("invalid_action", f"{steak.label} can't be moved to '{zone}' now.")
        before = steak.zone_id
        steak.sighting.zones.force(zone)
        if zone != before:
            self._zone_events(steak, before, zone, manual=True)
        if resumes:
            self._back_in_step_zone(steak, now)
        elif finishes:
            self._finish(steak, now, "manual_move")
        elif target is not None:
            self._moved(steak, target, now, now, "manual_move")
        else:
            self._off_heat(steak, zone, now)

    def _adjust_time(self, steak: SteakEntity, delta_ms: int, now: int) -> None:
        p = steak.progress
        if p.timer is None or not steak.active:
            raise ActionError("invalid_action", f"{steak.label} has no timer to adjust.")
        if p.timer.duration_ms + delta_ms <= 0:
            raise ActionError("invalid_action", "The step can't be shortened below zero.")
        p.timer.adjust(delta_ms)
        remaining = p.timer.remaining(now)
        if p.phase == "action_due" and remaining > 0:
            p.phase, p.due_since, p.reminders_sent = "cooking", None, 0
            p.attention.pop("action_overdue", None)
        if remaining > self.settings.audio.pre_alert_s * 1000:
            p.pre_alerted = False

    def _skip_step(self, steak: SteakEntity, now: int) -> None:
        if not steak.active:
            raise ActionError("invalid_action", f"{steak.label} is already {steak.phase}.")
        if self._pending_kind(steak) == "remove":  # "Taken off": the step is complete, not skipped
            self._finish(steak, now, "manual")
            return
        self._advance(steak, self.recipe.next_timed(steak.progress.step_index), now, "skipped")
        if steak.phase == "cooking" and (timer := steak.progress.timer):
            step = self._step(steak)
            args = PromptArgs((steak.number,), step.zone_id, timer.duration_ms)
            self._announcer.say("step_started", now, variants=[step.id], args=args, step_id=step.id)

    def _restart_step(self, steak: SteakEntity, now: int) -> None:
        if steak.progress.timer is None or not steak.active:
            raise ActionError("invalid_action", f"{steak.label} has no step to restart.")
        off_heat = steak.phase == "paused"
        self._remember(steak)
        self._begin_timer(steak, now)
        if off_heat and steak.progress.timer:
            steak.progress.phase = "paused"
            steak.progress.timer.hold("zone", now)

    def _swap(self, a: SteakEntity, b: SteakEntity) -> None:
        if a is b:
            raise ActionError("invalid_action", "A steak can't be swapped with itself.")
        a.sighting, b.sighting = b.sighting, a.sighting
        for steak in (a, b):
            steak.sighting.disturbance.reset()
            steak.progress.attention.pop("lost", None)
            if steak.active and steak.sighting.visibility.state == "lost":
                steak.progress.attention["lost"] = f"{steak.label} is out of sight."
        self._event("labels_swapped", a, f"{a.label} and {b.label} swapped", other_steak_id=b.id)

    # ------------------------------------------------------------------ time

    def tick(self) -> None:
        now = self.clock.mono_ms()
        if self.status != "running":
            return
        if not self.camera_lost and now - self._signal_since > CAMERA_LOST_MS:
            self.camera_lost = True
            self._event("scene_degraded", None, "Camera signal lost", reason="no_signal")
            self._announcer.say("camera_lost", now)
            self._changed()
        for steak in self.steaks:
            if steak.phase == "cooking":
                self._tick_cooking(steak, now)
            elif steak.phase == "action_due":
                self._tick_due(steak, now)
        self._announce_new_steaks(now)
        if self._refused_since is not None and now - self._refused_since > TOO_MANY_NOTICE_MS:
            self._refused_since = None
            for steak in self.steaks:
                steak.progress.attention.pop("too_many_steaks", None)
        self._announcer.flush(now, self._alert_valid, self._alert_joins, self._seconds_left)

    def _alert(self, key: str, steak: SteakEntity) -> Alert:
        step = self._step(steak)
        done = step.on_complete
        return Alert(key, done.action if done else "custom", step.id, done.to_zone_id if done else None)

    def _tick_cooking(self, steak: SteakEntity, now: int) -> None:
        p, timer = steak.progress, steak.progress.timer
        if timer is None:
            return
        remaining = timer.remaining(now)
        if remaining == 0:
            due_at, step = now - timer.overdue(now), self._step(steak)
            if step.on_complete is None:  # nothing for the cook to do: go on by itself
                self._advance(steak, self.recipe.next_timed(p.step_index), due_at, "auto_move")
            else:
                p.phase, p.due_since = "action_due", due_at
                action = step.on_complete.action
                self._event(
                    "action_due", steak, f"{steak.label}: {action} is due", action=action, step_id=step.id
                )
                self._announcer.queue(self._alert(DUE_KEYS[action], steak), steak.number, now)
            self._changed()
            return
        lead = self.settings.audio.pre_alert_s * 1000
        if not p.pre_alerted and remaining <= lead:
            p.pre_alerted = True
            if remaining >= MIN_PRE_ALERT_MS and timer.duration_ms > lead and self._step(steak).on_complete:
                self._announcer.queue(self._alert("pre_alert", steak), steak.number, now)

    def _reminders_due(self, p: StepProgress) -> int:
        if p.timer is None:
            return 0
        audio = self.settings.audio
        return min(
            p.timer.overdue(self.clock.mono_ms()) // (audio.reminder_interval_s * 1000), audio.reminder_max
        )

    def _tick_due(self, steak: SteakEntity, now: int) -> None:
        p = steak.progress
        if p.timer and p.timer.overdue(now) >= self.settings.audio.reminder_interval_s * 1000:
            p.attention.setdefault("action_overdue", f"{steak.label} is waiting for you.")
        due = self._reminders_due(p)
        if due > p.reminders_sent:
            p.reminders_sent = due
            self._announcer.queue(self._alert("reminder", steak), steak.number, now)

    def _alert_valid(self, alert: Alert, number: int) -> bool:
        phase = "cooking" if alert.key == "pre_alert" else "action_due"
        return any(
            s.number == number and s.phase == phase and self._step(s).id == alert.step_id for s in self.steaks
        )

    def _alert_joins(self, alert: Alert, within_ms: int) -> bool:
        """Will another steak raise the same alert within ``within_ms``?"""
        now, audio = self.clock.mono_ms(), self.settings.audio
        for steak in self.steaks:
            p = steak.progress
            if self._step(steak).id != alert.step_id or p.timer is None or not p.timer.running:
                continue
            if alert.key == "pre_alert":
                eta = p.timer.remaining(now) - audio.pre_alert_s * 1000
                if p.phase == "cooking" and not p.pre_alerted and eta <= within_ms:
                    return True
            elif alert.key == "reminder":
                eta = (p.reminders_sent + 1) * audio.reminder_interval_s * 1000 - p.timer.overdue(now)
                if p.phase == "action_due" and p.reminders_sent < audio.reminder_max and eta <= within_ms:
                    return True
            elif p.phase == "cooking" and p.timer.remaining(now) <= within_ms:
                return True
        return False

    def _seconds_left(self, number: int) -> int:
        now = self.clock.mono_ms()
        timer = next((s.progress.timer for s in self.steaks if s.number == number), None)
        return round(timer.remaining(now) / 1000) if timer else 0

    def _announce_new_steaks(self, now: int) -> None:
        if self._new_steaks_since is None or now - self._new_steaks_since < SEEN_DEBOUNCE_MS:
            return
        self._new_steaks_since = None
        count = sum(1 for s in self.steaks if s.phase == "waiting")
        if count:
            self._announcer.say(
                "steaks_seen", now, variants=["one"] if count == 1 else [], args=PromptArgs(count=count)
            )

    # ------------------------------------------------------------------ output

    def _ulid(self) -> str:
        return str(ULID.from_timestamp(self.clock.wall_ms() / 1000))

    def _changed(self) -> None:
        self.listener.on_change()

    def _zone_events(self, steak: SteakEntity, before: str | None, after: str | None, manual: bool) -> None:
        if before is not None:
            self._event("zone_left", steak, f"{steak.label} left {before}", zone_id=before, manual=manual)
        if after is not None:
            self._event("zone_entered", steak, f"{steak.label} entered {after}", zone_id=after, manual=manual)

    def _event(self, kind: str, steak: SteakEntity | None, text: str, **data: EventValue) -> None:
        self.listener.on_event(
            DomainEvent.model_validate(
                {
                    "id": self._ulid(),
                    "at": self.to_wall(self.clock.mono_ms()),
                    "kind": kind,
                    "steak_id": steak.id if steak else None,
                    "data": data,
                    "text": text,
                }
            )
        )

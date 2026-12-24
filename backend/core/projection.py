"""Domain state → contract ``SessionState`` (CONTRACT §1.5)."""

from __future__ import annotations

from typing import get_args

from backend.core.engine import SessionEngine
from backend.core.models import SteakEntity
from backend.shared.schemas import (
    ActionKind,
    Attention,
    AttentionReason,
    BBox,
    ChecklistItem,
    ChecklistStatus,
    FrameInfo,
    NextAction,
    Occluder,
    OccluderKind,
    PendingAction,
    RecipeStep,
    Scene,
    SceneReason,
    SessionInfo,
    SessionState,
    Steak,
    StepRecord,
    StepRef,
    Timer,
    ZoneLive,
)
from backend.shared.types import BBox as CoreBBox

SOON_MS = 30_000
MERGE_MS = 2_000

_ATTENTION_ORDER: tuple[AttentionReason, ...] = (
    "lost",
    "action_overdue",
    "unexpected_zone",
    "skipped_step",
    "too_many_steaks",
    "low_confidence",
)
_SCENE_REASONS = frozenset(get_args(SceneReason))
_OCCLUDER_KINDS = frozenset(get_args(OccluderKind))


def build_state(engine: SessionEngine) -> SessionState:
    return _Projection(engine).state()


def wire_bbox(box: CoreBBox) -> BBox:
    """Clamped into the frame and rounded (rounding must not push it back out)."""
    b = box.clamp()
    x, y = min(round(b.x, 5), 0.9999), min(round(b.y, 5), 0.9999)
    return BBox(x=x, y=y, w=max(min(round(b.w, 5), 1 - x), 1e-5), h=max(min(round(b.h, 5), 1 - y), 1e-5))


def _score(value: float) -> float:
    return round(min(max(value, 0.0), 1.0), 3)


def _countdown(ms: int) -> str:
    minutes, seconds = divmod(round(ms / 1000), 60)
    return f"{minutes}:{seconds:02d}"


def _names(steaks: list[SteakEntity]) -> str:
    items = [f"#{s.number}" for s in steaks]
    joined = items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"
    return f"Steak {joined}"


class _Projection:
    def __init__(self, engine: SessionEngine) -> None:
        self.engine = engine
        self.recipe = engine.recipe
        self.steps = engine.recipe.recipe.steps
        self.now = engine.clock.mono_ms()
        self.wall = engine.to_wall

    def state(self) -> SessionState:
        e = self.engine
        return SessionState(
            session=SessionInfo(
                id=e.session_id,
                status=e.status,
                recipe_id=self.recipe.id,
                recipe_name=self.recipe.recipe.name,
                started_at=self._at(e.started_ms),
                paused_at=self._at(e.paused_ms),
            ),
            frame=self._frame(),
            zones=[
                ZoneLive(
                    id=z.id,
                    label=z.label,
                    color=z.color,
                    cooking=z.cooking,
                    steak_count=sum(1 for s in e.steaks if s.active and s.zone_id == z.id),
                )
                for z in self.recipe.recipe.zones
            ],
            steaks=[self._steak(s) for s in e.steaks],
            occluders=[
                Occluder.model_validate(
                    {
                        "bbox": wire_bbox(d.bbox),
                        "kind": d.label if d.label in _OCCLUDER_KINDS else "other",
                        "score": _score(d.score),
                    }
                )
                for d in e.occluders
            ],
            next_action=self._next_action(),
            checklist=self._checklist(),
            scene=self._scene(),
        )

    def _at(self, mono_ms: int | None) -> int | None:
        return None if mono_ms is None else self.wall(mono_ms)

    def _frame(self) -> FrameInfo | None:
        f = self.engine.frame
        if f is None:
            return None
        return FrameInfo(frame_id=f.frame_id, captured_at=f.captured_wall_ms, width=f.width, height=f.height)

    def _scene(self) -> Scene:
        quality = self.engine.frame.quality if self.engine.frame else None
        reasons = [r for r in quality.reasons if r in _SCENE_REASONS] if quality and quality.degraded else []
        if self.engine.camera_lost:
            reasons = ["no_signal"]
        degraded = self.engine.camera_lost or bool(quality and quality.degraded)
        return Scene.model_validate({"degraded": degraded, "reasons": reasons, "camera_moved": False})

    # ------------------------------------------------------------------ steaks

    def _steak(self, s: SteakEntity) -> Steak:
        p, sighting = s.progress, s.sighting
        step = self.steps[p.step_index]
        reason = next((r for r in _ATTENTION_ORDER if r in p.attention), None)
        return Steak(
            id=s.id,
            number=s.number,
            label=s.label,
            track_id=sighting.track_id,
            bbox=wire_bbox(sighting.bbox),
            confidence=_score(sighting.score),
            presence=sighting.visibility.state,
            last_seen_at=self.wall(sighting.last_seen_ms),
            zone_id=s.zone_id,
            phase=p.phase,
            step=StepRef(
                id=step.id, label=step.label, index=p.step_index, count=len(self.steps), side=step.side
            ),
            timer=self._timer(s),
            pending_action=self._pending(s, step),
            attention=Attention(reason=reason, message=p.attention[reason]) if reason else None,
            history=[
                StepRecord(
                    step_id=h.step_id,
                    started_at=self.wall(h.started_ms),
                    ended_at=self.wall(h.ended_ms),
                    duration_ms=h.duration_ms,
                    ended_by=h.ended_by,
                )
                for h in p.history
            ],
        )

    def _timer(self, s: SteakEntity) -> Timer | None:
        t = s.progress.timer
        if t is None:
            return None
        return Timer(
            step_id=self.steps[s.progress.step_index].id,
            duration_ms=t.duration_ms,
            elapsed_ms=t.elapsed(self.now),
            remaining_ms=t.remaining(self.now),
            overdue_ms=t.overdue(self.now),
            running=t.running,
            as_of=self.wall(self.now),
        )

    def _pending(self, s: SteakEntity, step: RecipeStep) -> PendingAction | None:
        due, done = s.progress.due_since, step.on_complete
        if s.phase != "action_due" or due is None or done is None:
            return None
        labels: dict[ActionKind, str] = {
            "flip": "Flip now",
            "move": f"Move to {self.recipe.zone_label(done.to_zone_id or '')}",
            "remove": "Take off the heat",
            "custom": step.label,
        }
        return PendingAction(
            kind=done.action, label=labels[done.action], to_zone_id=done.to_zone_id, due_since=self.wall(due)
        )

    # ------------------------------------------------------------------ next action

    def _next_action(self) -> NextAction | None:
        """The most urgent thing to do, merging steaks that need the same thing."""
        if not self.engine.in_session:
            return None
        due = [(s.progress.due_since, s) for s in self.engine.steaks if s.progress.due_since is not None]
        if due:
            due.sort(key=lambda d: (d[0], d[1].number))
            first_at, first = due[0]
            same = [s for _, s in due if self._action(s) == self._action(first)]
            return self._action_card(first, same, "now", first_at)
        coming = [
            (s.progress.timer.remaining(self.now), s)
            for s in self.engine.steaks
            if s.phase == "cooking" and s.progress.timer and self.steps[s.progress.step_index].on_complete
        ]
        if coming:
            coming.sort(key=lambda c: (c[0], c[1].number))
            left, first = coming[0]
            same = [s for ms, s in coming if ms - left <= MERGE_MS and self._action(s) == self._action(first)]
            return self._action_card(first, same, "soon" if left <= SOON_MS else "info", self.now + left)
        waiting = [s for s in self.engine.steaks if s.phase == "waiting"]
        target = self.recipe.next_timed(-1)
        if waiting and target is not None:
            zone = self.recipe.zone_label(self.steps[target].zone_id)
            return NextAction(
                steak_ids=[s.id for s in waiting],
                kind="move",
                text=f"Move {_names(waiting)} to {zone}",
                urgency="info",
                due_at=None,
            )
        return None

    def _action(self, s: SteakEntity) -> tuple[ActionKind, str | None]:
        done = self.steps[s.progress.step_index].on_complete
        return (done.action, done.to_zone_id) if done else ("custom", None)

    def _action_card(
        self, first: SteakEntity, steaks: list[SteakEntity], urgency: str, due: int
    ) -> NextAction:
        kind, zone_id = self._action(first)
        steaks = sorted(steaks, key=lambda s: s.number)
        names = _names(steaks)
        what = {
            "flip": f"Flip {names}",
            "move": f"Move {names} to {self.recipe.zone_label(zone_id or '')}",
            "remove": f"Take {names} off the heat",
            "custom": f"{names}: {self.steps[first.progress.step_index].label}",
        }[kind]
        when = "now" if urgency == "now" else f"in {_countdown(due - self.now)}"
        return NextAction.model_validate(
            {
                "steak_ids": [s.id for s in steaks],
                "kind": kind,
                "text": f"{what} {when}",
                "urgency": urgency,
                "due_at": self.wall(due),
            }
        )

    # ------------------------------------------------------------------ checklist

    def _checklist(self) -> list[ChecklistItem]:
        zones = self.engine.zones
        items = [
            ChecklistItem(
                id="global:zones",
                steak_id=None,
                step_id=None,
                label="Calibrate zones",
                status="done" if zones.complete else "active",
                timer=None,
                completed_at=zones.updated_at if zones.complete else None,
            )
        ]
        for steak in self.engine.steaks:
            if steak.phase != "removed":
                items += [
                    self._checklist_item(steak, i, step)
                    for i, step in enumerate(self.steps)
                    if step.kind == "timed"
                ]
        return items

    def _checklist_item(self, s: SteakEntity, index: int, step: RecipeStep) -> ChecklistItem:
        p = s.progress
        current = index == p.step_index and s.phase in ("cooking", "action_due", "paused")
        record = next((h for h in reversed(p.history) if h.step_id == step.id), None)
        status: ChecklistStatus
        if current:
            status = "due" if s.phase == "action_due" else "active"
        elif step.id in p.skipped or (record and record.ended_by == "skipped"):
            status = "skipped"
        else:
            status = "done" if record else "upcoming"
        return ChecklistItem(
            id=f"{s.id}:{step.id}",
            steak_id=s.id,
            step_id=step.id,
            label=f"{s.label} · {step.label}",
            status=status,
            timer=self._timer(s) if current else None,
            completed_at=self.wall(record.ended_ms) if record and status == "done" else None,
        )

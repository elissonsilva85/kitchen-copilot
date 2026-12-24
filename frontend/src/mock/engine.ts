/**
 * Deterministic fake of the core engine: a scenario plus user actions produce contract payloads.
 * No timers and no browser APIs: the caller advances virtual time (in-app driver or mock server).
 */
import type {
  AudioEvent,
  BBox,
  ChecklistItem,
  DomainEvent,
  NextAction,
  Occluder,
  Recipe,
  RecipeStep,
  SessionState,
  Settings,
  Steak,
  SteakActionRequest,
  SystemStatus,
  Timer,
} from '../contract/types.gen';
import recipeFixture from '../../../contract/fixtures/rest/recipe.pan-seared-steak.json';
import { slot } from './geometry';
import type { Scenario, ScriptEvent, ZoneName } from './scenario';
import { renderText, steakNames, type AudioKey } from './texts';

export const RECIPE = recipeFixture as Recipe;
export const EPOCH_MS = 1_766_595_800_000;
export const SESSION_ID = '01JH0Z3K6R5Q4N8V2W7X9Y1ABC';
const SUBSTEP_MS = 100;
const MOVE_MS = 1000;

export type EngineOutput =
  | { type: 'audio'; payload: AudioEvent }
  | { type: 'event'; payload: DomainEvent }
  | { type: 'drop'; seconds: number };

interface SimSteak {
  number: number;
  zone: ZoneName;
  stepIndex: number;
  elapsed: number;
  dueSince: number | null;
  preAlerted: boolean;
  remindedAt: number | null;
  reminders: number;
  from: BBox;
  to: BBox;
  movedAt: number;
  occludedUntil: number;
  lostUntil: number;
  trackId: number;
  done: boolean;
  removed: boolean;
  dismissed: boolean;
  /** Set by undo so the virtual cook does not immediately redo the action. */
  holdCook: boolean;
  history: Steak['history'];
  stepStartedAt: number;
}

export class ActionError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
  ) {
    super(message);
  }
}

export class MockEngine {
  status: SessionState['session']['status'] = 'idle';
  cameraOn = true;
  degraded = false;
  zonesCalibrated = true;
  private now_ = EPOCH_MS;
  private runMs = 0;
  private startedAt: number | null = null;
  private pausedAt: number | null = null;
  private steaks: SimSteak[] = [];
  private scriptIndex = 0;
  private script: ScriptEvent[] = [];
  private undoStack: { steak: SimSteak; at: number }[] = [];
  private outbox: EngineOutput[] = [];
  private ids = 0;

  constructor(
    public scenario: Scenario,
    public settings: Settings,
  ) {
    this.reset();
  }

  now = (): number => this.now_;

  /** Scenario seconds elapsed since Start. */
  get runSeconds(): number {
    return this.runMs / 1000;
  }

  reset(): void {
    this.status = 'idle';
    this.startedAt = this.pausedAt = null;
    this.cameraOn = true;
    this.degraded = false;
    this.runMs = 0;
    this.scriptIndex = 0;
    this.script = [...this.scenario.script].sort((a, b) => a.at - b.at);
    this.undoStack = [];
    this.steaks = [];
    for (const zone of this.scenario.initial) this.addSteak(zone);
  }

  start(): void {
    if (this.status === 'running' || this.status === 'paused') {
      throw new ActionError(409, 'session_running', 'The session is already running.');
    }
    if (this.status === 'finished') this.reset();
    this.status = 'running';
    this.startedAt = this.now_;
    this.say('session_started', 'normal', {});
    if (!this.zonesCalibrated) this.say('zones_missing', 'normal', {});
    const waiting = this.steaks.filter((s) => s.zone === 'prep').length;
    if (waiting && this.settings.audio.announce_detections) {
      this.say('steaks_seen', 'normal', { count: waiting });
    }
    for (const s of this.steaks) if (s.zone !== 'prep') this.enterStep(s, 1);
  }

  pause(): void {
    this.requireActive();
    this.status = 'paused';
    this.pausedAt = this.now_;
  }

  resume(): void {
    this.requireActive();
    this.status = 'running';
    this.pausedAt = null;
  }

  stop(): void {
    this.requireActive();
    this.status = 'finished';
    this.pausedAt = null;
  }

  undo(): void {
    this.requireActive();
    const entry = this.undoStack.pop();
    if (!entry) throw new ActionError(409, 'invalid_action', 'Nothing to undo.');
    this.restore(entry);
  }

  act(steakId: string, action: SteakActionRequest): void {
    this.requireActive();
    const s = this.find(steakId);
    switch (action.action) {
      case 'mark_flipped':
        if (this.step(s).on_complete?.action !== 'flip') {
          throw new ActionError(409, 'invalid_action', 'This steak is not waiting for a flip.');
        }
        this.complete(s, 'manual_flip');
        break;
      case 'mark_moved': {
        const next = RECIPE.steps[s.stepIndex + 1];
        if (next?.zone_id !== action.to_zone_id || next.zone_id === this.step(s).zone_id) {
          throw new ActionError(409, 'invalid_action', `This steak cannot move to ${action.to_zone_id}.`);
        }
        this.complete(s, 'manual_move');
        break;
      }
      case 'adjust_time': {
        const duration = this.duration(s);
        const delta = action.delta_ms;
        if (duration === null || delta <= -duration || delta > 600_000) {
          throw new ActionError(409, 'invalid_action', 'That time adjustment is out of range.');
        }
        this.remember(s);
        s.elapsed -= delta; // same remaining time as a longer step, without per-steak durations
        if (s.elapsed < duration) s.dueSince = null;
        break;
      }
      case 'skip_step':
        this.complete(
          s,
          s.dueSince !== null && this.step(s).on_complete?.action === 'remove' ? 'manual' : 'skipped',
        );
        break;
      case 'restart_step':
        this.remember(s);
        s.elapsed = 0;
        s.dueSince = null;
        s.preAlerted = false;
        break;
      case 'undo': {
        const index = this.undoStack.map((e) => e.steak.number).lastIndexOf(s.number);
        if (index < 0) throw new ActionError(409, 'invalid_action', 'Nothing to undo for this steak.');
        this.restore(this.undoStack.splice(index, 1)[0]!);
        break;
      }
      case 'dismiss':
        this.remember(s);
        s.dismissed = true;
        this.event('steak_dismissed', s, `Steak #${s.number} dismissed`);
        break;
      case 'swap_with': {
        const other = this.find(action.other_steak_id);
        if (other === s) throw new ActionError(409, 'invalid_action', 'Pick a different steak.');
        [s.number, other.number] = [other.number, s.number];
        this.event('labels_swapped', s, `Steaks #${other.number} and #${s.number} swapped`);
        break;
      }
    }
  }

  setCamera(on: boolean): void {
    if (on === this.cameraOn) return;
    this.cameraOn = on;
    this.say(on ? 'camera_restored' : 'camera_lost', 'urgent', {});
  }

  setDegraded(on: boolean): void {
    if (on === this.degraded) return;
    this.degraded = on;
    this.event(on ? 'scene_degraded' : 'scene_ok', null, on ? 'Scene degraded' : 'Scene OK');
    if (on) this.say('scene_degraded', 'info', {});
  }

  testAudio(locale: string | null): void {
    this.say('test', 'normal', {}, [], locale ?? undefined);
  }

  /** Advance virtual time and return what happened. */
  advance(ms: number): EngineOutput[] {
    let left = ms;
    while (left > 0) {
      const dt = Math.min(SUBSTEP_MS, left);
      left -= dt;
      this.tick(dt);
    }
    return this.drain();
  }

  drain(): EngineOutput[] {
    return this.outbox.splice(0);
  }

  private tick(dt: number): void {
    this.now_ += dt;
    if (this.status !== 'running') return;
    this.runMs += dt;

    let event = this.script[this.scriptIndex];
    while (event && event.at * 1000 <= this.runMs) {
      this.runScript(event);
      event = this.script[++this.scriptIndex];
    }

    const newlyDue: SimSteak[] = [];
    const soon: SimSteak[] = [];
    for (const s of this.live()) {
      if (s.lostUntil && s.lostUntil <= this.now_) {
        s.lostUntil = 0;
        this.event('steak_found', s, `Steak #${s.number} found again`);
        this.say('found', 'normal', { steak: this.name(s) }, [s]);
      }
      const duration = this.duration(s);
      if (duration === null) continue;
      s.elapsed += dt;
      const remaining = duration - s.elapsed;
      const preAlert = this.settings.audio.pre_alert_s * 1000;
      if (!s.preAlerted && remaining > 0 && remaining <= preAlert) {
        s.preAlerted = true;
        soon.push(s);
      }
      if (remaining <= 0 && s.dueSince === null) {
        s.dueSince = this.now_;
        newlyDue.push(s);
      }
      if (s.dueSince !== null) this.whileDue(s);
    }
    if (soon.length) this.say('pre_alert', 'info', { steaks: this.names(soon) }, soon);
    this.announceDue(newlyDue);
    if (this.steaks.length && this.steaks.every((s) => s.done || s.dismissed)) this.status = 'finished';
  }

  private whileDue(s: SimSteak): void {
    const due = this.now_ - s.dueSince!;
    const cookDelay = this.scenario.autoCookAfterS;
    if (cookDelay !== undefined && !s.holdCook && due >= cookDelay * 1000) {
      this.cook(s);
      return;
    }
    const interval = this.settings.audio.reminder_interval_s * 1000;
    if (s.reminders < this.settings.audio.reminder_max && this.now_ - s.remindedAt! >= interval) {
      s.remindedAt = this.now_;
      s.reminders++;
      this.say('reminder', 'normal', { steaks: this.name(s) }, [s]);
    }
  }

  private announceDue(due: SimSteak[]): void {
    for (const s of due) {
      s.remindedAt = this.now_;
      this.event('action_due', s, `Steak #${s.number}: ${this.step(s).on_complete?.action} due`);
    }
    const flips = due.filter((s) => this.step(s).on_complete?.action === 'flip');
    const moves = due.filter((s) => this.step(s).on_complete?.action === 'move');
    if (flips.length) this.say('flip_now', 'urgent', { steaks: this.names(flips) }, flips);
    if (moves.length) {
      this.say(
        'move_now',
        'urgent',
        {
          steaks: this.names(moves),
          zone: this.settings.audio.locale === 'pt-BR' ? 'a frigideira' : 'the pan',
        },
        moves,
      );
    }
    for (const s of due) {
      if (this.step(s).on_complete?.action === 'remove') {
        this.say('done', 'urgent', { steak: this.name(s) }, [s]);
      }
    }
  }

  private cook(s: SimSteak): void {
    const action = this.step(s).on_complete?.action;
    s.occludedUntil = this.now_ + 2000;
    if (action === 'flip') this.complete(s, 'auto_flip');
    else this.complete(s, action === 'move' ? 'auto_move' : 'removed');
  }

  private runScript(event: ScriptEvent): void {
    switch (event.op) {
      case 'camera':
        return this.setCamera(event.on);
      case 'degraded':
        return this.setDegraded(event.on);
      case 'drop':
        this.outbox.push({ type: 'drop', seconds: event.seconds });
        return;
      case 'add':
        this.event('steak_created', this.addSteak(event.zone), 'New steak detected');
        return;
      default:
        break;
    }
    const s = this.live().find((x) => x.number === event.steak);
    if (!s) return;
    if (event.op === 'occlude') s.occludedUntil = this.now_ + event.seconds * 1000;
    else if (event.op === 'lose') {
      s.lostUntil = this.now_ + event.seconds * 1000;
      this.event('steak_lost', s, `Steak #${s.number} lost`);
      this.say('lost', 'normal', { steak: this.name(s) }, [s]);
    } else if (event.op === 'new_track') {
      const old = s.trackId;
      s.trackId += 10;
      this.event('track_rebound', s, `Steak #${s.number} re-identified`, {
        old_track_id: old,
        new_track_id: s.trackId,
      });
    } else if (event.op === 'move') {
      s.occludedUntil = this.now_ + 2000;
      this.event('zone_entered', s, `Steak #${s.number} entered ${event.zone}`);
      const next = RECIPE.steps[s.stepIndex + 1];
      if (next?.zone_id === event.zone && s.zone !== event.zone) this.complete(s, 'auto_move');
      else this.relocate(s, event.zone);
    } else if (event.op === 'flip') {
      s.occludedUntil = this.now_ + 2000;
      if (s.dueSince !== null && this.step(s).on_complete?.action === 'flip') {
        this.event('flip_detected', s, `Steak #${s.number} flipped`);
        this.complete(s, 'auto_flip');
      }
    }
  }

  private complete(s: SimSteak, endedBy: Steak['history'][number]['ended_by']): void {
    const step = this.step(s);
    this.remember(s);
    if (step.kind === 'timed') {
      s.history = [
        ...s.history,
        {
          step_id: step.id,
          started_at: s.stepStartedAt,
          ended_at: this.now_,
          duration_ms: Math.max(0, this.now_ - s.stepStartedAt),
          ended_by: endedBy,
        },
      ];
    }
    const action = step.on_complete?.action;
    this.event('step_completed', s, `Steak #${s.number}: ${step.label} done`);
    if (action === 'flip') this.say('flipped', 'normal', { steak: this.name(s) }, [s]);
    if (action === 'move') this.say('moved', 'normal', { steak: this.name(s) }, [s]);
    if (s.stepIndex + 1 >= RECIPE.steps.length) {
      s.done = true;
      s.removed = endedBy === 'removed';
      s.dueSince = null;
    } else {
      const next = RECIPE.steps[s.stepIndex + 1]!;
      if (next.zone_id !== s.zone) this.relocate(s, next.zone_id as ZoneName);
      this.enterStep(s, s.stepIndex + 1);
    }
  }

  private enterStep(s: SimSteak, index: number): void {
    s.stepIndex = index;
    s.elapsed = 0;
    s.dueSince = null;
    s.preAlerted = false;
    s.reminders = 0;
    s.holdCook = false;
    s.stepStartedAt = this.now_;
    const step = this.step(s);
    this.event('step_started', s, `Steak #${s.number}: ${step.label}`);
  }

  private remember(s: SimSteak): void {
    this.undoStack.push({ steak: structuredClone(s), at: this.now_ });
  }

  private restore({ steak, at }: { steak: SimSteak; at: number }): void {
    const restored = { ...structuredClone(steak), holdCook: true };
    // Time kept passing on the griddle: the reverted step's timer continues.
    if (this.duration(restored) !== null) restored.elapsed += this.now_ - at;
    this.steaks = this.steaks.map((s) => (s.trackId === steak.trackId ? restored : s));
    if (this.status === 'finished') this.status = 'running';
    this.event('undo', restored, `Undid Steak #${restored.number}`);
  }

  private addSteak(zone: ZoneName): SimSteak {
    const number = this.steaks.length + 1;
    const box = slot(zone, this.steaks.filter((s) => s.zone === zone).length);
    const steak: SimSteak = {
      number,
      zone,
      stepIndex: 0,
      elapsed: 0,
      dueSince: null,
      preAlerted: false,
      remindedAt: null,
      reminders: 0,
      from: box,
      to: box,
      movedAt: 0,
      occludedUntil: 0,
      lostUntil: 0,
      trackId: 16 + number,
      done: false,
      removed: false,
      dismissed: false,
      holdCook: false,
      history: [],
      stepStartedAt: this.now_,
    };
    this.steaks.push(steak);
    return steak;
  }

  private relocate(s: SimSteak, zone: ZoneName): void {
    const used = this.live().filter((o) => o !== s && o.zone === zone);
    let index = 0;
    while (used.some((o) => o.to.x === slot(zone, index).x && o.to.y === slot(zone, index).y)) index++;
    s.from = this.bbox(s);
    s.to = slot(zone, index);
    s.movedAt = this.now_;
    s.zone = zone;
  }

  private bbox(s: SimSteak): BBox {
    const t = Math.min(1, (this.now_ - s.movedAt) / MOVE_MS);
    const lerp = (a: number, b: number) => Math.round((a + (b - a) * t) * 10_000) / 10_000;
    return { x: lerp(s.from.x, s.to.x), y: lerp(s.from.y, s.to.y), w: s.to.w, h: s.to.h };
  }

  private live(): SimSteak[] {
    return this.steaks.filter((s) => !s.done && !s.dismissed);
  }

  private step(s: SimSteak): RecipeStep {
    return RECIPE.steps[s.stepIndex]!;
  }

  private duration(s: SimSteak): number | null {
    const param = this.step(s).duration_param;
    if (!param || s.done) return null;
    const value =
      this.settings.recipe_params[RECIPE.id]?.[param] ?? RECIPE.params.find((p) => p.id === param)!.default;
    return value * 1000;
  }

  private find(steakId: string): SimSteak {
    const s = this.steaks.find((x) => `steak-${x.number}` === steakId && !x.dismissed);
    if (!s) throw new ActionError(404, 'steak_not_found', `No steak ${steakId}.`);
    return s;
  }

  private requireActive(): void {
    if (this.status !== 'running' && this.status !== 'paused') {
      throw new ActionError(409, 'session_not_running', 'Start the session first.');
    }
  }

  private id(): string {
    return `01JH0Z${String(++this.ids).padStart(20, '0')}`;
  }

  private name(s: SimSteak): string {
    return steakNames([s.number], this.settings.audio.locale);
  }

  private names(list: SimSteak[]): string {
    return steakNames(
      list.map((s) => s.number),
      this.settings.audio.locale,
    );
  }

  private say(
    key: AudioKey,
    priority: AudioEvent['priority'],
    params: Parameters<typeof renderText>[2],
    steaks: SimSteak[] = [],
    locale = this.settings.audio.locale,
  ): void {
    const rendered = renderText(key, locale, params);
    const steakIds = steaks.map((s) => `steak-${s.number}`);
    const id = this.id();
    this.outbox.push({
      type: 'audio',
      payload: {
        id,
        key,
        params: params as Record<string, string | number>,
        ...rendered,
        priority,
        chime: priority === 'urgent',
        steak_ids: steakIds,
        dedupe_key: key === 'test' ? id : `${key}:${steakIds.join(',')}:${steaks[0]?.stepIndex ?? ''}`,
        created_at: this.now_,
        expires_at: this.now_ + 60_000,
      },
    });
  }

  private event(
    kind: DomainEvent['kind'],
    s: SimSteak | null,
    text: string,
    data: DomainEvent['data'] = {},
  ): void {
    this.outbox.push({
      type: 'event',
      payload: {
        id: this.id(),
        at: this.now_,
        kind,
        steak_id: s ? `steak-${s.number}` : null,
        data,
        text,
      },
    });
  }

  private timer(s: SimSteak): Timer | null {
    const duration = this.duration(s);
    if (duration === null) return null;
    const elapsed = Math.max(0, Math.round(s.elapsed));
    return {
      step_id: this.step(s).id,
      duration_ms: duration,
      elapsed_ms: elapsed,
      remaining_ms: Math.max(0, duration - elapsed),
      overdue_ms: Math.max(0, elapsed - duration),
      running: this.status === 'running',
      as_of: this.now_,
    };
  }

  private steakView(s: SimSteak): Steak {
    const step = this.step(s);
    const presence = s.lostUntil ? 'lost' : s.occludedUntil > this.now_ ? 'occluded' : 'visible';
    const action = s.dueSince !== null ? step.on_complete : null;
    const phase = s.done
      ? s.removed
        ? 'removed'
        : 'done'
      : this.status === 'paused'
        ? 'paused'
        : action
          ? 'action_due'
          : step.kind === 'timed'
            ? 'cooking'
            : 'waiting';
    const labels = { flip: 'Flip now', move: 'Move to pan', remove: 'Take it off', custom: 'Act now' };
    return {
      id: `steak-${s.number}`,
      number: s.number,
      label: `Steak #${s.number}`,
      track_id: s.lostUntil ? null : s.trackId,
      bbox: this.bbox(s),
      confidence: presence === 'visible' ? 0.71 : 0.4,
      presence,
      last_seen_at: this.now_,
      zone_id: s.zone,
      phase,
      step: {
        id: step.id,
        label: step.label,
        index: s.stepIndex,
        count: RECIPE.steps.length,
        side: step.side,
      },
      timer: this.timer(s),
      pending_action: action
        ? {
            kind: action.action,
            label: labels[action.action],
            to_zone_id: action.to_zone_id,
            due_since: s.dueSince!,
          }
        : null,
      attention:
        s.dueSince !== null && this.now_ - s.dueSince > 5000
          ? { reason: 'action_overdue', message: `${labels[step.on_complete!.action]} is overdue` }
          : null,
      history: s.history,
    };
  }

  private checklist(): ChecklistItem[] {
    const items: ChecklistItem[] = [
      {
        id: 'global:zones',
        steak_id: null,
        step_id: null,
        label: 'Calibrate zones',
        status: this.zonesCalibrated ? 'done' : 'active',
        timer: null,
        completed_at: null,
      },
    ];
    for (const s of this.steaks.filter((x) => !x.dismissed)) {
      RECIPE.steps.forEach((step, index) => {
        if (step.kind !== 'timed') return;
        const record = [...s.history].reverse().find((h) => h.step_id === step.id);
        const current = !s.done && index === s.stepIndex;
        const past = s.done || index < s.stepIndex;
        items.push({
          id: `steak-${s.number}:${step.id}`,
          steak_id: `steak-${s.number}`,
          step_id: step.id,
          label: `Steak #${s.number} · ${step.label}`,
          status: current
            ? s.dueSince !== null
              ? 'due'
              : 'active'
            : past
              ? record?.ended_by === 'skipped'
                ? 'skipped'
                : 'done'
              : 'upcoming',
          timer: current ? this.timer(s) : null,
          completed_at: past ? (record?.ended_at ?? null) : null,
        });
      });
    }
    return items;
  }

  private nextAction(): NextAction | null {
    if (this.status !== 'running') return null;
    const timed = this.live().filter((s) => this.duration(s) !== null);
    const remaining = (s: SimSteak) => this.duration(s)! - s.elapsed;
    const first = [...timed].sort((a, b) => remaining(a) - remaining(b))[0];
    if (!first) return null;
    const kind = this.step(first).on_complete!.action;
    const due = first.dueSince !== null;
    const group = due
      ? timed.filter((s) => s.dueSince !== null && this.step(s).on_complete?.action === kind)
      : [first];
    const verb = { flip: 'Flip', move: 'Move', remove: 'Remove', custom: 'Check' }[kind];
    const left = Math.max(0, Math.ceil(remaining(first) / 1000));
    const when = due ? 'now' : `in ${Math.floor(left / 60)}:${String(left % 60).padStart(2, '0')}`;
    return {
      steak_ids: group.map((s) => `steak-${s.number}`),
      kind,
      text: `${verb} ${this.namesEn(group)} ${when}`,
      urgency: due ? 'now' : left <= 30 ? 'soon' : 'info',
      due_at: due ? first.dueSince : this.now_ + left * 1000,
    };
  }

  private namesEn(list: SimSteak[]): string {
    return steakNames(
      list.map((s) => s.number),
      'en-US',
    );
  }

  state(): SessionState {
    const visible = this.steaks.filter((s) => !s.dismissed && !s.removed);
    const occluders: Occluder[] = visible
      .filter((s) => s.occludedUntil > this.now_)
      .map((s) => {
        const box = this.bbox(s);
        return {
          bbox: { x: box.x, y: Math.max(0, box.y - 0.03), w: box.w + 0.02, h: box.h + 0.06 },
          kind: 'hand',
          score: 0.58,
        };
      });
    const reasons: SessionState['scene']['reasons'] = this.cameraOn
      ? this.degraded
        ? ['blur', 'dark']
        : []
      : ['no_signal'];
    return {
      session: {
        id: SESSION_ID,
        status: this.status,
        recipe_id: RECIPE.id,
        recipe_name: RECIPE.name,
        started_at: this.startedAt,
        paused_at: this.pausedAt,
      },
      frame: {
        frame_id: Math.floor((this.now_ - EPOCH_MS) / 33),
        captured_at: this.now_,
        width: 1280,
        height: 720,
      },
      zones: RECIPE.zones.map((z) => ({
        ...z,
        steak_count: visible.filter((s) => s.zone === z.id).length,
      })),
      steaks: visible.map((s) => this.steakView(s)),
      occluders,
      next_action: this.nextAction(),
      checklist: this.checklist(),
      scene: { degraded: reasons.length > 0, reasons, camera_moved: false },
    };
  }

  systemStatus(camera: Partial<SystemStatus['camera']> = {}): SystemStatus {
    const on = this.cameraOn;
    return {
      camera: {
        state: on ? 'live' : 'no_signal',
        mode: 'browser',
        source_label: 'Mock kitchen',
        camera_key: null,
        width: 1280,
        height: 720,
        fps: on ? 30 : 0,
        error: null,
        ...camera,
      },
      inference: {
        fps: on ? 4 : 0,
        latency_ms_p50: 180,
        latency_ms_p95: 240,
        model: 'mock',
        imgsz: 640,
        device: 'cpu',
        error: null,
      },
      stream: { fps: on ? 30 : 0, clients: 1 },
      server: { uptime_s: Math.floor((this.now_ - EPOCH_MS) / 1000), cpu_percent: null },
    };
  }
}

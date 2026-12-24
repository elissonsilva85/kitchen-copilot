import type { ChecklistItem, SessionState, Steak, Timer } from '../contract/types.gen';

export interface TimerDisplay {
  elapsed: number;
  remaining: number;
  overdue: number;
  text: string;
}

export function formatClock(ms: number, round: 'up' | 'down' = 'up'): string {
  const total = Math.max(0, round === 'up' ? Math.ceil(ms / 1000) : Math.floor(ms / 1000));
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, '0')}`;
}

/** Contract §1.5 timer display rule. */
export function timerDisplay(timer: Timer, now: number): TimerDisplay {
  const elapsed = timer.elapsed_ms + (timer.running ? Math.max(0, now - timer.as_of) : 0);
  const remaining = Math.max(0, timer.duration_ms - elapsed);
  const overdue = Math.max(0, elapsed - timer.duration_ms);
  const text = overdue >= 1000 ? `+${formatClock(overdue, 'down')}` : formatClock(remaining);
  return { elapsed, remaining, overdue, text };
}

/** Steaks needing `kind`, most overdue first. */
export function pendingSteaks(state: SessionState | null, kind: 'flip' | 'move'): Steak[] {
  return (state?.steaks ?? [])
    .filter((s) => s.pending_action?.kind === kind)
    .sort((a, b) => a.pending_action!.due_since - b.pending_action!.due_since);
}

export interface ChecklistGroup {
  steak: Steak | null;
  steakId: string;
  items: ChecklistItem[];
}

export function checklistGroups(state: SessionState): {
  global: ChecklistItem[];
  groups: ChecklistGroup[];
} {
  const global: ChecklistItem[] = [];
  const groups = new Map<string, ChecklistGroup>();
  for (const item of state.checklist) {
    if (!item.steak_id) {
      global.push(item);
      continue;
    }
    let group = groups.get(item.steak_id);
    if (!group) {
      const steak = state.steaks.find((s) => s.id === item.steak_id) ?? null;
      group = { steak, steakId: item.steak_id, items: [] };
      groups.set(item.steak_id, group);
    }
    group.items.push(item);
  }
  return { global, groups: [...groups.values()] };
}

import type { ChecklistItem } from '../contract/types.gen';
import { checklistGroups, timerDisplay } from '../state/selectors';
import { useStore } from '../state/store';
import { useServerNow } from './useServerNow';

const ICONS = { done: '✓', active: '▶', due: '!', upcoming: '○', skipped: '⤼' };

function Item({ item, now }: { item: ChecklistItem; now: number }) {
  const label = item.label.replace(/^.*· /, '');
  return (
    <li
      data-status={item.status}
      className={`flex items-center gap-2 text-lg ${item.status === 'due' ? 'font-bold text-danger' : ''} ${item.status === 'upcoming' ? 'text-muted' : ''}`}
    >
      <span aria-label={item.status} className="w-5 text-center">
        {ICONS[item.status]}
      </span>
      <span className="grow">{label}</span>
      {item.timer && <span className="text-2xl">{timerDisplay(item.timer, now).text}</span>}
    </li>
  );
}

export function ChecklistPanel() {
  const session = useStore((s) => s.session);
  const now = useServerNow();
  if (!session) return null;
  const { global, groups } = checklistGroups(session);
  return (
    <section aria-label="Checklist" data-testid="checklist" className="flex flex-col gap-3">
      <ul>
        {global.map((item) => (
          <li key={item.id}>
            <button
              className="btn w-full justify-start"
              onClick={() => useStore.setState({ calibrating: true })}
            >
              <span aria-label={item.status}>{ICONS[item.status]}</span> {item.label}
            </button>
          </li>
        ))}
      </ul>
      {groups.map(({ steak, steakId, items }) => {
        const done = items.filter((i) => i.status === 'done' || i.status === 'skipped');
        return (
          <article key={steakId} className="rounded-xl border border-border bg-surface p-3">
            <button
              className="btn w-full justify-between"
              disabled={!steak}
              onClick={() => useStore.setState({ selectedSteak: steakId })}
              aria-label={`Actions for Steak #${steakId.replace('steak-', '')}`}
            >
              <strong>Steak #{steak?.number ?? steakId.replace('steak-', '')}</strong>
              <span className="text-muted">
                {done.length === items.length ? '✓ done' : (steak?.step.label ?? '')} ⋯
              </span>
            </button>
            <progress
              className="h-2 w-full"
              value={done.length}
              max={items.length}
              aria-label="Steps completed"
            />
            <ul>
              {items
                .filter((i) => !done.includes(i))
                .map((item) => (
                  <Item key={item.id} item={item} now={now} />
                ))}
            </ul>
            {done.length > 0 && (
              <details>
                <summary className="min-h-8 cursor-pointer text-muted">{done.length} done</summary>
                <ul>
                  {done.map((item) => (
                    <Item key={item.id} item={item} now={now} />
                  ))}
                </ul>
              </details>
            )}
          </article>
        );
      })}
    </section>
  );
}

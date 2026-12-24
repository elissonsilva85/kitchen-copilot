import { useEffect, useState } from 'react';
import { useController } from '../app/context';
import { useStore } from '../state/store';

const UNDO_LABEL_MS = 30_000;
const tone = { now: 'banner-now', soon: 'banner-soon', info: 'banner-info' };

export function NextActionBanner() {
  const { markAll, steakAction, undo } = useController();
  const next = useStore((s) => s.session?.next_action ?? null);
  const transition = useStore((s) => s.transition);
  const [expired, setExpired] = useState<number | null>(null);

  useEffect(() => {
    if (!transition) return;
    const timer = setTimeout(
      () => setExpired(transition.at),
      Math.max(0, transition.at + UNDO_LABEL_MS - Date.now()),
    );
    return () => clearTimeout(timer);
  }, [transition]);
  const undoable = transition && expired !== transition.at ? transition : null;
  const numbers = next?.steak_ids.map((id) => `#${id.replace('steak-', '')}`).join(' ') ?? '';
  const now = next?.urgency === 'now';

  return (
    <section aria-label="Next action" className="flex flex-col gap-2">
      <div
        aria-live="assertive"
        data-testid="banner"
        className={`banner ${next ? tone[next.urgency] : 'banner-info'}`}
      >
        {next?.text ?? 'Nothing to do yet'}
      </div>
      {now && (next.kind === 'flip' || next.kind === 'move') && (
        <button
          className="btn btn-giant"
          onClick={() => void markAll(next.kind as 'flip' | 'move', next.steak_ids)}
        >
          {next.kind === 'flip' ? '⟳ Mark flipped' : '→ Mark moved'} {numbers}
        </button>
      )}
      {now && next.kind === 'remove' && (
        <button
          className="btn btn-giant"
          onClick={() => next.steak_ids.forEach((id) => void steakAction(id, { action: 'skip_step' }))}
        >
          ✓ Taken off {numbers}
        </button>
      )}
      <button className="btn min-h-16 text-xl" disabled={!undoable} onClick={() => void undo()}>
        {undoable ? `↶ Undo: ${undoable.text}` : '↶ Undo'}
      </button>
    </section>
  );
}

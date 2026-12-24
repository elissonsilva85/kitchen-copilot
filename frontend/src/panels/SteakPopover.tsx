import { useEffect, useRef } from 'react';
import { useController } from '../app/context';
import { useStore } from '../state/store';
import type { SteakActionRequest } from '../contract/types.gen';

export function SteakPopover() {
  const { steakAction } = useController();
  const id = useStore((s) => s.selectedSteak);
  const steaks = useStore((s) => s.session?.steaks);
  const recipe = useStore((s) => s.recipe);
  const close = () => useStore.setState({ selectedSteak: null });
  const ref = useRef<HTMLDivElement>(null);
  const steak = steaks?.find((s) => s.id === id);
  const open = !!steak;
  useEffect(() => {
    if (open) ref.current?.focus();
  }, [open]);
  if (!steak) return null;

  const step = recipe?.steps[steak.step.index];
  const nextZone = recipe?.steps[steak.step.index + 1]?.zone_id;
  const moveTo =
    steak.pending_action?.to_zone_id ?? (nextZone && nextZone !== step?.zone_id ? nextZone : null);
  const act = (action: SteakActionRequest) => {
    void steakAction(steak.id, action);
    close();
  };

  return (
    <div
      ref={ref}
      tabIndex={-1}
      role="dialog"
      aria-label={steak.label}
      className="fixed inset-x-4 bottom-4 z-40 mx-auto flex max-w-xl flex-wrap gap-2 rounded-2xl border-2 border-border bg-surface p-4 shadow-2xl"
      onKeyDown={(e) => e.key === 'Escape' && close()}
    >
      <h2 className="w-full text-2xl font-bold">
        {steak.label} · {steak.step.label}
      </h2>
      <button
        className="btn grow"
        disabled={step?.on_complete?.action !== 'flip'}
        onClick={() => act({ action: 'mark_flipped' })}
      >
        ⟳ Mark flipped
      </button>
      <button
        className="btn grow"
        disabled={!moveTo}
        onClick={() => act({ action: 'mark_moved', to_zone_id: moveTo! })}
      >
        → Mark moved
      </button>
      <button
        className="btn"
        disabled={!steak.timer}
        onClick={() => act({ action: 'adjust_time', delta_ms: -15_000 })}
      >
        −15 s
      </button>
      <button
        className="btn"
        disabled={!steak.timer}
        onClick={() => act({ action: 'adjust_time', delta_ms: 15_000 })}
      >
        +15 s
      </button>
      <button className="btn" onClick={() => act({ action: 'restart_step' })}>
        Restart step
      </button>
      <button className="btn" onClick={() => act({ action: 'skip_step' })}>
        Skip step
      </button>
      <button className="btn" onClick={() => act({ action: 'undo' })}>
        ↶ Undo
      </button>
      <button className="btn" onClick={() => act({ action: 'dismiss' })}>
        Not a steak
      </button>
      {steaks!
        .filter((o) => o.id !== steak.id)
        .map((o) => (
          <button
            key={o.id}
            className="btn"
            onClick={() => act({ action: 'swap_with', other_steak_id: o.id })}
          >
            Swap with {o.label}
          </button>
        ))}
      <button className="btn ml-auto" onClick={close}>
        Close
      </button>
    </div>
  );
}

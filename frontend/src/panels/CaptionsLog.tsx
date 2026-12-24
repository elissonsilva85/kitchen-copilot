import { useStore } from '../state/store';

export function CaptionsLog() {
  const captions = useStore((s) => s.captions);
  return (
    <section aria-label="Spoken messages">
      <ol data-testid="captions" aria-live="polite" className="flex flex-col gap-1">
        {captions.map((caption, i) => (
          <li
            key={caption.id}
            lang={caption.locale}
            className={i === 0 ? 'text-2xl font-semibold' : 'text-muted'}
          >
            <time className="mr-2 text-sm text-muted">
              {new Date(caption.at).toLocaleTimeString([], { hour12: false })}
            </time>
            {caption.text}
          </li>
        ))}
      </ol>
    </section>
  );
}

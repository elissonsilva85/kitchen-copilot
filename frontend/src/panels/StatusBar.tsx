import { useEffect, useState } from 'react';
import { useStore } from '../state/store';

const CONNECTION = {
  connecting: ['○', 'Connecting…', 'text-warn'],
  open: ['●', 'Live', 'text-ok'],
  reconnecting: ['⟳', 'Reconnecting…', 'text-danger'],
  closed: ['✕', 'Disconnected', 'text-danger'],
} as const;

function useHidden(): boolean {
  const [hidden, setHidden] = useState(document.hidden);
  useEffect(() => {
    const update = () => setHidden(document.hidden);
    document.addEventListener('visibilitychange', update);
    return () => document.removeEventListener('visibilitychange', update);
  }, []);
  return hidden;
}

export function StatusBar({ onSettings, onHelp }: { onSettings: () => void; onHelp: () => void }) {
  const connection = useStore((s) => s.connection);
  const status = useStore((s) => s.status);
  const vision = useStore((s) => s.hello?.capabilities.vision);
  const scene = useStore((s) => s.session?.scene);
  const { muted, theme } = useStore((s) => s.prefs);
  const setPrefs = useStore((s) => s.setPrefs);
  const hidden = useHidden();
  const [icon, label, color] = CONNECTION[connection];

  return (
    <header className="flex flex-wrap items-center gap-x-4 gap-y-1 border-b border-border bg-surface px-3 py-1">
      <h1 className="text-xl font-bold">Kitchen Copilot</h1>
      <span data-testid="connection" role="status" className={color}>
        {icon} {label}
      </span>
      {status && (
        <>
          <span data-testid="camera-state">
            Camera: {status.camera.state.replace('_', ' ')}
            {status.camera.error ? ` — ${status.camera.error}` : ''}
          </span>
          {status.inference.error ? (
            <span role="alert" className="text-danger">
              Detection: {status.inference.error}
            </span>
          ) : (
            <span className="text-muted" data-testid="inference">
              {status.inference.model === null && vision === 'real'
                ? 'Loading the detector…'
                : `Inference ${status.inference.fps.toFixed(1)} FPS · ${status.inference.latency_ms_p95} ms`}
            </span>
          )}
        </>
      )}
      {scene?.degraded && (
        <span role="alert" className="text-warn">
          ⚠ Poor picture: {scene.reasons.join(', ').replaceAll('_', ' ')}
        </span>
      )}
      {hidden && <span className="text-warn">Keep this tab visible</span>}
      <span className="grow" />
      <button className="btn" aria-pressed={muted} onClick={() => setPrefs({ muted: !muted })}>
        {muted ? 'Muted' : 'Sound on'}
      </button>
      <button className="btn" onClick={() => setPrefs({ theme: theme === 'dark' ? 'light' : 'dark' })}>
        {theme === 'dark' ? 'Light' : 'Dark'} theme
      </button>
      <button
        className="btn"
        onClick={() =>
          void (document.fullscreenElement
            ? document.exitFullscreen()
            : document.documentElement.requestFullscreen?.())
        }
      >
        Fullscreen
      </button>
      <button className="btn" onClick={() => useStore.setState({ calibrating: true })}>
        Zones
      </button>
      <button className="btn" onClick={onSettings}>
        Settings
      </button>
      <button className="btn" onClick={onHelp} aria-label="Keyboard shortcuts">
        ?
      </button>
    </header>
  );
}

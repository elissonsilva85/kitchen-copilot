import { useState } from 'react';
import { useController } from '../app/context';
import { useStore } from '../state/store';

/** Start gate (unlocks audio) and the session buttons. */
export function SessionControls() {
  const { startCooking, unlockVoice, pause, resume, stop, reset } = useController();
  const status = useStore((s) => s.session?.session.status);
  const unlocked = useStore((s) => s.voiceUnlocked);
  const [confirm, setConfirm] = useState<'stop' | 'reset' | null>(null);
  const active = status === 'running' || status === 'paused';

  if (confirm) {
    return (
      <div role="alertdialog" aria-label={`Confirm ${confirm}`} className="flex gap-2">
        <button
          className="btn btn-danger grow"
          onClick={() => {
            void (confirm === 'stop' ? stop() : reset());
            setConfirm(null);
          }}
        >
          Yes, {confirm} the session
        </button>
        <button className="btn" onClick={() => setConfirm(null)}>
          Keep going
        </button>
      </div>
    );
  }
  return (
    <div className="flex flex-wrap gap-2">
      {!active && (
        <button
          className="btn btn-primary btn-giant grow"
          disabled={!status}
          onClick={() => void startCooking()}
        >
          ▶ Start cooking
        </button>
      )}
      {active && !unlocked && (
        <button className="btn btn-primary grow" onClick={unlockVoice}>
          Enable voice
        </button>
      )}
      {status === 'running' && (
        <button className="btn grow" onClick={() => void pause()}>
          ❚❚ Pause
        </button>
      )}
      {status === 'paused' && (
        <button className="btn btn-primary grow" onClick={() => void resume()}>
          ▶ Resume
        </button>
      )}
      {active && (
        <button className="btn" onClick={() => setConfirm('stop')}>
          ■ Stop
        </button>
      )}
      {status && status !== 'idle' && (
        <button className="btn" onClick={() => setConfirm('reset')}>
          Reset
        </button>
      )}
    </div>
  );
}

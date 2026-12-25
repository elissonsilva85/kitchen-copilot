import { useState } from 'react';
import { useController } from '../app/context';
import { useStore } from '../state/store';

/** The score a detection needs to start a track (`detection.conf_new`). */
export function DetectionConfidence() {
  const { patchSettings } = useController();
  const saved = useStore((s) => s.settings?.detection.conf_new);
  const [draft, setDraft] = useState<number | null>(null);
  const value = draft ?? saved;
  if (value === undefined) return null;
  const save = async () => {
    if (draft === null) return;
    await patchSettings({ detection: { conf_new: draft } });
    setDraft(null);
  };
  return (
    <label className="field">
      Detection confidence {value.toFixed(2)}
      <input
        type="range"
        // Nothing under 0.05 reaches the tracker (detection.conf_keep).
        min={0.05}
        max={0.9}
        step={0.01}
        value={value}
        onChange={(e) => setDraft(Number(e.target.value))}
        onPointerUp={() => void save()}
        onKeyUp={() => void save()}
      />
      <span className="text-muted">Lower finds more steaks; higher ignores more false alarms.</span>
    </label>
  );
}

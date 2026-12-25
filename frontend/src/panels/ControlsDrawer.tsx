import { useEffect, useRef, useState } from 'react';
import { AudioSettings } from '../audio/AudioSettings';
import { useStore } from '../state/store';
import { CameraSelector } from './CameraSelector';
import { DetectionConfidence } from './DetectionConfidence';
import { TimerPresets } from './TimerPresets';

const TABS = ['Camera', 'Timers', 'Audio'] as const;

export function ControlsDrawer({
  onClose,
  onCameraApplied,
}: {
  onClose: () => void;
  onCameraApplied: () => void;
}) {
  const [tab, setTab] = useState<(typeof TABS)[number]>('Camera');
  const { showOccluders } = useStore((s) => s.prefs);
  const setPrefs = useStore((s) => s.setPrefs);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => ref.current?.focus(), []);
  return (
    <div
      ref={ref}
      tabIndex={-1}
      role="dialog"
      aria-label="Settings"
      className="fixed inset-y-0 right-0 z-30 flex w-full max-w-md flex-col gap-3 overflow-y-auto border-l border-border bg-surface p-4 shadow-2xl"
      onKeyDown={(e) => e.key === 'Escape' && onClose()}
    >
      <div className="flex gap-2" role="tablist">
        {TABS.map((name) => (
          <button
            key={name}
            role="tab"
            aria-selected={tab === name}
            className="btn"
            onClick={() => setTab(name)}
          >
            {name}
          </button>
        ))}
        <button className="btn ml-auto" onClick={onClose}>
          Close
        </button>
      </div>
      {tab === 'Camera' && (
        <>
          <CameraSelector onApplied={onCameraApplied} />
          <DetectionConfidence />
        </>
      )}
      {tab === 'Timers' && <TimerPresets />}
      {tab === 'Audio' && <AudioSettings />}
      <label className="btn mt-auto">
        <input
          type="checkbox"
          checked={showOccluders}
          onChange={(e) => setPrefs({ showOccluders: e.target.checked })}
        />
        Show hands and tools (debug)
      </label>
    </div>
  );
}

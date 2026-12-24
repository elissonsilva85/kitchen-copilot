import { useEffect, useState } from 'react';
import type { MockDriver } from './driver';
import { SCENARIOS } from './scenarios';

export function DevPanel({ driver, defaultOpen }: { driver: MockDriver; defaultOpen: boolean }) {
  const [, setTick] = useState(0);
  useEffect(() => driver.onChange(() => setTick((n) => n + 1)), [driver]);
  const engine = driver.backend.engine;
  const refresh = () => setTick((n) => n + 1);
  return (
    <details
      className="border-y border-border bg-surface px-3 text-sm"
      data-testid="dev-panel"
      open={defaultOpen}
    >
      <summary className="cursor-pointer py-1 text-muted">
        Mock mode · {driver.scenarioId} · {driver.speed}× · t={Math.floor(engine.runSeconds)}s
      </summary>
      <div className="flex flex-wrap items-center gap-2 pb-2">
        <label>
          Scenario{' '}
          <select value={driver.scenarioId} onChange={(e) => (driver.setScenario(e.target.value), refresh())}>
            {Object.values(SCENARIOS).map((s) => (
              <option key={s.id} value={s.id}>
                {s.title}
              </option>
            ))}
          </select>
        </label>
        {[1, 2, 4, 10].map((speed) => (
          <button
            key={speed}
            className="btn"
            aria-pressed={driver.speed === speed}
            onClick={() => (driver.setSpeed(speed), refresh())}
          >
            {speed}×
          </button>
        ))}
        <button className="btn" onClick={() => (driver.togglePause(), refresh())}>
          {driver.paused ? 'Play' : 'Freeze time'}
        </button>
        <input
          type="range"
          aria-label="Seek"
          min={0}
          max={engine.scenario.durationS}
          value={Math.floor(engine.runSeconds)}
          onChange={(e) => driver.seek(Number(e.target.value))}
        />
        <button className="btn" onClick={() => driver.drop(3)}>
          Drop connection
        </button>
        <button className="btn" onClick={() => engine.setCamera(!engine.cameraOn)}>
          {engine.cameraOn ? 'Camera lost' : 'Camera back'}
        </button>
        <button className="btn" onClick={() => engine.setDegraded(!engine.degraded)}>
          Degraded scene
        </button>
      </div>
    </details>
  );
}

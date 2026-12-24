import { useState } from 'react';
import type { RecipeParam } from '../contract/types.gen';
import { useController } from '../app/context';
import { formatClock } from '../state/selectors';
import { useStore } from '../state/store';

function Param({ recipeId, param }: { recipeId: string; param: RecipeParam }) {
  const { patchSettings } = useController();
  const saved = useStore((s) => s.settings?.recipe_params[recipeId]?.[param.id]) ?? param.default;
  const [draft, setDraft] = useState<number | null>(null);
  const value = draft ?? saved;
  const save = async (next: number) => {
    const clamped = Math.min(param.max, Math.max(param.min, next));
    setDraft(clamped);
    await patchSettings({ recipe_params: { [recipeId]: { [param.id]: clamped } } });
    setDraft(null);
  };
  return (
    <fieldset className="flex flex-wrap items-center gap-2">
      <legend className="font-bold">
        {param.label}: <output>{formatClock(value * 1000)}</output>
      </legend>
      <button
        className="btn"
        aria-label={`Less ${param.label}`}
        onClick={() => void save(value - param.step)}
      >
        −
      </button>
      <input
        type="range"
        className="min-h-12 grow"
        aria-label={param.label}
        min={param.min}
        max={param.max}
        step={param.step}
        value={value}
        onChange={(e) => setDraft(Number(e.target.value))}
        onPointerUp={() => void save(value)}
        onKeyUp={() => void save(value)}
      />
      <button
        className="btn"
        aria-label={`More ${param.label}`}
        onClick={() => void save(value + param.step)}
      >
        +
      </button>
      {param.presets.map((preset) => (
        <button
          key={preset}
          className="btn"
          aria-pressed={preset === saved}
          onClick={() => void save(preset)}
        >
          {formatClock(preset * 1000)}
        </button>
      ))}
    </fieldset>
  );
}

export function TimerPresets() {
  const recipe = useStore((s) => s.recipe);
  if (!recipe) return null;
  return (
    <section aria-label="Timers" className="flex flex-col gap-3">
      {recipe.params.map((param) => (
        <Param key={param.id} recipeId={recipe.id} param={param} />
      ))}
    </section>
  );
}

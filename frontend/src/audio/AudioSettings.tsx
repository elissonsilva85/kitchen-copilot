import { useEffect, useState } from 'react';
import { useController } from '../app/context';
import { useStore } from '../state/store';
import { voicesForLanguage } from './speech-engine';

const PINNED = [
  ['en-US', 'English (US)'],
  ['pt-BR', 'Português (Brasil)'],
] as const;

export function AudioSettings() {
  const { engine, patchSettings, testVoice } = useController();
  const locale = useStore((s) => s.settings?.audio.locale ?? 'en-US');
  const prefs = useStore((s) => s.prefs);
  const setPrefs = useStore((s) => s.setPrefs);
  const [voices, setVoices] = useState(() => engine.voices());

  useEffect(() => {
    const update = () => setVoices(engine.voices());
    update();
    return engine.onVoicesChanged(update);
  }, [engine]);

  const others = [...new Set(voices.map((v) => v.lang.replace('_', '-')))]
    .filter((lang) => !PINNED.some(([pinned]) => pinned === lang))
    .sort();
  const matching = voicesForLanguage(voices, locale);

  return (
    <section aria-label="Audio" className="flex flex-col gap-3">
      <label className="field">
        Language
        <select value={locale} onChange={(e) => void patchSettings({ audio: { locale: e.target.value } })}>
          {PINNED.map(([value, name]) => (
            <option key={value} value={value}>
              {name}
            </option>
          ))}
          {others.map((lang) => (
            <option key={lang} value={lang}>
              {lang}
            </option>
          ))}
        </select>
      </label>
      <label className="field">
        Voice
        <select
          value={prefs.voices[locale] ?? ''}
          onChange={(e) => setPrefs({ voices: { ...prefs.voices, [locale]: e.target.value } })}
        >
          <option value="">Automatic</option>
          {matching.map((v) => (
            <option key={v.uri} value={v.uri}>
              {v.name} ({v.lang})
            </option>
          ))}
        </select>
      </label>
      {matching.length === 0 && (
        <p role="alert" className="text-warn">
          {locale.startsWith('pt')
            ? 'No Portuguese voice found in this browser. Install one in Windows Settings → Time & language → Speech.'
            : 'No voice for this language in this browser.'}{' '}
          Using the default voice.
        </p>
      )}
      <label className="field">
        Speed {prefs.rate.toFixed(1)}×
        <input
          type="range"
          min={0.6}
          max={1.6}
          step={0.1}
          value={prefs.rate}
          onChange={(e) => setPrefs({ rate: Number(e.target.value) })}
        />
      </label>
      <label className="field">
        Volume {Math.round(prefs.volume * 100)}%
        <input
          type="range"
          min={0}
          max={1}
          step={0.05}
          value={prefs.volume}
          onChange={(e) => setPrefs({ volume: Number(e.target.value) })}
        />
      </label>
      <label className="btn">
        <input
          type="checkbox"
          checked={prefs.muted}
          onChange={(e) => setPrefs({ muted: e.target.checked })}
        />{' '}
        Mute
      </label>
      <button className="btn btn-primary" onClick={() => void testVoice(locale)}>
        Test voice
      </button>
    </section>
  );
}

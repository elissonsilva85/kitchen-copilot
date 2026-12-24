import { useEffect, useState } from 'react';
import { useController } from '../app/context';
import { useStore } from '../state/store';
import { localVoices } from './local-tts-engine';
import { voicesForLanguage } from './speech-engine';

const PINNED = [
  ['en-US', 'English (US)'],
  ['pt-BR', 'Português (Brasil)'],
] as const;

export function AudioSettings() {
  const { engine, hasLocalTts, patchSettings, testVoice } = useController();
  const locale = useStore((s) => s.settings?.audio.locale ?? 'en-US');
  const prefs = useStore((s) => s.prefs);
  const setPrefs = useStore((s) => s.setPrefs);
  const tts = useStore((s) => s.tts);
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
  const installed = hasLocalTts && Boolean(tts?.available);
  const offered = hasLocalTts ? localVoices(tts, locale) : [];
  // What will actually speak, which is what the voice list has to match.
  const local = prefs.ttsEngine === 'kokoro' && offered.length > 0;
  const [voiceKey, voiceOptions] = local
    ? (['localVoices', offered.map((id) => [id, id] as const)] as const)
    : (['voices', matching.map((v) => [v.uri, `${v.name} (${v.lang})`] as const)] as const);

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
      {hasLocalTts && (
        <label className="field">
          Voice engine
          <select
            value={installed && prefs.ttsEngine === 'kokoro' ? 'kokoro' : 'browser'}
            onChange={(e) => setPrefs({ ttsEngine: e.target.value === 'kokoro' ? 'kokoro' : 'browser' })}
          >
            <option value="kokoro" disabled={!installed}>
              Local Neural (Kokoro-82M){installed ? '' : ' – not installed'}
            </option>
            <option value="browser">Browser Voice</option>
          </select>
        </label>
      )}
      {hasLocalTts && !installed && (
        <p className="text-muted">
          For the neural voice, run <code>make install-tts</code> on the server and restart it.
        </p>
      )}
      {installed && prefs.ttsEngine === 'kokoro' && !offered.length && (
        <p className="text-muted">Kokoro has no voice for this language here, so the browser speaks.</p>
      )}
      <label className="field">
        Voice
        <select
          value={prefs[voiceKey][locale] ?? ''}
          onChange={(e) => setPrefs({ [voiceKey]: { ...prefs[voiceKey], [locale]: e.target.value } })}
        >
          <option value="">Automatic</option>
          {voiceOptions.map(([value, name]) => (
            <option key={value} value={value}>
              {name}
            </option>
          ))}
        </select>
      </label>
      {!local && matching.length === 0 && (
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

export interface Voice {
  uri: string;
  name: string;
  lang: string;
  isDefault: boolean;
}

export interface SpeakOptions {
  lang: string;
  voiceURI: string | null;
  rate: number;
  volume: number;
}

/** A future ServerAudioEngine (playing /api/tts) implements the same interface. */
export interface SpeechEngine {
  /** Resolves when the utterance ends, fails or is cancelled. Never rejects. */
  speak(text: string, options: SpeakOptions): Promise<void>;
  cancel(): void;
  voices(): Voice[];
  onVoicesChanged(cb: () => void): () => void;
  /** Call from a user gesture to satisfy browser autoplay policies. */
  unlock(): void;
}

const normalize = (lang: string) => lang.replace('_', '-').toLowerCase();

export function voicesForLanguage(voices: Voice[], lang: string): Voice[] {
  const prefix = normalize(lang).split('-')[0]!;
  return voices.filter((v) => normalize(v.lang).split('-')[0] === prefix);
}

/** Lower is better: neural voices, then Google's, then the browser default. */
function quality(voice: Voice): number {
  if (/natural|neural/i.test(voice.name)) return 0;
  if (/google/i.test(voice.name)) return 1;
  return voice.isDefault ? 2 : 3;
}

/**
 * User's choice for the language, else the best voice with the exact lang, else the best of the same
 * language, else the browser default.
 */
export function pickVoice(voices: Voice[], lang: string, preferred: string | null): Voice | null {
  const family = voicesForLanguage(voices, lang);
  const exact = family.filter((v) => normalize(v.lang) === normalize(lang));
  const [best] = [...(exact.length ? exact : family)].sort((a, b) => quality(a) - quality(b));
  return family.find((v) => v.uri === preferred) ?? best ?? voices.find((v) => v.isDefault) ?? null;
}

/** Short chunks avoid Chrome cutting utterances off after ~15 s. */
export function splitSentences(text: string): string[] {
  return (
    text
      .match(/[^.!?]+[.!?]*/g)
      ?.map((s) => s.trim())
      .filter(Boolean) ?? []
  );
}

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

/** User's choice for the language, else exact lang, else same language, else browser default. */
export function pickVoice(voices: Voice[], lang: string, preferred: string | null): Voice | null {
  const family = voicesForLanguage(voices, lang);
  return (
    family.find((v) => v.uri === preferred) ??
    family.find((v) => normalize(v.lang) === normalize(lang)) ??
    family[0] ??
    voices.find((v) => v.isDefault) ??
    null
  );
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

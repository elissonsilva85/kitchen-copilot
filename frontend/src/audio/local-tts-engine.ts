/** The backend's neural voice, with the browser's speech whenever that can't deliver. */
import { ApiError } from '../api/client';
import type { TtsClient } from '../api/tts-client';
import type { TtsRequest, TtsStatus } from '../contract/types.gen';
import type { SpeakOptions, SpeechEngine } from './speech-engine';
import type { AudioPlayer } from './wav-player';

/** Synthesis takes 1–3.5 s for a new line on a laptop CPU. Past this, speak with the browser. */
export const TTS_TIMEOUT_MS = 6000;

export type TtsChoice = 'kokoro' | 'browser';

export interface TtsSettings {
  status: TtsStatus | null;
  choice: TtsChoice;
  /** Chosen server voice per locale. */
  voices: Record<string, string>;
}

/** The server voices for a locale, default first; empty when the server can't speak it. */
export function localVoices(status: TtsStatus | null, locale: string): string[] {
  return (status?.available ? status.voices[locale] : undefined) ?? [];
}

export interface LocalTtsDeps {
  client: TtsClient;
  player: AudioPlayer;
  fallback: SpeechEngine;
  settings: () => TtsSettings;
  /** The server said it has no engine (anymore). */
  onUnavailable: () => void;
  timeoutMs?: number;
}

export class LocalTtsEngine implements SpeechEngine {
  private readonly active = new Set<AbortController>();

  constructor(private readonly deps: LocalTtsDeps) {}

  voices = () => this.deps.fallback.voices();
  onVoicesChanged = (cb: () => void) => this.deps.fallback.onVoicesChanged(cb);

  unlock(): void {
    this.deps.fallback.unlock();
    this.deps.player.unlock();
  }

  cancel(): void {
    this.active.forEach((line) => line.abort());
    this.active.clear();
    this.deps.fallback.cancel();
  }

  async speak(text: string, options: SpeakOptions): Promise<void> {
    const { status, choice, voices } = this.deps.settings();
    const offered = localVoices(status, options.lang);
    if (choice !== 'kokoro' || !offered.length || !this.deps.player.ready()) {
      return this.deps.fallback.speak(text, options);
    }
    const chosen = voices[options.lang];
    const line = new AbortController();
    this.active.add(line);
    try {
      const wav = await this.fetch(
        {
          text,
          lang: options.lang as TtsRequest['lang'],
          voice: chosen && offered.includes(chosen) ? chosen : null,
          speed: Math.min(2, Math.max(0.5, options.rate)),
        },
        line.signal,
      );
      if (line.signal.aborted) return;
      await this.deps.player.play(wav, options.volume, line.signal);
    } catch (error) {
      if (line.signal.aborted) return; // cancelled, not failed: stay quiet
      console.warn('Local speech failed, using the browser voice', error);
      if (error instanceof ApiError && error.code === 'tts_unavailable') this.deps.onUnavailable();
      await this.deps.fallback.speak(text, options);
    } finally {
      this.active.delete(line);
    }
  }

  /** The request, aborted by `cancel()` or by the timeout. */
  private async fetch(request: TtsRequest, cancelled: AbortSignal): Promise<ArrayBuffer> {
    const controller = new AbortController();
    const abort = () => controller.abort();
    cancelled.addEventListener('abort', abort);
    const timeout = setTimeout(abort, this.deps.timeoutMs ?? TTS_TIMEOUT_MS);
    try {
      return await this.deps.client.synthesize(request, controller.signal);
    } finally {
      clearTimeout(timeout);
      cancelled.removeEventListener('abort', abort);
    }
  }
}

/** The only module allowed to call the Web Speech API. */
import { pickVoice, splitSentences, type SpeakOptions, type SpeechEngine, type Voice } from './speech-engine';

export class WebSpeechEngine implements SpeechEngine {
  private generation = 0;
  private finish: (() => void) | null = null;

  private get synth(): SpeechSynthesis | null {
    return typeof window !== 'undefined' && 'speechSynthesis' in window ? window.speechSynthesis : null;
  }

  voices(): Voice[] {
    return (this.synth?.getVoices() ?? []).map((v) => ({
      uri: v.voiceURI,
      name: v.name,
      lang: v.lang,
      isDefault: v.default,
    }));
  }

  onVoicesChanged(cb: () => void): () => void {
    this.synth?.addEventListener?.('voiceschanged', cb);
    return () => this.synth?.removeEventListener?.('voiceschanged', cb);
  }

  unlock(): void {
    this.synth?.speak(new SpeechSynthesisUtterance(' '));
  }

  async speak(text: string, options: SpeakOptions): Promise<void> {
    const synth = this.synth;
    if (!synth) return;
    const generation = this.generation;
    const voice = pickVoice(this.voices(), options.lang, options.voiceURI);
    const native = synth.getVoices().find((v) => v.voiceURI === voice?.uri) ?? null;
    for (const sentence of splitSentences(text)) {
      if (generation !== this.generation) return;
      await this.say(synth, sentence, native, options);
    }
  }

  cancel(): void {
    this.generation++;
    this.synth?.cancel();
    this.finish?.();
  }

  private say(
    synth: SpeechSynthesis,
    text: string,
    voice: SpeechSynthesisVoice | null,
    options: SpeakOptions,
  ): Promise<void> {
    return new Promise((resolve) => {
      const utterance = new SpeechSynthesisUtterance(text);
      utterance.lang = options.lang;
      if (voice) utterance.voice = voice;
      utterance.rate = options.rate;
      utterance.volume = options.volume;
      // Some browsers never fire onend (no voices, locked audio): don't let the queue stall.
      const watchdog = setTimeout(() => done(), 2000 + (text.length * 120) / options.rate);
      const done = () => {
        clearTimeout(watchdog);
        this.finish = null;
        resolve();
      };
      utterance.onend = utterance.onerror = done;
      this.finish = done;
      synth.speak(utterance);
    });
  }
}

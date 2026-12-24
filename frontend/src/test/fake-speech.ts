import type { SpeakOptions, SpeechEngine, Voice } from '../audio/speech-engine';

export class FakeSpeechEngine implements SpeechEngine {
  spoken: { text: string; options: SpeakOptions }[] = [];
  cancels = 0;
  voiceList: Voice[] = [];
  private pending: (() => void)[] = [];
  speak(text: string, options: SpeakOptions) {
    this.spoken.push({ text, options });
    return new Promise<void>((resolve) => this.pending.push(resolve));
  }
  async finish() {
    this.pending.shift()?.();
    await Promise.resolve();
    await Promise.resolve();
  }
  cancel() {
    this.cancels++;
    this.pending.splice(0).forEach((r) => r());
  }
  voices = () => this.voiceList;
  onVoicesChanged = () => () => {};
  unlock() {}
}

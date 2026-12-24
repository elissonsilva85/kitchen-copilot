import { audioContext, unlockAudio } from './audio-context';

export interface AudioPlayer {
  /** Whether sound can be played right now. */
  ready(): boolean;
  unlock(): void;
  /** Resolves when playback ends or is aborted. Rejects if the audio can't be played. */
  play(wav: ArrayBuffer, volume: number, signal: AbortSignal): Promise<void>;
}

export class WebAudioPlayer implements AudioPlayer {
  ready = () => audioContext() !== null;
  unlock = unlockAudio;

  async play(wav: ArrayBuffer, volume: number, signal: AbortSignal): Promise<void> {
    const context = audioContext();
    if (!context) throw new Error('audio is locked');
    const buffer = await context.decodeAudioData(wav);
    if (signal.aborted) return;
    const source = context.createBufferSource();
    const gain = context.createGain();
    source.buffer = buffer;
    gain.gain.value = volume;
    source.connect(gain).connect(context.destination);
    await new Promise<void>((resolve) => {
      // `onended` doesn't fire if the context gets suspended: don't let the queue stall.
      const watchdog = setTimeout(() => done(), 2000 + buffer.duration * 1000);
      const done = () => {
        clearTimeout(watchdog);
        signal.removeEventListener('abort', stop);
        source.onended = null;
        resolve();
      };
      const stop = () => {
        source.stop();
        done();
      };
      source.onended = done;
      signal.addEventListener('abort', stop);
      source.start();
    });
  }
}

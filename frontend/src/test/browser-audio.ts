/** Stand-ins for the browser's speech and Web Audio, to see which of the two spoke. */
export interface BrowserAudio {
  /** Lines given to `speechSynthesis` (without the unlock blank). */
  spoken: string[];
  /** Server audio that was started, as the text the fake server "synthesized". */
  played: string[];
  stopped: number;
}

/** The app keeps one AudioContext for its whole life, so the stub writes to the latest log. */
let current: BrowserAudio;

export function stubBrowserAudio(): BrowserAudio {
  const log: BrowserAudio = { spoken: [], played: [], stopped: 0 };
  current = log;

  class Utterance {
    lang = '';
    voice: unknown = null;
    rate = 1;
    volume = 1;
    onend: (() => void) | null = null;
    onerror: (() => void) | null = null;
    constructor(public text: string) {}
  }
  vi.stubGlobal('SpeechSynthesisUtterance', Utterance);
  vi.stubGlobal('speechSynthesis', {
    getVoices: () => [{ voiceURI: 'web-en', name: 'Web English', lang: 'en-US', default: true }],
    speak: (u: Utterance) => {
      if (u.text.trim()) log.spoken.push(u.text);
      setTimeout(() => u.onend?.(), 1);
    },
    cancel: () => {},
    addEventListener: () => {},
    removeEventListener: () => {},
  });

  const node = () => ({
    connect: (next: unknown) => next,
    gain: { value: 1, setValueAtTime: () => {}, exponentialRampToValueAtTime: () => {} },
  });
  class Context {
    state = 'suspended';
    currentTime = 0;
    destination = {};
    resume() {
      this.state = 'running';
      return Promise.resolve();
    }
    createGain = node;
    createOscillator = () => ({ ...node(), frequency: { value: 0 }, start: () => {}, stop: () => {} });
    decodeAudioData(data: ArrayBuffer) {
      return Promise.resolve({ duration: 0.02, text: new TextDecoder().decode(data) });
    }
    createBufferSource() {
      const source = {
        ...node(),
        buffer: null as { text: string } | null,
        onended: null as (() => void) | null,
        start: () => {
          current.played.push(source.buffer!.text);
          setTimeout(() => source.onended?.(), 1);
        },
        stop: () => {
          current.stopped++;
        },
      };
      return source;
    }
  }
  vi.stubGlobal('AudioContext', Context);
  return log;
}

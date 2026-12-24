import type { TtsClient } from '../api/tts-client';
import { FakeSpeechEngine } from '../test/fake-speech';
import { LocalTtsEngine, TTS_TIMEOUT_MS, type TtsSettings } from './local-tts-engine';
import type { AudioPlayer } from './wav-player';

const OPTIONS = { lang: 'en-US', voiceURI: 'web-en', rate: 1, volume: 0.5 };

beforeEach(() => vi.useFakeTimers());
afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

function setup(patch: Partial<TtsSettings> = {}, ready = true) {
  const settings: TtsSettings = {
    status: { available: true, engine: 'kokoro-82m', voices: { 'en-US': ['af_heart'], 'pt-BR': [] } },
    choice: 'kokoro',
    voices: {},
    ...patch,
  };
  const fallback = new FakeSpeechEngine();
  const signals: AbortSignal[] = [];
  let answer: (wav: ArrayBuffer) => void = () => {};
  const client: TtsClient = {
    status: () => Promise.reject(new Error('unused')),
    synthesize: vi.fn((_, signal: AbortSignal) => {
      signals.push(signal);
      return new Promise<ArrayBuffer>((resolve, reject) => {
        answer = resolve;
        signal.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')));
      });
    }),
  };
  const player: AudioPlayer = { ready: () => ready, unlock: vi.fn(), play: vi.fn(async () => {}) };
  const engine = new LocalTtsEngine({
    client,
    player,
    fallback,
    settings: () => settings,
    onUnavailable: vi.fn(),
  });
  return { engine, client, player, fallback, signals, answer: () => answer(new ArrayBuffer(4)) };
}

it('plays the server audio at the chosen volume, omitting a voice the server does not offer', async () => {
  const t = setup({ voices: { 'en-US': 'gone' } });
  const done = t.engine.speak('Hi.', { ...OPTIONS, rate: 3 });
  t.answer();
  await done;
  expect(t.client.synthesize).toHaveBeenCalledWith(
    { text: 'Hi.', lang: 'en-US', voice: null, speed: 2 },
    expect.any(AbortSignal),
  );
  expect(t.player.play).toHaveBeenCalledWith(expect.any(ArrayBuffer), 0.5, expect.any(AbortSignal));
  expect(t.fallback.spoken).toEqual([]);
});

it('gives up after the timeout and speaks with the browser, keeping its options', async () => {
  vi.spyOn(console, 'warn').mockImplementation(() => {});
  const t = setup();
  void t.engine.speak('Slow.', OPTIONS);
  await vi.advanceTimersByTimeAsync(TTS_TIMEOUT_MS - 1);
  expect(t.fallback.spoken).toEqual([]);
  await vi.advanceTimersByTimeAsync(1);
  expect(t.signals[0]!.aborted).toBe(true);
  expect(t.fallback.spoken).toEqual([{ text: 'Slow.', options: OPTIONS }]);
});

it('stays quiet when cancelled while waiting: no late audio, no fallback', async () => {
  const t = setup();
  const done = t.engine.speak('Interrupted.', OPTIONS);
  t.engine.cancel();
  await done;
  expect(t.signals[0]!.aborted).toBe(true);
  expect(t.player.play).not.toHaveBeenCalled();
  expect(t.fallback.spoken).toEqual([]);
  expect(t.fallback.cancels).toBe(1);
});

it('falls back when the audio cannot be played', async () => {
  vi.spyOn(console, 'warn').mockImplementation(() => {});
  const t = setup();
  vi.mocked(t.player.play).mockRejectedValue(new Error('bad wav'));
  void t.engine.speak('Hi.', OPTIONS);
  t.answer();
  await vi.advanceTimersByTimeAsync(0);
  expect(t.fallback.spoken.map((s) => s.text)).toEqual(['Hi.']);
});

it.each<[string, Partial<TtsSettings>, boolean]>([
  ['the user chose the browser', { choice: 'browser' }, true],
  ['the server has not answered', { status: null }, true],
  ['audio is still locked', {}, false],
])('does not call the server when %s', async (_, patch, ready) => {
  const t = setup(patch, ready);
  void t.engine.speak('Hi.', OPTIONS);
  expect(t.client.synthesize).not.toHaveBeenCalled();
  expect(t.fallback.spoken).toHaveLength(1);
});

it('uses the browser for a language the server has no voice for', () => {
  const t = setup();
  void t.engine.speak('Oi.', { ...OPTIONS, lang: 'pt-BR' });
  expect(t.client.synthesize).not.toHaveBeenCalled();
  expect(t.fallback.spoken).toHaveLength(1);
});

it('unlocks both engines from the same gesture', () => {
  const t = setup();
  t.engine.unlock();
  expect(t.player.unlock).toHaveBeenCalled();
});

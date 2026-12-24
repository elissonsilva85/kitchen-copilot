import type { AudioEvent } from '../contract/types.gen';
import { FakeSpeechEngine } from '../test/fake-speech';
import { AudioQueue } from './audio-queue';
import { pickVoice, splitSentences, type Voice } from './speech-engine';

let n = 0;
const line = (
  text: string,
  priority: AudioEvent['priority'] = 'normal',
  extra: Partial<AudioEvent> = {},
): AudioEvent => ({
  id: `id-${++n}`,
  key: 'flip_now',
  params: {},
  text,
  locale: 'en-US',
  priority,
  chime: priority === 'urgent',
  steak_ids: [],
  dedupe_key: text,
  created_at: 0,
  expires_at: 100_000,
  ...extra,
});

function setup(muted = false) {
  const engine = new FakeSpeechEngine();
  const captions: string[] = [];
  const chime = vi.fn();
  let now = 0;
  const queue = new AudioQueue({
    engine,
    chime,
    now: () => now,
    onCaption: (e) => captions.push(e.text),
    prefs: () => ({ voiceURI: null, rate: 1, volume: 1, muted }),
  });
  return { engine, captions, chime, queue, advance: (ms: number) => (now += ms) };
}

it('queues normal lines and lets urgent preempt, with a chime', async () => {
  const t = setup();
  t.queue.push(line('first'));
  t.queue.push(line('second'));
  t.queue.push(line('FLIP', 'urgent'));
  expect(t.engine.cancels).toBe(1);
  expect(t.captions).toEqual(['first', 'FLIP']);
  expect(t.chime).toHaveBeenCalledTimes(1);
  await t.engine.finish();
  expect(t.captions).toEqual(['first', 'FLIP', 'second']);
});

it('does not let one urgent line cut off another', () => {
  const t = setup();
  t.queue.push(line('flip 1', 'urgent'));
  t.queue.push(line('flip 2', 'urgent'));
  expect(t.engine.cancels).toBe(0);
});

it('drops info while busy', async () => {
  const t = setup();
  t.queue.push(line('first'));
  t.queue.push(line('fyi', 'info'));
  await t.engine.finish();
  expect(t.captions).toEqual(['first']);
});

it('dedupes by id and, within 10 s, by dedupe_key', async () => {
  const t = setup();
  const a = line('a');
  t.queue.push(a);
  t.queue.push(a);
  t.queue.push(line('a'));
  await t.engine.finish();
  expect(t.captions).toEqual(['a']);
  t.advance(10_001);
  t.queue.push(line('a'));
  expect(t.captions).toEqual(['a', 'a']);
});

it('speaks every voice test, even twice in a row', async () => {
  const t = setup();
  t.queue.push(line('This is a voice test.', 'normal', { key: 'test', dedupe_key: 'test' }));
  await t.engine.finish();
  t.queue.push(line('Este é um teste de voz.', 'normal', { key: 'test', dedupe_key: 'test' }));
  expect(t.captions).toEqual(['This is a voice test.', 'Este é um teste de voz.']);
});

it('drops expired lines instead of speaking a backlog', async () => {
  const t = setup();
  t.queue.push(line('first'));
  t.queue.push(line('stale', 'normal', { expires_at: 5000 }));
  t.advance(6000);
  await t.engine.finish();
  expect(t.captions).toEqual(['first']);
});

it('still captions while muted', async () => {
  const t = setup(true);
  t.queue.push(line('quiet', 'urgent'));
  await Promise.resolve();
  expect(t.captions).toEqual(['quiet']);
  expect(t.engine.spoken).toEqual([]);
  expect(t.chime).not.toHaveBeenCalled();
});

it('picks a voice by the event locale with fallbacks', () => {
  const voice = (uri: string, lang: string, isDefault = false): Voice => ({
    uri,
    name: uri,
    lang,
    isDefault,
  });
  const voices = [
    voice('us', 'en-US', true),
    voice('pt-pt', 'pt-PT'),
    voice('br', 'pt_BR'),
    voice('br2', 'pt-BR'),
  ];
  expect(pickVoice(voices, 'pt-BR', null)?.uri).toBe('br');
  expect(pickVoice(voices, 'pt-BR', 'br2')?.uri).toBe('br2');
  expect(pickVoice(voices, 'pt-BR', 'us')?.uri).toBe('br');
  expect(pickVoice(voices.slice(0, 2), 'pt-BR', null)?.uri).toBe('pt-pt');
  expect(pickVoice(voices.slice(0, 1), 'pt-BR', null)?.uri).toBe('us');
  expect(splitSentences('Flip now. Then move!')).toEqual(['Flip now.', 'Then move!']);
});

test('automatic voice prefers Natural/Neural, then Google, then the default, within the locale', () => {
  const voice = (uri: string, name: string, lang = 'en-US', isDefault = false): Voice => ({
    uri,
    name,
    lang,
    isDefault,
  });
  const voices = [
    voice('plain', 'Microsoft David'),
    voice('default', 'Microsoft Zira', 'en-US', true),
    voice('google', 'Google US English'),
    voice('natural', 'Microsoft Aria Online (Natural)'),
    voice('gb', 'Microsoft Sonia Neural', 'en-GB'),
  ];
  expect(pickVoice(voices, 'en-US', null)?.uri).toBe('natural');
  expect(pickVoice(voices, 'en-US', 'plain')?.uri).toBe('plain');
  expect(pickVoice(voices.slice(0, 3), 'en-US', null)?.uri).toBe('google');
  expect(pickVoice(voices.slice(0, 2), 'en-US', null)?.uri).toBe('default');
});

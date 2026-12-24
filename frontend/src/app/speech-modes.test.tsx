/** Which voice speaks: the browser's in Mock and Demo mode, the backend's (with fallback) otherwise. */
import { act, fireEvent, render, screen } from '@testing-library/react';
import { Server, WebSocket as MockWebSocket } from 'mock-socket';
import type { AudioEvent, TtsStatus } from '../contract/types.gen';
import { setVirtualClock } from '../state/clock';
import { useStore } from '../state/store';
import { stubBrowserAudio } from '../test/browser-audio';
import { App } from './App';
import { createApp, detectMode } from './create';

const initial = useStore.getState();
const STATUS: TtsStatus = {
  available: true,
  engine: 'kokoro-82m',
  voices: { 'en-US': ['af_heart', 'am_michael'], 'pt-BR': ['pf_dora'] },
};

const cleanup: (() => void)[] = [];

beforeEach(() => {
  useStore.setState(initial, true);
  localStorage.clear();
  HTMLCanvasElement.prototype.getContext = () => null;
});
afterEach(() => {
  cleanup.splice(0).forEach((stop) => stop());
  setVirtualClock(null);
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const openAudioSettings = () => {
  fireEvent.click(screen.getByRole('button', { name: /Settings/ }));
  fireEvent.click(screen.getByRole('tab', { name: 'Audio' }));
};

describe.each([
  ['the public demo', '', { MODE: 'production', VITE_DEMO_MODE: 'true' }],
  ['?mock=', '?mock=flip-due-overdue&speed=10', { MODE: 'development' }],
])('in %s', (_, search, env) => {
  it('speaks with the Web Speech API and never calls /api/tts', async () => {
    vi.useFakeTimers();
    const audio = stubBrowserAudio();
    const fetchSpy = vi.fn(() => Promise.reject(new Error('there is no backend')));
    vi.stubGlobal('fetch', fetchSpy);
    const advance = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));

    const controller = await createApp(detectMode(search, env));
    expect(controller.hasLocalTts).toBe(false);
    const view = render(<App controller={controller} />);
    cleanup.push(view.unmount);
    await advance(200);
    fireEvent.click(screen.getByRole('button', { name: /Start cooking/ }));
    await advance(4000);
    openAudioSettings();
    expect(screen.queryByLabelText('Voice engine')).not.toBeInTheDocument();
    expect(screen.getByRole('option', { name: 'Web English (en-US)' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Test voice' }));
    await advance(2000);

    expect(audio.spoken).toContain('This is a voice test.');
    expect(audio.played).toEqual([]);
    expect(fetchSpy).not.toHaveBeenCalled();
  });
});

describe('with the real backend', () => {
  type Reply = 'wav' | 'unavailable' | 'broken';

  async function setup(status: TtsStatus | 'missing' = STATUS) {
    const audio = stubBrowserAudio();
    const server = new Server(`ws://${window.location.host}/ws`);
    vi.stubGlobal('WebSocket', MockWebSocket);
    cleanup.push(() => server.stop());
    let socket: { send(data: string): void } | null = null;
    server.on('connection', (client) => (socket = client));

    const requests: { url: string; body: Record<string, unknown> | null }[] = [];
    const backend = { reply: 'wav' as Reply };
    const json = (code: number, body: unknown) => new Response(JSON.stringify(body), { status: code });
    const failure = (code: number, name: string) =>
      json(code, { error: { code: name, message: name, details: {} } });
    vi.stubGlobal('fetch', async (url: string, init?: RequestInit) => {
      const body = init?.body ? (JSON.parse(String(init.body)) as Record<string, unknown>) : null;
      requests.push({ url, body });
      if (url === '/api/tts/status') {
        return status === 'missing' ? failure(404, 'not_found') : json(200, status);
      }
      if (url === '/api/tts') {
        if (backend.reply === 'unavailable') return failure(503, 'tts_unavailable');
        if (backend.reply === 'broken') return failure(500, 'internal_error');
        return new Response(String(body!.text), { headers: { 'Content-Type': 'audio/wav' } });
      }
      return failure(404, 'not_found');
    });

    const controller = await createApp(detectMode('', { MODE: 'production' }));
    const view = render(<App controller={controller} />);
    cleanup.push(view.unmount);
    await vi.waitFor(() => expect(socket).not.toBeNull());
    await vi.waitFor(() => expect(requests.map((r) => r.url)).toContain('/api/tts/status'));
    act(() => controller.unlockVoice());

    let n = 0;
    const say = (text: string, priority: AudioEvent['priority'] = 'normal', locale = 'en-US') => {
      const now = Date.now();
      const payload: AudioEvent = {
        id: `01JH0Z4M2C3D4E5F6G7H8J9K${String(++n).padStart(2, '0')}`,
        key: 'flip_now',
        params: {},
        text,
        locale,
        priority,
        chime: priority === 'urgent',
        steak_ids: [],
        dedupe_key: text,
        created_at: now,
        expires_at: now + 10_000,
      };
      act(() => socket!.send(JSON.stringify({ v: 1, type: 'audio', seq: n - 1, ts: now, payload })));
    };
    const posts = () => requests.filter((r) => r.url === '/api/tts').map((r) => r.body);
    const statusQueries = () => requests.filter((r) => r.url === '/api/tts/status').length;
    return { audio, backend, say, posts, statusQueries, controller };
  }

  it('asks for the status once, then speaks with the server voice', async () => {
    const t = await setup();
    await vi.waitFor(() => expect(useStore.getState().tts).toEqual(STATUS));
    t.say('Flip Steak #1 now.', 'urgent');
    t.say('Flip Steak #2 now.', 'urgent');
    await vi.waitFor(() => expect(t.audio.played).toEqual(['Flip Steak #1 now.', 'Flip Steak #2 now.']));
    expect(t.posts()[0]).toEqual({ text: 'Flip Steak #1 now.', lang: 'en-US', voice: null, speed: 1.3 });
    expect(t.audio.spoken).toEqual([]);
    expect(t.statusQueries()).toBe(1);
  });

  it('defaults to Dora at 1.3x for Portuguese', async () => {
    const t = await setup();
    await vi.waitFor(() => expect(useStore.getState().tts).not.toBeNull());
    t.say('Vire o Bife #1 agora.', 'urgent', 'pt-BR');
    await vi.waitFor(() => expect(t.audio.played).toHaveLength(1));
    expect(t.posts()[0]).toMatchObject({ lang: 'pt-BR', voice: 'pf_dora', speed: 1.3 });
  });

  it('falls back to the browser voice when a line fails, and tries the server again next time', async () => {
    vi.spyOn(console, 'warn').mockImplementation(() => {});
    const t = await setup();
    await vi.waitFor(() => expect(useStore.getState().tts).not.toBeNull());
    t.backend.reply = 'broken';
    t.say('First.');
    await vi.waitFor(() => expect(t.audio.spoken).toEqual(['First.']));
    t.backend.reply = 'wav';
    t.say('Second.');
    await vi.waitFor(() => expect(t.audio.played).toEqual(['Second.']));
    expect(t.audio.spoken).toEqual(['First.']);
  });

  it('stops asking once the server says it has no engine', async () => {
    vi.spyOn(console, 'warn').mockImplementation(() => {});
    const t = await setup();
    await vi.waitFor(() => expect(useStore.getState().tts).not.toBeNull());
    t.backend.reply = 'unavailable';
    t.say('First.');
    t.say('Second.');
    await vi.waitFor(() => expect(t.audio.spoken).toEqual(['First.', 'Second.']));
    expect(t.posts()).toHaveLength(1);
  });

  it.each([
    ['is not installed', { available: false, engine: 'none', voices: { 'en-US': [], 'pt-BR': [] } }],
    ['is an older one without speech', 'missing'],
  ] as const)('uses the browser voice when the server %s', async (_, status) => {
    const t = await setup(status as TtsStatus | 'missing');
    t.say('Hello.');
    await vi.waitFor(() => expect(t.audio.spoken).toEqual(['Hello.']));
    expect(t.posts()).toEqual([]);
    openAudioSettings();
    expect(screen.getByLabelText('Voice engine')).toHaveValue('browser');
    expect(screen.getByRole('option', { name: /Kokoro-82M.*not installed/ })).toBeDisabled();
  });

  it('lets the user pick the engine and its voice, and honours mute and volume', async () => {
    const t = await setup();
    await vi.waitFor(() => expect(useStore.getState().tts).not.toBeNull());
    openAudioSettings();
    expect(screen.getByLabelText('Voice engine')).toHaveValue('kokoro');
    expect(screen.queryByRole('option', { name: 'Web English (en-US)' })).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Voice'), { target: { value: 'am_michael' } });
    fireEvent.change(screen.getByLabelText(/Speed/), { target: { value: '1.5' } });
    t.say('With Michael.');
    await vi.waitFor(() => expect(t.audio.played).toHaveLength(1));
    expect(t.posts()[0]).toMatchObject({ voice: 'am_michael', speed: 1.5 });

    fireEvent.click(screen.getByRole('checkbox', { name: 'Mute' }));
    t.say('Muted.');
    await vi.waitFor(() => expect(useStore.getState().captions[0]?.text).toBe('Muted.'));
    expect(t.posts()).toHaveLength(1);
    fireEvent.click(screen.getByRole('checkbox', { name: 'Mute' }));

    fireEvent.change(screen.getByLabelText('Voice engine'), { target: { value: 'browser' } });
    expect(screen.getByRole('option', { name: 'Web English (en-US)' })).toBeInTheDocument();
    t.say('Browser again.');
    await vi.waitFor(() => expect(t.audio.spoken).toEqual(['Browser again.']));
    expect(t.posts()).toHaveLength(1);
  });

  it('speaks Test voice with the server voice, also when the server cannot broadcast it', async () => {
    const t = await setup();
    await vi.waitFor(() => expect(useStore.getState().tts).not.toBeNull());
    await act(() => t.controller.testVoice('en-US')); // POST /api/audio/test answers 404 here
    expect(t.audio.played).toEqual(['This is a voice test.']);
    expect(t.audio.spoken).toEqual([]);
  });
});

/** Chooses Mock Mode (level A) or the real transport and HTTP client. */
import { createHttpClient } from '../api/http-client';
import { createTtsClient } from '../api/tts-client';
import { WebAudioPlayer } from '../audio/wav-player';
import { WebSpeechEngine } from '../audio/web-speech-engine';
import { setVirtualClock } from '../state/clock';
import { WebSocketTransport } from '../transport/ws-transport';
import { createController, type ControllerDeps } from './controller';
import { DEMO_SPEED } from './demo';

export interface Mode {
  scenario: string | null;
  speed: number;
}

export function detectMode(
  search: string,
  env: { MODE: string; VITE_MOCK?: string; VITE_DEMO_MODE?: string },
): Mode {
  const params = new URLSearchParams(search);
  const demo = env.VITE_DEMO_MODE === 'true';
  const forced = demo || env.MODE === 'mock' || env.VITE_MOCK === '1';
  const fallbackSpeed = demo ? DEMO_SPEED : 1;
  const scenario = params.get('mock') ?? (forced ? 'two-steaks' : null);
  const speed = Number(params.get('speed') ?? fallbackSpeed);
  return { scenario: scenario === '' ? 'two-steaks' : scenario, speed: speed > 0 ? speed : fallbackSpeed };
}

export async function createApp({ scenario, speed }: Mode) {
  let validate: ControllerDeps['validate'];
  if (import.meta.env.DEV) {
    const { violation } = await import('../transport/validate');
    validate = (message) => violation('ServerMessage', message);
  }
  const engine = new WebSpeechEngine();
  if (scenario !== null) {
    const { MockDriver } = await import('../mock/driver');
    const mock = new MockDriver(scenario, speed, window.localStorage);
    setVirtualClock(mock.now);
    return createController({ transport: mock, api: mock.api, engine, mock, validate });
  }
  const scheme = window.location.protocol === 'https:' ? 'wss' : 'ws';
  const transport = new WebSocketTransport({ url: `${scheme}://${window.location.host}/ws` });
  const localTts = { client: createTtsClient(), player: new WebAudioPlayer() };
  return createController({ transport, api: createHttpClient(), engine, localTts, mock: null, validate });
}

import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import type { SessionState, Settings } from '../contract/types.gen';
import { violation } from '../transport/validate';
import { envelope, MockBackend, type OutgoingMessage } from './backend';
import { SCENARIOS } from './scenarios';

const FIXTURES = resolve(__dirname, '../../../contract/fixtures');
const index = JSON.parse(readFileSync(resolve(FIXTURES, 'index.json'), 'utf8')) as {
  messages: { file: string }[];
};

it.each(index.messages.map((m) => m.file))('dev validation accepts fixture %s', (file) => {
  expect(violation('ServerMessage', JSON.parse(readFileSync(resolve(FIXTURES, file), 'utf8')))).toBeNull();
});

it('dev validation rejects a broken message', () => {
  expect(violation('ServerMessage', { v: 1, type: 'state', seq: 0, ts: 0, payload: {} })).not.toBeNull();
});

describe.each(Object.values(SCENARIOS))('scenario $id', (scenario) => {
  it('plays end to end with only contract-valid messages', () => {
    const backend = new MockBackend(scenario);
    let seq = 0;
    const check = (m: OutgoingMessage) =>
      expect(violation('ServerMessage', envelope(m, seq++, backend.engine.now()))).toBeNull();
    check(backend.hello());
    expect(backend.handle('POST', '/api/session/start', {}).status).toBe(200);
    backend.flush().forEach(check);
    for (let t = 0; t < scenario.durationS; t++) {
      backend.advance(1000).messages.forEach(check);
      check(backend.state());
      check(backend.status());
    }
  });
});

function run(id: string) {
  const backend = new MockBackend(SCENARIOS[id]!);
  const call = (method: string, path: string, body?: unknown) => backend.handle(method, path, body);
  const state = () => backend.engine.state();
  const texts = () => backend.flush().flatMap((m) => (m.type === 'audio' ? [m.payload.text] : []));
  return { backend, call, state, texts };
}

it('cooks two steaks to the end with the virtual cook', () => {
  const t = run('two-steaks');
  t.call('POST', '/api/session/start');
  const said: string[] = t.texts();
  for (let i = 0; i < 150; i++) {
    said.push(
      ...t.backend.advance(1000).messages.flatMap((m) => (m.type === 'audio' ? [m.payload.text] : [])),
    );
  }
  expect(said).toContain('I see 2 steaks ready.');
  expect(said).toContain('Flip Steak #1 now.');
  expect(t.state().session.status).toBe('finished');
  expect(t.state().checklist.every((c) => c.status === 'done')).toBe(true);
});

it('mark_flipped advances the step and undo reverts it while time keeps running', () => {
  const t = run('flip-due-overdue');
  t.call('POST', '/api/session/start');
  t.backend.advance(33_000);
  expect(t.state().next_action).toMatchObject({ kind: 'flip', urgency: 'now', steak_ids: ['steak-1'] });
  t.call('POST', '/api/session/steaks/steak-1/actions', { action: 'mark_flipped' });
  expect(t.state().steaks[0]!.step.id).toBe('sear_side_2');
  t.backend.advance(2000);
  t.call('POST', '/api/session/undo');
  const steak = t.state().steaks[0]!;
  expect(steak.step.id).toBe('sear_side_1');
  expect(steak.timer!.elapsed_ms).toBe(35_000);
  expect(steak.pending_action?.kind).toBe('flip');
});

it('keeps the timer running while a steak is occluded', () => {
  const t = run('occlusion-flip');
  t.call('POST', '/api/session/start');
  t.backend.advance(9000);
  const before = t.state().steaks[0]!;
  expect(before.presence).toBe('occluded');
  t.backend.advance(5000);
  expect(t.state().steaks[0]!.timer!.elapsed_ms - before.timer!.elapsed_ms).toBe(5000);
});

it('mirrors the contract error codes', () => {
  const t = run('two-steaks');
  expect(t.call('POST', '/api/session/pause')).toMatchObject({
    status: 409,
    body: { error: { code: 'session_not_running' } },
  });
  t.call('POST', '/api/session/start');
  expect(t.call('POST', '/api/session/start')).toMatchObject({
    body: { error: { code: 'session_running' } },
  });
  expect(t.call('PUT', '/api/zones', {})).toMatchObject({ status: 409 });
  expect(t.call('POST', '/api/session/steaks/steak-9/actions', { action: 'undo' })).toMatchObject({
    status: 404,
  });
});

it('returns contract-valid REST bodies and renders pt-BR after a settings patch', () => {
  const t = run('two-steaks');
  const valid = (model: string, path: string) =>
    expect(violation(model, t.call('GET', path).body)).toBeNull();
  valid('Health', '/api/health');
  valid('Settings', '/api/settings');
  valid('Recipe', '/api/recipes/pan-seared-steak');
  valid('RecipeList', '/api/recipes');
  valid('ZoneConfig', '/api/zones');
  valid('CameraList', '/api/cameras');
  valid('CameraState', '/api/camera');
  const patched = t.call('PATCH', '/api/settings', { audio: { locale: 'pt-BR' } }).body as Settings;
  expect(patched.audio.pre_alert_s).toBe(15);
  t.call('POST', '/api/session/start');
  expect(t.texts()).toContain('Sessão iniciada.');
  expect((t.call('GET', '/api/session').body as SessionState).session.status).toBe('running');
});

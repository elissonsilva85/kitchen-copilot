/** End to end with the real Python backend: a simulated cook, then a browser camera. */
import { spawn, type ChildProcess } from 'node:child_process';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { expect, test, type Page } from '@playwright/test';
import { BACKEND_PORT, BACKEND_UI_PORT } from '../playwright.config';
import type { AudioEvent, ServerMessage, Steak, ZoneConfig } from '../src/contract/types.gen';
import { fakeSpeech, spoken } from './helpers';

const API = `http://127.0.0.1:${BACKEND_PORT}/api`;
const UI = `http://localhost:${BACKEND_UI_PORT}/`;
const RECIPE = 'pan-seared-steak';

let server: ChildProcess | null = null;
let dataDir = '';

async function launch(args: string[], env: Record<string, string> = {}): Promise<void> {
  const child = spawn(
    'uv',
    [
      'run',
      '--no-sync',
      'kitchen-copilot',
      'serve',
      '--port',
      String(BACKEND_PORT),
      '--data-dir',
      dataDir,
      ...args,
    ],
    // An empty voice directory: these tests listen to the (fake) browser speech, installed Kokoro or not.
    {
      cwd: resolve('..'),
      env: { ...process.env, KC_TTS_DIR: dataDir, ...env },
      stdio: ['ignore', 'ignore', 'inherit'],
    },
  );
  server = child;
  await expect(async () => {
    if (child.exitCode !== null) throw new Error(`the backend exited with ${child.exitCode}`);
    expect((await fetch(`${API}/health`)).ok).toBe(true);
  }).toPass({ timeout: 30_000 });
}

async function kill(): Promise<void> {
  const child = server;
  server = null;
  if (!child || child.exitCode !== null) return;
  await new Promise((done) => {
    child.once('exit', done);
    child.kill();
  });
}

const get = async <T>(path: string) => (await (await fetch(API + path)).json()) as T;
const send = async (method: string, path: string, body?: unknown) => {
  const response = await fetch(API + path, {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body ?? {}),
  });
  expect(response.ok, `${method} ${path}: ${response.status}`).toBe(true);
};

/** Everything the page received on /ws, and every problem it reported. */
function watch(page: Page) {
  const messages: ServerMessage[] = [];
  const problems: string[] = [];
  page.on('websocket', (ws) => {
    if (!/\/ws$/.test(ws.url())) return;
    ws.on('framereceived', (f) => messages.push(JSON.parse(String(f.payload)) as ServerMessage));
  });
  page.on('pageerror', (e) => problems.push(e.message));
  page.on('console', (m) => m.type() === 'error' && problems.push(m.text()));
  return { messages, problems };
}

const distinct = <T>(values: T[]) => values.filter((v, i) => i === 0 || v !== values[i - 1]);

test.describe.configure({ mode: 'serial' });
test.use({
  // The full browser: the headless shell gives cameras a new deviceId on every page load, Chrome doesn't.
  channel: 'chromium',
  permissions: ['camera'],
  launchOptions: { args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream'] },
});
test.beforeEach(() => {
  dataDir = mkdtempSync(join(tmpdir(), 'kc-e2e-'));
});
test.afterEach(async () => {
  await kill();
  rmSync(dataDir, { recursive: true, force: true });
});

const LINES = {
  'en-US': [
    'Steak #1 is on the griddle. Searing side one for 30 seconds.',
    'Flip Steak #1 now.',
    'Steak #2 flipped. Side two, 30 seconds.',
    'Move Steak #1 to the finishing pan with butter and herbs.',
    'Steak #1 done. Take it off and let it rest.',
  ],
  'pt-BR': [
    'Bife #1 na chapa. Selando o primeiro lado por 30 segundos.',
    'Vire o Bife #1 agora.',
    'Bife #2 virado. Segundo lado, 30 segundos.',
    'Mova o Bife #1 para a frigideira com manteiga e ervas.',
    'Bife #1 pronto. Tire do fogo e deixe descansar.',
  ],
};

for (const [locale, lines] of Object.entries(LINES)) {
  test(`cooks two simulated steaks in ${locale}`, async ({ page }) => {
    test.setTimeout(90_000);
    await launch([
      '--vision',
      'sim',
      '--scenario',
      resolve('e2e/short-cook.yaml'),
      '--speed',
      '10',
      '--no-autostart',
    ]);
    await send('PATCH', '/settings', {
      audio: { locale },
      recipe_params: { [RECIPE]: { sear_per_side_s: 30, baste_s: 15 } },
    });
    await fakeSpeech(page);
    const { messages, problems } = watch(page);
    await page.goto(UI);
    await expect(page.getByTestId('connection')).toHaveText(/Live/);
    // The simulator is its own camera, although the saved one is the browser's.
    await expect(page.getByRole('img', { name: 'Kitchen camera stream' })).toBeVisible();
    await page.getByRole('button', { name: /Start cooking/ }).click();

    const takenOff = page.getByRole('button', { name: /Taken off #1 #2/ });
    await takenOff.click({ timeout: 40_000 });
    await expect(page.getByTestId('checklist')).toContainText(/Steak #1.*3 done.*Steak #2.*3 done/);
    await expect(takenOff).toBeHidden();

    const allStates = () => messages.flatMap((m) => (m.type === 'state' ? [m.payload] : []));
    await expect
      .poll(() =>
        allStates()
          .at(-1)!
          .steaks.map((s) => s.phase),
      )
      .toEqual(['done', 'done']);
    const states = allStates();
    for (const id of ['steak-1', 'steak-2']) {
      const seen = states.flatMap((s) => s.steaks.filter((k: Steak) => k.id === id));
      expect(distinct(seen.map((s) => s.zone_id).filter((z) => z !== null))).toEqual([
        'prep',
        'sear',
        'baste',
      ]);
      expect(distinct(seen.map((s) => s.step.id))).toEqual(['wait', 'sear_side_1', 'sear_side_2', 'baste']);
      expect(seen.at(-1)!.history.map((h) => h.ended_by)).toEqual(['auto_flip', 'auto_move', 'manual']);
    }
    // The hand over steak #1 before its flip was due changed nothing, and its timer kept counting.
    const side1 = states
      .flatMap((s) => s.steaks)
      .filter((s) => s.id === 'steak-1' && s.step.id === 'sear_side_1' && s.phase === 'cooking');
    const hidden = side1.filter((s) => s.presence === 'occluded').map((s) => s.timer!.elapsed_ms);
    expect(Math.max(...hidden) - Math.min(...hidden)).toBeGreaterThan(2000);
    const elapsed = side1.map((s) => s.timer!.elapsed_ms);
    expect(elapsed).toEqual([...elapsed].sort((a, b) => a - b));
    expect(side1.every((s) => s.timer!.running)).toBe(true);
    expect(new Set(states.flatMap((s) => s.steaks.map((k) => k.id))).size).toBe(2);

    const audio = messages.flatMap((m): AudioEvent[] => (m.type === 'audio' ? [m.payload] : []));
    expect(new Set(audio.map((a) => a.locale))).toEqual(new Set([locale]));
    const said = (await spoken(page)).filter((u) => u.text.trim());
    expect(new Set(said.map((u) => `${u.lang} ${u.voice}`))).toEqual(new Set([`${locale} ${locale}`]));
    // The speech engine speaks sentence by sentence.
    expect(audio.map((a) => a.text)).toEqual(expect.arrayContaining(lines));
    const all = said.map((u) => u.text).join(' ');
    for (const line of lines.slice(1, 4)) expect(all).toContain(line);
    expect(problems).toEqual([]);
  });
}

test('keeps the zones of a browser camera across reloads and server restarts', async ({ page }) => {
  test.setTimeout(90_000);
  const real = () => launch(['--vision', 'real'], { KC_DETECTOR: 'fake-empty' });
  await real();
  test.skip((await get<{ vision: string }>('/health')).vision !== 'real', 'needs uv sync --extra vision');
  await fakeSpeech(page);
  await page.goto(UI);
  await expect(page.getByTestId('camera-state')).toHaveText(/Camera: live/, { timeout: 15_000 });
  const key = (await get<ZoneConfig>('/zones')).camera_key;
  expect(key).toMatch(/^browser-[0-9a-f]{8}$/);

  await page.getByRole('button', { name: 'Zones', exact: true }).click();
  const names = ['Prep / Raw', 'Sear / Griddle', 'Baste / Pan'];
  const box = (await page.getByTestId('roi-editor').boundingBox())!;
  for (const [i, name] of names.entries()) {
    await page.getByRole('button', { name: new RegExp(`[○✓] ${name}`) }).click();
    await page.getByRole('button', { name: 'Draw rectangle' }).click();
    await page.mouse.move(box.x + box.width * (0.05 + i * 0.32), box.y + box.height * 0.3);
    await page.mouse.down();
    await page.mouse.move(box.x + box.width * (0.3 + i * 0.32), box.y + box.height * 0.8, { steps: 4 });
    await page.mouse.up();
  }
  await page.getByRole('button', { name: 'Save zones' }).click();
  await expect(page.getByTestId('roi-editor')).toBeHidden();
  const saved = await get<ZoneConfig>('/zones');
  expect(saved.camera_key).toBe(key);
  expect(saved.zones.map((z) => z.shape?.points.length)).toEqual([4, 4, 4]);
  expect(saved.zones[0]!.shape!.points[0]![0]).toBeCloseTo(0.05, 1);

  const editorShowsZones = async () => {
    await expect(page.getByTestId('camera-state')).toHaveText(/Camera: live/, { timeout: 20_000 });
    await expect.poll(async () => (await get<ZoneConfig>('/zones')).camera_key).toBe(key);
    await page.getByRole('button', { name: 'Zones', exact: true }).click();
    for (const name of names) await expect(page.getByRole('button', { name: `✓ ${name}` })).toBeVisible();
    await page.getByRole('button', { name: 'Cancel' }).click();
  };
  await page.reload();
  await editorShowsZones();
  await kill();
  await expect(page.getByTestId('connection')).toHaveText(/Reconnecting/);
  await real();
  await editorShowsZones();
  expect(await get<ZoneConfig>('/zones')).toEqual(saved);

  // A rotated camera is shown the way the server sees it, so overlays stay aligned.
  const overlay = page.getByTestId('overlay');
  const wide = (await overlay.boundingBox())!;
  expect(wide.width).toBeGreaterThan(wide.height);
  await send('PUT', '/camera', { mode: 'browser', rotation: 90 });
  await page.reload();
  await expect(page.getByTestId('camera-state')).toHaveText(/Camera: live/, { timeout: 15_000 });
  await expect(overlay).toBeVisible();
  const video = (await page.getByLabel('Kitchen camera').boundingBox())!;
  const tall = (await overlay.boundingBox())!;
  expect(tall.height).toBeGreaterThan(tall.width);
  expect(video.x + video.width / 2).toBeCloseTo(tall.x + tall.width / 2, 0);
  expect(video.height).toBeCloseTo(tall.height, 0);
});

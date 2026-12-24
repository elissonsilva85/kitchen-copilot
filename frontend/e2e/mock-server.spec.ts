/** Level B smoke test: the production transport and HTTP client against frontend/mock-server. */
import { spawn, type ChildProcess } from 'node:child_process';
import { expect, test } from '@playwright/test';
import { MOCK_SERVER_PORT, SERVER_UI_PORT } from '../playwright.config';
import { fakeSpeech, start } from './helpers';

let server: ChildProcess | null = null;

async function launch(): Promise<void> {
  const child = spawn(
    'node_modules/.bin/tsx',
    [
      'mock-server/server.ts',
      '--port',
      String(MOCK_SERVER_PORT),
      '--scenario',
      'flip-due-overdue',
      '--speed',
      '4',
    ],
    { stdio: ['ignore', 'pipe', 'inherit'] },
  );
  server = child;
  await new Promise<void>((resolve, reject) => {
    child.stdout!.once('data', () => resolve());
    child.once('exit', (code) => reject(new Error(`mock server exited with ${code}`)));
  });
}

async function kill(): Promise<void> {
  const child = server;
  server = null;
  if (!child || child.exitCode !== null) return;
  await new Promise((resolve) => {
    child.once('exit', resolve);
    child.kill();
  });
}

test.use({
  launchOptions: { args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream'] },
});
test.afterEach(kill);

test('connects, uploads browser frames, and survives a server restart', async ({ page }) => {
  await launch();
  await fakeSpeech(page);
  const acks: string[] = [];
  page.on('websocket', (ws) => {
    if (!ws.url().includes('/ws/ingest')) return;
    ws.on('framereceived', (f) => acks.push(String(f.payload)));
  });
  await page.goto(`http://localhost:${SERVER_UI_PORT}/`);
  await expect(page.getByTestId('connection')).toHaveText(/Live/);
  await start(page);
  await expect(page.getByTestId('captions')).toContainText('Flip Steak #1 now', { timeout: 20_000 });
  await expect.poll(() => acks.filter((a) => a.includes('"accepted":true')).length).toBeGreaterThan(2);

  // A server-side source switches the picture to the MJPEG stream, overlays still on top.
  await page.getByRole('button', { name: 'Settings' }).click();
  await page.getByLabel('Test pattern').check();
  await page.getByRole('button', { name: 'Apply camera' }).click();
  await expect(page.getByRole('img', { name: 'Kitchen camera stream' })).toBeVisible();
  await expect(page.getByTestId('overlay')).toBeVisible();
  await page.getByRole('button', { name: 'Close' }).click();

  await kill();
  await expect(page.getByTestId('connection')).toHaveText(/Reconnecting/);
  await launch();
  await expect(page.getByTestId('connection')).toHaveText(/Live/, { timeout: 20_000 });
  await expect(page.getByRole('button', { name: /Start cooking/ })).toBeVisible();
  await expect(page.getByText('Contract violation')).toHaveCount(0);
});

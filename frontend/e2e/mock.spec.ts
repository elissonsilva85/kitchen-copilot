import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { expect, test } from '@playwright/test';
import { fakeSpeech, open, start } from './helpers';

/** The in-app mock has no network, so record requests where the mock backend receives them. */
const spyRequests = `
  window.__requests = [];
  const parse = JSON.parse;
  JSON.parse = function (text, ...rest) {
    const value = parse.call(this, text, ...rest);
    if (value && typeof value === 'object' && typeof value.mode === 'string' && !('status' in value)) window.__requests.push(value);
    if (value && typeof value === 'object' && value.audio && Object.keys(value).length === 1) window.__requests.push(value);
    return value;
  };
`;

test('two steaks are announced and cooked to the end', async ({ page }) => {
  await open(page, 'two-steaks');
  await start(page);
  await expect(page.getByTestId('captions')).toContainText('Flip Steak #1 now', { timeout: 15_000 });
  await expect(page.getByTestId('checklist').getByText('✓ done')).toHaveCount(2, { timeout: 30_000 });
});

test('an occluded steak keeps counting down', async ({ page }) => {
  await open(page, 'occlusion-flip', 2);
  await start(page);
  await page.getByText(/^Mock mode/).click();
  await page.getByLabel('Seek').fill('10');
  await page.getByRole('button', { name: 'Freeze time' }).click();
  const timer = page
    .getByTestId('checklist')
    .getByRole('article')
    .first()
    .locator('li[data-status="active"]');
  const before = await timer.textContent();
  await page.getByRole('button', { name: 'Play' }).click();
  await expect(timer).not.toHaveText(before!);
  await expect(page.getByTestId('overlay')).toBeVisible();
});

test('zones can be drawn, saved and survive a reload', async ({ page }) => {
  await open(page, 'two-steaks', 1);
  await page.getByRole('button', { name: 'Zones', exact: true }).click();
  const svg = page.getByTestId('roi-editor');
  const box = (await svg.boundingBox())!;
  const names = ['Prep / Raw', 'Sear / Griddle', 'Baste / Pan'];
  for (const [i, name] of names.entries()) {
    await page.getByRole('button', { name: new RegExp(`^[✓○] ${name}`) }).click();
    await page.getByRole('button', { name: 'Draw rectangle' }).click();
    await page.mouse.move(box.x + box.width * (0.05 + i * 0.3), box.y + box.height * 0.3);
    await page.mouse.down();
    await page.mouse.move(box.x + box.width * (0.3 + i * 0.3), box.y + box.height * 0.8, { steps: 5 });
    await page.mouse.up();
  }
  const drawn = await svg.locator('polygon').evaluateAll((all) => all.map((p) => p.getAttribute('points')));
  await page.getByRole('button', { name: 'Save zones' }).click();
  await expect(svg).toBeHidden();
  await page.reload();
  await expect(page.getByTestId('connection')).toHaveText(/Live/);
  await page.getByRole('button', { name: 'Zones', exact: true }).click();
  await expect(svg.locator('polygon')).toHaveCount(3);
  expect(await svg.locator('polygon').evaluateAll((all) => all.map((p) => p.getAttribute('points')))).toEqual(
    drawn,
  );
});

test('a dropped connection recovers without duplicate captions', async ({ page }) => {
  await open(page, 'reconnect', 4);
  await start(page);
  await expect(page.getByTestId('connection')).toHaveText(/Reconnecting/, { timeout: 15_000 });
  await expect(page.getByTestId('connection')).toHaveText(/Live/);
  await page.waitForTimeout(500);
  const lines = await page.getByTestId('captions').locator('li').allTextContents();
  expect(lines.length).toBeGreaterThan(0);
  expect(new Set(lines).size).toBe(lines.length);
});

test('changing the voice language patches the server settings', async ({ page }) => {
  await page.addInitScript(spyRequests);
  await open(page, 'two-steaks', 1);
  await page.getByRole('button', { name: 'Settings' }).click();
  await page.getByRole('tab', { name: 'Audio' }).click();
  await page.getByLabel('Language').selectOption('pt-BR');
  await expect
    .poll(() => page.evaluate(() => (window as unknown as { __requests: unknown[] }).__requests))
    .toContainEqual({ audio: { locale: 'pt-BR' } });
  await page.getByRole('button', { name: 'Test voice' }).click();
  await expect(page.getByTestId('captions')).toContainText('Este é um teste de voz.');
});

test('each camera mode sends the contract fixture body', async ({ page }) => {
  await page.addInitScript(spyRequests);
  await open(page, 'two-steaks', 1);
  await page.getByRole('button', { name: 'Settings' }).click();
  const fixture = (name: string): unknown =>
    JSON.parse(readFileSync(resolve('../contract/fixtures/rest', `camera-selection.${name}.json`), 'utf8'));
  const sent = async (name: string) => {
    await page.getByRole('button', { name: 'Apply camera' }).click();
    await expect
      .poll(() => page.evaluate(() => (window as unknown as { __requests: unknown[] }).__requests))
      .toContainEqual(fixture(name));
  };
  await page.getByLabel('Resolution').selectOption('960x540');
  await sent('browser');
  await page.getByLabel('Resolution').selectOption('1280x720');
  await page.getByLabel('Device (server)').check();
  await sent('device-index');
  await page.getByLabel('Stream URL', { exact: true }).first().check();
  await page.getByRole('textbox', { name: 'Stream URL' }).fill('http://192.168.0.12:4747/video');
  await sent('url-http');
  await page.getByLabel('Video file').check();
  await page.getByLabel('File path').fill('data/recordings/rehearsal.mp4');
  await sent('file');
  await page.getByLabel('Test pattern').check();
  await sent('test');
});

test('the giant button flips and Undo reverts it', async ({ page }) => {
  await open(page, 'flip-due-overdue');
  await start(page);
  await page.getByRole('button', { name: /Mark flipped #1/ }).click({ timeout: 15_000 });
  await expect(page.getByTestId('checklist')).toContainText('1 done');
  await page.getByRole('button', { name: /Undo: Steak #1/ }).click();
  await expect(page.getByTestId('checklist')).not.toContainText('1 done');
});

test('main screen at 1920×1080', async ({ page }) => {
  await page.setViewportSize({ width: 1920, height: 1080 });
  await page.clock.setFixedTime(new Date('2026-01-01T12:00:00Z'));
  await fakeSpeech(page);
  await page.goto('/?mock=flip-due-overdue&speed=1');
  await expect(page.getByTestId('overlay')).toBeVisible();
  await page.getByText(/^Mock mode/).click();
  await page.getByRole('button', { name: 'Freeze time' }).click();
  await page.getByLabel('Seek').fill('40');
  await page.getByText(/^Mock mode/).click();
  await expect(page.getByTestId('banner')).toHaveText(/Flip Steak #1 now/);
  await expect(page).toHaveScreenshot('main-1920.png', {
    animations: 'disabled',
    mask: [page.locator('time')],
    maxDiffPixelRatio: 0.02,
  });
});

import { SCENARIOS } from '../mock/scenarios';
import { MockBackend } from '../mock/backend';
import { drawSteak, drawZones, placeBadge, textOn, timerFontSize } from './draw';
import { Interpolator } from './interpolate';

const stage = { width: 1280, height: 720 };

function fakeContext() {
  const calls: [string, unknown[]][] = [];
  const state: Record<string, unknown> = {};
  const ctx = new Proxy(state, {
    get: (target, name: string) =>
      name in target
        ? target[name]
        : name === 'measureText'
          ? (t: string) => ({ width: t.length * 10 })
          : (...args: unknown[]) => calls.push([name, args]),
  }) as unknown as CanvasRenderingContext2D;
  return { ctx, calls, named: (n: string) => calls.filter(([c]) => c === n).map(([, a]) => a) };
}

it('places the timer badge outside the box, flipping inside near edges', () => {
  const badge = { width: 80, height: 40 };
  expect(placeBadge({ x: 100, y: 100, w: 100, h: 90 }, badge, stage)).toEqual({ x: 200, y: 60 });
  expect(placeBadge({ x: 1180, y: 0, w: 100, h: 90 }, badge, stage)).toEqual({ x: 1200, y: 0 });
  expect(timerFontSize(20, stage)).toBe(32);
  expect(timerFontSize(20, { width: 500, height: 300 })).toBe(20);
  expect(textOn('#FACC15')).toBe('#000000');
  expect(textOn('#111111')).toBe('#ffffff');
});

it('interpolates between boxes without extrapolating', () => {
  const tracks = new Interpolator();
  const box = { x: 0, y: 0, w: 0.1, h: 0.1 };
  tracks.update('a', box, false, 0);
  tracks.update('a', { ...box, x: 0.4 }, false, 1000);
  expect(tracks.box('a', 1100)!.x).toBeCloseTo(0.2);
  expect(tracks.box('a', 5000)!.x).toBeCloseTo(0.4);
});

it('draws occluded steaks dashed with their timer, and hides long-lost ones', () => {
  const backend = new MockBackend(SCENARIOS['occlusion-flip']!);
  backend.handle('POST', '/api/session/start');
  backend.advance(9000);
  const steak = backend.engine.state().steaks[0]!;
  const t = fakeContext();
  drawSteak(
    t.ctx,
    { steak, box: steak.bbox, color: '#F97316', lostForMs: null },
    stage,
    backend.engine.now(),
    0,
  );
  expect(t.named('setLineDash')[0]).toEqual([[10, 7]]);
  expect(t.named('fillText').map((a) => a[0])).toContain('0:31');

  const gone = fakeContext();
  drawSteak(
    gone.ctx,
    { steak: { ...steak, presence: 'lost' }, box: steak.bbox, color: '#000000', lostForMs: 11_000 },
    stage,
    0,
    0,
  );
  expect(gone.calls).toEqual([]);
});

it('draws 10 steaks within the frame budget (canvas calls mocked)', () => {
  const backend = new MockBackend(SCENARIOS['occlusion-flip']!);
  backend.handle('POST', '/api/session/start');
  const steak = backend.engine.state().steaks[0]!;
  const t = fakeContext();
  drawZones(t.ctx, null, [], stage);
  const start = performance.now();
  for (let frame = 0; frame < 100; frame++) {
    for (let i = 0; i < 10; i++)
      drawSteak(t.ctx, { steak, box: steak.bbox, color: '#F97316', lostForMs: null }, stage, 0, frame);
  }
  // Generous for CI: this measures our JS only, not rasterisation.
  expect((performance.now() - start) / 100).toBeLessThan(8);
});

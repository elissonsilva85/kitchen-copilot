import { ACK_TIMEOUT_MS, deviceHash, encodeFrame, FrameUploader, scaledSize } from './frame-uploader';
import { orientedSize, orientedStyle } from './orientation';
import { contentRect, toNorm, toPx } from './useContentRect';

it('computes letterbox and pillarbox rects', () => {
  expect(contentRect({ width: 1000, height: 1000 }, { width: 1280, height: 720 })).toEqual({
    left: 0,
    top: 218.75,
    width: 1000,
    height: 562.5,
  });
  expect(contentRect({ width: 1600, height: 450 }, { width: 1280, height: 720 })).toEqual({
    left: 400,
    top: 0,
    width: 800,
    height: 450,
  });
  expect(contentRect({ width: 400, height: 800 }, { width: 720, height: 1280 }).width).toBe(400);
  expect(contentRect({ width: 0, height: 10 }, { width: 1, height: 1 }).width).toBe(0);
  const size = { width: 800, height: 450 };
  expect(toNorm(...toPx(0.25, 0.5, size), size)).toEqual([0.25, 0.5]);
});

it('orients the local picture like the server: rotate clockwise, then mirror', () => {
  const size = { width: 1280, height: 720 };
  expect(orientedSize(size, 180)).toEqual(size);
  expect(orientedSize(size, 90)).toEqual({ width: 720, height: 1280 });
  expect(orientedStyle(0, false)).toMatchObject({ width: '100cqw', height: '100cqh' });
  expect(orientedStyle(270, true)).toEqual({
    width: '100cqh',
    height: '100cqw',
    transform: 'translate(-50%, -50%) scaleX(-1) rotate(270deg)', // the rightmost one applies first
  });
});

it('encodes the ingest frame byte layout', () => {
  const header = { seq: 1, client_ts: 2, width: 3, height: 4 };
  const out = new Uint8Array(encodeFrame(header, new Uint8Array([0xff, 0xd8, 9]).buffer));
  const length = new DataView(out.buffer).getUint32(0);
  expect(JSON.parse(new TextDecoder().decode(out.slice(4, 4 + length)))).toEqual(header);
  expect([...out.slice(4 + length)]).toEqual([0xff, 0xd8, 9]);
  expect(scaledSize(1920, 1080)).toEqual({ width: 960, height: 540 });
  expect(deviceHash('abc')).toMatch(/^[0-9a-f]{8}$/);
});

it('waits for the ack and the minimum interval, and resends after an ack timeout', async () => {
  vi.useFakeTimers();
  const sent: ArrayBuffer[] = [];
  let socket!: FakeSocket;
  class FakeSocket {
    onopen: (() => void) | null = null;
    onmessage: ((e: { data: string }) => void) | null = null;
    onclose: (() => void) | null = null;
    constructor() {
      // eslint-disable-next-line @typescript-eslint/no-this-alias
      socket = this;
    }
    send(data: ArrayBuffer) {
      sent.push(data);
    }
    close() {}
  }
  const uploader = new FrameUploader({
    url: 'ws://x',
    WebSocketImpl: FakeSocket as unknown as typeof WebSocket,
    capture: async () => ({ jpeg: new ArrayBuffer(2), width: 1, height: 1 }),
    minIntervalMs: () => 250,
    onProblem: () => {},
    isHidden: () => false,
  });
  uploader.start();
  socket.onopen!();
  await vi.advanceTimersByTimeAsync(10);
  expect(sent).toHaveLength(1);
  await vi.advanceTimersByTimeAsync(500);
  expect(sent).toHaveLength(1); // no ack yet
  socket.onmessage!({ data: JSON.stringify({ type: 'ack', seq: 1, accepted: true }) });
  await vi.advanceTimersByTimeAsync(10);
  expect(sent).toHaveLength(2); // interval already elapsed
  socket.onmessage!({ data: JSON.stringify({ type: 'ack', seq: 2, accepted: true }) });
  await vi.advanceTimersByTimeAsync(100);
  expect(sent).toHaveLength(2); // throttled
  await vi.advanceTimersByTimeAsync(200);
  expect(sent).toHaveLength(3);
  await vi.advanceTimersByTimeAsync(ACK_TIMEOUT_MS + 10);
  expect(sent).toHaveLength(4);
  uploader.stop();
  vi.useRealTimers();
});

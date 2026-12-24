import { Server, WebSocket as MockWebSocket } from 'mock-socket';
import { backoffDelay, WebSocketTransport } from './ws-transport';
import type { ConnectionStatus } from './types';

const URL_ = 'ws://test.local/ws';

describe('WebSocketTransport', () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it('backs off from 0.5 s to 8 s with jitter', () => {
    expect([0, 1, 2, 3, 4, 9].map((n) => backoffDelay(n, () => 1))).toEqual([
      500, 1000, 2000, 4000, 8000, 8000,
    ]);
    expect(backoffDelay(0, () => 0)).toBe(400);
  });

  function setup() {
    const server = new Server(URL_);
    const received: string[] = [];
    let client: Parameters<Parameters<Server['on']>[1]>[0] | undefined;
    server.on('connection', (socket) => {
      client = socket;
      (socket as unknown as { on(e: string, cb: (d: string) => void): void }).on('message', (d) =>
        received.push(d),
      );
    });
    const transport = new WebSocketTransport({
      url: URL_,
      WebSocketImpl: MockWebSocket as unknown as typeof WebSocket,
      random: () => 1,
    });
    const statuses: ConnectionStatus[] = [];
    transport.onStatus((s) => statuses.push(s));
    const push = (seq: number) =>
      (client as unknown as { send(d: string): void }).send(
        JSON.stringify({ v: 1, type: 'pong', seq, ts: 0, payload: { client_ts: 0 } }),
      );
    return { server, transport, statuses, received, push, drop: () => server.clients()[0]?.close() };
  }

  it('reports a seq gap, but not consecutive messages', async () => {
    const t = setup();
    const gap = vi.fn();
    t.transport.onGap(gap);
    t.transport.connect();
    await vi.advanceTimersByTimeAsync(20);
    t.push(0);
    t.push(1);
    await vi.advanceTimersByTimeAsync(20);
    expect(gap).not.toHaveBeenCalled();
    t.push(5);
    await vi.advanceTimersByTimeAsync(20);
    expect(gap).toHaveBeenCalledTimes(1);
    t.transport.close();
    t.server.stop();
  });

  it('pings, and reconnects after the server drops it', async () => {
    const t = setup();
    t.transport.connect();
    await vi.advanceTimersByTimeAsync(20);
    for (let seq = 0; seq < 11; seq++) {
      t.push(seq);
      await vi.advanceTimersByTimeAsync(1000);
    }
    expect(JSON.parse(t.received[0]!)).toMatchObject({ v: 1, type: 'ping' });
    t.drop();
    await vi.advanceTimersByTimeAsync(20);
    expect(t.statuses.at(-1)).toBe('reconnecting');
    await vi.advanceTimersByTimeAsync(600);
    expect(t.statuses.at(-1)).toBe('open');
    t.transport.close();
    t.server.stop();
  });

  it('treats a silent socket as dead', async () => {
    const t = setup();
    t.transport.connect();
    await vi.advanceTimersByTimeAsync(20);
    await vi.advanceTimersByTimeAsync(6100);
    expect(t.statuses).toContain('reconnecting');
    t.transport.close();
    t.server.stop();
  });
});

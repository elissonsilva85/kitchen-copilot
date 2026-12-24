/**
 * Level B mock: a fake backend with real HTTP, /ws and /ws/ingest, to exercise the production
 * transport, API client and frame uploader without Python.
 *
 *   pnpm mock:server [--scenario two-steaks] [--speed 1] [--port 8000]
 */
import { readFileSync } from 'node:fs';
import { createServer } from 'node:http';
import { pathToFileURL } from 'node:url';
import { parseArgs } from 'node:util';
import { WebSocketServer, type WebSocket } from 'ws';
import { envelope, MockBackend, type OutgoingMessage } from '../src/mock/backend';
import { SCENARIOS } from '../src/mock/scenarios';

const TICK_MS = 250;
const MAX_FRAME_BYTES = 4 * 1024 * 1024;
const FRAME = readFileSync(new URL('./frame.jpg', import.meta.url));

export interface MockServerOptions {
  port: number;
  scenario?: string;
  speed?: number;
}

export async function startMockServer({ port, scenario = 'two-steaks', speed = 1 }: MockServerOptions) {
  const script = SCENARIOS[scenario];
  if (!script) throw new Error(`unknown scenario ${scenario}: ${Object.keys(SCENARIOS).join(', ')}`);
  const backend = new MockBackend(script);
  const clients = new Map<WebSocket, number>();
  let ingest: WebSocket | null = null;
  const streams = new Set<NodeJS.Timeout>();

  const send = (ws: WebSocket, message: OutgoingMessage) => {
    const seq = clients.get(ws)!;
    clients.set(ws, seq + 1);
    ws.send(JSON.stringify(envelope(message, seq, backend.engine.now())));
  };
  const broadcast = (messages: OutgoingMessage[]) => {
    for (const ws of clients.keys()) messages.forEach((m) => send(ws, m));
  };

  const server = createServer((req, res) => {
    const path = new URL(req.url ?? '/', 'http://mock').pathname;
    const json = (status: number, body: unknown) => {
      res.writeHead(status, { 'Content-Type': 'application/json' });
      res.end(status === 204 ? undefined : JSON.stringify(body));
    };
    const error = (status: number, code: string, message: string) =>
      json(status, { error: { code, message, details: {} } });

    if (req.method === 'GET' && path === '/api/tts/status') {
      json(200, { available: false, engine: 'none', voices: { 'en-US': [], 'pt-BR': [] } });
      return;
    }
    if (req.method === 'GET' && path === '/api/frame.jpg') {
      res.writeHead(200, { 'Content-Type': 'image/jpeg' });
      res.end(FRAME);
      return;
    }
    if (req.method === 'GET' && path === '/api/stream.mjpg') {
      if ((backend.status().payload as { camera: { mode: string } }).camera.mode === 'browser') {
        error(409, 'mode_mismatch', 'Browser mode video is local.');
        return;
      }
      res.writeHead(200, { 'Content-Type': 'multipart/x-mixed-replace; boundary=frame' });
      const push = () => {
        res.write(`--frame\r\nContent-Type: image/jpeg\r\nContent-Length: ${FRAME.length}\r\n\r\n`);
        res.write(FRAME);
        res.write('\r\n');
      };
      push();
      const timer = setInterval(push, 500);
      streams.add(timer);
      res.on('close', () => {
        clearInterval(timer);
        streams.delete(timer);
      });
      return;
    }

    let raw = '';
    req.on('data', (chunk: Buffer) => (raw += chunk.toString()));
    req.on('end', () => {
      let body: unknown;
      try {
        body = raw ? JSON.parse(raw) : undefined;
      } catch {
        error(422, 'validation_error', 'Body is not JSON.');
        return;
      }
      try {
        const reply = backend.handle(req.method ?? 'GET', req.url ?? '/', body);
        json(reply.status, reply.body);
        broadcast([...backend.flush(), backend.state()]);
      } catch (cause) {
        console.error(cause);
        error(500, 'internal_error', 'Mock server error.');
      }
    });
  });

  const wsServer = new WebSocketServer({ noServer: true, maxPayload: MAX_FRAME_BYTES });
  server.on('upgrade', (req, socket, head) => {
    const path = new URL(req.url ?? '/', 'http://mock').pathname;
    if (path !== '/ws' && path !== '/ws/ingest') {
      socket.destroy();
      return;
    }
    wsServer.handleUpgrade(req, socket, head, (ws) => (path === '/ws' ? onClient(ws) : onIngest(ws)));
  });

  function onClient(ws: WebSocket) {
    clients.set(ws, 0);
    [backend.hello(), backend.state(), backend.status()].forEach((m) => send(ws, m));
    ws.on('message', (data) => {
      const message = JSON.parse(String(data)) as { type?: string; ts?: number };
      send(
        ws,
        message.type === 'ping'
          ? { type: 'pong', payload: { client_ts: message.ts! } }
          : {
              type: 'error',
              payload: {
                code: 'unsupported_message',
                message: 'Only ping is accepted on /ws',
                recoverable: true,
              },
            },
      );
    });
    ws.on('close', () => clients.delete(ws));
  }

  function onIngest(ws: WebSocket) {
    if ((backend.status().payload as { camera: { mode: string } }).camera.mode !== 'browser') {
      ws.close(4410, 'camera mode is not browser');
      return;
    }
    if (ingest) {
      ws.close(4409, 'another ingest client is active');
      return;
    }
    ingest = ws;
    ws.on('close', () => (ingest = null));
    ws.on('message', (data: Buffer, isBinary) => {
      try {
        if (!isBinary) throw new Error('not binary');
        const length = data.readUInt32BE(0);
        const header = JSON.parse(data.subarray(4, 4 + length).toString()) as { seq: number };
        const jpeg = data.subarray(4 + length);
        const accepted = jpeg[0] === 0xff && jpeg[1] === 0xd8;
        ws.send(
          JSON.stringify({
            type: 'ack',
            seq: header.seq,
            accepted,
            ...(accepted ? {} : { reason: 'decode_failed' }),
          }),
        );
      } catch {
        ws.close(4400, 'malformed frame');
      }
    });
  }

  let ticks = 0;
  const loop = setInterval(() => {
    const { messages, dropSeconds } = backend.advance(TICK_MS * speed);
    broadcast([...messages, backend.state()]);
    if (++ticks % 4 === 0) broadcast([backend.status()]);
    if (dropSeconds !== null) for (const ws of clients.keys()) ws.terminate();
  }, TICK_MS);

  await new Promise<void>((resolve, reject) => {
    server.once('error', reject);
    server.listen(port, '127.0.0.1', resolve);
  });

  return {
    backend,
    close: async () => {
      clearInterval(loop);
      streams.forEach(clearInterval);
      for (const ws of wsServer.clients) ws.terminate();
      server.closeAllConnections();
      await new Promise((resolve) => server.close(resolve));
    },
  };
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? '').href) {
  const { values } = parseArgs({
    options: { scenario: { type: 'string' }, speed: { type: 'string' }, port: { type: 'string' } },
  });
  const port = Number(values.port ?? process.env.KC_PORT ?? 8000);
  await startMockServer({ port, scenario: values.scenario, speed: Number(values.speed ?? 1) });
  console.log(`Mock backend on http://127.0.0.1:${port} (run the UI with KC_BACKEND_URL pointing here)`);
}

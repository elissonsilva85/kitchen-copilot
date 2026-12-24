import type { ServerMessage } from '../contract/types.gen';
import { Emitter, type ConnectionStatus, type RealtimeTransport } from './types';

export const BACKOFF_MIN_MS = 500;
export const BACKOFF_MAX_MS = 8000;
export const PING_INTERVAL_MS = 10_000;
/** The server sends a 1 Hz heartbeat, so this much silence means a dead socket. */
export const SILENCE_TIMEOUT_MS = 6000;

export interface WsTransportOptions {
  url: string;
  WebSocketImpl?: typeof WebSocket;
  random?: () => number;
}

export function backoffDelay(attempt: number, random: () => number = Math.random): number {
  const base = Math.min(BACKOFF_MAX_MS, BACKOFF_MIN_MS * 2 ** attempt);
  return Math.round(base * (0.8 + 0.2 * random()));
}

export class WebSocketTransport implements RealtimeTransport {
  private readonly messages = new Emitter<ServerMessage>();
  private readonly statuses = new Emitter<ConnectionStatus>();
  private readonly gaps = new Emitter<void>();
  private socket: WebSocket | null = null;
  private attempt = 0;
  private lastSeq: number | null = null;
  private retry: ReturnType<typeof setTimeout> | undefined;
  private ping: ReturnType<typeof setInterval> | undefined;
  private silence: ReturnType<typeof setTimeout> | undefined;
  private disposed = false;

  constructor(private readonly options: WsTransportOptions) {}

  onMessage = this.messages.on;
  onStatus = this.statuses.on;
  onGap = this.gaps.on;

  connect(): void {
    this.disposed = false;
    this.statuses.emit('connecting');
    this.open();
  }

  close(): void {
    this.disposed = true;
    clearTimeout(this.retry);
    this.teardown();
    this.statuses.emit('closed');
  }

  private open(): void {
    const Impl = this.options.WebSocketImpl ?? WebSocket;
    const socket = new Impl(this.options.url);
    this.socket = socket;
    this.lastSeq = null;
    this.armSilence();

    socket.onopen = () => {
      this.statuses.emit('open');
      this.ping = setInterval(() => {
        socket.send(JSON.stringify({ v: 1, type: 'ping', ts: Date.now() }));
      }, PING_INTERVAL_MS);
    };
    socket.onmessage = (event: MessageEvent<string>) => {
      this.armSilence();
      let message: ServerMessage;
      try {
        message = JSON.parse(event.data) as ServerMessage;
      } catch (error) {
        console.error('Unparseable server message', error);
        return;
      }
      this.attempt = 0;
      if (this.lastSeq !== null && message.seq > this.lastSeq + 1) this.gaps.emit();
      this.lastSeq = message.seq;
      this.messages.emit(message);
    };
    socket.onclose = () => this.reconnect();
  }

  private armSilence(): void {
    clearTimeout(this.silence);
    this.silence = setTimeout(() => this.reconnect(), SILENCE_TIMEOUT_MS);
  }

  private teardown(): void {
    clearInterval(this.ping);
    clearTimeout(this.silence);
    const socket = this.socket;
    this.socket = null;
    if (socket) {
      socket.onopen = socket.onmessage = socket.onclose = null;
      socket.close();
    }
  }

  private reconnect(): void {
    this.teardown();
    if (this.disposed) return;
    this.statuses.emit('reconnecting');
    clearTimeout(this.retry);
    this.retry = setTimeout(() => this.open(), backoffDelay(this.attempt++, this.options.random));
  }
}

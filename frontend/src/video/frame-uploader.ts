/** Contract §3: binary frames with ack-based flow control. */
export const ACK_TIMEOUT_MS = 2000;
export const MAX_SIDE = 960;
const RECONNECT_MS = 2000;

export interface FrameHeader {
  seq: number;
  client_ts: number;
  width: number;
  height: number;
}

export interface CapturedFrame {
  jpeg: ArrayBuffer;
  width: number;
  height: number;
}

/** `[uint32 BE header_len][header JSON][JPEG]` */
export function encodeFrame(header: FrameHeader, jpeg: ArrayBuffer): ArrayBuffer {
  const json = new TextEncoder().encode(JSON.stringify(header));
  const out = new Uint8Array(4 + json.length + jpeg.byteLength);
  new DataView(out.buffer).setUint32(0, json.length);
  out.set(json, 4);
  out.set(new Uint8Array(jpeg), 4 + json.length);
  return out.buffer;
}

export function scaledSize(width: number, height: number): { width: number; height: number } {
  const scale = Math.min(1, MAX_SIDE / Math.max(width, height));
  return { width: Math.round(width * scale), height: Math.round(height * scale) };
}

export interface UploaderDeps {
  url: string;
  capture: () => Promise<CapturedFrame | null>;
  minIntervalMs: () => number;
  onProblem: (message: string | null) => void;
  WebSocketImpl?: typeof WebSocket;
  isHidden?: () => boolean;
}

export class FrameUploader {
  private socket: WebSocket | null = null;
  private seq = 0;
  private awaiting: number | null = null;
  private sentAt = 0;
  private timer: ReturnType<typeof setTimeout> | undefined;
  private retry: ReturnType<typeof setTimeout> | undefined;
  private stopped = true;

  constructor(private readonly deps: UploaderDeps) {}

  start(): void {
    this.stopped = false;
    this.open();
  }

  stop(): void {
    this.stopped = true;
    clearTimeout(this.timer);
    clearTimeout(this.retry);
    if (this.socket) this.socket.onclose = null;
    this.socket?.close();
    this.socket = null;
  }

  private open(): void {
    const Impl = this.deps.WebSocketImpl ?? WebSocket;
    const socket = new Impl(this.deps.url);
    this.socket = socket;
    this.awaiting = null;
    socket.onopen = () => {
      this.deps.onProblem(null);
      this.schedule(0);
    };
    socket.onmessage = (event: MessageEvent<string>) => {
      const ack = JSON.parse(event.data) as { seq: number; accepted: boolean };
      if (ack.seq !== this.awaiting) return;
      this.awaiting = null;
      this.schedule(Math.max(0, this.deps.minIntervalMs() - (Date.now() - this.sentAt)));
    };
    socket.onclose = (event: CloseEvent) => {
      clearTimeout(this.timer);
      if (this.stopped) return;
      if (event.code === 4410) {
        this.deps.onProblem('The server is not in browser camera mode.');
        return;
      }
      this.deps.onProblem(
        event.code === 4409 ? 'Another tab is already sending camera frames.' : 'Camera upload disconnected.',
      );
      this.retry = setTimeout(() => this.open(), RECONNECT_MS);
    };
  }

  private schedule(delay: number): void {
    clearTimeout(this.timer);
    this.timer = setTimeout(() => void this.send(), delay);
  }

  private async send(): Promise<void> {
    const socket = this.socket;
    const hidden = this.deps.isHidden?.() ?? document.hidden;
    const frame = hidden ? null : await this.deps.capture().catch(() => null);
    if (this.stopped || socket !== this.socket || !socket) return;
    if (!frame) {
      this.schedule(this.deps.minIntervalMs());
      return;
    }
    const seq = ++this.seq;
    this.awaiting = seq;
    this.sentAt = Date.now();
    socket.send(
      encodeFrame({ seq, client_ts: this.sentAt, width: frame.width, height: frame.height }, frame.jpeg),
    );
    // Ack timeout: drop it and send the latest frame, never a backlog.
    this.schedule(ACK_TIMEOUT_MS);
  }
}

/** FNV-1a: the 8-hex-digit `device_hash` query parameter. */
export function deviceHash(deviceId: string): string {
  let hash = 0x811c9dc5;
  for (const char of deviceId) hash = Math.imul(hash ^ char.charCodeAt(0), 0x01000193) >>> 0;
  return hash.toString(16).padStart(8, '0');
}

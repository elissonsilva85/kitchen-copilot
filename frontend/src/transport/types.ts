import type { ServerMessage } from '../contract/types.gen';

export type ConnectionStatus = 'connecting' | 'open' | 'reconnecting' | 'closed';

export interface RealtimeTransport {
  connect(): void;
  close(): void;
  onMessage(cb: (message: ServerMessage) => void): () => void;
  onStatus(cb: (status: ConnectionStatus) => void): () => void;
  /** Fired when `seq` skips: the client must resync with GET /api/session. */
  onGap(cb: () => void): () => void;
}

export class Emitter<T> {
  private readonly listeners = new Set<(value: T) => void>();
  on = (cb: (value: T) => void): (() => void) => {
    this.listeners.add(cb);
    return () => this.listeners.delete(cb);
  };
  emit(value: T): void {
    for (const cb of this.listeners) cb(value);
  }
}

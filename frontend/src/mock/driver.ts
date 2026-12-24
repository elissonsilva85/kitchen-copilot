/** In-app mock (level A): a MockTransport and an ApiClient served by a MockBackend in the browser. */
import type { ServerMessage } from '../contract/types.gen';
import type { ApiClient } from '../api/client';
import { createHttpClient } from '../api/http-client';
import { Emitter, type ConnectionStatus, type RealtimeTransport } from '../transport/types';
import { envelope, MockBackend, type KeyValueStore, type OutgoingMessage } from './backend';
import { SCENARIOS } from './scenarios';

const TICK_MS = 100;

export class MockDriver implements RealtimeTransport {
  backend: MockBackend;
  speed: number;
  paused = false;
  readonly api: ApiClient;
  private readonly messages = new Emitter<ServerMessage>();
  private readonly statuses = new Emitter<ConnectionStatus>();
  private readonly changes = new Emitter<void>();
  private readonly restarts = new Emitter<void>();
  private seq = 0;
  private ticks = 0;
  private timer: ReturnType<typeof setInterval> | undefined;
  private droppedForMs = 0;
  private lastAudio: OutgoingMessage | null = null;

  constructor(
    scenarioId: string,
    speed = 1,
    private readonly store?: KeyValueStore,
  ) {
    this.speed = speed;
    this.backend = this.createBackend(scenarioId);
    const client = createHttpClient(async (url, init) => {
      if (this.droppedForMs > 0) throw new TypeError('offline');
      const body = init?.body ? (JSON.parse(init.body as string) as unknown) : undefined;
      const reply = this.backend.handle(init?.method ?? 'GET', url, body);
      // After the reply, so callers see it before the resulting broadcasts.
      queueMicrotask(() => this.broadcast(this.backend.flush(), true));
      return new Response(reply.status === 204 ? null : JSON.stringify(reply.body), {
        status: reply.status,
      });
    });
    // There is no server to fetch pictures from: the mock scene is drawn client-side.
    this.api = { ...client, frameUrl: () => '', streamUrl: () => '' };
  }

  onMessage = this.messages.on;
  onStatus = this.statuses.on;
  onGap = () => () => {};
  /** DevPanel re-render hook. */
  onChange = this.changes.on;
  /** A new mock server replaced the old one: its clock and ids start over. */
  onRestart = this.restarts.on;

  setSpeed(speed: number): void {
    this.speed = speed;
  }

  togglePause(): void {
    this.paused = !this.paused;
  }

  now = (): number => this.backend.engine.now();

  connect(): void {
    this.statuses.emit('connecting');
    this.open();
    clearInterval(this.timer);
    this.timer = setInterval(() => this.tick(), TICK_MS);
  }

  close(): void {
    clearInterval(this.timer);
    this.statuses.emit('closed');
  }

  get scenarioId(): string {
    return this.backend.engine.scenario.id;
  }

  setScenario(id: string): void {
    this.backend = this.createBackend(id);
    this.lastAudio = null;
    this.droppedForMs = 0;
    this.restarts.emit();
    this.open();
  }

  /** Deterministic replay from the start to `seconds` (user actions are discarded). */
  seek(seconds: number): void {
    const engine = this.backend.engine;
    engine.reset();
    engine.start();
    engine.advance(seconds * 1000);
    this.broadcast([this.backend.state()]);
  }

  drop(seconds: number): void {
    this.droppedForMs = seconds * 1000;
    this.statuses.emit('reconnecting');
  }

  private createBackend(id: string): MockBackend {
    const scenario = SCENARIOS[id] ?? SCENARIOS['two-steaks']!;
    return new MockBackend(scenario, this.store);
  }

  private open(): void {
    this.seq = 0;
    this.statuses.emit('open');
    this.broadcast([this.backend.hello(), this.backend.state(), this.backend.status()]);
  }

  private tick(): void {
    if (this.droppedForMs > 0) {
      this.droppedForMs -= TICK_MS;
      this.backend.advance(this.paused ? 0 : TICK_MS * this.speed);
      if (this.droppedForMs <= 0) {
        this.open();
        // A replayed line after reconnecting must be deduplicated by the client.
        if (this.lastAudio) this.broadcast([this.lastAudio]);
      }
      return;
    }
    const { messages, dropSeconds } = this.backend.advance(this.paused ? 0 : TICK_MS * this.speed);
    this.ticks++;
    this.broadcast(messages, messages.length > 0 || this.ticks % 3 === 0);
    if (this.ticks % 10 === 0) this.broadcast([this.backend.status()]);
    if (dropSeconds !== null) this.drop(dropSeconds);
    this.changes.emit();
  }

  private broadcast(messages: OutgoingMessage[], withState = false): void {
    if (this.droppedForMs > 0) return;
    for (const message of withState ? [...messages, this.backend.state()] : messages) {
      if (message.type === 'audio') this.lastAudio = message;
      this.messages.emit(envelope(message, this.seq++, this.now()));
    }
  }
}

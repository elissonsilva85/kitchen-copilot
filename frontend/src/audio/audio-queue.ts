/** Priority, preemption, dedupe and expiry rules of contract §1.6. */
import type { AudioEvent } from '../contract/types.gen';
import type { SpeakOptions, SpeechEngine } from './speech-engine';

export const DEDUPE_WINDOW_MS = 10_000;

export interface QueueDeps {
  engine: SpeechEngine;
  now: () => number;
  prefs: (locale: string) => Omit<SpeakOptions, 'lang'> & { muted: boolean };
  onCaption: (event: AudioEvent) => void;
  chime: (volume: number) => void;
}

export class AudioQueue {
  private queue: AudioEvent[] = [];
  private current: AudioEvent | null = null;
  private token = 0;
  private readonly seenIds = new Set<string>();
  private readonly seenKeys = new Map<string, number>();

  constructor(private readonly deps: QueueDeps) {}

  push(event: AudioEvent): void {
    const now = this.deps.now();
    const lastKey = this.seenKeys.get(event.dedupe_key);
    if (this.seenIds.has(event.id)) return;
    // A voice test is always a deliberate click, e.g. right after changing the language.
    if (event.key !== 'test' && lastKey !== undefined && now - lastKey < DEDUPE_WINDOW_MS) return;
    this.seenIds.add(event.id);
    this.seenKeys.set(event.dedupe_key, now);
    if (event.expires_at < now) return;

    if (event.priority === 'urgent') {
      // Preempt whatever is talking, but keep urgent lines in order among themselves.
      if (this.current && this.current.priority !== 'urgent') {
        this.token++;
        this.current = null;
        this.deps.engine.cancel();
      }
      const at = this.queue.findIndex((e) => e.priority !== 'urgent');
      this.queue.splice(at < 0 ? this.queue.length : at, 0, event);
    } else if (event.priority === 'info' && (this.current || this.queue.length > 2)) {
      return;
    } else {
      this.queue.push(event);
    }
    void this.next();
  }

  clear(): void {
    this.queue = [];
    this.current = null;
    this.token++;
    this.deps.engine.cancel();
  }

  /** Drop the queue and the dedupe memory: the server that issued those ids is gone. */
  reset(): void {
    this.clear();
    this.seenIds.clear();
    this.seenKeys.clear();
  }

  private async next(): Promise<void> {
    if (this.current) return;
    let event = this.queue.shift();
    while (event && event.expires_at < this.deps.now()) event = this.queue.shift();
    if (!event) return;
    this.current = event;
    const token = ++this.token;
    this.deps.onCaption(event);
    const { muted, ...options } = this.deps.prefs(event.locale);
    if (!muted) {
      if (event.chime) this.deps.chime(options.volume);
      await this.deps.engine.speak(event.text, { ...options, lang: event.locale });
    }
    if (token !== this.token) return;
    this.current = null;
    void this.next();
  }
}

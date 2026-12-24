/** Server clock estimate (contract §1.1): offset = min(client_now − ts) over the last 30 messages. */
export class OffsetEstimator {
  private readonly samples: number[] = [];
  constructor(private readonly window = 30) {}

  add(clientNow: number, serverTs: number): void {
    this.samples.push(clientNow - serverTs);
    if (this.samples.length > this.window) this.samples.shift();
  }

  get offset(): number {
    return this.samples.length ? Math.min(...this.samples) : 0;
  }

  reset(): void {
    this.samples.length = 0;
  }
}

export const offsetEstimator = new OffsetEstimator();

/** Mock Mode replaces the server clock with the scenario's virtual clock. */
let virtualClock: (() => number) | null = null;

export function setVirtualClock(clock: (() => number) | null): void {
  virtualClock = clock;
}

export function observeServerTs(ts: number): void {
  if (!virtualClock) offsetEstimator.add(Date.now(), ts);
}

export function serverNow(): number {
  return virtualClock ? virtualClock() : Date.now() - offsetEstimator.offset;
}

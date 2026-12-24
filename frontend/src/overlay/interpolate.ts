import type { BBox } from '../contract/types.gen';

export const LERP_MS = 200;

interface Track {
  from: BBox;
  to: BBox;
  since: number;
  lostSince: number | null;
}

/** Smooths 4 Hz boxes: lerp previous → latest, never extrapolate. */
export class Interpolator {
  private readonly tracks = new Map<string, Track>();

  update(id: string, box: BBox, lost: boolean, now: number): void {
    const track = this.tracks.get(id);
    const lostSince = lost ? (track?.lostSince ?? now) : null;
    if (!track) {
      this.tracks.set(id, { from: box, to: box, since: now, lostSince });
      return;
    }
    track.lostSince = lostSince;
    const { to } = track;
    if (to.x === box.x && to.y === box.y && to.w === box.w && to.h === box.h) return;
    track.from = this.box(id, now)!;
    track.to = box;
    track.since = now;
  }

  box(id: string, now: number): BBox | null {
    const track = this.tracks.get(id);
    if (!track) return null;
    const t = Math.min(1, Math.max(0, (now - track.since) / LERP_MS));
    const { from: a, to: b } = track;
    return {
      x: a.x + (b.x - a.x) * t,
      y: a.y + (b.y - a.y) * t,
      w: a.w + (b.w - a.w) * t,
      h: a.h + (b.h - a.h) * t,
    };
  }

  lostFor(id: string, now: number): number | null {
    const since = this.tracks.get(id)?.lostSince;
    return since == null ? null : now - since;
  }
}

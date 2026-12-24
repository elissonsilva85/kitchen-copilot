import type { BBox } from '../contract/types.gen';
import type { ZoneName } from './scenario';

/** Where the fake kitchen draws its areas (matches the contract's zones example). */
export const AREAS: Record<ZoneName, BBox> = {
  prep: { x: 0.02, y: 0.55, w: 0.28, h: 0.4 },
  sear: { x: 0.33, y: 0.1, w: 0.33, h: 0.8 },
  baste: { x: 0.7, y: 0.2, w: 0.28, h: 0.6 },
};

const SIZE = { w: 0.11, h: 0.13 };

export function slot(zone: ZoneName, index: number): BBox {
  const area = AREAS[zone];
  const columns = Math.max(1, Math.floor(area.w / (SIZE.w + 0.02)));
  return {
    x: area.x + 0.02 + (index % columns) * (SIZE.w + 0.03),
    y: area.y + 0.04 + Math.floor(index / columns) * (SIZE.h + 0.06),
    ...SIZE,
  };
}

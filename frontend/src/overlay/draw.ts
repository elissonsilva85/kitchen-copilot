import type { BBox, Occluder, Steak, ZoneConfig, ZoneLive } from '../contract/types.gen';
import { timerDisplay } from '../state/selectors';
import type { Rect, Size } from '../video/useContentRect';

export const GHOST_MS = 10_000;
const FONT = 'system-ui, sans-serif';

export interface PxBox {
  x: number;
  y: number;
  w: number;
  h: number;
}

export const boxToPx = (box: BBox, size: Size): PxBox => ({
  x: box.x * size.width,
  y: box.y * size.height,
  w: box.w * size.width,
  h: box.h * size.height,
});

/** Black or white, whichever reads better on `hex`. */
export function textOn(hex: string): '#000000' | '#ffffff' {
  const [r, g, b] = [1, 3, 5].map((i) => {
    const v = parseInt(hex.slice(i, i + 2), 16) / 255;
    return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
  }) as [number, number, number];
  return 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.179 ? '#000000' : '#ffffff';
}

export function timerFontSize(boxHeight: number, stage: Size): number {
  const base = stage.height >= 600 ? 32 : 20;
  return Math.round(Math.min(56, Math.max(base, boxHeight * 0.4)));
}

/** Top-right corner: outside the box when there is room, otherwise flipped inside the frame. */
export function placeBadge(box: PxBox, badge: Size, stage: Size): { x: number; y: number } {
  let x = box.x + box.w;
  if (x + badge.width > stage.width) x = box.x + box.w - badge.width;
  let y = box.y - badge.height;
  if (y < 0) y = box.y;
  return {
    x: Math.max(0, Math.min(x, stage.width - badge.width)),
    y: Math.max(0, Math.min(y, stage.height - badge.height)),
  };
}

export function drawZones(
  ctx: CanvasRenderingContext2D,
  config: ZoneConfig | null,
  live: ZoneLive[],
  size: Size,
): void {
  for (const zone of config?.zones ?? []) {
    if (!zone.shape) continue;
    const color = live.find((z) => z.id === zone.id)?.color ?? zone.color;
    ctx.beginPath();
    zone.shape.points.forEach(([x, y], i) => ctx[i ? 'lineTo' : 'moveTo'](x * size.width, y * size.height));
    ctx.closePath();
    ctx.globalAlpha = 0.1;
    ctx.fillStyle = color;
    ctx.fill();
    ctx.globalAlpha = 1;
    ctx.strokeStyle = color;
    ctx.lineWidth = 2;
    ctx.stroke();
    const [x, y] = zone.shape.points[0]!;
    ctx.font = `600 14px ${FONT}`;
    ctx.textBaseline = 'top';
    const [left, top] = [x * size.width + 4, y * size.height + 4];
    ctx.fillStyle = 'rgba(11, 13, 16, 0.8)';
    ctx.beginPath();
    ctx.roundRect(left, top, ctx.measureText(zone.label).width + 16, 22, 11);
    ctx.fill();
    ctx.fillStyle = '#ffffff';
    ctx.fillText(zone.label, left + 8, top + 4);
  }
}

export function drawOccluders(ctx: CanvasRenderingContext2D, list: Occluder[], size: Size): void {
  ctx.setLineDash([4, 4]);
  ctx.strokeStyle = '#ffffff';
  ctx.lineWidth = 1;
  for (const occluder of list) {
    const box = boxToPx(occluder.bbox, size);
    ctx.strokeRect(box.x, box.y, box.w, box.h);
    ctx.font = `12px ${FONT}`;
    ctx.fillStyle = '#ffffff';
    ctx.fillText(occluder.kind, box.x + 2, box.y + 2);
  }
  ctx.setLineDash([]);
}

export interface SteakView {
  steak: Steak;
  box: BBox;
  color: string;
  lostForMs: number | null;
}

export function phaseIcon(steak: Steak): string {
  if (steak.presence === 'lost') return '?';
  if (steak.phase === 'done') return '✓';
  if (steak.phase === 'paused') return '❚❚';
  const kind = steak.pending_action?.kind;
  if (kind === 'flip') return '⟳';
  if (kind === 'move') return '→';
  return kind ? '!' : '';
}

export function drawSteak(
  ctx: CanvasRenderingContext2D,
  view: SteakView,
  size: Size | Rect,
  now: number,
  clock: number,
  reducedMotion = false,
): void {
  const { steak, color } = view;
  if (steak.presence === 'lost' && view.lostForMs !== null && view.lostForMs > GHOST_MS) return;
  const box = boxToPx(view.box, size);
  const due = steak.phase === 'action_due';
  const pulse = due && !reducedMotion ? 2 * Math.sin(clock / 160) : 0;

  ctx.save();
  if (steak.presence === 'lost') ctx.globalAlpha = 0.4;
  ctx.strokeStyle = steak.phase === 'waiting' ? '#9ca3af' : steak.phase === 'done' ? '#22c55e' : color;
  ctx.lineWidth = due ? 7 + pulse : steak.phase === 'waiting' ? 2 : 4;
  if (steak.presence !== 'visible') ctx.setLineDash([10, 7]);
  ctx.strokeRect(box.x, box.y, box.w, box.h);
  ctx.setLineDash([]);

  if (steak.phase === 'paused') {
    ctx.beginPath();
    for (let x = box.x - box.h; x < box.x + box.w; x += 14) {
      const from = Math.max(x, box.x);
      const to = Math.min(x + box.h, box.x + box.w);
      ctx.moveTo(from, box.y + box.h - (from - x));
      ctx.lineTo(to, box.y + box.h - (to - x));
    }
    ctx.lineWidth = 2;
    ctx.stroke();
  }

  const caption = [phaseIcon(steak), steak.label, steak.pending_action?.label ?? steak.step.label]
    .filter(Boolean)
    .join(' ');
  ctx.font = `700 ${due ? 20 : 16}px ${FONT}`;
  ctx.textBaseline = 'top';
  const labelHeight = due ? 28 : 22;
  const labelWidth = ctx.measureText(caption).width + 10;
  const labelY = Math.min(box.y + box.h + 3, size.height - labelHeight);
  const labelX = Math.max(0, Math.min(box.x, size.width - labelWidth));
  ctx.fillStyle = '#0b0d10';
  ctx.fillRect(labelX, labelY, labelWidth, labelHeight);
  ctx.fillStyle = '#ffffff';
  ctx.fillText(caption, labelX + 5, labelY + 4);

  if (steak.timer) {
    const text = timerDisplay(steak.timer, now).text;
    const font = timerFontSize(box.h, size);
    ctx.font = `800 ${font}px ${FONT}`;
    const badge = { width: ctx.measureText(text).width + font * 0.5, height: font * 1.25 };
    const at = placeBadge(box, badge, size);
    ctx.fillStyle = color;
    ctx.fillRect(at.x, at.y, badge.width, badge.height);
    ctx.fillStyle = textOn(color);
    ctx.fillText(text, at.x + font * 0.25, at.y + font * 0.15);
  }
  ctx.restore();
}

/** A fake overhead kitchen drawn with the same normalized boxes the overlays use. */
import type { SessionState } from '../contract/types.gen';
import { AREAS } from './geometry';

export function drawMockScene(
  ctx: CanvasRenderingContext2D,
  width: number,
  height: number,
  state: SessionState | null,
): void {
  ctx.fillStyle = '#6b5a48';
  ctx.fillRect(0, 0, width, height);
  const area = (name: keyof typeof AREAS, color: string, radius: number) => {
    const a = AREAS[name];
    ctx.fillStyle = color;
    ctx.beginPath();
    ctx.roundRect(a.x * width, a.y * height, a.w * width, a.h * height, radius);
    ctx.fill();
  };
  area('prep', '#c8a97e', 16);
  area('sear', '#33363b', 24);
  area('baste', '#1f2023', height * 0.28);

  for (const steak of state?.steaks ?? []) {
    if (steak.presence === 'lost') continue;
    const { x, y, w, h } = steak.bbox;
    // Raw → seared: the tint changes with every completed cooking step.
    ctx.fillStyle = ['#b4434a', '#a3524a', '#7d4527', '#5e3219'][
      Math.min(3, steak.history.length + (steak.step.index > 1 ? 1 : 0))
    ]!;
    ctx.beginPath();
    ctx.roundRect(x * width, y * height, w * width, h * height, h * height * 0.4);
    ctx.fill();
  }
  ctx.fillStyle = '#d9a37f';
  for (const hand of state?.occluders ?? []) {
    const { x, y, w, h } = hand.bbox;
    ctx.beginPath();
    ctx.ellipse((x + w / 2) * width, (y + h / 2) * height, (w / 2) * width, (h / 2) * height, 0, 0, 7);
    ctx.fill();
    ctx.fillRect((x + w / 3) * width, (y + h / 2) * height, (w / 3) * width, h * height);
  }
}

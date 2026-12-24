import { useEffect, useRef, type MouseEvent } from 'react';
import { serverNow } from '../state/clock';
import { useStore } from '../state/store';
import type { Rect } from '../video/useContentRect';
import { drawOccluders, drawSteak, drawZones } from './draw';
import { Interpolator } from './interpolate';

export function OverlayCanvas({ rect }: { rect: Rect }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const tracks = useRef(new Interpolator());

  useEffect(() => {
    const canvas = ref.current!;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    const reducedMotion = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false;
    let frame = 0;
    const draw = (clock: number) => {
      const { session, zones, prefs, calibrating } = useStore.getState();
      const ratio = window.devicePixelRatio || 1;
      const [width, height] = [Math.round(rect.width * ratio), Math.round(rect.height * ratio)];
      if (canvas.width !== width || canvas.height !== height) {
        canvas.width = width;
        canvas.height = height;
      }
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
      ctx.clearRect(0, 0, rect.width, rect.height);
      if (session && !calibrating) {
        drawZones(ctx, zones, session.zones, rect);
        if (prefs.showOccluders) drawOccluders(ctx, session.occluders, rect);
        for (const steak of session.steaks) {
          tracks.current.update(steak.id, steak.bbox, steak.presence === 'lost', clock);
          drawSteak(
            ctx,
            {
              steak,
              box: tracks.current.box(steak.id, clock)!,
              color: session.zones.find((z) => z.id === steak.zone_id)?.color ?? '#9ca3af',
              lostForMs: tracks.current.lostFor(steak.id, clock),
            },
            rect,
            serverNow(),
            clock,
            reducedMotion,
          );
        }
      }
      frame = requestAnimationFrame(draw);
    };
    frame = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(frame);
  }, [rect]);

  const onClick = (event: MouseEvent<HTMLCanvasElement>) => {
    const bounds = event.currentTarget.getBoundingClientRect();
    const x = (event.clientX - bounds.left) / bounds.width;
    const y = (event.clientY - bounds.top) / bounds.height;
    const hit = useStore
      .getState()
      .session?.steaks.find(({ bbox: b }) => x >= b.x && x <= b.x + b.w && y >= b.y && y <= b.y + b.h);
    useStore.setState({ selectedSteak: hit?.id ?? null });
  };

  return (
    <canvas
      ref={ref}
      data-testid="overlay"
      className="absolute"
      style={{ left: rect.left, top: rect.top, width: rect.width, height: rect.height }}
      onClick={onClick}
      aria-hidden="true"
    />
  );
}

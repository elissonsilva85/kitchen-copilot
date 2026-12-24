import { useEffect, useRef } from 'react';
import { drawMockScene } from '../mock/mock-scene';
import { useStore } from '../state/store';
import type { Size } from './useContentRect';

const SIZE: Size = { width: 1280, height: 720 };

export function MockVideoView({ onSize }: { onSize: (size: Size) => void }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const session = useStore((s) => s.session);
  const frozen = useStore((s) => s.calibrating);

  useEffect(() => onSize(SIZE), [onSize]);
  useEffect(() => {
    const ctx = ref.current?.getContext('2d');
    if (ctx && !frozen) drawMockScene(ctx, SIZE.width, SIZE.height, session);
  }, [session, frozen]);

  return (
    <canvas
      ref={ref}
      width={SIZE.width}
      height={SIZE.height}
      className="video-source h-full w-full object-contain"
      role="img"
      aria-label="Simulated kitchen"
    />
  );
}

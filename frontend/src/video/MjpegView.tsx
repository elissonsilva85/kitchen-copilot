import { useEffect, useState } from 'react';
import { useController } from '../app/context';
import { useStore } from '../state/store';
import type { Size } from './useContentRect';

const STALL_MS = 3000;

export function MjpegView({ onSize }: { onSize: (size: Size) => void }) {
  const { api } = useController();
  const [src, setSrc] = useState(() => api.streamUrl());
  const stalled = useStore((s) => s.status?.stream.fps === 0);

  useEffect(() => {
    if (!stalled) return;
    const timer = setInterval(() => setSrc(api.streamUrl()), STALL_MS);
    return () => clearInterval(timer);
  }, [stalled, api]);

  return (
    <img
      className="video-source h-full w-full object-contain"
      src={src}
      alt="Kitchen camera stream"
      onLoad={(e) => onSize({ width: e.currentTarget.naturalWidth, height: e.currentTarget.naturalHeight })}
      onError={() => setTimeout(() => setSrc(api.streamUrl()), 1000)}
    />
  );
}

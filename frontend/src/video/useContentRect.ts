import { useEffect, useState, type RefObject } from 'react';

export interface Rect {
  left: number;
  top: number;
  width: number;
  height: number;
}

export interface Size {
  width: number;
  height: number;
}

/** Where an `object-fit: contain` picture of `natural` size lands inside `container`. */
export function contentRect(container: Size, natural: Size): Rect {
  if (!(container.width > 0 && container.height > 0 && natural.width > 0 && natural.height > 0)) {
    return { left: 0, top: 0, width: 0, height: 0 };
  }
  const scale = Math.min(container.width / natural.width, container.height / natural.height);
  const width = natural.width * scale;
  const height = natural.height * scale;
  return { left: (container.width - width) / 2, top: (container.height - height) / 2, width, height };
}

export const toPx = (x: number, y: number, rect: Size): [number, number] => [x * rect.width, y * rect.height];
export const toNorm = (x: number, y: number, rect: Size): [number, number] => [
  x / rect.width,
  y / rect.height,
];

export function useContentRect(container: RefObject<HTMLElement | null>, natural: Size | null): Rect | null {
  const [size, setSize] = useState<Size>({ width: 0, height: 0 });
  useEffect(() => {
    const element = container.current;
    if (!element) return;
    const measure = () => setSize({ width: element.clientWidth, height: element.clientHeight });
    measure();
    if (typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, [container]);
  if (!natural) return null;
  const rect = contentRect(size, natural);
  return rect.width > 0 ? rect : null;
}

export type Point = [number, number];

export const MIN_AREA = 0.01;

export const clamp01 = (v: number): number => Math.min(1, Math.max(0, v));
export const round4 = (v: number): number => Math.round(v * 10_000) / 10_000;

export function normalizePoint(x: number, y: number, width: number, height: number): Point {
  return [round4(clamp01(x / width)), round4(clamp01(y / height))];
}

export function rectPoints(a: Point, b: Point): Point[] {
  const [x1, x2] = [Math.min(a[0], b[0]), Math.max(a[0], b[0])];
  const [y1, y2] = [Math.min(a[1], b[1]), Math.max(a[1], b[1])];
  return [
    [x1, y1],
    [x2, y1],
    [x2, y2],
    [x1, y2],
  ];
}

export function polygonArea(points: Point[]): number {
  let twice = 0;
  points.forEach(([x1, y1], i) => {
    const [x2, y2] = points[(i + 1) % points.length]!;
    twice += x1 * y2 - x2 * y1;
  });
  return Math.abs(twice) / 2;
}

const cross = (o: Point, a: Point, b: Point) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);

const onSegment = (p: Point, a: Point, b: Point) =>
  cross(a, b, p) === 0 &&
  Math.min(a[0], b[0]) <= p[0] &&
  p[0] <= Math.max(a[0], b[0]) &&
  Math.min(a[1], b[1]) <= p[1] &&
  p[1] <= Math.max(a[1], b[1]);

function segmentsTouch(a: Point, b: Point, c: Point, d: Point): boolean {
  if (cross(a, b, c) * cross(a, b, d) < 0 && cross(c, d, a) * cross(c, d, b) < 0) return true;
  return onSegment(c, a, b) || onSegment(d, a, b) || onSegment(a, c, d) || onSegment(b, c, d);
}

export function selfIntersects(points: Point[]): boolean {
  const n = points.length;
  for (let i = 0; i < n; i++) {
    for (let j = i + 1; j < n; j++) {
      if (j === i + 1 || (i === 0 && j === n - 1)) continue; // adjacent edges share a vertex
      if (segmentsTouch(points[i]!, points[(i + 1) % n]!, points[j]!, points[(j + 1) % n]!)) return true;
    }
  }
  return false;
}

export function validatePolygon(points: Point[]): string | null {
  if (points.length < 3) return 'needs at least 3 points';
  if (points.length > 32) return 'has more than 32 points';
  if (selfIntersects(points)) return 'edges cross each other';
  if (polygonArea(points) < MIN_AREA) return 'is smaller than 1% of the frame';
  return null;
}

export function pointInPolygon([x, y]: Point, points: Point[]): boolean {
  let inside = false;
  for (let i = 0, j = points.length - 1; i < points.length; j = i++) {
    const [xi, yi] = points[i]!;
    const [xj, yj] = points[j]!;
    if (yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}

export function polygonsOverlap(a: Point[], b: Point[]): boolean {
  for (let i = 0; i < a.length; i++) {
    for (let j = 0; j < b.length; j++) {
      const [p1, p2] = [a[i]!, a[(i + 1) % a.length]!];
      const [q1, q2] = [b[j]!, b[(j + 1) % b.length]!];
      if (cross(p1, p2, q1) * cross(p1, p2, q2) < 0 && cross(q1, q2, p1) * cross(q1, q2, p2) < 0) return true;
    }
  }
  return a.some((p) => pointInPolygon(p, b)) || b.some((p) => pointInPolygon(p, a));
}

/** Translate a polygon without letting any vertex leave the frame. */
export function translate(points: Point[], dx: number, dy: number): Point[] {
  const xs = points.map((p) => p[0]);
  const ys = points.map((p) => p[1]);
  const cx = Math.min(1 - Math.max(...xs), Math.max(-Math.min(...xs), dx));
  const cy = Math.min(1 - Math.max(...ys), Math.max(-Math.min(...ys), dy));
  return points.map(([x, y]) => [round4(clamp01(x + cx)), round4(clamp01(y + cy))]);
}

/** Index after which a new vertex should go when double-clicking near an edge. */
export function nearestEdge(p: Point, points: Point[]): number {
  let best = 0;
  let bestDistance = Infinity;
  points.forEach((a, i) => {
    const b = points[(i + 1) % points.length]!;
    const dx = b[0] - a[0];
    const dy = b[1] - a[1];
    const len = dx * dx + dy * dy || 1;
    const t = clamp01(((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / len);
    const distance = Math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy);
    if (distance < bestDistance) [best, bestDistance] = [i, distance];
  });
  return best;
}

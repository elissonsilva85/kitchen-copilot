import { useEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from 'react';
import type { Zone } from '../contract/types.gen';
import { useController } from '../app/context';
import { useStore } from '../state/store';
import type { Rect } from '../video/useContentRect';
import {
  nearestEdge,
  normalizePoint,
  polygonsOverlap,
  rectPoints,
  translate,
  validatePolygon,
  type Point,
} from './geometry';

const NUDGE = 0.002;
const LONG_PRESS_MS = 600;

type Drag =
  { kind: 'draw'; start: Point } | { kind: 'vertex'; index: number } | { kind: 'move'; last: Point };

/** SVG layer over the (frozen) picture, plus its toolbar. */
export function RoiEditor({ rect }: { rect: Rect | null }) {
  const { api, mock, saveZones } = useController();
  const recipe = useStore((s) => s.recipe);
  const saved = useStore((s) => s.zones);
  const serverPicture = useStore((s) => !!s.settings && s.settings.camera.mode !== 'browser');
  const [zones, setZones] = useState<Zone[]>(() =>
    (recipe?.zones ?? []).map((z) => ({
      id: z.id,
      label: z.label,
      color: z.color,
      shape: saved?.zones.find((s) => s.id === z.id)?.shape ?? null,
    })),
  );
  const [active, setActive] = useState(0);
  const [drawing, setDrawing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [frame] = useState(() => (serverPicture && !mock ? api.frameUrl() : null));
  const drag = useRef<Drag | null>(null);
  const press = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const svg = useRef<SVGSVGElement>(null);

  // Browser mode freezes the live picture while calibrating.
  useEffect(() => {
    const video = document.querySelector<HTMLVideoElement>('video.video-source');
    video?.pause();
    return () => {
      clearTimeout(press.current);
      void video?.play()?.catch(() => {});
    };
  }, []);

  const points = (index: number): Point[] => (zones[index]?.shape?.points ?? []) as Point[];
  const setPoints = (index: number, next: Point[] | null) => {
    setError(null);
    setZones((all) =>
      all.map((z, i) => (i === index ? { ...z, shape: next && { type: 'polygon', points: next } } : z)),
    );
  };

  const pointAt = (event: PointerEvent | React.MouseEvent): Point => {
    const bounds = svg.current!.getBoundingClientRect();
    return normalizePoint(
      event.clientX - bounds.left,
      event.clientY - bounds.top,
      bounds.width || rect!.width,
      bounds.height || rect!.height,
    );
  };

  const capture = (event: PointerEvent) => svg.current?.setPointerCapture?.(event.pointerId);

  const onPointerDown = (event: PointerEvent) => {
    if (!drawing || event.button > 0) return;
    capture(event);
    drag.current = { kind: 'draw', start: pointAt(event) };
  };
  const onPointerMove = (event: PointerEvent) => {
    const current = drag.current;
    if (!current) return;
    clearTimeout(press.current);
    const p = pointAt(event);
    if (current.kind === 'draw') setPoints(active, rectPoints(current.start, p));
    else if (current.kind === 'vertex') {
      setPoints(
        active,
        points(active).map((q, i) => (i === current.index ? p : q)),
      );
    } else {
      setPoints(active, translate(points(active), p[0] - current.last[0], p[1] - current.last[1]));
      drag.current = { kind: 'move', last: p };
    }
  };
  const onPointerUp = () => {
    clearTimeout(press.current);
    if (drag.current?.kind === 'draw') setDrawing(false);
    drag.current = null;
  };

  const removeVertex = (index: number) => {
    if (points(active).length > 3) {
      setPoints(
        active,
        points(active).filter((_, i) => i !== index),
      );
    }
    drag.current = null;
  };

  const onVertexKey = (event: KeyboardEvent, index: number) => {
    const step = event.shiftKey ? NUDGE * 10 : NUDGE;
    const delta: Record<string, [number, number]> = {
      ArrowLeft: [-step, 0],
      ArrowRight: [step, 0],
      ArrowUp: [0, -step],
      ArrowDown: [0, step],
    };
    if (event.key === 'Delete' || event.key === 'Backspace') removeVertex(index);
    const d = delta[event.key];
    if (!d) return;
    event.preventDefault();
    setPoints(
      active,
      points(active).map((q, i) => (i === index ? translate([q], d[0], d[1])[0]! : q)),
    );
  };

  const overlapping = zones.some((a, i) =>
    zones.slice(i + 1).some((b) => a.shape && b.shape && polygonsOverlap(a.shape.points, b.shape.points)),
  );

  const save = async () => {
    const invalid = zones
      .map((z) => z.shape && [z.label, validatePolygon(z.shape.points as Point[])])
      .find((r) => r && r[1]);
    if (invalid) return setError(`${invalid[0]} ${invalid[1]}.`);
    const failure = await saveZones({
      camera_key: saved?.camera_key ?? 'browser-mock',
      zones,
      reference_frame_id: null,
      updated_at: null,
    });
    if (failure) setError(failure);
    else useStore.setState({ calibrating: false });
  };

  return (
    <>
      {frame && (
        <img src={frame} alt="Frozen frame" className="absolute inset-0 h-full w-full object-contain" />
      )}
      {rect && (
        <svg
          ref={svg}
          data-testid="roi-editor"
          className="absolute z-10 touch-none"
          style={{
            left: rect.left,
            top: rect.top,
            width: rect.width,
            height: rect.height,
            cursor: drawing ? 'crosshair' : 'default',
          }}
          viewBox={`0 0 ${rect.width} ${rect.height}`}
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
          onPointerCancel={onPointerUp}
        >
          {zones.map((zone, index) => {
            if (!zone.shape) return null;
            const px = zone.shape.points.map(([x, y]) => `${x * rect.width},${y * rect.height}`).join(' ');
            return (
              <polygon
                key={zone.id}
                data-testid={`zone-${zone.id}`}
                points={px}
                fill={zone.color}
                fillOpacity={index === active ? 0.3 : 0.12}
                stroke={zone.color}
                strokeWidth={index === active ? 3 : 1.5}
                onPointerDown={(e) => {
                  if (drawing) return;
                  e.stopPropagation();
                  setActive(index);
                  capture(e);
                  drag.current = { kind: 'move', last: pointAt(e) };
                }}
                onDoubleClick={(e) => {
                  if (index !== active || points(index).length >= 32) return;
                  const p = pointAt(e);
                  const after = nearestEdge(p, points(index));
                  setPoints(index, [
                    ...points(index).slice(0, after + 1),
                    p,
                    ...points(index).slice(after + 1),
                  ]);
                }}
              />
            );
          })}
          {!drawing &&
            points(active).map(([x, y], index) => (
              <circle
                key={index}
                cx={x * rect.width}
                cy={y * rect.height}
                r={14}
                fill="#ffffff"
                fillOpacity={0.85}
                stroke="#000000"
                tabIndex={0}
                role="button"
                aria-label={`${zones[active]!.label} point ${index + 1}. Arrows move, Delete removes.`}
                onKeyDown={(e) => onVertexKey(e, index)}
                onContextMenu={(e) => {
                  e.preventDefault();
                  removeVertex(index);
                }}
                onPointerDown={(e) => {
                  e.stopPropagation();
                  if (e.button > 0) return;
                  capture(e);
                  drag.current = { kind: 'vertex', index };
                  press.current = setTimeout(() => removeVertex(index), LONG_PRESS_MS);
                }}
              />
            ))}
        </svg>
      )}
      <div
        role="toolbar"
        aria-label="Zone calibration"
        className="absolute inset-x-2 top-2 z-20 flex flex-wrap items-center gap-2 rounded-xl bg-surface/95 p-2"
      >
        {zones.map((zone, index) => (
          <button
            key={zone.id}
            className="btn"
            aria-pressed={index === active}
            style={{ borderColor: zone.color, borderWidth: index === active ? 4 : 2 }}
            onClick={() => {
              setActive(index);
              setDrawing(false);
            }}
          >
            {zone.shape ? '✓' : '○'} {zone.label}
          </button>
        ))}
        <button className="btn" aria-pressed={drawing} onClick={() => setDrawing((d) => !d)}>
          Draw rectangle
        </button>
        <button className="btn" onClick={() => setPoints(active, null)}>
          Clear
        </button>
        <span className="grow" />
        <button className="btn btn-primary" onClick={() => void save()}>
          Save zones
        </button>
        <button className="btn" onClick={() => useStore.setState({ calibrating: false })}>
          Cancel
        </button>
        {overlapping && <p className="w-full text-warn">Zones overlap (allowed).</p>}
        {drawing && <p className="w-full">Drag on the picture to draw “{zones[active]?.label}”.</p>}
        {error && (
          <p role="alert" className="w-full text-xl text-danger">
            {error}
          </p>
        )}
      </div>
    </>
  );
}

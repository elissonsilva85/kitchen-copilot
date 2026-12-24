import { fireEvent, render, screen } from '@testing-library/react';
import { ControllerContext } from '../app/context';
import type { Controller } from '../app/controller';
import type { ZoneConfig } from '../contract/types.gen';
import { RECIPE } from '../mock/engine';
import { useStore } from '../state/store';
import { violation } from '../transport/validate';
import {
  nearestEdge,
  polygonArea,
  polygonsOverlap,
  rectPoints,
  selfIntersects,
  translate,
  validatePolygon,
  type Point,
} from './geometry';
import { RoiEditor } from './RoiEditor';

const square = rectPoints([0.5, 0.5], [0.1, 0.1]);

it('checks polygons', () => {
  expect(polygonArea(square)).toBeCloseTo(0.16);
  expect(validatePolygon(square)).toBeNull();
  const bowtie: Point[] = [
    [0, 0],
    [1, 1],
    [1, 0],
    [0, 1],
  ];
  expect(selfIntersects(bowtie)).toBe(true);
  expect(validatePolygon(rectPoints([0, 0], [0.05, 0.05]))).toMatch('1%');
  expect(
    validatePolygon([
      [0, 0],
      [1, 1],
    ]),
  ).toMatch('3 points');
  expect(translate(square, 2, -2)[0]).toEqual([0.6, 0]);
  expect(polygonsOverlap(square, rectPoints([0.4, 0.4], [0.9, 0.9]))).toBe(true);
  expect(polygonsOverlap(square, rectPoints([0.6, 0.6], [0.9, 0.9]))).toBe(false);
  expect(nearestEdge([0.3, 0.09], square)).toBe(0);
});

it('draws three zones with the pointer and saves the contract shape', async () => {
  const saveZones = vi.fn<(config: ZoneConfig) => Promise<null>>(async () => null);
  const controller = { api: {}, mock: null, saveZones } as unknown as Controller;
  useStore.setState({ recipe: RECIPE, zones: null, settings: null, calibrating: true });
  render(
    <ControllerContext.Provider value={controller}>
      <RoiEditor rect={{ left: 0, top: 0, width: 1000, height: 500 }} />
    </ControllerContext.Provider>,
  );
  const svg = screen.getByTestId('roi-editor');
  const drag = (from: [number, number], to: [number, number]) => {
    fireEvent.click(screen.getByRole('button', { name: 'Draw rectangle' }));
    fireEvent.pointerDown(svg, { button: 0, clientX: from[0], clientY: from[1] });
    fireEvent.pointerMove(svg, { clientX: to[0], clientY: to[1] });
    fireEvent.pointerUp(svg);
  };
  for (const [i, label] of ['Prep / Raw', 'Sear / Griddle', 'Baste / Pan'].entries()) {
    fireEvent.click(screen.getByRole('button', { name: new RegExp(label) }));
    drag([i * 300 + 20, 50], [i * 300 + 220, 250]);
  }
  // Keyboard nudge of the first vertex of the last zone.
  fireEvent.keyDown(screen.getByRole('button', { name: /Baste \/ Pan point 1/ }), {
    key: 'ArrowRight',
    shiftKey: true,
  });
  fireEvent.click(screen.getByRole('button', { name: 'Save zones' }));
  await vi.waitFor(() => expect(useStore.getState().calibrating).toBe(false));
  const config = saveZones.mock.calls[0]![0];
  expect(violation('ZoneConfig', config)).toBeNull();
  expect(config.zones[0]!.shape!.points).toEqual([
    [0.02, 0.1],
    [0.22, 0.1],
    [0.22, 0.5],
    [0.02, 0.5],
  ]);
  expect(config.zones[2]!.shape!.points[0]).toEqual([0.64, 0.1]);
});

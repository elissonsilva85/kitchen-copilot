import { act, fireEvent, render, screen } from '@testing-library/react';
import { MockDriver } from '../mock/driver';
import { setVirtualClock } from '../state/clock';
import { useStore } from '../state/store';
import { FakeSpeechEngine } from '../test/fake-speech';
import { violation } from '../transport/validate';
import { App } from './App';
import { createController } from './controller';
import { detectMode } from './create';

const initial = useStore.getState();

beforeEach(() => {
  vi.useFakeTimers();
  useStore.setState(initial, true);
  HTMLCanvasElement.prototype.getContext = () => null;
});
afterEach(() => {
  setVirtualClock(null);
  vi.useRealTimers();
});

const advance = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));

function setup(scenario: string) {
  const driver = new MockDriver(scenario, 10);
  setVirtualClock(driver.now);
  const engine = new FakeSpeechEngine();
  const controller = createController({
    transport: driver,
    api: driver.api,
    engine,
    mock: driver,
    validate: (m) => violation('ServerMessage', m),
  });
  render(<App controller={controller} />);
  return { driver, engine };
}

it('starts, flips with the giant button and undoes it', async () => {
  setup('flip-due-overdue');
  await advance(200);
  fireEvent.click(screen.getByRole('button', { name: /Start cooking/ }));
  await advance(4000);
  expect(screen.getByTestId('banner')).toHaveTextContent('Flip Steak #1 now');
  expect(screen.getByTestId('captions')).toHaveTextContent('Flip Steak #1 now.');
  fireEvent.click(screen.getByRole('button', { name: /Mark flipped #1/ }));
  await advance(300);
  expect(screen.getByTestId('checklist')).toHaveTextContent('1 done');
  fireEvent.click(screen.getByRole('button', { name: /Undo: Steak #1/ }));
  await advance(300);
  expect(screen.getByTestId('checklist')).not.toHaveTextContent('1 done');
  expect(useStore.getState().toasts).toEqual([]);
});

it('works from the keyboard', async () => {
  setup('flip-due-overdue');
  await advance(200);
  fireEvent.click(screen.getByRole('button', { name: /Start cooking/ }));
  await advance(4000);
  fireEvent.keyDown(window, { key: 'f' });
  await advance(300);
  expect(useStore.getState().session!.steaks[0]!.step.id).toBe('sear_side_2');
  fireEvent.keyDown(window, { key: ' ' });
  expect(useStore.getState().prefs.muted).toBe(true);
  fireEvent.keyDown(window, { key: ' ' });
  fireEvent.keyDown(window, { key: '?' });
  expect(screen.getByRole('dialog', { name: 'Keyboard shortcuts' })).toBeInTheDocument();
});

it('recovers from a dropped connection without repeating a caption', async () => {
  const { driver } = setup('flip-due-overdue');
  await advance(200);
  fireEvent.click(screen.getByRole('button', { name: /Start cooking/ }));
  await advance(4000);
  const before = useStore.getState().captions.map((c) => c.id);
  act(() => driver.drop(1));
  expect(screen.getByTestId('connection')).toHaveTextContent('Reconnecting');
  await advance(1500);
  expect(screen.getByTestId('connection')).toHaveTextContent('Live');
  const ids = useStore.getState().captions.map((c) => c.id);
  expect(new Set(ids).size).toBe(ids.length);
  expect(ids).toEqual(expect.arrayContaining(before));
});

it('blocks on a protocol major mismatch', async () => {
  setup('two-steaks');
  await advance(200);
  act(() => useStore.setState({ hello: { ...useStore.getState().hello!, protocol_version: '2.0' } }));
  expect(screen.getByRole('alertdialog', { name: 'Protocol mismatch' })).toBeInTheDocument();
});

it('chooses mock mode from the URL or the environment', () => {
  expect(detectMode('', { MODE: 'development' })).toEqual({ scenario: null, speed: 1 });
  expect(detectMode('?mock=reconnect&speed=4', { MODE: 'development' })).toEqual({
    scenario: 'reconnect',
    speed: 4,
  });
  expect(detectMode('', { MODE: 'mock' }).scenario).toBe('two-steaks');
  expect(detectMode('', { MODE: 'production', VITE_MOCK: '1' }).scenario).toBe('two-steaks');
  const demo = { MODE: 'production', VITE_DEMO_MODE: 'true' };
  expect(detectMode('', demo)).toEqual({ scenario: 'two-steaks', speed: 2 });
  expect(detectMode('?mock=reconnect&speed=1', demo)).toEqual({ scenario: 'reconnect', speed: 1 });
});

import { OffsetEstimator } from './clock';
import { formatClock, timerDisplay } from './selectors';

it('takes the minimum offset over a sliding window', () => {
  const clock = new OffsetEstimator(3);
  clock.add(1000, 500); // 500
  clock.add(1000, 900); // 100
  clock.add(1000, 700);
  expect(clock.offset).toBe(100);
  clock.add(1000, 600);
  clock.add(1000, 600);
  clock.add(1000, 600);
  expect(clock.offset).toBe(400);
});

it('formats countdown and overdue per contract §1.5', () => {
  const timer = {
    step_id: 'a',
    duration_ms: 150_000,
    elapsed_ms: 0,
    remaining_ms: 150_000,
    overdue_ms: 0,
    running: true,
    as_of: 0,
  };
  expect(timerDisplay(timer, 0).text).toBe('2:30');
  expect(timerDisplay(timer, 145_000).text).toBe('0:05');
  expect(timerDisplay(timer, 162_000).text).toBe('+0:12');
  expect(timerDisplay({ ...timer, running: false }, 99_000).text).toBe('2:30');
  expect(formatClock(-1)).toBe('0:00');
});

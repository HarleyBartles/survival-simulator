import { expect, test } from 'vitest';
import { formatElapsedTime, scenarioClock } from './clock';

test.each([
  [0, 'Day 1 · 18:00:00'],
  [1, 'Day 1 · 18:00:01'],
  [6 * 60 * 60, 'Day 2 · 00:00:00'],
  [7 * 24 * 60 * 60, 'Day 8 · 18:00:00'],
])('formats elapsed %i seconds against the scenario start', (elapsed, expected) => {
  expect(scenarioClock(18 * 60 * 60, elapsed)).toBe(expected);
});

test.each([
  [1, '0h 0m 1s'],
  [65, '0h 1m 5s'],
  [3661, '1h 1m 1s'],
])('shows all elapsed time units for %i seconds', (elapsed, expected) => {
  expect(formatElapsedTime(elapsed)).toBe(expected);
});

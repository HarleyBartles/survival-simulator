import { expect, test } from 'vitest';
import { scenarioClock } from './clock';

test.each([
  [0, 'Day 1 · 18:00'],
  [6 * 60 * 60, 'Day 2 · 00:00'],
  [7 * 24 * 60 * 60, 'Day 8 · 18:00'],
])('formats elapsed %i seconds against the scenario start', (elapsed, expected) => {
  expect(scenarioClock(18 * 60 * 60, elapsed)).toBe(expected);
});

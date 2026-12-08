// @vitest-environment jsdom
import '@testing-library/jest-dom/vitest';
import {render, screen} from '@testing-library/react';
import {expect, test} from 'vitest';
import {ActivityDetails, NeedDetails} from './components/HotelPlaybackDetails';

test('selected person details show their needs on the simulation scale', () => {
  render(<NeedDetails needs={{hunger: 245, thirst: 80, fatigue: 12, recreation: 34}}/>);

  expect(screen.getByRole('heading', {name: 'Needs'})).toBeInTheDocument();
  expect(screen.getByText('hunger · 245')).toBeInTheDocument();
  expect(screen.getByText('recreation · 34')).toBeInTheDocument();
});

test('offering activity shows its human label, status and finish time', () => {
  render(<ActivityDetails activity={{kind: 'offering', label: 'watch television',
    status: 'active', ends_at: 1800}} startTime={64800}/>);

  expect(screen.getByText('watch television')).toBeInTheDocument();
  expect(screen.getByText(/active · until Day 1 · 18:30:00/)).toBeInTheDocument();
});

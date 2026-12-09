// @vitest-environment jsdom
import '@testing-library/jest-dom/vitest';
import {render, screen} from '@testing-library/react';
import {expect, test} from 'vitest';
import {ActivityDetails, NeedDetails, WorkTaskDetails} from './components/HotelPlaybackDetails';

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

test('selected person details show the task target, lifecycle and recorded progress', () => {
  render(<WorkTaskDetails task={{id: 'clean-bedroom_1-1', type: 'room_cleaning',
    purpose: 'Clean bedroom 1', room_id: 'bedroom_1', status: 'in_progress',
    owner_id: 'person_92', progress_seconds: 900, duration_seconds: 2700,
    waiting_reason: 'Waiting for the room occupant to respond',
    last_outcome: {status: 'claimed', reason: 'scheduled_due'},
    due_at: 54000, review_at: null}}/>);

  expect(screen.getByRole('heading', {name: 'Work task'})).toBeInTheDocument();
  expect(screen.getByText(/in progress · bedroom 1 · 900 \/ 2700 seconds/)).toBeInTheDocument();
  expect(screen.getByText('Waiting for the room occupant to respond')).toBeInTheDocument();
  expect(screen.getByText('Last outcome: claimed · scheduled due')).toBeInTheDocument();
  expect(screen.getByLabelText('Work task progress')).toHaveAttribute('value', '900');
});

test('role duty shows its work location and blocked result', () => {
  render(<WorkTaskDetails task={{id: 'duty-meal-preparation-1', type: 'meal_preparation',
    purpose: 'Prepare an evening batch of meals', location_id: 'kitchen', status: 'blocked',
    owner_id: null, progress_seconds: 0, duration_seconds: 1200, due_at: 900, review_at: null,
    result: {status: 'blocked', reason: 'missing_food'}}}/>);

  expect(screen.getByText(/blocked · kitchen · 0 \/ 1200 seconds/)).toBeInTheDocument();
  expect(screen.getByText('Last outcome: blocked · missing food')).toBeInTheDocument();
});

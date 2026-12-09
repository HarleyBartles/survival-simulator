// @vitest-environment jsdom
import '@testing-library/jest-dom/vitest';
import {render, screen, within} from '@testing-library/react';
import {expect, test, vi} from 'vitest';
import Timeline from './components/Timeline';
import type {SimEvent} from './types';

const names = new Map([
  ['guest-1', 'Ava Guest'], ['receptionist-1', 'Rita Reception'],
  ['manager-1', 'Morgan Manager'], ['worker-1', 'Holly Housekeeper'],
]);

function event(id: string, kind: string, actors: string[], data: Record<string, unknown>): SimEvent {
  return {id, moment: 0, kind, actors, location: 'reception', data};
}

test('timeline explains delivered and forwarded room-cleaning requests by person and room', () => {
  const events = [
    event('event_0001', 'guest_service_request_delivered', ['guest-1', 'receptionist-1'],
      {request_id: 'request-1', requester_id: 'guest-1', recipient_id: 'receptionist-1', room_id: 'bedroom_4'}),
    event('event_0002', 'guest_service_request_forwarded', ['receptionist-1', 'manager-1'],
      {request_id: 'request-1', requester_id: 'guest-1', room_id: 'bedroom_4'}),
  ];

  render(<Timeline events={events} startTimeSeconds={64800} people={names} selectPerson={vi.fn()}/>);

  expect(screen.getByText(/Ava Guest requested room cleaning for bedroom 4\./)).toBeInTheDocument();
  expect(screen.getByText(/Rita Reception forwarded the room-cleaning request for bedroom 4 to Morgan Manager\./)).toBeInTheDocument();
});

test('timeline explains manager offers and worker responses', () => {
  const events = [
    event('event_0003', 'manager_task_created_and_offered', ['manager-1', 'worker-1'],
      {request_id: 'request-1', task_id: 'clean-bedroom_4-1', worker_id: 'worker-1', room_id: 'bedroom_4'}),
    event('event_0004', 'staff_task_offer_accepted', ['worker-1', 'manager-1'],
      {request_id: 'request-1', task_id: 'clean-bedroom_4-1', room_id: 'bedroom_4'}),
  ];

  render(<Timeline events={events} startTimeSeconds={64800} people={names} selectPerson={vi.fn()}/>);

  expect(screen.getByText(/Morgan Manager created a cleaning task for bedroom 4 and offered it to Holly Housekeeper\./)).toBeInTheDocument();
  expect(screen.getByText(/Holly Housekeeper accepted the cleaning task for bedroom 4\./)).toBeInTheDocument();
});

test('timeline renders events without a location', () => {
  const eventWithoutLocation = {...event('event_0005', 'work_task_paused', ['worker-1'], {}),
    location: null} as unknown as SimEvent;

  render(<Timeline events={[eventWithoutLocation]} startTimeSeconds={64800} people={names} selectPerson={vi.fn()}/>);

  expect(screen.getByText('work task paused')).toBeInTheDocument();
  const eventRow = screen.getByText('work task paused').closest('li');
  expect(within(eventRow!).queryByRole('link')).not.toBeInTheDocument();
});

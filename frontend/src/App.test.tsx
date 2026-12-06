// @vitest-environment jsdom
import '@testing-library/jest-dom/vitest';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';
import App from './App';

vi.mock('./components/HotelPlayback', () => ({default: () => null}));

const run = { id: 'run-1', status: 'paused', time: 300, duration: 604800, last_moment: 0,
  summary: { people: 1, uninfected: 1, bitten: 0, turned: 0, inactive: 0, dead: 0, escaped: 0 },
  resources: { food: 10, water_litres: 10, power: true }, error: null, parent: null,
  pause_requested: false, stop_requested: false };

beforeEach(() => {
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    let data: unknown = {};
    let status = 200;
    if (url === '/api/runs/' && !init?.method) data = { runs: [] };
    else if (url === '/api/runs/' && init?.method === 'POST') { data = run; status = 201; }
    else if (url === '/api/runs/run-1/') data = run;
    else if (url === '/api/runs/run-1/locations/') data = { locations: [{ id: 'lobby', kind: 'lobby', occupants: [{id: 'person_1', name: 'Alex', role: 'guest', health: 'healthy', infection: 'uninfected'}, {id: 'person_3', name: 'Morgan', role: 'guest', health: 'healthy', infection: 'uninfected'}] }], connections: [{from: 'lobby', to: 'reception', door: null}] };
    else if (url === '/api/runs/run-1/events/') data = { events: [], next_cursor: null };
    else if (url === '/api/runs/run-1/people/person_1/?before=2') data = { person: { id: 'person_1', name: 'Alex', role: 'guest', location: 'lobby', knowledge: [], history: [], relationships: [], needs: {}, traits: {} }, decisions: [{request_id: '1:person_1', moment_sequence: 1, request: {}, answer: {option_id: 'stay'}}], next_decision_cursor: null };
    else if (url === '/api/runs/run-1/people/person_1/') data = { person: { id: 'person_1', name: 'Alex', role: 'guest', location: 'lobby', knowledge: [], history: [], relationships: [], needs: {}, traits: {} }, decisions: [{request_id: '3:person_1', moment_sequence: 3, request: {}, answer: {option_id: 'stay'}}], next_decision_cursor: 2 };
    else if (url === '/api/runs/run-1/people/person_3/') data = { person: { id: 'person_3', name: 'Morgan', role: 'guest', location: 'lobby', knowledge: [], history: [], relationships: [], needs: {}, traits: {} }, decisions: [], next_decision_cursor: null };
    else if (url === '/api/runs/run-1/announcements/') { status = 409; data = { error: 'The announcement system is unavailable' }; }
    return new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } });
  }));
});

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

test('creates a run and inspects an individual', async () => {
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole('button', { name: 'Create run' }));
  await user.click(await screen.findByRole('button', { name: /Alex/ }));
  expect(await screen.findByRole('heading', { name: 'Alex' })).toBeInTheDocument();
  expect(screen.getByText('guest')).toBeInTheDocument();
  expect(screen.getByText('Connected to: reception')).toBeInTheDocument();
  await user.click(screen.getByRole('button', { name: 'Load earlier decisions' }));
  expect(await screen.findByText(/1:person_1/)).toBeInTheDocument();
});

test('timeline event links select its person and point to its hotel room', async () => {
  const original = vi.mocked(fetch).getMockImplementation()!;
  vi.mocked(fetch).mockImplementation(async (input, init) => {
    if (String(input) === '/api/runs/run-1/events/') return new Response(JSON.stringify({events: [
      {id:'event-1',moment:30,kind:'travel_arrived',actors:['person_1'],location:'lobby',data:{}}
    ],next_cursor:null}), {status:200,headers:{'Content-Type':'application/json'}});
    return original(input, init);
  });
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole('button', {name:'Create run'}));
  expect(await screen.findByRole('link', {name:'lobby'})).toHaveAttribute('href', '#hotel-location-lobby');
  await user.click(await screen.findByRole('button', {name:'View Alex'}));
  expect(await screen.findByRole('heading', {name:'Alex'})).toBeInTheDocument();
});

test('does not replace the selected person when an earlier-history request finishes late', async () => {
  const original = vi.mocked(fetch).getMockImplementation()!;
  const secondRun = {...run, id: 'run-2'};
  let release: ((response: Response) => void) | undefined;
  vi.mocked(fetch).mockImplementation((input, init) => {
    const url = String(input);
    if (url === '/api/runs/run-1/people/person_1/?before=2') return new Promise(resolve => { release = resolve; });
    if (url === '/api/runs/' && !init?.method)
      return Promise.resolve(new Response(JSON.stringify({ runs: [secondRun] }), { status: 200 }));
    if (url === '/api/runs/run-2/') return Promise.resolve(new Response(JSON.stringify(secondRun), { status: 200 }));
    if (url === '/api/runs/run-2/locations/')
      return Promise.resolve(new Response(JSON.stringify({ locations: [{ id: 'lobby', kind: 'lobby', occupants: [{id: 'person_1', name: 'Alex Two', role: 'guest', health: 'healthy', infection: 'uninfected'}] }], connections: [] }), { status: 200 }));
    if (url === '/api/runs/run-2/events/')
      return Promise.resolve(new Response(JSON.stringify({ events: [], next_cursor: null }), { status: 200 }));
    if (url === '/api/runs/run-2/people/person_1/')
      return Promise.resolve(new Response(JSON.stringify({ person: { id: 'person_1', name: 'Alex Two', role: 'guest', location: 'lobby' }, decisions: [], next_decision_cursor: null }), { status: 200 }));
    return original(input, init);
  });
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole('button', { name: 'Create run' }));
  await user.click(await screen.findByRole('button', { name: /Alex/ }));
  await user.click(await screen.findByRole('button', { name: 'Load earlier decisions' }));
  await user.selectOptions(screen.getByLabelText('Previous runs'), 'run-2');
  await user.click(await screen.findByRole('button', { name: /Alex Two/ }));
  expect(await screen.findByRole('heading', { name: 'Alex Two' })).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Resume' })).toBeDisabled();
  if (!release) throw new Error('Earlier-history request was not started');
  release(new Response(JSON.stringify({
    person: { id: 'person_1', name: 'Alex', role: 'guest', location: 'lobby' },
    decisions: [{ request_id: '1:person_1', moment_sequence: 1, request: {}, answer: { option_id: 'stay' } }],
    next_decision_cursor: null,
  }), { status: 200, headers: { 'Content-Type': 'application/json' } }));
  await waitFor(() => expect(screen.getByRole('button', { name: 'Resume' })).toBeEnabled());
  expect(screen.getByRole('heading', { name: 'Alex Two' })).toBeInTheDocument();
  expect(screen.queryByRole('heading', { name: /^Alex$/ })).not.toBeInTheDocument();
  expect(screen.getByText('Decisions (0)')).toBeInTheDocument();
});

test('shows the reason an announcement was rejected', async () => {
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole('button', { name: 'Create run' }));
  await user.type(await screen.findByLabelText('Announcement'), 'Avoid the lobby');
  await user.click(screen.getByRole('button', { name: 'Send announcement' }));
  expect(await screen.findByRole('alert')).toHaveTextContent('The announcement system is unavailable');
});

test('shows a failed decision and sends an explicit retry', async () => {
  const original = vi.mocked(fetch).getMockImplementation()!;
  const failed = {...run, status: 'decision_failed', error: {request_id: '0:person_1', code: 'provider_unavailable', message: 'Provider unavailable', attempts: 3}};
  vi.mocked(fetch).mockImplementation(async (input, init) => {
    const url = String(input);
    if ((url === '/api/runs/' && init?.method === 'POST') || url === '/api/runs/run-1/')
      return new Response(JSON.stringify(failed), {status: 200, headers: {'Content-Type': 'application/json'}});
    if (url === '/api/runs/run-1/retry/' || url === '/api/runs/run-1/resume/')
      return new Response(JSON.stringify({...run, status: 'running'}), {status: 200, headers: {'Content-Type': 'application/json'}});
    return original(input, init);
  });
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole('button', {name: 'Create run'}));
  expect(await screen.findByRole('alert')).toHaveTextContent('Provider unavailable');
  await user.click(screen.getByRole('button', {name: 'Retry'}));
  expect(vi.mocked(fetch).mock.calls.some(([url, init]) => String(url) === '/api/runs/run-1/retry/' && init?.method === 'POST')).toBe(true);
});

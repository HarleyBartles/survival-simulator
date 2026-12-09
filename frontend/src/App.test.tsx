// @vitest-environment jsdom
import '@testing-library/jest-dom/vitest';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';
import App from './App';

vi.mock('./components/HotelPlayback', () => ({default: () => null}));

const worker = { available: true, online: true, compatible: true, required_version: 3,
  supported_snapshot_versions: [1, 2, 3], state: 'idle', last_seen: null, run_id: null };
const run = { id: 'run-1', status: 'paused', version: 4, time: 300, start_time_seconds: 64800, duration: 604800, last_moment: 0,
  summary: { people: 1, uninfected: 1, bitten: 0, turned: 0, inactive: 0, dead: 0, escaped: 0 },
  resources: { food: 10, water_litres: 10, power: true }, error: null, parent: null,
  pause_requested: false, stop_requested: false };

beforeEach(() => {
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    let data: unknown = {};
    let status = 200;
    if (url === '/api/health/') data = {status: 'ok', ready: true, worker};
    else if (url === '/api/roadmap-progress/') data = {plans: [], plan_complete: 0, plan_total: 0, task_complete: 0, task_total: 0};
    else if (url === '/api/runs/' && !init?.method) data = { runs: [] };
    else if (url === '/api/runs/' && init?.method === 'POST') { data = run; status = 201; }
    else if (url === '/api/runs/run-1/') data = run;
    else if (url === '/api/runs/run-1/locations/') data = { locations: [{ id: 'lobby', kind: 'lobby', occupants: [{id: 'person_1', name: 'Alex', role: 'guest', health: 'healthy', infection: 'uninfected'}, {id: 'person_3', name: 'Morgan', role: 'guest', health: 'healthy', infection: 'uninfected'}] }], connections: [{from: 'lobby', to: 'reception', door: null}] };
    else if (url === '/api/runs/run-1/events/') data = { events: [], next_cursor: null };
    else if (url === '/api/runs/run-1/people/person_1/?before=2') data = { person: { id: 'person_1', name: 'Alex', role: 'guest', location: 'lobby', knowledge: [], history: [], relationships: [], needs: {}, traits: {} }, clock: {start_time_seconds: 64800, elapsed_seconds: 300}, decisions: [{request_id: '1:person_1', moment_sequence: 1, request: {}, answer: {option_id: 'stay'}}], next_decision_cursor: null };
    else if (url === '/api/runs/run-1/people/person_1/') data = { person: { id: 'person_1', name: 'Alex', role: 'guest', location: 'lobby', age: 40, gender: 'female', family_role: 'guardian', bedroom: 'bedroom_1', guardians: [], dependents: ['person_2'], knowledge: [], history: [{id: 'bg-1', kind: 'shared_family_memory', provenance: 'generated_background', description: 'They travelled together before the storm.'}], relationships: [], needs: {}, traits: {} }, related_people: [{person_id: 'person_2', name: 'Jordan', role: 'guest', relationship_role: 'child', care_role: 'guardian', trust: 8, importance: 0.5, description: 'close and protective'}], clock: {start_time_seconds: 64800, elapsed_seconds: 300}, decisions: [{request_id: '3:person_1', moment_sequence: 3, request: {}, answer: {option_id: 'stay'}}], next_decision_cursor: 2 };
    else if (url === '/api/runs/run-1/people/person_3/') data = { person: { id: 'person_3', name: 'Morgan', role: 'guest', location: 'lobby', knowledge: [], history: [], relationships: [], needs: {}, traits: {} }, clock: {start_time_seconds: 64800, elapsed_seconds: 300}, decisions: [], next_decision_cursor: null };
    else if (url === '/api/runs/run-1/announcements/') { status = 409; data = { error: 'The announcement system is unavailable' }; }
    return new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } });
  }));
});

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

test('creates a run and inspects an individual', async () => {
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole('button', { name: 'Create run' }));
  expect(screen.getByRole('heading', { name: 'Day 1 · 18:05:00' })).toBeInTheDocument();
  expect(screen.getByText('Elapsed: 0h 5m 0s')).toBeInTheDocument();
  await user.click(await screen.findByRole('button', { name: /Alex/ }));
  expect(await screen.findByRole('heading', { name: 'Alex' })).toBeInTheDocument();
  expect(screen.getByText(/Day 1 · 18:05:00 · elapsed 0h 5m 0s/)).toBeInTheDocument();
  expect(screen.getByText('guest · age 40 · female')).toBeInTheDocument();
  expect(screen.getByText('Assigned room: bedroom 1')).toBeInTheDocument();
  expect(screen.getByText('Before Day 1, 18:00 (1)')).toBeInTheDocument();
  expect(screen.getByText(/Alex → Jordan: child \(guardian\)/)).toBeInTheDocument();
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

test('family travel timeline names willing travelers and children left behind', async () => {
  const original = vi.mocked(fetch).getMockImplementation()!;
  vi.mocked(fetch).mockImplementation(async (input, init) => {
    if (String(input) === '/api/runs/run-1/events/') return new Response(JSON.stringify({events: [
      {id:'family-review',moment:30,kind:'family_guardian_reviewed',actors:['person_1'],location:'bedroom_1',
        data:{choice:'family_travel:proceed_with_willing_members',left_at_origin:['person_3']}},
      {id:'family-start',moment:30,kind:'family_travel_started',actors:['person_1'],location:'bedroom_1',
        data:{destination:'lobby',route:['corridor_1','lobby']}}
    ],next_cursor:null}), {status:200,headers:{'Content-Type':'application/json'}});
    return original(input, init);
  });
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole('button', {name:'Create run'}));
  expect(await screen.findByText(/Staying behind: Morgan\./)).toBeInTheDocument();
  expect(screen.getByText(/Family travel to lobby started with Alex\./)).toBeInTheDocument();
});

test('room access timeline explains requests, refusals, entry and security response', async () => {
  const original = vi.mocked(fetch).getMockImplementation()!;
  vi.mocked(fetch).mockImplementation(async (input, init) => {
    if (String(input) === '/api/runs/run-1/events/') return new Response(JSON.stringify({events: [
      {id:'room-request',moment:30,kind:'room_access_requested',actors:['person_1'],location:'corridor_1',
        data:{room_id:'bedroom_2',purpose:'emergency_shelter',visitor_ids:['person_1'],
          stated_reason:'I saw a violent attack in the corridor'}},
      {id:'room-refusal',moment:60,kind:'room_access_refused',actors:['person_3','person_1'],location:'bedroom_2',
        data:{room_id:'bedroom_2',purpose:'emergency_shelter',visitor_ids:['person_1']}},
      {id:'staff-entry',moment:90,kind:'security_room_entered',actors:['person_3'],location:'bedroom_2',
        data:{room_id:'bedroom_2',purpose:'observed_immediate_threat'}}
    ],next_cursor:null}), {status:200,headers:{'Content-Type':'application/json'}});
    return original(input, init);
  });
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole('button', {name:'Create run'}));
  expect(await screen.findByText(/Alex asked for emergency shelter in bedroom 2/)).toBeInTheDocument();
  expect(screen.getByText(/They reported: I saw a violent attack in the corridor/)).toBeInTheDocument();
  expect(screen.getByText(/Morgan refused Alex entry to bedroom 2/)).toBeInTheDocument();
  expect(screen.getAllByText(/Morgan entered bedroom 2 after observing an immediate threat/)[0]).toBeInTheDocument();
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
      return Promise.resolve(new Response(JSON.stringify({ person: { id: 'person_1', name: 'Alex Two', role: 'guest', location: 'lobby' }, clock: {start_time_seconds: 64800, elapsed_seconds: 0}, decisions: [], next_decision_cursor: null }), { status: 200 }));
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
    clock: {start_time_seconds: 64800, elapsed_seconds: 0},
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

test('explains worker outage and disables starting a ready run', async () => {
  const original = vi.mocked(fetch).getMockImplementation()!;
  vi.mocked(fetch).mockImplementation(async (input, init) => {
    if (String(input) === '/api/health/') return new Response(JSON.stringify({status: 'ok', ready: false,
      worker: {...worker, available: false, online: false, compatible: false, state: 'offline'}}), {status: 200});
    if (String(input) === '/api/runs/') return new Response(JSON.stringify({runs: [{...run, status: 'ready'}]}), {status: 200});
    if (String(input) === '/api/runs/run-1/') return new Response(JSON.stringify({...run, status: 'ready'}), {status: 200});
    return original(input, init);
  });
  const user = userEvent.setup();
  render(<App />);
  expect(await screen.findByText('Simulation worker offline')).toBeInTheDocument();
  await user.selectOptions(screen.getByLabelText('Previous runs'), 'run-1');
  expect(screen.getByRole('button', {name: 'Start'})).toBeDisabled();
  expect(screen.getByText(/Start the worker with/)).toBeInTheDocument();
});

test('disables resume and retry when the worker is offline', async () => {
  const original = vi.mocked(fetch).getMockImplementation()!;
  for (const status of ['paused', 'decision_failed']) {
    const current = {...run, status};
    vi.mocked(fetch).mockImplementation(async (input, init) => {
      if (String(input) === '/api/health/') return new Response(JSON.stringify({status: 'ok', ready: false,
        worker: {...worker, available: false, online: false, compatible: false, state: 'offline'}}), {status: 200});
      if (String(input) === '/api/runs/') return new Response(JSON.stringify({runs: [current]}), {status: 200});
      if (String(input) === '/api/runs/run-1/') return new Response(JSON.stringify(current), {status: 200});
      return original(input, init);
    });
    const view = render(<App />);
    const user = userEvent.setup();
    await screen.findByRole('option', {name: /run-1/});
    await user.selectOptions(screen.getByLabelText('Previous runs'), 'run-1');
    const button = await screen.findByRole('button', {name: status === 'paused' ? 'Resume' : 'Retry'});
    expect(button).toBeDisabled();
    view.unmount();
  }
});

test('explains that an offline worker cannot finish a pending stop request', async () => {
  const original = vi.mocked(fetch).getMockImplementation()!;
  const current = {...run, status: 'running', stop_requested: true};
  vi.mocked(fetch).mockImplementation(async (input, init) => {
    if (String(input) === '/api/health/') return new Response(JSON.stringify({status: 'ok', ready: false,
      worker: {...worker, available: false, online: false, compatible: false, state: 'offline'}}), {status: 200});
    if (String(input) === '/api/runs/') return new Response(JSON.stringify({runs: [current]}), {status: 200});
    if (String(input) === '/api/runs/run-1/') return new Response(JSON.stringify(current), {status: 200});
    return original(input, init);
  });
  const user = userEvent.setup();
  render(<App />);
  await screen.findByRole('option', {name: /run-1/});
  await user.selectOptions(screen.getByLabelText('Previous runs'), 'run-1');
  expect(await screen.findByText(/Worker offline\. The stop request is recorded/)).toBeInTheDocument();
});

test('shows an incompatible worker and prevents creating a mismatched run', async () => {
  vi.mocked(fetch).mockImplementation(async (input, init) => {
    if (String(input) === '/api/health/') return new Response(JSON.stringify({status: 'ok', ready: false,
      worker: {...worker, available: false, compatible: false, state: 'incompatible',
        supported_snapshot_versions: [1, 2]}}), {status: 200});
    if (String(input) === '/api/roadmap-progress/') return new Response(JSON.stringify({
      plans: [], plan_complete: 0, plan_total: 0, task_complete: 0, task_total: 0,
    }), {status: 200});
    if (String(input) === '/api/runs/' && !init?.method) return new Response(JSON.stringify({runs: []}), {status: 200});
    return new Response(JSON.stringify({}), {status: 200});
  });
  render(<App />);

  expect(await screen.findByText('Simulation worker version mismatch')).toBeInTheDocument();
  expect(screen.getByText(/supports snapshot versions 1, 2, while this API creates version 3/)).toBeInTheDocument();
  expect(screen.getByRole('button', {name: 'Create run'})).toBeDisabled();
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

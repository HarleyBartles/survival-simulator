import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState, type ComponentProps } from 'react'
import { afterEach, expect, test, vi } from 'vitest'
import type { PersonDetail, SimulationRun } from '../app/simulationTypes'
import SimulationPage from './SimulationPage'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const person = {
  id: 7,
  name: 'Avery Guest',
  role: 'guest',
  floor: 1,
  location_id: 'lobby',
  location_name: 'Lobby',
  needs: { hunger: 0.2, tiredness: 0.1, danger: 0 },
  intention_label: 'Ask reception',
}

const detail: PersonDetail = {
  id: 7,
  meal_history: [],
  reception_service_history: [],
  known_understanding: [{
    subject_kind: 'service', subject_id: 'front-desk', predicate: 'reported_status',
    value: 'open', status: 'consistent', effective_at: 90,
    evidence: [{ value: 'open', kind: 'notice_observation', source: 'event 12', learned_at: 90, source_event_sequence: 12 }],
  }],
  known_evidence: [],
  pressure_deferrals: {},
  decision_history: [{ id: 123, selected_option: { label: 'Ask for current hours' }, status: 'applied',
    time: 80, reasons: ['The posted hours were unclear'] }],
  activities: [],
  events: [],
  room_visits: [],
  history_has_older: { decision_history: true },
}

const run = {
  id: 42,
  status: 'paused',
  scenario: 'calm_hotel',
  seed: 5,
  bootstrap_ruleset: 'v2',
  provider: 'scripted',
  meal_slot_capacity: 1,
  meal_preparation_seconds: 600,
  meal_eating_seconds: 600,
  guest_room_cleaning_seconds: 600,
  clock: 'Day 1 · 00:01:40',
  day: 1,
  simulation_time: 100,
  revision: 1,
  counts: { people: 1, events: 12, activities: 0, evidence: 1 },
  pending_decisions: [],
  people: [person],
  locations: [],
  connections: [],
  events: [],
  decision_input_signals: [],
  staff_tasks: [],
  meal_service: { unresolved_orders: 0, orders: { served: 0, cancelled: 0 },
    preparations: { preparing: 0 }, seats: [], active_preparations: [] },
  reception_service: { queued: 0, in_service: 0, capacity: 1, service_seconds: 600, requests: {} },
} as unknown as SimulationRun

const pageProps = {
  run,
  createRun: vi.fn(async () => {}),
  busy: false,
  provider: 'scripted',
  providerBlocked: false,
  runProviderDefinition: undefined,
  playing: false,
  setPlaying: vi.fn(),
  pendingCount: 0,
  resolve: vi.fn(async () => {}),
  advance: vi.fn(async () => {}),
  transitionRun: vi.fn(async () => {}),
  commandProgress: null as 'queued' | 'running' | null,
  respondToRoomVisit: vi.fn(async () => {}),
  error: '',
  setError: vi.fn(),
  freshClaimedDecisions: [],
  canApplySavedAnswers: false,
  retryableDecisionCount: 0,
  decisions: [],
  activities: 0,
  floor: 1,
  setFloor: vi.fn(),
  selectPerson: vi.fn(),
  selectedId: 7,
  selectedPerson: person,
  closePerson: vi.fn(),
  eventPlaybackActive: false,
  playbackEvents: [],
  timelineEvents: [],
  selectedPlaybackEvent: undefined,
  playbackCursorIndex: 0,
  playbackAtStart: true,
  playbackAtEnd: true,
  capturePlaybackWindow: vi.fn(),
  stepEventPlayback: vi.fn(),
  toggleEventPlayback: vi.fn(),
  hasOlderEvents: false,
  currentEventHistory: { runId: 42, events: [], limit: 50, hasOlder: false, loading: false },
  loadOlderEvents: vi.fn(async () => {}),
} satisfies Omit<ComponentProps<typeof SimulationPage>, 'selectedPersonDetail' | 'updatePersonDetail'>

function PersonDetailHarness(props: typeof pageProps) {
  const [currentDetail, setCurrentDetail] = useState<PersonDetail | null>(detail)
  return <SimulationPage {...props} selectedPersonDetail={currentDetail} updatePersonDetail={setCurrentDetail} />
}

function GuestCheckInHarness({ state }: {
  state: NonNullable<PersonDetail['guest_check_in']>
}) {
  const [currentDetail, setCurrentDetail] = useState<PersonDetail | null>({ ...detail, guest_check_in: state })
  const v3Run = { ...run, execution_version: 'v3' } as SimulationRun
  return <SimulationPage {...pageProps} run={v3Run} selectedPersonDetail={currentDetail}
    updatePersonDetail={setCurrentDetail} />
}

test('person panel shows the selected guest check-in phase and boundary', () => {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={queryClient}>
    <GuestCheckInHarness state={{ status: 'waiting', wait_deadline: 900 }} />
  </QueryClientProvider>)

  expect(screen.getByText('Arrival and check-in')).toBeInTheDocument()
  expect(screen.getByText('Waiting for reception')).toBeInTheDocument()
  expect(screen.getByText('Patience deadline · Day 1 · 00:15:00')).toBeInTheDocument()
})

test('paused check-in does not display its expired patience deadline as a live boundary', () => {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={queryClient}>
    <GuestCheckInHarness state={{ status: 'paused' }} />
  </QueryClientProvider>)

  expect(screen.getByText('Check-in paused')).toBeInTheDocument()
  expect(screen.queryByText(/Boundary ·/)).not.toBeInTheDocument()
})

test('person panel reports the active water journey deadline and source', () => {
  const waterPerson = {
    ...person,
    water_journey: {
      id: 17, status: 'drinking', source_location_code: 'room-001',
      started_at: 100, deadline_at: 105, remaining_seconds: 5,
    },
  }

  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={queryClient}>
    <PersonDetailHarness {...pageProps} selectedPerson={waterPerson} />
  </QueryClientProvider>)

  expect(screen.getByText('Water journey')).toBeInTheDocument()
  expect(screen.getByText('drinking')).toBeInTheDocument()
  expect(screen.getByText('Water source · room-001')).toBeInTheDocument()
  expect(screen.getByText('5s remaining')).toBeInTheDocument()
})

test('person history shows the receptionist and fact in a delivered meal-hours answer', () => {
  const communicationDetail: PersonDetail = {
    ...detail,
    meal_schedule_communications: [{
      sender_code: 'receptionist-001',
      sender_name: 'Jordan Lee',
      recipient_code: 'guest-001',
      communicated_at: 64800,
      source_event_sequence: 17,
      meal_service_windows: {
        breakfast: { start_seconds: 25200, end_seconds: 32400 },
        lunch: { start_seconds: 43200, end_seconds: 50400 },
        dinner: { start_seconds: 64800, end_seconds: 79200 },
      },
    }],
  }
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={queryClient}>
    <SimulationPage {...pageProps} selectedPersonDetail={communicationDetail}
      updatePersonDetail={vi.fn()} />
  </QueryClientProvider>)

  expect(screen.getByText('Communicated meal hours')).toBeInTheDocument()
  expect(screen.getByText('Communicated by Jordan Lee')).toBeInTheDocument()
  expect(screen.getByText('Breakfast 07:00 to 09:00 · Lunch 12:00 to 14:00 · Dinner 18:00 to 22:00'))
    .toBeInTheDocument()
  expect(screen.getByText('Communicated Day 1 18:00:00 · source event 17')).toBeInTheDocument()
})

test('person panel shows travel and waiting status for a v3 meal service wait', () => {
  const waitingDetail: PersonDetail = {
    ...detail,
    meal_service_wait: {
      id: 9, status: 'waiting', started_at: 39600, deadline_at: 43200,
      service_open_at: 43200, remaining_seconds: 300,
    },
  }
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={queryClient}>
    <SimulationPage {...pageProps} selectedPersonDetail={waitingDetail}
      updatePersonDetail={vi.fn()} />
  </QueryClientProvider>)

  expect(screen.getByText('Meal service journey')).toBeTruthy()
  expect(screen.getByText('Waiting for meal service to open')).toBeTruthy()
  expect(screen.getByText('At the restaurant · no meal has been ordered')).toBeTruthy()
})

test('a v3 person choice is resolved before the next SimPy boundary', async () => {
  const user = userEvent.setup()
  const resolve = vi.fn(async () => {})
  const advance = vi.fn(async () => {})
  const v3Run = { ...run, execution_version: 'v3', available_person_choice: true } as SimulationRun
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })

  render(<QueryClientProvider client={queryClient}>
    <PersonDetailHarness {...pageProps} run={v3Run} resolve={resolve} advance={advance} />
  </QueryClientProvider>)

  await user.click(screen.getByRole('button', { name: 'Resolve next person choice' }))

  expect(resolve).toHaveBeenCalledOnce()
  expect(advance).not.toHaveBeenCalled()
})

test('a paused v3 Run exposes durable resume and disables auto-advance', async () => {
  const user = userEvent.setup()
  const transitionRun = vi.fn(async () => {})
  const v3Run = { ...run, execution_version: 'v3', status: 'paused',
    worker_lease: { status: 'unclaimed', heartbeat_at: null, expires_at: null } } as SimulationRun
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })

  render(<QueryClientProvider client={queryClient}>
    <PersonDetailHarness {...pageProps} run={v3Run} transitionRun={transitionRun} commandProgress="queued" />
  </QueryClientProvider>)

  expect(screen.getByRole('button', { name: 'Resume Run' })).toBeEnabled()
  expect(screen.getByText('worker lease unclaimed')).toBeInTheDocument()
  expect(screen.getByText('lifecycle command queued')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: /Auto-advance simulation/ })).toBeDisabled()
  await user.click(screen.getByRole('button', { name: 'Resume Run' }))
  expect(transitionRun).toHaveBeenCalledOnce()
})

test('an ended observation window labels the explicit clear-and-continue action', () => {
  const v3Run = { ...run, execution_version: 'v3', status: 'paused',
    observation_window_ended: true } as SimulationRun
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })

  render(<QueryClientProvider client={queryClient}>
    <PersonDetailHarness {...pageProps} run={v3Run} />
  </QueryClientProvider>)

  expect(screen.getByRole('button', { name: 'Continue without observation end' })).toBeEnabled()
})

test('historical run snapshots keep the simulation controls read only', () => {
  const v2Person = {
    ...person,
    room_visit: {
      id: '19', visit_id: 19, person_id: 71, room: 'Guest room 1',
      status: 'access_pending', role: 'occupant', response: 'pending',
      requested_at: 110, deadline_at: 410, requester_name: 'Housekeeper 1',
    },
  }
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={queryClient}>
    <PersonDetailHarness {...pageProps} run={{ ...run, execution_version: 'v2' }}
      selectedPerson={v2Person} />
  </QueryClientProvider>)

  expect(screen.getByRole('button', { name: /Auto-advance simulation/ })).toBeDisabled()
  expect(screen.getByRole('button', { name: 'Next boundary →' })).toBeDisabled()
  expect(screen.queryByRole('button', { name: 'Allow entry' })).not.toBeInTheDocument()
  expect(screen.getByText('This historical housekeeping request is read only.')).toBeVisible()
})

test('an occupant can answer the visible v3 housekeeping request from the person panel', async () => {
  const user = userEvent.setup()
  const respondToRoomVisit = vi.fn(async () => {})
  const v3Person = {
    ...person,
    room_visit: {
      id: '19', visit_id: 19, person_id: 71, room: 'Guest room 1',
      status: 'access_pending', role: 'occupant', response: 'pending',
      requested_at: 110, deadline_at: 410, requester_name: 'Housekeeper 1',
    },
  }
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={queryClient}>
    <SimulationPage {...pageProps} run={{ ...run, execution_version: 'v3' }} selectedPerson={v3Person}
      selectedPersonDetail={{ ...detail, room_visit: v3Person.room_visit }}
      updatePersonDetail={vi.fn()} respondToRoomVisit={respondToRoomVisit} />
  </QueryClientProvider>)

  await user.click(screen.getByRole('button', { name: 'Allow entry' }))

  expect(respondToRoomVisit).toHaveBeenCalledWith(19, 71, 'allow')
  queryClient.clear()
})

test('a guest sees the D1 response path while a cleaner is in the room', async () => {
  const v3Person = {
    ...person,
    room_visit: {
      id: '19', visit_id: 19, person_id: 71, room: 'Guest room 1',
      status: 'cleaning', role: 'occupant', response: 'cleaning',
      requested_at: 110, deadline_at: 140, requester_name: 'Housekeeper 1',
    },
  }
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={queryClient}>
    <PersonDetailHarness {...pageProps} selectedPerson={v3Person} />
  </QueryClientProvider>)

  expect(screen.getByText(/Your guest's next person choice can ask the housekeeper to leave or let them finish/)).toBeVisible()
  expect(screen.getByText(/Use Resolve next person choice to apply it/)).toBeVisible()
  expect(screen.queryByRole('button', { name: 'Ask housekeeper to leave' })).not.toBeInTheDocument()
  queryClient.clear()
})

test('person history renders understanding and appends older decisions through the existing page-owned request', async () => {
  const user = userEvent.setup()
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    expect(String(input)).toBe('/api/runs/42/people/7/history/decisions/?limit=50&before_id=123')
    return new Response(JSON.stringify({ records: [{ id: 122, selected_option: { label: 'Read the posted hours' },
      status: 'applied', time: 70, reasons: ['The board listed the opening time'] }], has_older: false }),
    { status: 200, headers: { 'Content-Type': 'application/json' } })
  })
  vi.stubGlobal('fetch', fetchMock)

  render(<QueryClientProvider client={queryClient}><PersonDetailHarness {...pageProps} /></QueryClientProvider>)

  expect(screen.getByRole('heading', { name: 'Current understanding' })).toBeVisible()
  expect(screen.getByText('front-desk · reported status')).toBeVisible()
  expect(screen.getByText(/open · notice_observation by event 12/)).toBeVisible()
  expect(screen.getByText('Ask for current hours')).toBeVisible()

  await user.click(screen.getByRole('button', { name: 'Load older decisions' }))

  await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1))
  expect(await screen.findByText('Read the posted hours')).toBeVisible()
  expect(screen.getByText('Ask for current hours')).toBeVisible()
  await act(async () => { await queryClient.cancelQueries() })
  queryClient.clear()
})

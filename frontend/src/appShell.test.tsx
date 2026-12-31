import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, useLocation } from 'react-router'
import { expect, test, vi } from 'vitest'
import App from './App'
import type { SimulationRun } from './app/simulationTypes'

const run: SimulationRun = {
  id: 42,
  execution_version: 'v3',
  status: 'running',
  scenario: 'storm_hotel',
  seed: 1,
  bootstrap_ruleset: 'v1',
  provider: 'jev',
  meal_slot_capacity: 4,
  meal_preparation_seconds: 300,
  meal_eating_seconds: 600,
  guest_room_cleaning_seconds: 600,
  clock: '18:00:00',
  day: 1,
  simulation_time: 64800,
  revision: 1,
  counts: { people: 0, events: 0, activities: 0, evidence: 0 },
  pending_decisions: [],
  people: [],
  locations: [],
  connections: [],
  events: [],
  staff_tasks: [],
  decision_input_signals: [],
}

function jsonResponse(value: unknown) {
  return new Response(JSON.stringify(value), { status: 200, headers: { 'Content-Type': 'application/json' } })
}

function dashboardSnapshot() {
  const source = { available: true, freshness: null, warnings: [] }
  return {
    generated_at: 'now',
    roadmap: { ...source, source: 'Fetched origin/main', revision: null, stages: [], status_counts: {}, cross_stage_work: [], unassigned_work: [], cross_stage_queue: [], unassigned_queue: [] },
    work_slices: { ...source, status_counts: {}, items: [], cross_stage_items: [] },
    sessions: { ...source, summary: '0 sessions', status_counts: {}, items: [] },
    manager_queue: { ...source, status_counts: {}, items: [], unassigned: [], completed: [] },
    design_questions: { ...source, items: [] },
    sources: { roadmap_revision: null, generated_at: 'now', work_slices_modified_at: null, sessions_roster_modified_at: null, manager_queue_modified_at: null, design_questions_modified_at: null },
  }
}

function RouteProbe() {
  const location = useLocation()
  return <output aria-label="Current route">{location.pathname}</output>
}

test('simulation shell and its single playback loop survive dashboard navigation', async () => {
  let currentRun = { ...run }
  let advanceCalls = 0
  const calls: Array<{ url: string; method: string }> = []
  const createBodies: Array<Record<string, unknown>> = []
  const settingBodies: Array<Record<string, unknown>> = []
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const method = init?.method || 'GET'
    calls.push({ url, method })
    if (url === '/api/runs/v3/' && method === 'POST') {
      const body = JSON.parse(String(init?.body)) as Record<string, unknown>
      createBodies.push(body)
      currentRun = { ...run, id: 43, status: 'ready' }
      return jsonResponse(currentRun)
    }
    if (url === '/api/runs/43/sandbox-settings/' && method === 'POST') {
      const body = JSON.parse(String(init?.body)) as Record<string, unknown>
      settingBodies.push(body)
      currentRun = { ...currentRun, guest_room_cleaning_seconds: Number(body.guest_room_cleaning_seconds) }
      return jsonResponse(currentRun)
    }
    if (url === '/api/runs/' && method === 'GET') return jsonResponse({ runs: [
      { id: 42, clock: run.clock, status: run.status },
      ...(currentRun.id === 43 ? [{ id: 43, clock: currentRun.clock, status: currentRun.status }] : []),
    ] })
    if (url === '/api/runs/42/' && method === 'GET') return jsonResponse(currentRun)
    if (url === '/api/runs/v3/setup/') return jsonResponse({
      schema_version: 3,
      scenario: { code: 'first_hotel', label: 'First hotel', version: '6' },
      start: { start_time: 64_800, guest_count: 12, cook_count: 4, housekeeper_count: 2, receptionist_count: 3 },
      arrival_policy: {
        seconds_after_start_by_guest_code: { 'guest-001': 1800, 'guest-002': 2700 },
        arrivals_by_guest_count: { '1': 0, '4': 2, '12': 2 },
      },
      guest_count_options: [1, 4, 12],
      settings: {
        meal_preparation_seconds: { default: 300, min: 1, max: 32767 },
        meal_eating_seconds: { default: 600, min: 1, max: 32767 },
        meal_slot_capacity: { default: 3, options: [1, 2, 3, 4, 6] },
        room_cleaning_seconds: { default: 600, options: [300, 600, 900] },
          restaurant_tables: { default: 8, default_by_guest_count: { '1': 1, '4': 2, '12': 6 } },
          meal_service_windows: {
            breakfast: { start_seconds: 25_200, end_seconds: 32_400 },
            lunch: { start_seconds: 43_200, end_seconds: 50_400 },
            dinner: { start_seconds: 64_800, end_seconds: 79_200 },
          },
      },
    })
    if (url === '/api/decision-providers/') return jsonResponse({ default_provider: 'jev', providers: [
      { code: 'scripted', label: 'Scripted', status: 'ready', action: 'Deterministic local decisions are available.', default: false },
      { code: 'system_one', label: 'Local System One', status: 'not_loaded', action: 'Start a run to load the local model.',
        default: false, version: null, model: 'd1:3b-v2-32768', expected_context_tokens: 32768,
        output_reserve_tokens: 1, fallback_ready: false },
      { code: 'jev', label: 'Jev', status: 'ready', action: 'Hosted fallback credentials are configured.', default: true },
    ] })
    if (url === '/api/runs/42/advance/' && method === 'POST') {
      advanceCalls += 1
      return jsonResponse({ command_id: `advance-${advanceCalls}`, status: 'queued', created: true })
    }
    const advanceCommand = url.match(/^\/api\/runs\/42\/commands\/(advance-\d+)\/$/)
    if (advanceCommand && method === 'GET') {
      currentRun = { ...currentRun, simulation_time: currentRun.simulation_time + 1,
        revision: currentRun.revision + 1, clock: '18:00:01' }
      return jsonResponse({ command_id: advanceCommand[1], status: 'complete', result: {}, error_code: null })
    }
    if (url === '/api/manager-dashboard/') return jsonResponse(dashboardSnapshot())
    throw new Error(`Unexpected request: ${method} ${url}`)
  }))

  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const user = userEvent.setup()
  const view = render(<QueryClientProvider client={queryClient}><MemoryRouter initialEntries={['/']}>
    <RouteProbe /><App />
  </MemoryRouter></QueryClientProvider>)
  try {
    expect(screen.getByLabelText('Current route')).toHaveTextContent('/simulation')
    await screen.findByRole('option', { name: /Run 42/ })
    await waitFor(() => {
      expect(screen.getByRole('combobox', { name: /PROVIDER FOR NEW RUNS/ })).toBeEnabled()
      expect(within(screen.getByRole('combobox', { name: /PROVIDER FOR NEW RUNS/ })).getByRole('option', { name: 'Scripted' })).toBeInTheDocument()
      expect(within(screen.getByRole('combobox', { name: /PROVIDER FOR NEW RUNS/ })).getByRole('option', { name: /Local System One/ })).toBeInTheDocument()
      expect(screen.getByLabelText('Run start')).toHaveValue('First hotel · 18:00')
      expect(screen.getByRole('combobox', { name: /GUESTS/ })).toBeEnabled()
      expect(screen.getByRole('spinbutton', { name: /PREP SECONDS/ })).toHaveValue(300)
      expect(screen.getByRole('spinbutton', { name: /EAT SECONDS/ })).toHaveValue(600)
      expect(screen.getByRole('combobox', { name: /COOK SLOTS/ })).toHaveValue('3')
      expect(within(screen.getByRole('combobox', { name: /ROOM CLEANING TIME/ })).getAllByRole('option')).toHaveLength(3)
    })
    await user.selectOptions(screen.getByRole('combobox', { name: /GUESTS/ }), '4')
    await user.type(screen.getByRole('spinbutton', { name: /SEED/ }), '7315')
    await user.clear(screen.getByRole('spinbutton', { name: /PREP SECONDS/ }))
    await user.type(screen.getByRole('spinbutton', { name: /PREP SECONDS/ }), '600')
    await user.clear(screen.getByRole('spinbutton', { name: /EAT SECONDS/ }))
    await user.type(screen.getByRole('spinbutton', { name: /EAT SECONDS/ }), '720')
    await user.selectOptions(screen.getByRole('combobox', { name: /COOK SLOTS/ }), '6')
    await user.selectOptions(screen.getByLabelText('RUN'), '42')
    expect(await screen.findByRole('heading', { name: 'First hotel' })).toBeVisible()
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval', 'Date'] })
    fireEvent.click(screen.getByRole('button', { name: /Auto-advance simulation/ }))
    await user.click(screen.getByRole('link', { name: 'Dashboard' }))
    expect(await screen.findByRole('heading', { name: 'Roadmap stages' })).toBeVisible()
    expect(screen.getByLabelText('Current route')).toHaveTextContent('/dashboard/stages/')
    await act(async () => { await vi.advanceTimersByTimeAsync(650) })
    expect(advanceCalls).toBe(1)
    await user.click(screen.getByRole('link', { name: 'Simulation' }))
    await act(async () => { await vi.advanceTimersByTimeAsync(650) })
    expect(await screen.findByRole('heading', { name: 'First hotel' })).toBeVisible()
    expect(screen.getByRole('combobox', { name: 'RUN' })).toHaveValue('42')
    expect(calls.filter((call) => call.url.endsWith('/advance/'))).toHaveLength(2)
    expect(calls.filter((call) => call.url.startsWith('/api/manager-dashboard/') && call.method !== 'GET')).toHaveLength(0)
    expect(screen.queryByRole('combobox', { name: /Sandbox setting: guest room cleaning duration/ })).toBeNull()
    const cleaningDurationSelect = screen.getByRole('combobox', { name: /ROOM CLEANING TIME/ })
    await waitFor(() => {
      expect(cleaningDurationSelect).toBeEnabled()
      expect(within(cleaningDurationSelect).getByRole('option', { name: '15 min/room' })).toHaveValue('900')
    })
    await user.selectOptions(cleaningDurationSelect, '900')
    expect(cleaningDurationSelect).toHaveValue('900')
    await user.click(screen.getByRole('button', { name: /New simulation/ }))
    expect(await screen.findByRole('option', { name: /Run 43/ })).toBeInTheDocument()
    expect(createBodies[0]).toEqual({
      start: { guest_count: 4 },
      settings: { meal_preparation_seconds: 600, meal_eating_seconds: 720,
        meal_slot_capacity: 6, room_cleaning_seconds: 900, seed: 7315 },
    })
    expect(settingBodies).toEqual([])
    view.unmount()
    const directClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const directView = render(<QueryClientProvider client={directClient}><MemoryRouter initialEntries={['/dashboard']}>
      <RouteProbe /><App />
    </MemoryRouter></QueryClientProvider>)
    expect(await screen.findByRole('heading', { name: 'Roadmap stages' })).toBeVisible()
    expect(screen.getByLabelText('Current route')).toHaveTextContent('/dashboard/stages/')
    directView.unmount()
    directClient.clear()
  } finally {
    view.unmount()
    queryClient.clear()
    vi.useRealTimers()
    vi.unstubAllGlobals()
  }
}, 15_000)

test('manager dashboard renders its valid snapshot while preserving the simulation schema error', async () => {
  const databaseError = 'The database schema could not be checked. Verify the database and migrations, then restart the backend.'
  const dashboard = { ...dashboardSnapshot(), manager_queue: {
    ...dashboardSnapshot().manager_queue,
    completed: [{ work_item: 'Refresh the RunRuntime JIT', verified_at: '2026-12-17T09:30:00Z' }],
  } }
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
    if (String(input) === '/api/manager-dashboard/') return jsonResponse(dashboard)
    return new Response(JSON.stringify({ error: 'schema_status_unavailable', message: databaseError }), { status: 503 })
  }))
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })
  const user = userEvent.setup()
  const view = render(<QueryClientProvider client={queryClient}><MemoryRouter initialEntries={['/dashboard']}>
    <RouteProbe /><App />
  </MemoryRouter></QueryClientProvider>)
  try {
    expect(await screen.findByRole('heading', { name: 'Roadmap stages' })).toBeVisible()
    await user.click(screen.getByRole('link', { name: 'Sessions' }))
    await user.click(screen.getByText('Completed manager work (1)'))
    expect(screen.getByText('Refresh the RunRuntime JIT')).toBeVisible()
    expect(screen.getAllByRole('alert').some((alert) => alert.textContent?.includes(databaseError))).toBe(true)
    expect(screen.queryByText('The manager dashboard returned an invalid response.')).not.toBeInTheDocument()
  } finally {
    view.unmount()
    queryClient.clear()
    vi.unstubAllGlobals()
  }
})

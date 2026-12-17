import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { expect, test, vi } from 'vitest'
import App from './App'
import type { SimulationRun } from './app/simulationTypes'

const run: SimulationRun = {
  id: 42,
  status: 'running',
  scenario: 'storm_hotel',
  seed: 1,
  bootstrap_ruleset: 'v1',
  provider: 'jev',
  meal_slot_capacity: 4,
  meal_preparation_seconds: 900,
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
    if (url === '/api/runs/' && method === 'POST') {
      const body = JSON.parse(String(init?.body)) as Record<string, unknown>
      createBodies.push(body)
      currentRun = { ...run, id: 43, status: 'ready', guest_room_cleaning_seconds: Number(body.guest_room_cleaning_seconds) }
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
    if (url === '/api/scenario-configuration/') return jsonResponse({
      scenarios: [{ code: 'storm_hotel', default: true }], default_meal_slot_capacity: 4,
      default_meal_preparation_seconds: 900, meal_slot_capacity_values: [4], meal_preparation_duration_seconds: [900],
      default_guest_room_cleaning_seconds: 600, guest_room_cleaning_duration_seconds: [300, 600, 900],
      default_reception_service_capacity: 1, reception_service_capacity_values: [1, 2],
    })
    if (url === '/api/decision-providers/') return jsonResponse({ default_provider: 'jev', providers: [{
      code: 'jev', id: 'jev', label: 'Jev', readiness: 'ready', supported: true, status: 'ready', default: true,
    }] })
    if (url === '/api/runs/42/advance/' && method === 'POST') {
      advanceCalls += 1
      currentRun = { ...currentRun, simulation_time: currentRun.simulation_time + 1, revision: currentRun.revision + 1, clock: '18:00:01' }
      return jsonResponse({})
    }
    if (url === '/api/manager-dashboard/') return jsonResponse({
      generated_at: 'now',
      roadmap: { available: true, stages: [], status_counts: {}, warnings: [] },
      work_slices: { available: true, status_counts: {}, warnings: [] },
      sessions: { available: true, items: [], warnings: [] },
      manager_queue: { available: true, items: [], completed: [], status_counts: {}, warnings: [] },
      design_questions: { available: true, items: [], warnings: [] },
      sources: {},
    })
    throw new Error(`Unexpected request: ${method} ${url}`)
  }))

  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const user = userEvent.setup()
  const view = render(<QueryClientProvider client={queryClient}><MemoryRouter initialEntries={['/']}><App /></MemoryRouter></QueryClientProvider>)
  try {
    await screen.findByRole('option', { name: /Run 42/ })
    await user.selectOptions(screen.getByLabelText('RUN'), '42')
    expect(await screen.findByRole('heading', { name: 'Storm shelter' })).toBeVisible()
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval', 'Date'] })
    fireEvent.click(screen.getByRole('button', { name: /Auto-advance simulation/ }))
    await user.click(screen.getByRole('link', { name: 'Dashboard' }))
    expect(await screen.findByRole('heading', { name: 'Roadmap stages' })).toBeVisible()
    await act(async () => { await vi.advanceTimersByTimeAsync(650) })
    expect(advanceCalls).toBe(1)
    await user.click(screen.getByRole('link', { name: 'Simulation' }))
    await act(async () => { await vi.advanceTimersByTimeAsync(650) })
    expect(await screen.findByRole('heading', { name: 'Storm shelter' })).toBeVisible()
    expect(screen.getByRole('combobox', { name: 'RUN' })).toHaveValue('42')
    expect(calls.filter((call) => call.url.endsWith('/advance/'))).toHaveLength(2)
    expect(calls.filter((call) => call.url.startsWith('/api/manager-dashboard/') && call.method !== 'GET')).toHaveLength(0)
    const cleaningDurationSelect = screen.getByRole('combobox', { name: /ROOM CLEANING TIME/ })
    await waitFor(() => {
      expect(cleaningDurationSelect).toBeEnabled()
      expect(within(cleaningDurationSelect).getByRole('option', { name: '15 min/room' })).toHaveValue('900')
    })
    await user.selectOptions(cleaningDurationSelect, '900')
    expect(cleaningDurationSelect).toHaveValue('900')
    await user.click(screen.getByRole('button', { name: /New simulation/ }))
    expect(await screen.findByRole('option', { name: /Run 43/ })).toBeInTheDocument()
    expect(createBodies[0].guest_room_cleaning_seconds).toBe(900)
    await user.selectOptions(screen.getByRole('combobox', {
      name: /Sandbox setting: guest room cleaning duration/,
    }), '300')
    expect(settingBodies).toEqual([{ guest_room_cleaning_seconds: 300 }])
    view.unmount()
    const directClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const directView = render(<QueryClientProvider client={directClient}><MemoryRouter initialEntries={['/dashboard']}><App /></MemoryRouter></QueryClientProvider>)
    expect(await screen.findByRole('heading', { name: 'Roadmap stages' })).toBeVisible()
    directView.unmount()
    directClient.clear()
  } finally {
    view.unmount()
    queryClient.clear()
    vi.useRealTimers()
    vi.unstubAllGlobals()
  }
})

test('manager dashboard renders its valid snapshot while preserving the simulation schema error', async () => {
  const databaseError = 'The database schema could not be checked. Verify the database and migrations, then restart the backend.'
  const dashboard = {
    generated_at: '2026-12-17T10:00:00Z',
    roadmap: { available: true, stages: [], warnings: [] },
    work_slices: { available: true, warnings: [] },
    sessions: { available: true, items: [], warnings: [] },
    manager_queue: { available: true, items: [], completed: [
      { work_item: 'Refresh the RunRuntime JIT', verified_at: '2026-12-17T09:30:00Z' },
    ], warnings: [] },
    design_questions: { available: true, items: [], warnings: [] },
    sources: {},
  }
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
    if (String(input) === '/api/manager-dashboard/') return jsonResponse(dashboard)
    return new Response(JSON.stringify({ error: 'schema_status_unavailable', message: databaseError }), { status: 503 })
  }))
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })
  const user = userEvent.setup()
  const view = render(<QueryClientProvider client={queryClient}><MemoryRouter initialEntries={['/dashboard']}><App /></MemoryRouter></QueryClientProvider>)
  try {
    expect(await screen.findByRole('heading', { name: 'Roadmap stages' })).toBeVisible()
    await user.click(screen.getByRole('button', { name: 'Sessions' }))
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

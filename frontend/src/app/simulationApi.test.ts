import { afterEach, expect, test, vi } from 'vitest'
import { getEventHistoryPage, getPersonDetail, getPersonHistoryPage, getRun, getScenarioConfiguration,
  advanceRun, createRun, listDecisionProviders, listRuns, requestJson,
  respondToHousekeeping, stopHousekeeping } from './simulationApi'

afterEach(() => {
  vi.unstubAllGlobals()
  localStorage.clear()
})

function jsonResponse(value: unknown): Response {
  return new Response(JSON.stringify(value), { status: 200, headers: { 'Content-Type': 'application/json' } })
}

test('advance waits for its durable Run command receipt before resolving', async () => {
  const fetchMock = vi.fn()
    .mockResolvedValueOnce(jsonResponse({ command_id: 'c-1', status: 'queued', created: true }))
    .mockResolvedValueOnce(jsonResponse({ command_id: 'c-1', status: 'complete', result: { no_future_work: true }, error_code: null }))
  vi.stubGlobal('fetch', fetchMock)
  vi.stubGlobal('crypto', { randomUUID: () => 'idempotency-1' })

  await expect(advanceRun(17)).resolves.toEqual({ no_future_work: true })
  expect(fetchMock).toHaveBeenNthCalledWith(1, '/api/runs/17/advance/', expect.objectContaining({
    method: 'POST', headers: expect.objectContaining({ 'Idempotency-Key': 'idempotency-1' }),
  }))
  expect(fetchMock).toHaveBeenNthCalledWith(2, '/api/runs/17/commands/c-1/', expect.any(Object))
})

test('housekeeping response is sent as an idempotent fenced resolve command', async () => {
  const fetchMock = vi.fn()
    .mockResolvedValueOnce(jsonResponse({ command_id: 'h-1', status: 'queued', created: true }))
    .mockResolvedValueOnce(jsonResponse({ command_id: 'h-1', status: 'complete',
      result: { visit_status: 'cleaning' }, error_code: null }))
  vi.stubGlobal('fetch', fetchMock)
  vi.stubGlobal('crypto', { randomUUID: () => 'housekeeping-idempotency' })

  await expect(respondToHousekeeping(51, 19, 71, 'allow')).resolves.toEqual({ visit_status: 'cleaning' })

  expect(fetchMock).toHaveBeenNthCalledWith(1, '/api/runs/51/resolve/', expect.objectContaining({
    method: 'POST',
    body: JSON.stringify({ action: 'housekeeping_consent', visit_id: 19, person_id: 71, response: 'allow' }),
    headers: expect.objectContaining({ 'Idempotency-Key': 'housekeeping-idempotency' }),
  }))
})

test('guest stop request keeps its visit-scoped idempotency key', async () => {
  const fetchMock = vi.fn()
    .mockResolvedValueOnce(jsonResponse({ command_id: 'h-2', status: 'queued', created: true }))
    .mockResolvedValueOnce(jsonResponse({ command_id: 'h-2', status: 'complete',
      result: { visit_status: 'exiting' }, error_code: null }))
  vi.stubGlobal('fetch', fetchMock)
  vi.stubGlobal('crypto', { randomUUID: () => 'stop-idempotency' })

  await expect(stopHousekeeping(51, 19, 71)).resolves.toEqual({ visit_status: 'exiting' })

  expect(fetchMock).toHaveBeenNthCalledWith(1, '/api/runs/51/resolve/', expect.objectContaining({
    method: 'POST',
    body: JSON.stringify({ action: 'housekeeping_stop', visit_id: 19, person_id: 71 }),
    headers: expect.objectContaining({ 'Idempotency-Key': 'stop-idempotency' }),
  }))
})

test('advance surfaces a failed durable Run command instead of reporting success', async () => {
  vi.stubGlobal('fetch', vi.fn()
    .mockResolvedValueOnce(jsonResponse({ command_id: 'c-2', status: 'queued', created: true }))
    .mockResolvedValueOnce(jsonResponse({ command_id: 'c-2', status: 'failed', result: null, error_code: 'stale_owner' })))
  vi.stubGlobal('crypto', { randomUUID: () => 'idempotency-2' })

  await expect(advanceRun(18)).rejects.toThrow('stale_owner')
})

test('advance retry reuses its key when the enqueue response is lost after acceptance', async () => {
  const commands = new Map<string, { command_id: string; status: string; created: boolean }>()
  const submittedKeys: string[] = []
  let acceptedCommands = 0
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = String(input)
    if (path === '/api/runs/31/advance/') {
      const key = new Headers(init?.headers).get('Idempotency-Key')!
      submittedKeys.push(key)
      let command = commands.get(key)
      if (!command) {
        acceptedCommands += 1
        command = { command_id: 'c-recovered', status: 'queued', created: true }
        commands.set(key, command)
      }
      if (submittedKeys.length === 1) throw new TypeError('response lost after enqueue')
      return jsonResponse({ ...command, created: false })
    }
    if (path === '/api/runs/31/commands/c-recovered/') {
      return jsonResponse({ command_id: 'c-recovered', status: 'complete',
        result: { no_future_work: true }, error_code: null })
    }
    throw new Error(`Unexpected request: ${path}`)
  })
  let nextKey = 0
  vi.stubGlobal('fetch', fetchMock)
  vi.stubGlobal('crypto', { randomUUID: () => `lost-response-${++nextKey}` })

  await expect(advanceRun(31)).rejects.toThrow('response lost after enqueue')
  await expect(advanceRun(31)).resolves.toEqual({ no_future_work: true })

  expect(acceptedCommands).toBe(1)
  expect(submittedKeys).toEqual(['lost-response-1', 'lost-response-1'])
  expect(localStorage.getItem('survival-simulator:run-command:31:advance')).toBeNull()
})

test('advance retry recovers the accepted command after status polling is interrupted', async () => {
  const commands = new Map<string, { command_id: string; status: string; created: boolean }>()
  const submittedKeys: string[] = []
  let acceptedCommands = 0
  let statusRequests = 0
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = String(input)
    if (path === '/api/runs/32/advance/') {
      const key = new Headers(init?.headers).get('Idempotency-Key')!
      submittedKeys.push(key)
      let command = commands.get(key)
      if (!command) {
        acceptedCommands += 1
        command = { command_id: 'c-polled', status: 'queued', created: true }
        commands.set(key, command)
      }
      return jsonResponse({ ...command, created: submittedKeys.length === 1 })
    }
    if (path === '/api/runs/32/commands/c-polled/') {
      statusRequests += 1
      if (statusRequests === 1) throw new TypeError('status poll interrupted')
      return jsonResponse({ command_id: 'c-polled', status: 'complete',
        result: { no_future_work: true }, error_code: null })
    }
    throw new Error(`Unexpected request: ${path}`)
  })
  let nextKey = 0
  vi.stubGlobal('fetch', fetchMock)
  vi.stubGlobal('crypto', { randomUUID: () => `poll-interrupted-${++nextKey}` })

  await expect(advanceRun(32)).rejects.toThrow('status poll interrupted')
  await expect(advanceRun(32)).resolves.toEqual({ no_future_work: true })

  expect(acceptedCommands).toBe(1)
  expect(submittedKeys).toEqual(['poll-interrupted-1', 'poll-interrupted-1'])
  expect(localStorage.getItem('survival-simulator:run-command:32:advance')).toBeNull()
})

const djangoProviderCatalog = {
  default_provider: 'system_one',
  providers: [
    { code: 'scripted', label: 'Scripted', default: false, status: 'ready', action: 'Deterministic local decisions are available.' },
    { code: 'system_one', label: 'Local System One (hosted Jev fallback)', default: true,
      status: 'not_loaded', version: null, model: 'd1:3b-v2-32768', expected_context_tokens: 32768,
      output_reserve_tokens: 1, action: 'Start a run to load the local model, or issue a warm-up decision.', fallback_ready: false },
    { code: 'jev', label: 'Hosted Jev', default: false, status: 'unavailable',
      action: 'Configure the Jev provider credential to enable hosted decisions.' },
  ],
}

const djangoScenarioConfiguration = {
  scenarios: [
    { code: 'storm_hotel', label: 'Storm hotel', default: true, person_count: null,
      guest_count: null, staff_count: 11, experimental: false },
    { code: 'management_coverage_control', label: 'Management coverage - control', default: false,
      person_count: 112, guest_count: 100, staff_count: 12, staff_room_count_options: [0, 6],
      staff_room_time_sharing_supported: true, default_staff_room_time_sharing_enabled: false,
      experimental: false, schedule: 'Manager 06:00-18:00; deputy 18:00-06:00' },
    { code: 'management_coverage_experimental', label: 'Management coverage - experimental shifts', default: false,
      person_count: 112, guest_count: 100, staff_count: 12, staff_room_count_options: [0, 6],
      staff_room_time_sharing_supported: true, default_staff_room_time_sharing_enabled: false,
      experimental: true, schedule: 'Manager 08:00-20:00; deputy 20:00-08:00' },
    { code: 'ratio_staffed_hotel', label: 'Ratio-scaled roster', default: false,
      person_count: null, guest_count: null, staff_count: null, staff_room_count_default: 'ceil(staff_count/3)',
      staff_room_count_override_supported: true, staff_room_time_sharing_supported: false, experimental: true },
    { code: 'locked_restaurant_entrance', label: 'Restaurant entrance secured and reopened', default: false,
      person_count: null, guest_count: null, staff_count: 11, experimental: true },
    { code: 'locked_reception_door', label: 'Reception corridor secured and reopened', default: false,
      person_count: null, guest_count: null, staff_count: 11, experimental: true },
  ],
  profiler_scenarios: [],
  meal_slot_capacity_values: [1, 2, 3, 4, 6], default_meal_slot_capacity: 4,
  meal_preparation_duration_seconds: [600, 900, 1200], default_meal_preparation_seconds: 900,
  guest_room_cleaning_duration_seconds: [300, 600, 900], default_guest_room_cleaning_seconds: 600,
  reception_service_capacity_values: [1, 2], default_reception_service_capacity: 1,
  population_guidance: 'person_count is total people.',
}

test('run list parsing accepts a valid response and rejects a malformed nested run summary', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(jsonResponse({ runs: [{ id: 8, clock: '18:00', status: 'ready' }] }))
    .mockResolvedValueOnce(jsonResponse({ runs: [{ id: 'eight', clock: 18, status: null }] })))

  await expect(listRuns()).resolves.toEqual([{ id: 8, clock: '18:00', status: 'ready' }])
  await expect(listRuns()).rejects.toThrow('invalid response')
})

test('new simulations use the declared v3 first-hotel contract', async () => {
  const run = {
    id: 73, execution_version: 'v3', status: 'ready', scenario: 'first_hotel', seed: 42,
    bootstrap_ruleset: 'v3.declared_hotel.v1', provider: 'scripted', meal_slot_capacity: 4,
    meal_preparation_seconds: 600, guest_room_cleaning_seconds: 900, clock: '18:00', day: 1,
    simulation_time: 64_800, revision: 1,
    counts: { people: 7, events: 0, activities: 0, evidence: 0 }, pending_decisions: [],
    people: [], locations: [], connections: [], events: [], staff_tasks: [], decision_input_signals: [],
  }
  const fetchMock = vi.fn().mockResolvedValueOnce(jsonResponse(run))
  vi.stubGlobal('fetch', fetchMock)

  await expect(createRun({ provider: 'scripted', person_count: 4, meal_preparation_seconds: 600,
    guest_room_cleaning_seconds: 900, seed: 42 })).resolves.toEqual(run)

  expect(fetchMock).toHaveBeenCalledWith('/api/runs/v3/', expect.objectContaining({
    method: 'POST',
    body: JSON.stringify({
      provider: 'scripted',
      start: { code: 'first-hotel-42', start_time: 64_800, guest_count: 4,
        cook_count: 4, housekeeper_count: 2 },
      settings: { meal_preparation_seconds: 600, room_cleaning_seconds: 900,
        restaurant_tables: 2, seed: 42 },
    }),
  }))
})

test('run parsing rejects invalid people before view code can read their needs', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse({
    id: 1, status: 'ready', scenario: 'test', seed: 1, bootstrap_ruleset: 'v1', provider: 'local',
    meal_slot_capacity: 4, meal_preparation_seconds: 60, guest_room_cleaning_seconds: 600,
    clock: '18:00', day: 1, simulation_time: 0, revision: 1,
    counts: { people: 1, events: 0, activities: 0, evidence: 0 }, pending_decisions: [],
    people: [{ id: 4, name: 'Guest', role: 'guest', floor: 1, location_id: 'lobby', location_name: 'Lobby', needs: { hunger: 'unknown' } }],
    locations: [], connections: [], events: [], staff_tasks: [], decision_input_signals: [],
  })))

  await expect(getRun(1)).rejects.toThrow('invalid response')
})

test('run parsing rejects malformed optional service data before the page reads nested totals', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse({
    id: 1, status: 'ready', scenario: 'test', seed: 1, bootstrap_ruleset: 'v1', provider: 'local',
    meal_slot_capacity: 4, meal_preparation_seconds: 60, guest_room_cleaning_seconds: 600,
    clock: '18:00', day: 1, simulation_time: 0, revision: 1,
    counts: { people: 0, events: 0, activities: 0, evidence: 0 }, pending_decisions: [], people: [],
    locations: [], connections: [], events: [], staff_tasks: [], decision_input_signals: [],
    meal_service: { unresolved_orders: 0, orders: null, preparations: { preparing: 0 }, seats: [], active_preparations: [] },
  })))

  await expect(getRun(1)).rejects.toThrow('invalid response')
})

test('person detail parsing rejects malformed meal history records', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse({
    id: 4,
    meal_history: [{ service_window: 'Dinner', status: 3, requested_at: 100, activity_status: 'waiting' }],
    reception_service_history: [], known_understanding: [], known_evidence: [], pressure_deferrals: {},
    decision_history: [], activities: [], events: [], room_visits: [],
  })))

  await expect(getPersonDetail(1, 4)).rejects.toThrow('invalid response')
})

test('person detail parsing preserves the owner’s v3 sleep forecast and fatigue profile', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse({
    id: 'guest-001', meal_history: [], reception_service_history: [], known_understanding: [],
    known_evidence: [], pressure_deferrals: {}, decision_history: [], activities: [], events: [],
    room_visits: [], fatigue_profile: { growth_per_hour: 0.05, tolerance: 0.88, recovery_seconds: 28800 },
    sleep: { kind: 'nap', status: 'sleeping', selected_at: 50000, predicted_wake_at: 55400,
      wake_at: null, wake_reason: 'nap_cap', door_dnd: true },
  })))

  await expect(getPersonDetail(1, 'guest-001')).resolves.toMatchObject({
    sleep: { predicted_wake_at: 55400, door_dnd: true },
    fatigue_profile: { tolerance: 0.88 },
  })
})

test('run parsing rejects malformed optional staff task and decision signal fields', async () => {
  const run = {
    id: 1, status: 'ready', scenario: 'test', seed: 1, bootstrap_ruleset: 'v1', provider: 'local',
    meal_slot_capacity: 4, meal_preparation_seconds: 60, guest_room_cleaning_seconds: 600,
    clock: '18:00', day: 1, simulation_time: 0, revision: 1,
    counts: { people: 0, events: 0, activities: 0, evidence: 0 }, pending_decisions: [], people: [],
    locations: [], connections: [], events: [], staff_tasks: [], decision_input_signals: [],
  }
  vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(jsonResponse({
    ...run, staff_tasks: [{ id: 1, label: 'Work', meaning: 'Task', status: 'active', target: { room: 'lobby' } }],
  })).mockResolvedValueOnce(jsonResponse({
    ...run, decision_input_signals: [{ boundary_sequence: 1, owner_name: { secret: 'bad value' } }],
  })))

  await expect(getRun(1)).rejects.toThrow('invalid response')
  await expect(getRun(1)).rejects.toThrow('invalid response')
})

test('provider and scenario parsing validates declared optional catalog fields', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(jsonResponse({ default_provider: 'local', providers: [{
    code: 'local', id: 'local', label: 'Local', readiness: 'ready', supported: true, status: 'ready', fallback_ready: 'yes',
  }] })).mockResolvedValueOnce(jsonResponse({
    scenarios: [{ code: 'hotel', staff_room_count_options: [1, 'two'] }],
    default_meal_slot_capacity: 4, default_meal_preparation_seconds: 60,
    meal_slot_capacity_values: [4], meal_preparation_duration_seconds: [60],
    default_guest_room_cleaning_seconds: 600, guest_room_cleaning_duration_seconds: [300, 600, 900],
  })))

  await expect(listDecisionProviders()).rejects.toThrow('invalid response')
  await expect(getScenarioConfiguration()).rejects.toThrow('invalid response')
})

test('provider parser accepts the current Django endpoint contract', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(jsonResponse(djangoProviderCatalog)))

  await expect(listDecisionProviders()).resolves.toMatchObject({
    default_provider: 'system_one',
    providers: [
      { code: 'scripted', status: 'ready' },
      { code: 'system_one', status: 'not_loaded', fallback_ready: false, expected_context_tokens: 32768 },
      { code: 'jev', status: 'unavailable' },
    ],
  })
})

test('scenario parser accepts current Django nullable counts and setup choices', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(jsonResponse(djangoScenarioConfiguration)))

  const configuration = await getScenarioConfiguration()
  expect(configuration.scenarios.find(({ code }) => code === 'storm_hotel'))
    .toMatchObject({ guest_count: null, staff_count: 11 })
  expect(configuration.scenarios.find(({ code }) => code === 'ratio_staffed_hotel'))
    .toMatchObject({ person_count: null, guest_count: null, staff_count: null })
  expect(configuration).toMatchObject({
    meal_slot_capacity_values: [1, 2, 3, 4, 6],
    meal_preparation_duration_seconds: [600, 900, 1200],
    default_reception_service_capacity: 1,
    reception_service_capacity_values: [1, 2],
  })
})

test('provider and scenario parsers keep malformed fields rejected', async () => {
  const malformedProviders = {
    ...djangoProviderCatalog,
    providers: djangoProviderCatalog.providers.map((provider) => provider.code === 'system_one'
      ? { ...provider, expected_context_tokens: '32768' }
      : provider),
  }
  const malformedScenarios = {
    ...djangoScenarioConfiguration,
    scenarios: djangoScenarioConfiguration.scenarios.map((scenario) => scenario.code === 'management_coverage_control'
      ? { ...scenario, guest_count: '100' }
      : scenario),
  }
  vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(jsonResponse(malformedProviders))
    .mockResolvedValueOnce(jsonResponse(malformedScenarios)))

  await expect(listDecisionProviders()).rejects.toThrow('invalid response')
  await expect(getScenarioConfiguration()).rejects.toThrow('invalid response')
})

test('run parsing rejects malformed optional pending-decision fields', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse({
    id: 1, status: 'ready', scenario: 'test', seed: 1, bootstrap_ruleset: 'v1', provider: 'local',
    meal_slot_capacity: 4, meal_preparation_seconds: 60, guest_room_cleaning_seconds: 600,
    clock: '18:00', day: 1, simulation_time: 0, revision: 1,
    counts: { people: 0, events: 0, activities: 0, evidence: 0 },
    pending_decisions: [{ id: 1, status: 'pending', claim_age_seconds: 'old' }], people: [],
    locations: [], connections: [], events: [], staff_tasks: [], decision_input_signals: [],
  })))

  await expect(getRun(1)).rejects.toThrow('invalid response')
})

test('person history pagination validates records according to its stream', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse({
    records: [{ id: 1, reasons: 'not an array' }], has_older: false,
  })))

  await expect(getPersonHistoryPage(1, 4, 'decisions', new URLSearchParams()))
    .rejects.toThrow('invalid response')
})

test('event pagination rejects a malformed location field', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse({
    events: [{ sequence: 1, time: 1, kind: 'notice', clock: '18:00', actors: [], location: {} }], has_older: false,
  })))
  await expect(getEventHistoryPage(1, 0)).rejects.toThrow('invalid response')
})

test('event pagination rejects a malformed reason code', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse({
    events: [{ sequence: 1, time: 1, kind: 'notice', clock: '18:00', actors: [], payload: { reason_code: 3 } }], has_older: false,
  })))
  await expect(getEventHistoryPage(1, 0)).rejects.toThrow('invalid response')
})

test('successful responses with invalid JSON fail at the API boundary', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('{', { status: 200 })))
  await expect(requestJson('/api/example/', (value): value is { ok: boolean } =>
    typeof value === 'object' && value !== null && 'ok' in value && typeof value.ok === 'boolean'))
    .rejects.toThrow('unreadable response')
})

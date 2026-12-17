import type { HistoryPage, Person, PersonDetail, RunSummary, SimulationRun } from './simulationTypes'
import type { PlaybackEvent } from '../eventPlayback'

export interface ProviderDefinition {
  code: string
  id: string
  label: string
  readiness: string
  supported: boolean
  status: string
  default?: boolean
  fallback_ready?: boolean
  loaded_context_tokens?: number
  action?: string
  model?: string | null
  reason?: string
}

export interface ProviderCatalog { default_provider: string; providers: ProviderDefinition[] }
export interface ScenarioConfiguration {
  scenarios: Array<{
    code: string
    label?: string
    default?: boolean
    guest_count?: number
    staff_count?: number
    schedule?: string
    experimental?: boolean
    person_count?: number | null
    staff_room_count_options?: number[]
    staff_room_time_sharing_supported?: boolean
  }>
  default_meal_slot_capacity: number
  default_meal_preparation_seconds: number
  meal_slot_capacity_values: number[]
  meal_preparation_duration_seconds: number[]
  population_guidance?: string
}

export type PersonHistoryStream = 'decisions' | 'activities' | 'events'
export type SimulationAction = 'pause' | 'resume'

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function isString(value: unknown): value is string { return typeof value === 'string' }
function isNumber(value: unknown): value is number { return typeof value === 'number' && Number.isFinite(value) }
function isId(value: unknown): value is number | string { return isNumber(value) || isString(value) }
function isArrayOf<T>(value: unknown, isItem: (item: unknown) => item is T): value is T[] {
  return Array.isArray(value) && value.every(isItem)
}

function hasFields<T>(value: unknown, isValid: (record: Record<string, unknown>) => boolean): value is T {
  return isRecord(value) && isValid(value)
}

function isRecordMatching(value: unknown, isValid: (record: Record<string, unknown>) => boolean): value is Record<string, unknown> {
  return isRecord(value) && isValid(value)
}

function isRunSummary(value: unknown): value is RunSummary {
  return hasFields<RunSummary>(value, (item) => isNumber(item.id) && isString(item.clock) && isString(item.status))
}

function isProvider(value: unknown): value is ProviderDefinition {
  return hasFields<ProviderDefinition>(value, (item) => isString(item.code) && isString(item.id)
    && isString(item.label) && isString(item.readiness) && typeof item.supported === 'boolean' && isString(item.status))
}

function isScenario(value: unknown): value is ScenarioConfiguration['scenarios'][number] {
  return hasFields(value, (item) => isString(item.code)
    && (item.label === undefined || isString(item.label))
    && (item.person_count === undefined || item.person_count === null || isNumber(item.person_count)))
}

function isPerson(value: unknown): value is Person {
  return hasFields<Person>(value, (item) => isId(item.id)
    && isString(item.name) && isString(item.role) && isNumber(item.floor)
    && isString(item.location_id) && isString(item.location_name)
    && isRecord(item.needs) && Object.values(item.needs).every(isNumber))
}

function isLocation(value: unknown): value is SimulationRun['locations'][number] {
  return hasFields(value, (item) => isString(item.id) && isNumber(item.floor) && isString(item.name)
    && isNumber(item.occupant_capacity)
    && (item.map_geometry === undefined || hasFields(item.map_geometry, (box) =>
      isNumber(box.x) && isNumber(box.y) && isNumber(box.width) && isNumber(box.height)))
    && (item.marker_grid === undefined || hasFields(item.marker_grid, (grid) =>
      isArrayOf(grid.slots, (slot): slot is { x: number; y: number } => isRecordMatching(slot, (point) => isNumber(point.x) && isNumber(point.y)))
      && isNumber(grid.overflow_count) && isNumber(grid.display_count)
      && isNumber(grid.marker_radius) && isNumber(grid.selected_marker_radius))))
}

function isConnection(value: unknown): value is SimulationRun['connections'][number] {
  return hasFields(value, (item) => isString(item.origin) && isString(item.destination)
    && hasFields(item.door, (door) => isNumber(door.x) && isNumber(door.y)
      && (door.axis === 'horizontal' || door.axis === 'vertical')))
}

function isPlaybackEvent(value: unknown): value is PlaybackEvent {
  return hasFields<PlaybackEvent>(value, (item) => isNumber(item.sequence) && isNumber(item.time)
    && isString(item.kind) && isString(item.clock) && isArrayOf(item.actors, isString))
}

function isSimulationRun(value: unknown): value is SimulationRun {
  return hasFields<SimulationRun>(value, (item) => isNumber(item.id) && isString(item.status)
    && isString(item.scenario) && isId(item.seed) && isString(item.bootstrap_ruleset) && isString(item.provider)
    && isNumber(item.meal_slot_capacity) && isNumber(item.meal_preparation_seconds) && isString(item.clock)
    && isNumber(item.day) && isNumber(item.simulation_time) && isNumber(item.revision)
    && hasFields(item.counts, (counts) => ['people', 'events', 'activities', 'evidence'].every((key) => isNumber(counts[key])))
    && isArrayOf(item.pending_decisions, (decision): decision is { id: number; status: string } =>
      isRecordMatching(decision, (record) => isNumber(record.id) && isString(record.status)))
    && isArrayOf(item.people, isPerson) && isArrayOf(item.locations, isLocation)
    && isArrayOf(item.connections, isConnection) && isArrayOf(item.events, isPlaybackEvent)
    && isArrayOf(item.staff_tasks, (task): task is SimulationRun['staff_tasks'][number] => isRecordMatching(task, (record) => isNumber(record.id)
      && isString(record.label) && isString(record.meaning) && isString(record.status)))
    && isArrayOf(item.decision_input_signals, (signal): signal is SimulationRun['decision_input_signals'][number] =>
      isRecordMatching(signal, (record) => isNumber(record.boundary_sequence))))
}

function isPersonDetail(value: unknown): value is PersonDetail {
  return hasFields<PersonDetail>(value, (item) => isId(item.id)
    && ['meal_history', 'reception_service_history', 'known_understanding', 'known_evidence', 'decision_history', 'activities', 'events', 'room_visits']
      .every((key) => isArrayOf(item[key], (entry): entry is Record<string, unknown> => isRecord(entry)))
    && isRecord(item.pressure_deferrals))
}

function parseAs<T>(value: unknown, isValue: (item: unknown) => item is T, path: string): T {
  if (!isValue(value)) throw new Error(`The server returned an invalid response for ${path}.`)
  return value
}

export async function requestJson<T>(path: string, validate: (value: unknown) => value is T, options: RequestInit = {}): Promise<T> {
  const response = await fetch(path, {
    headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
    ...options,
  })
  const body = await response.text()
  let value: unknown
  try {
    value = body ? JSON.parse(body) : {}
  } catch {
    if (response.ok) throw new Error(`The server returned an unreadable response (${response.status}).`)
    value = null
  }
  if (!response.ok) {
    const message = value && typeof value === 'object' && 'message' in value && typeof value.message === 'string'
      ? value.message
      : value && typeof value === 'object' && 'error' in value && typeof value.error === 'string'
        ? value.error
        : `Request failed (${response.status})`
    throw new Error(message)
  }
  return parseAs(value, validate, path)
}

export async function listRuns(): Promise<RunSummary[]> {
  const result = await requestJson('/api/runs/', (value): value is { runs: RunSummary[] } =>
    hasFields(value, (item) => isArrayOf(item.runs, isRunSummary)))
  return result.runs
}

export function listDecisionProviders(): Promise<ProviderCatalog> {
  return requestJson('/api/decision-providers/', (value): value is ProviderCatalog =>
    hasFields(value, (item) => isString(item.default_provider) && isArrayOf(item.providers, isProvider)))
}

export function getScenarioConfiguration(): Promise<ScenarioConfiguration> {
  return requestJson('/api/scenario-configuration/', (value): value is ScenarioConfiguration =>
    hasFields(value, (item) => isArrayOf(item.scenarios, isScenario)
      && isNumber(item.default_meal_slot_capacity) && isNumber(item.default_meal_preparation_seconds)
      && isArrayOf(item.meal_slot_capacity_values, isNumber)
      && isArrayOf(item.meal_preparation_duration_seconds, isNumber)))
}

export function getRun(runId: number): Promise<SimulationRun> {
  return requestJson(`/api/runs/${runId}/`, isSimulationRun)
}

export function createRun(request: Record<string, string | number | boolean>): Promise<SimulationRun> {
  return requestJson('/api/runs/', isSimulationRun, { method: 'POST', body: JSON.stringify(request) })
}

export function advanceRun(runId: number): Promise<{ no_future_work?: boolean }> {
  return requestJson(`/api/runs/${runId}/advance/`, (value): value is { no_future_work?: boolean } =>
    hasFields(value, (item) => item.no_future_work === undefined || typeof item.no_future_work === 'boolean'),
  { method: 'POST', body: '{}' })
}

export function resolveRun(runId: number): Promise<unknown> {
  return requestJson(`/api/runs/${runId}/resolve/`, isRecord, { method: 'POST', body: '{}' })
}

export function setRunPaused(runId: number, action: SimulationAction): Promise<unknown> {
  return requestJson(`/api/runs/${runId}/${action}/`, isRecord, { method: 'POST', body: '{}' })
}

export function getPersonDetail(runId: number, personId: number | string): Promise<PersonDetail> {
  return requestJson(`/api/runs/${runId}/people/${personId}/?history=bounded`, isPersonDetail)
}

export function getPersonHistoryPage(runId: number, personId: number | string, stream: PersonHistoryStream, query: URLSearchParams): Promise<HistoryPage> {
  return requestJson(`/api/runs/${runId}/people/${personId}/history/${stream}/?${query}`,
    (value): value is HistoryPage => hasFields(value, (item) => isArrayOf(item.records, (record): record is Record<string, unknown> => isRecord(record)) && typeof item.has_older === 'boolean'))
}

export function getEventHistoryPage(runId: number, beforeSequence: number): Promise<{ events: PlaybackEvent[]; has_older: boolean }> {
  return requestJson(`/api/runs/${runId}/events/?limit=50&before_sequence=${beforeSequence}`,
    (value): value is { events: PlaybackEvent[]; has_older: boolean } => hasFields(value, (item) =>
      isArrayOf(item.events, isPlaybackEvent) && typeof item.has_older === 'boolean'))
}

export function getHistoricalPersonState(path: string): Promise<unknown> {
  return requestJson(path, (value): value is unknown => value !== undefined)
}

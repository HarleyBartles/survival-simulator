import type { HistoryPage, Person, PersonDetail, RunSummary, SimulationRun } from './simulationTypes'
import type { PlaybackEvent } from '../eventPlayback'

export interface ProviderDefinition {
  code: 'scripted' | 'system_one' | 'jev'
  label: string
  default: boolean
  status: 'ready' | 'not_loaded' | 'unsupported_version' | 'model_missing' | 'unavailable'
  action: string
  fallback_ready?: boolean
  expected_context_tokens?: number
  output_reserve_tokens?: number
  loaded_context_tokens?: number
  model?: string | null
  version?: string | null
}

export interface ProviderCatalog { default_provider: ProviderDefinition['code']; providers: ProviderDefinition[] }
export interface V3RunSetup {
  schema_version: 3
  scenario: { code: 'first_hotel'; label: string; version: string }
  start: { start_time: number; guest_count: number; cook_count: number; housekeeper_count: number; receptionist_count: number }
  arrival_policy: {
    seconds_after_start_by_guest_code: Record<string, number>
    arrivals_by_guest_count: Record<string, number>
  }
  guest_count_options: number[]
  settings: {
    meal_preparation_seconds: { default: number; min: number; max: number }
    meal_eating_seconds: { default: number; min: number; max: number }
    meal_slot_capacity: { default: number; options: number[] }
    room_cleaning_seconds: { default: number; options: number[] }
    restaurant_tables: { default: number; default_by_guest_count: Record<string, number> }
    meal_service_windows: Record<'breakfast' | 'lunch' | 'dinner', {
      start_seconds: number
      end_seconds: number
    }>
  }
}

export interface V3RunCreateRequest {
  provider?: ProviderDefinition['code']
  start?: Partial<{
    code: 'first_hotel'
    start_time: number
    guest_count: number
    cook_count: number
    housekeeper_count: number
  }>
  settings?: Partial<{
    meal_preparation_seconds: number
    meal_eating_seconds: number
    meal_slot_capacity: number
    room_cleaning_seconds: number
    restaurant_tables: number
    seed: number
  }>
}

export type PersonHistoryStream = 'decisions' | 'activities' | 'events'

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function isString(value: unknown): value is string { return typeof value === 'string' }
function isStringOrUndefined(value: unknown): boolean { return value === undefined || isString(value) }
function isNumber(value: unknown): value is number { return typeof value === 'number' && Number.isFinite(value) }
function isId(value: unknown): value is number | string { return isNumber(value) || isString(value) }
function isNullableNumber(value: unknown): boolean { return value === null || isNumber(value) }
function isOptionalBoolean(value: unknown): boolean { return value === undefined || typeof value === 'boolean' }
function isOptional(value: unknown, isValue: (item: unknown) => boolean): boolean {
  return value === undefined || isValue(value)
}
function isArrayOf<T>(value: unknown, isItem: (item: unknown) => item is T): value is T[] {
  return Array.isArray(value) && value.every(isItem)
}

function hasFields<T>(value: unknown, isValid: (record: Record<string, unknown>) => boolean): value is T {
  return isRecord(value) && isValid(value)
}

function isRecordMatching(value: unknown, isValid: (record: Record<string, unknown>) => boolean): value is Record<string, unknown> {
  return isRecord(value) && isValid(value)
}

function isMealServiceWindows(value: unknown): value is V3RunSetup['settings']['meal_service_windows'] {
  return hasFields(value, (windows) =>
    (['breakfast', 'lunch', 'dinner'] as const).every((name) => hasFields(windows[name], (window) =>
      isNumber(window.start_seconds) && isNumber(window.end_seconds)
      && window.start_seconds < window.end_seconds)))
}

function isRunSummary(value: unknown): value is RunSummary {
  return hasFields<RunSummary>(value, (item) => isNumber(item.id) && isString(item.clock) && isString(item.status))
}

function isProvider(value: unknown): value is ProviderDefinition {
  return hasFields<ProviderDefinition>(value, (item) =>
    (item.code === 'scripted' || item.code === 'system_one' || item.code === 'jev')
    && isString(item.label) && typeof item.default === 'boolean'
    && ['ready', 'not_loaded', 'unsupported_version', 'model_missing', 'unavailable'].includes(String(item.status))
    && isString(item.action)
    && (item.code !== 'system_one' || (isStringOrNull(item.version) && isStringOrNull(item.model)
      && isNumber(item.expected_context_tokens) && isNumber(item.output_reserve_tokens)
      && typeof item.fallback_ready === 'boolean'))
    && isOptionalBoolean(item.fallback_ready)
    && (item.expected_context_tokens === undefined || isNumber(item.expected_context_tokens))
    && (item.output_reserve_tokens === undefined || isNumber(item.output_reserve_tokens))
    && (item.loaded_context_tokens === undefined || isNumber(item.loaded_context_tokens))
    && isOptional(item.model, isStringOrNull) && isOptional(item.version, isStringOrNull))
}

function isStringOrNull(value: unknown): value is string | null { return value === null || isString(value) }

function isPerson(value: unknown): value is Person {
  return hasFields<Person>(value, (item) => isId(item.id)
    && isString(item.name) && isString(item.role) && isNumber(item.floor)
    && isString(item.location_id) && isString(item.location_name)
    && isRecord(item.needs) && Object.values(item.needs).every(isNumber)
    && isOptional(item.activity, (activity) => hasFields(activity, (record) =>
      ['kind', 'status', 'stage', 'target', 'wait_reason'].every((key) => isStringOrUndefined(record[key]))
      && (record.remaining_seconds === undefined || isNumber(record.remaining_seconds))
      && (record.route_index === undefined || isNumber(record.route_index))
      && (record.route === undefined || isArrayOf(record.route, (step): step is { to: string } =>
        isRecordMatching(step, (routeStep) => isString(routeStep.to))))))
    && isOptional(item.conditions, (conditions) => hasFields(conditions, (record) =>
      record.wet === undefined || typeof record.wet === 'boolean'))
    && (item.age === undefined || isNullableNumber(item.age))
    && ['intention_label', 'party_code'].every((key) => isStringOrUndefined(item[key]))
    && isOptional(item.staff_profile, (profile) => hasFields(profile, (record) =>
      isStringOrUndefined(record.title) && isStringOrUndefined(record.department)
      && isOptional(record.reports_to, (reportsTo) => hasFields(reportsTo, (manager) => isString(manager.name)))))
    && isOptional(item.staff_schedule, (schedule) => hasFields(schedule, (record) =>
      ['status', 'next_shift_label', 'duty_state', 'shift_label'].every((key) => isStringOrUndefined(record[key]))
      && ['next_shift_at', 'next_break_start', 'next_break_end'].every((key) => record[key] === undefined || isNullableNumber(record[key]))
      && (record.break_available === undefined || typeof record.break_available === 'boolean')))
    && isOptional(item.staff_task, (task) => hasFields(task, (record) =>
      ['code', 'label', 'meaning', 'status', 'room', 'target'].every((key) => isStringOrUndefined(record[key]))
      && (record.review_at === undefined || isNumber(record.review_at))))
    && isOptional(item.staff_task_offers, (offers) => isArrayOf(offers, (offer): offer is NonNullable<Person['staff_task_offers']>[number] =>
      isRecordMatching(offer, (record) => isString(record.id) && isString(record.meaning)
        && isNumber(record.candidate_count) && isString(record.offered_by_name)
        && isStringOrUndefined(record.target) && (record.offer_expires_at === undefined || isNumber(record.offer_expires_at)))))
    && isOptional(item.room_visit, (visit) => hasFields(visit, (record) => isString(record.id)
      && isString(record.room) && isString(record.status) && isString(record.role) && isString(record.response)
      && isNumber(record.requested_at) && (record.deadline_at === undefined || isNumber(record.deadline_at))
      && (record.visit_id === undefined || isNumber(record.visit_id))
      && (record.person_id === undefined || isNumber(record.person_id))
      && isStringOrUndefined(record.requester_name)
      && isOptional(record.latest_outcome, (outcome) => hasFields(outcome, (item) => isString(item.outcome)))))
    && isOptional(item.water_journey, (journey) => hasFields(journey, (record) =>
      isNumber(record.id) && isString(record.status) && isString(record.source_location_code)
      && isNumber(record.started_at) && isNumber(record.remaining_seconds)
      && (record.deadline_at === undefined || isNullableNumber(record.deadline_at))))
    && isOptional(item.meal_service_wait, (wait) => hasFields(wait, (record) =>
      isNumber(record.id) && (record.status === 'travelling' || record.status === 'waiting')
      && isNumber(record.started_at) && isNumber(record.deadline_at)
      && isNumber(record.service_open_at) && isNumber(record.remaining_seconds)))
    && isOptional(item.latest_water_outcome, (outcome) => hasFields(outcome, (record) =>
      isNumber(record.journey_id) && isString(record.status)
      && isString(record.source_location_code)
      && (record.completed_at === undefined || isNullableNumber(record.completed_at))))
    && isOptional(item.recreation_episode, (episode) => hasFields(episode, (record) =>
      isNumber(record.id) && (record.status === 'travelling' || record.status === 'watching')
      && isString(record.room_code) && isNumber(record.deadline_at)
      && isNumber(record.remaining_seconds)))
    && isOptional(item.latest_recreation_outcome, (outcome) => hasFields(outcome, (record) =>
      isNumber(record.episode_id) && record.activity_code === 'watch_tv'
      && isString(record.room_code) && isNumber(record.completed_at))))
}

function isLocation(value: unknown): value is SimulationRun['locations'][number] {
  return hasFields(value, (item) => isString(item.id) && isNumber(item.floor) && isString(item.name)
    && isNumber(item.occupant_capacity)
    && (item.activities === undefined || isArrayOf(item.activities, isString))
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
    && isString(item.kind) && isString(item.clock) && isArrayOf(item.actors, isString)
    && (item.location === undefined || item.location === null || isString(item.location))
    && isOptional(item.payload, (payload) => hasFields(payload, (record) => isStringOrUndefined(record.reason_code)))
    && (item.causal_event_sequence === undefined || isNullableNumber(item.causal_event_sequence))
    && (item.causal_decision_id === undefined || isNullableNumber(item.causal_decision_id)))
}

function isMealService(value: unknown): boolean {
  return hasFields(value, (record) => isNumber(record.unresolved_orders)
    && hasFields(record.orders, (orders) => isNumber(orders.served) && isNumber(orders.cancelled))
    && hasFields(record.preparations, (preparations) => isNumber(preparations.preparing))
    && isArrayOf(record.seats, (seat) => isRecordMatching(seat, (item) =>
      isString(item.location_code) && isString(item.location_name)
      && isArrayOf(item.occupants, isString) && isNumber(item.in_use) && isNumber(item.capacity)))
    && isArrayOf(record.active_preparations, (preparation) => isRecordMatching(preparation, (item) =>
      isString(item.code) && isString(item.location) && isString(item.cook_name)
      && isNumber(item.slot_number) && isNumber(item.remaining_seconds) && isString(item.status)))
    && isOptional(record.active_eating, (meals) => isArrayOf(meals, (meal) =>
      isRecordMatching(meal, (item) => isString(item.code) && isString(item.person_name)
        && isNumber(item.remaining_seconds))))
    && isOptional(record.seated_wait_reviews, (reviews) => isArrayOf(reviews, (review) =>
      isRecordMatching(review, (item) => isString(item.code) && isString(item.person_name)
        && isNumber(item.elapsed_seconds) && isNumber(item.review_in_seconds)))))
}

function isSimulationRun(value: unknown): value is SimulationRun {
  return hasFields<SimulationRun>(value, (item) => isNumber(item.id) && isString(item.status)
    && isOptional(item.execution_version, isString)
    && isOptional(item.worker_lease, (lease) => hasFields(lease, (record) =>
      ['unclaimed', 'active', 'expired'].includes(String(record.status))
      && isStringOrNull(record.heartbeat_at) && isStringOrNull(record.expires_at)))
    && isOptional(item.available_person_choice, (choice) => typeof choice === 'boolean')
    && isString(item.scenario) && isId(item.seed) && isString(item.bootstrap_ruleset) && isString(item.provider)
    && isNumber(item.meal_slot_capacity) && isNumber(item.meal_preparation_seconds)
    && isNumber(item.meal_eating_seconds)
    && isNumber(item.guest_room_cleaning_seconds) && isString(item.clock)
    && isNumber(item.day) && isNumber(item.simulation_time) && isNumber(item.revision)
    && hasFields(item.counts, (counts) => ['people', 'events', 'activities', 'evidence'].every((key) => isNumber(counts[key])))
    && isArrayOf(item.pending_decisions, (decision): decision is SimulationRun['pending_decisions'][number] =>
      isRecordMatching(decision, (record) => isNumber(record.id) && isString(record.status)
        && isOptionalBoolean(record.claim_is_stale)
        && ['claim_age_seconds', 'attempt_count'].every((key) => record[key] === undefined || isNumber(record[key]))
        && ['error_code', 'person_name'].every((key) => isStringOrUndefined(record[key]))))
    && isArrayOf(item.people, isPerson) && isArrayOf(item.locations, isLocation)
    && isArrayOf(item.connections, isConnection) && isArrayOf(item.events, isPlaybackEvent)
    && isArrayOf(item.staff_tasks, (task): task is SimulationRun['staff_tasks'][number] => isRecordMatching(task, (record) => isNumber(record.id)
      && isString(record.label) && isString(record.meaning) && isString(record.status)
      && ['target', 'offered_by_name', 'offered_to_name', 'owner_name'].every((key) => isStringOrUndefined(record[key]))
      && (record.offered_to_id === undefined || isNumber(record.offered_to_id))
      && ['offer_expires_at', 'available_at'].every((key) => record[key] === undefined || isNumber(record[key]))))
    && isArrayOf(item.decision_input_signals, (signal): signal is SimulationRun['decision_input_signals'][number] =>
      isRecordMatching(signal, (record) => isNumber(record.boundary_sequence)
        && isStringOrUndefined(record.owner_name)
        && (record.current_decision_id === undefined || isNullableNumber(record.current_decision_id))
        && (record.previous_applied_decision_id === undefined || isNullableNumber(record.previous_applied_decision_id))))
    && isOptional(item.meal_service, isMealService)
    && isOptional(item.reception_service, (service) => hasFields(service, (record) =>
      ['queued', 'in_service', 'capacity', 'service_seconds'].every((key) => isNumber(record[key]))
      && isRecord(record.requests) && Object.values(record.requests).every(isNumber)
      && isOptional(record.guest_check_in, (counts) => hasFields(counts, (state) =>
        ['scheduled', 'arrived', 'waiting', 'servicing', 'paused', 'travelling', 'checked_in']
          .every((key) => isNumber(state[key])))))))
}

function isMealHistory(value: unknown): value is PersonDetail['meal_history'][number] {
  return isRecordMatching(value, (item) => isString(item.service_window) && isString(item.status)
    && isNumber(item.requested_at) && isString(item.activity_status))
}

function isReceptionHistory(value: unknown): value is PersonDetail['reception_service_history'][number] {
  return isRecordMatching(value, (item) => isString(item.question_code) && isString(item.status)
    && isNumber(item.queued_at) && isNumber(item.observed_queue_ahead))
}

function isRecordOfPrimitiveValues(value: unknown): boolean {
  return isRecord(value) && Object.values(value).every((item) => item === null || isString(item) || isNumber(item) || typeof item === 'boolean')
}

function isUnderstanding(value: unknown): value is PersonDetail['known_understanding'][number] {
  return isRecordMatching(value, (item) => isString(item.subject_kind) && isId(item.subject_id)
    && isString(item.predicate) && isNumber(item.effective_at)
    && isArrayOf(item.evidence, (evidence): evidence is Record<string, string | number | boolean | null> => isRecordOfPrimitiveValues(evidence)))
}

function isEvidence(value: unknown): value is PersonDetail['known_evidence'][number] {
  return isRecordMatching(value, (item) => isString(item.subject_kind) && isId(item.subject_id)
    && isString(item.predicate) && isNumber(item.learned_at) && isNumber(item.effective_at))
}

function isDecisionHistory(value: unknown): value is PersonDetail['decision_history'][number] {
  return isRecordMatching(value, (item) => isArrayOf(item.reasons, isString))
}

function isActivityHistory(value: unknown): value is PersonDetail['activities'][number] {
  return isRecordMatching(value, (item) => isString(item.kind) && isNumber(item.started_at))
}

function isEventHistory(value: unknown): value is PersonDetail['events'][number] {
  return isRecordMatching(value, (item) => isString(item.kind) && isNumber(item.time) && isNumber(item.sequence))
}

function isRoomVisitHistory(value: unknown): value is PersonDetail['room_visits'][number] {
  return isRecordMatching(value, (item) => isString(item.room) && isString(item.status) && isString(item.role)
    && isString(item.response) && isNumber(item.requested_at))
}

function isGuestCheckInState(value: unknown): value is NonNullable<PersonDetail['guest_check_in']> {
  return hasFields(value, (item) => isString(item.status)
    && ['arrived', 'waiting', 'servicing', 'paused', 'travelling', 'checked_in', 'expired'].includes(item.status)
    && (item.wait_deadline === undefined || isNumber(item.wait_deadline))
    && (item.service_deadline === undefined || isNumber(item.service_deadline))
    && (item.travel_deadline === undefined || isNumber(item.travel_deadline)))
}

function isPressureDeferrals(value: unknown): boolean {
  return isRecord(value) && Object.values(value).every((deferral) => hasFields(deferral, (item) =>
    isNumber(item.repeat_count) && (item.review_at === undefined || isNullableNumber(item.review_at))))
}

function isSleepProjection(value: unknown): value is NonNullable<PersonDetail['sleep']> {
  return hasFields(value, (item) => isString(item.kind) && isString(item.status)
    && isNumber(item.selected_at) && isNumber(item.predicted_wake_at)
    && (item.wake_at === null || isNumber(item.wake_at))
    && isString(item.wake_reason) && typeof item.door_dnd === 'boolean')
}

function isFatigueProfile(value: unknown): value is NonNullable<PersonDetail['fatigue_profile']> {
  return hasFields(value, (item) => isNumber(item.growth_per_hour)
    && isNumber(item.tolerance) && isNumber(item.recovery_seconds))
}

function isPersonDetail(value: unknown): value is PersonDetail {
  return hasFields<PersonDetail>(value, (item) => isId(item.id)
    && isArrayOf(item.meal_history, isMealHistory)
    && isArrayOf(item.reception_service_history, isReceptionHistory)
    && isArrayOf(item.known_understanding, isUnderstanding)
    && isArrayOf(item.known_evidence, isEvidence)
    && isPressureDeferrals(item.pressure_deferrals)
    && isArrayOf(item.decision_history, isDecisionHistory)
    && isArrayOf(item.activities, isActivityHistory)
    && isArrayOf(item.events, isEventHistory)
    && isArrayOf(item.room_visits, isRoomVisitHistory)
    && isOptional(item.guest_check_in, (state) => state === null || isGuestCheckInState(state))
    && isOptional(item.sleep, (sleep) => sleep === null || isSleepProjection(sleep))
    && isOptional(item.meal_service_wait, (wait) => hasFields(wait, (record) =>
      isNumber(record.id) && (record.status === 'travelling' || record.status === 'waiting')
      && isNumber(record.started_at) && isNumber(record.deadline_at)
      && isNumber(record.service_open_at) && isNumber(record.remaining_seconds)))
    && isOptional(item.fatigue_profile, (profile) => profile === null || isFatigueProfile(profile))
    && isOptional(item.history_has_older, (history) => isRecord(history) && Object.values(history).every((flag) => typeof flag === 'boolean'))
    && isOptional(item.meal_seat_wait, (wait) => hasFields(wait, (record) => isString(record.status)
      && isNumber(record.people_ahead) && isNumber(record.deadline_at) && isNumber(record.remaining_seconds)
      && isStringOrUndefined(record.service_window))))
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
    hasFields(value, (item) => ['scripted', 'system_one', 'jev'].includes(String(item.default_provider))
      && isArrayOf(item.providers, isProvider)
      && item.providers.some((provider) => provider.code === item.default_provider)))
}

export function getV3RunSetup(): Promise<V3RunSetup> {
  return requestJson('/api/runs/v3/setup/', (value): value is V3RunSetup =>
    hasFields(value, (item) => item.schema_version === 3
      && hasFields(item.scenario, (scenario) => scenario.code === 'first_hotel'
        && scenario.label === 'First hotel' && isString(scenario.version) && scenario.version.length > 0)
      && hasFields(item.start, (start) => isNumber(start.start_time)
        && isNumber(start.guest_count)
        && isNumber(start.cook_count) && isNumber(start.housekeeper_count)
        && isNumber(start.receptionist_count))
      && hasFields(item.arrival_policy, (policy) => isRecord(policy.seconds_after_start_by_guest_code)
        && Object.values(policy.seconds_after_start_by_guest_code).every(isNumber)
        && isRecord(policy.arrivals_by_guest_count)
        && Object.values(policy.arrivals_by_guest_count).every(isNumber))
      && isArrayOf(item.guest_count_options, isNumber)
      && hasFields(item.settings, (settings) =>
        hasFields(settings.meal_preparation_seconds, (setting) =>
          isNumber(setting.default) && isNumber(setting.min) && isNumber(setting.max))
        && hasFields(settings.meal_eating_seconds, (setting) =>
          isNumber(setting.default) && isNumber(setting.min) && isNumber(setting.max))
        && hasFields(settings.meal_slot_capacity, (setting) =>
          isNumber(setting.default) && isArrayOf(setting.options, isNumber))
        && hasFields(settings.room_cleaning_seconds, (setting) =>
          isNumber(setting.default) && isArrayOf(setting.options, isNumber))
        && hasFields(settings.restaurant_tables, (setting) => isNumber(setting.default)
          && isRecord(setting.default_by_guest_count)
          && Object.values(setting.default_by_guest_count).every(isNumber))
        && isMealServiceWindows(settings.meal_service_windows))))
}

export function getRun(runId: number): Promise<SimulationRun> {
  return requestJson(`/api/runs/${runId}/`, isSimulationRun)
}

export function createRun(request: V3RunCreateRequest, idempotencyKey: string): Promise<SimulationRun> {
  return requestJson('/api/runs/v3/', isSimulationRun, {
    method: 'POST',
    headers: { 'Idempotency-Key': idempotencyKey },
    body: JSON.stringify(request),
  })
}

const pendingRunCreationStorageKey = 'survival-simulator:pending-v3-run-creation'

export async function createRunWithRetry(request: V3RunCreateRequest): Promise<SimulationRun> {
  const serialized = JSON.stringify(request)
  let pending: { key: string; request: string } | null = null
  try {
    const saved = sessionStorage.getItem(pendingRunCreationStorageKey)
    if (saved) {
      const parsed: unknown = JSON.parse(saved)
      if (isRecord(parsed) && isString(parsed.key) && isString(parsed.request)) {
        pending = { key: parsed.key, request: parsed.request }
      }
    }
  } catch { pending = null }
  const key = pending?.request === serialized ? pending.key : crypto.randomUUID()
  sessionStorage.setItem(pendingRunCreationStorageKey, JSON.stringify({ key, request: serialized }))
  const result = await createRun(request, key)
  sessionStorage.removeItem(pendingRunCreationStorageKey)
  return result
}

interface RunCommandSubmission { command_id: string; status: string; created: boolean }
interface RunCommandStatus { command_id: string; status: string; result: Record<string, unknown> | null; error_code: string | null }

function isRunCommandSubmission(value: unknown): value is RunCommandSubmission {
  return hasFields<RunCommandSubmission>(value, (item) =>
    isString(item.command_id) && isString(item.status) && typeof item.created === 'boolean')
}

function isRunCommandStatus(value: unknown): value is RunCommandStatus {
  return hasFields<RunCommandStatus>(value, (item) => isString(item.command_id) && isString(item.status)
    && (item.result === null || isRecord(item.result))
    && (item.error_code === null || isString(item.error_code)))
}

function runCommandStorageKey(runId: number, action: string): string {
  return `survival-simulator:run-command:${runId}:${action}`
}

function pendingRunCommandKey(storageKey: string): string {
  const existing = localStorage.getItem(storageKey)
  if (existing) return existing
  const created = crypto.randomUUID()
  localStorage.setItem(storageKey, created)
  return created
}

function clearPendingRunCommandKey(storageKey: string, key: string): void {
  if (localStorage.getItem(storageKey) === key) localStorage.removeItem(storageKey)
}

async function runCommand(runId: number, action: string, payload: Record<string, unknown> = {},
                          keySuffix = action,
                          onProgress?: (status: 'queued' | 'running') => void): Promise<Record<string, unknown>> {
  const storageKey = runCommandStorageKey(runId, keySuffix)
  const idempotencyKey = pendingRunCommandKey(storageKey)
  let submission: RunCommandSubmission
  try {
    submission = await requestJson(`/api/runs/${runId}/${action}/`, isRunCommandSubmission, {
      method: 'POST', body: JSON.stringify(payload), headers: { 'Idempotency-Key': idempotencyKey },
    })
  } catch (error) {
    if (error instanceof Error && error.message === 'advance_in_progress') {
      clearPendingRunCommandKey(storageKey, idempotencyKey)
    }
    throw error
  }
  if (submission.status === 'queued' || submission.status === 'running') onProgress?.(submission.status)
  const deadline = Date.now() + 10 * 60 * 1000
  while (Date.now() < deadline) {
    const status = await requestJson(`/api/runs/${runId}/commands/${submission.command_id}/`, isRunCommandStatus)
    if (status.status === 'queued' || status.status === 'running') onProgress?.(status.status)
    if (status.status === 'complete') {
      clearPendingRunCommandKey(storageKey, idempotencyKey)
      return status.result || {}
    }
    if (status.status === 'failed') {
      clearPendingRunCommandKey(storageKey, idempotencyKey)
      throw new Error(status.error_code || 'The run command failed.')
    }
    await new Promise((resolve) => window.setTimeout(resolve, 250))
  }
  throw new Error('The run command is still queued or running. Check the run before retrying.')
}

export async function advanceRun(runId: number): Promise<{ no_future_work?: boolean }> {
  return await runCommand(runId, 'advance') as { no_future_work?: boolean }
}

export function resolveRun(runId: number): Promise<Record<string, unknown>> {
  return runCommand(runId, 'resolve')
}

export function pauseRun(runId: number, onProgress?: (status: 'queued' | 'running') => void): Promise<Record<string, unknown>> {
  return runCommand(runId, 'pause', {}, 'pause', onProgress)
}

export function resumeRun(runId: number, observationEndSeconds?: number | null,
                          onProgress?: (status: 'queued' | 'running') => void): Promise<Record<string, unknown>> {
  const payload = observationEndSeconds === undefined
    ? {} : { observation_end_seconds: observationEndSeconds }
  return runCommand(runId, 'resume', payload, 'resume', onProgress)
}

export function respondToHousekeeping(runId: number, visitId: number, personId: number,
                                      response: 'allow' | 'refuse' | 'ignore'): Promise<Record<string, unknown>> {
  return runCommand(runId, 'resolve', {
    action: 'housekeeping_consent', visit_id: visitId, person_id: personId, response,
  }, `housekeeping-${visitId}-${personId}-${response}`)
}

export function getPersonDetail(runId: number, personId: number | string): Promise<PersonDetail> {
  return requestJson(`/api/runs/${runId}/people/${personId}/?history=bounded`, isPersonDetail)
}

export function getPersonHistoryPage(runId: number, personId: number | string, stream: PersonHistoryStream, query: URLSearchParams): Promise<HistoryPage> {
  return requestJson(`/api/runs/${runId}/people/${personId}/history/${stream}/?${query}`,
    (value): value is HistoryPage => hasFields(value, (item) => {
      const isValidStreamRecord = (record: unknown) => stream === 'decisions' ? isDecisionHistory(record)
        : stream === 'activities' ? isActivityHistory(record) : isEventHistory(record)
      return Array.isArray(item.records) && item.records.every(isValidStreamRecord) && typeof item.has_older === 'boolean'
    }))
}

export function getEventHistoryPage(runId: number, beforeSequence: number): Promise<{ events: PlaybackEvent[]; has_older: boolean }> {
  return requestJson(`/api/runs/${runId}/events/?limit=50&before_sequence=${beforeSequence}`,
    (value): value is { events: PlaybackEvent[]; has_older: boolean } => hasFields(value, (item) =>
      isArrayOf(item.events, isPlaybackEvent) && typeof item.has_older === 'boolean'))
}

export function getHistoricalPersonState(path: string): Promise<unknown> {
  return requestJson(path, (value): value is unknown => value !== undefined)
}

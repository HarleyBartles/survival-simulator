import type { HistoryPage, PersonDetail, RunSummary, SimulationRun } from './simulationTypes'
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

export async function requestJson<T>(path: string, options: RequestInit = {}): Promise<T> {
  const response = await fetch(path, {
    headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
    ...options,
  })
  const body = await response.text()
  let value: unknown
  try {
    value = body ? JSON.parse(body) : {}
  } catch {
    value = { message: `The server returned an unreadable response (${response.status}).` }
  }
  if (!response.ok) {
    const message = value && typeof value === 'object' && 'message' in value && typeof value.message === 'string'
      ? value.message
      : value && typeof value === 'object' && 'error' in value && typeof value.error === 'string'
        ? value.error
        : `Request failed (${response.status})`
    throw new Error(message)
  }
  return value as T
}

export async function listRuns(): Promise<RunSummary[]> {
  return (await requestJson<{ runs: RunSummary[] }>('/api/runs/')).runs
}

export function listDecisionProviders(): Promise<ProviderCatalog> {
  return requestJson('/api/decision-providers/')
}

export function getScenarioConfiguration(): Promise<ScenarioConfiguration> {
  return requestJson('/api/scenario-configuration/')
}

export function getRun(runId: number): Promise<SimulationRun> {
  return requestJson(`/api/runs/${runId}/`)
}

export function createRun(request: Record<string, string | number | boolean>): Promise<SimulationRun> {
  return requestJson('/api/runs/', { method: 'POST', body: JSON.stringify(request) })
}

export function advanceRun(runId: number): Promise<{ no_future_work?: boolean }> {
  return requestJson(`/api/runs/${runId}/advance/`, { method: 'POST', body: '{}' })
}

export function resolveRun(runId: number): Promise<unknown> {
  return requestJson(`/api/runs/${runId}/resolve/`, { method: 'POST', body: '{}' })
}

export function setRunPaused(runId: number, action: SimulationAction): Promise<unknown> {
  return requestJson(`/api/runs/${runId}/${action}/`, { method: 'POST', body: '{}' })
}

export function getPersonDetail(runId: number, personId: number | string): Promise<PersonDetail> {
  return requestJson(`/api/runs/${runId}/people/${personId}/?history=bounded`)
}

export function getPersonHistoryPage(runId: number, personId: number | string, stream: PersonHistoryStream, query: URLSearchParams): Promise<HistoryPage> {
  return requestJson(`/api/runs/${runId}/people/${personId}/history/${stream}/?${query}`)
}

export function getEventHistoryPage(runId: number, beforeSequence: number): Promise<{ events: PlaybackEvent[]; has_older: boolean }> {
  return requestJson(`/api/runs/${runId}/events/?limit=50&before_sequence=${beforeSequence}`)
}

export function getHistoricalPersonState(path: string): Promise<unknown> {
  return requestJson(path)
}

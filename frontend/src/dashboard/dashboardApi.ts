import type { DashboardSnapshot } from './dashboardTypes'

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function parseDashboardSnapshot(value: unknown): DashboardSnapshot {
  if (!isRecord(value) || !isRecord(value.roadmap) || !Array.isArray(value.roadmap.stages)
      || !isRecord(value.work_slices) || !isRecord(value.sessions)
      || !isRecord(value.manager_queue) || !isRecord(value.design_questions)
      || !isRecord(value.sources)) {
    throw new Error('The manager dashboard returned an invalid response.')
  }
  return value as unknown as DashboardSnapshot
}

export async function fetchManagerDashboard(): Promise<DashboardSnapshot> {
  const response = await fetch('/api/manager-dashboard/', { headers: { Accept: 'application/json' } })
  const body: unknown = await response.json()
  if (!response.ok) {
    const message = isRecord(body) && typeof body.message === 'string' ? body.message : null
    throw new Error(message || `Dashboard request failed (${response.status})`)
  }
  return parseDashboardSnapshot(body)
}

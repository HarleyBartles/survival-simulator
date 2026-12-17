import type { DashboardSnapshot } from './dashboardTypes'

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function isString(value: unknown): value is string { return typeof value === 'string' }
function isNumberOrNull(value: unknown): boolean { return value === null || (typeof value === 'number' && Number.isFinite(value)) }
function isStringOrUndefined(value: unknown): boolean { return value === undefined || isString(value) }
function isWarnings(value: unknown): boolean {
  return value === undefined || (Array.isArray(value) && value.every((warning) => isRecord(warning)
    && isString(warning.code) && isString(warning.message)))
}
function isSource(value: unknown): value is Record<string, unknown> {
  return isRecord(value) && typeof value.available === 'boolean'
    && isStringOrUndefined(value.freshness) && isWarnings(value.warnings)
}
function isSlice(value: unknown): boolean {
  return isRecord(value) && isString(value.slice_id) && isString(value.sub_slice)
    && isString(value.status) && isString(value.current_goal)
    && isStringOrUndefined(value.assigned_session) && isStringOrUndefined(value.blocker)
    && isStringOrUndefined(value.evidence)
}
function isCountRecord(value: unknown): boolean {
  return isRecord(value) && Object.values(value).every(isNumberOrNull)
}
function isStage(value: unknown): boolean {
  return isRecord(value) && isString(value.stage_id) && isString(value.stage)
    && isString(value.scope) && isString(value.stage_status)
    && isStringOrUndefined(value.evidence) && isStringOrUndefined(value.status)
    && (value.status_counts === undefined || isCountRecord(value.status_counts))
    && (value.slice_counts === undefined || isCountRecord(value.slice_counts))
    && Array.isArray(value.slices) && value.slices.every(isSlice)
}
function isQueueItem(value: unknown): boolean {
  return isRecord(value) && isString(value.status) && isString(value.work_item)
    && isString(value.why_it_matters) && isString(value.next_action)
    && isString(value.clears_when) && isStringOrUndefined(value.verified_at)
}
function isCompletedQueueItem(value: unknown): boolean {
  return isRecord(value) && isString(value.work_item) && isString(value.verified_at)
}

function parseDashboardSnapshot(value: unknown): DashboardSnapshot {
  if (!isRecord(value) || !isSource(value.roadmap) || !Array.isArray(value.roadmap.stages)
      || !value.roadmap.stages.every(isStage)
      || (value.roadmap.status_counts !== undefined && !isCountRecord(value.roadmap.status_counts))
      || (value.roadmap.cross_stage_slices !== undefined
        && (!Array.isArray(value.roadmap.cross_stage_slices) || !value.roadmap.cross_stage_slices.every(isSlice)))
      || !isSource(value.work_slices)
      || (value.work_slices.cross_stage_items !== undefined
        && (!Array.isArray(value.work_slices.cross_stage_items) || !value.work_slices.cross_stage_items.every(isSlice)))
      || !isSource(value.sessions) || !Array.isArray(value.sessions.items)
      || !value.sessions.items.every((session) => isRecord(session) && isString(session.session)
        && isString(session.status) && isString(session.focus) && isStringOrUndefined(session.verified_at))
      || !isSource(value.manager_queue) || !Array.isArray(value.manager_queue.items)
      || !value.manager_queue.items.every(isQueueItem) || !Array.isArray(value.manager_queue.completed)
      || !value.manager_queue.completed.every(isCompletedQueueItem)
      || (value.manager_queue.status_counts !== undefined && !isCountRecord(value.manager_queue.status_counts))
      || !isSource(value.design_questions) || !Array.isArray(value.design_questions.items)
      || !value.design_questions.items.every((question) => isRecord(question) && isString(question.question)
        && isString(question.details) && isString(question.consequence) && isString(question.recommendation))
      || !isRecord(value.sources) || !isStringOrUndefined(value.sources.sessions_roster_modified_at)
      || !isStringOrUndefined(value.generated_at)
      || !isStringOrUndefined(value.roadmap.source) || !isStringOrUndefined(value.roadmap.revision)
      || !isStringOrUndefined(value.sessions.summary)) {
    throw new Error('The manager dashboard returned an invalid response.')
  }
  return value as unknown as DashboardSnapshot
}

export async function fetchManagerDashboard(): Promise<DashboardSnapshot> {
  const response = await fetch('/api/manager-dashboard/', { headers: { Accept: 'application/json' } })
  let body: unknown
  try {
    body = await response.json()
  } catch {
    throw new Error(`The manager dashboard returned unreadable JSON (${response.status}).`)
  }
  if (!response.ok) {
    const message = isRecord(body) && typeof body.message === 'string' ? body.message : null
    throw new Error(message || `Dashboard request failed (${response.status})`)
  }
  return parseDashboardSnapshot(body)
}

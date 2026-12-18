import type { DashboardSnapshot } from './dashboardTypes'

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function isString(value: unknown): value is string { return typeof value === 'string' }
function isNullableString(value: unknown): value is string | null { return value === null || isString(value) }
function isNumberOrNull(value: unknown): boolean { return value === null || (typeof value === 'number' && Number.isFinite(value)) }
function isCountRecord(value: unknown): boolean {
  return isRecord(value) && Object.values(value).every(isNumberOrNull)
}
function isWarnings(value: unknown): boolean {
  return Array.isArray(value) && value.every((warning) => isRecord(warning)
    && isString(warning.code) && isString(warning.message))
}
function isSource(value: unknown): value is Record<string, unknown> {
  return isRecord(value) && typeof value.available === 'boolean'
    && isNullableString(value.freshness) && isWarnings(value.warnings)
}
function isSlice(value: unknown): boolean {
  return isRecord(value) && isString(value.slice_id) && isString(value.stage)
    && isString(value.sub_slice) && isString(value.lifecycle_status) && isString(value.status)
    && isString(value.dependency) && isString(value.evidence) && isString(value.verified_at)
}
function isOwnerWork(value: unknown): boolean {
  return isRecord(value) && isString(value.session) && isString(value.session_status)
    && isString(value.goal_status) && isString(value.goal) && isNullableString(value.slice_id)
    && isString(value.current_work) && isString(value.next_action)
}
function isQueueItem(value: unknown): boolean {
  return isRecord(value) && isString(value.status) && isString(value.work_item)
    && isString(value.why_it_matters) && isString(value.next_action) && isString(value.clears_when)
    && isString(value.verified_at) && isNullableString(value.stage_id)
    && Array.isArray(value.pr_numbers) && value.pr_numbers.every((number) => Number.isInteger(number) && number > 0)
    && ['valid', 'missing', 'invalid'].includes(String(value.association_state))
}
function isStage(value: unknown): boolean {
  return isRecord(value) && isString(value.stage_id) && isString(value.stage)
    && isString(value.purpose) && isString(value.next_outcome) && isString(value.scope)
    && isString(value.status) && isString(value.status_detail) && isString(value.stage_status)
    && Array.isArray(value.owner_work) && value.owner_work.every(isOwnerWork)
    && Array.isArray(value.manager_queue) && value.manager_queue.every(isQueueItem)
}
function isSession(value: unknown): boolean {
  return isRecord(value) && isString(value.session) && isString(value.session_status)
    && isString(value.goal_status) && isString(value.goal) && isNullableString(value.stage_id)
    && isNullableString(value.slice_id) && isString(value.current_work) && isString(value.next_action)
    && isString(value.branch) && isString(value.worktree) && isNullableString(value.pr)
    && (value.pr_number === null || (Number.isInteger(value.pr_number) && Number(value.pr_number) > 0))
    && isNullableString(value.pr_base) && isNullableString(value.pr_head)
    && isString(value.blocker) && isString(value.clears_when) && isString(value.notes)
    && isNullableString(value.verified_at) && typeof value.legacy_card === 'boolean'
}
function isCompletedItem(value: unknown): boolean {
  return isRecord(value) && isString(value.work_item) && isString(value.verified_at)
}
function isQuestion(value: unknown): boolean {
  return isRecord(value) && isString(value.question) && isString(value.details)
    && isString(value.consequence) && isString(value.recommendation)
}
function isNullableStringOrUndefined(value: unknown): boolean { return value === undefined || isNullableString(value) }

function parseDashboardSnapshot(value: unknown): DashboardSnapshot {
  if (!isRecord(value) || !isString(value.generated_at)
      || !isSource(value.roadmap) || !isString(value.roadmap.source)
      || !isNullableString(value.roadmap.revision) || !Array.isArray(value.roadmap.stages)
      || !value.roadmap.stages.every(isStage) || !isCountRecord(value.roadmap.status_counts)
      || !Array.isArray(value.roadmap.cross_stage_work) || !value.roadmap.cross_stage_work.every(isOwnerWork)
      || !Array.isArray(value.roadmap.unassigned_work) || !value.roadmap.unassigned_work.every(isOwnerWork)
      || !Array.isArray(value.roadmap.cross_stage_queue) || !value.roadmap.cross_stage_queue.every(isQueueItem)
      || !Array.isArray(value.roadmap.unassigned_queue) || !value.roadmap.unassigned_queue.every(isQueueItem)
      || !isSource(value.work_slices) || !(value.work_slices.status_counts === null || isCountRecord(value.work_slices.status_counts))
      || !Array.isArray(value.work_slices.items) || !value.work_slices.items.every(isSlice)
      || !Array.isArray(value.work_slices.cross_stage_items) || !value.work_slices.cross_stage_items.every(isSlice)
      || !isSource(value.sessions) || !isString(value.sessions.summary)
      || !isCountRecord(value.sessions.status_counts) || !Array.isArray(value.sessions.items)
      || !value.sessions.items.every(isSession) || !isSource(value.manager_queue)
      || !isCountRecord(value.manager_queue.status_counts) || !Array.isArray(value.manager_queue.items)
      || !value.manager_queue.items.every(isQueueItem) || !Array.isArray(value.manager_queue.unassigned)
      || !value.manager_queue.unassigned.every(isQueueItem) || !Array.isArray(value.manager_queue.completed)
      || !value.manager_queue.completed.every(isCompletedItem) || !isSource(value.design_questions)
      || !Array.isArray(value.design_questions.items) || !value.design_questions.items.every(isQuestion)
      || !isRecord(value.sources) || !isString(value.sources.generated_at)
      || !isNullableStringOrUndefined(value.sources.roadmap_revision)
      || !isNullableStringOrUndefined(value.sources.work_slices_modified_at)
      || !isNullableStringOrUndefined(value.sources.sessions_roster_modified_at)
      || !isNullableStringOrUndefined(value.sources.manager_queue_modified_at)
      || !isNullableStringOrUndefined(value.sources.design_questions_modified_at)) {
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

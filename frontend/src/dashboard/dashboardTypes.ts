export interface DashboardWarning {
  code: string
  message: string
}

export interface DashboardSource {
  available: boolean
  freshness: string | null
  warnings: DashboardWarning[]
}

export interface DashboardSlice {
  slice_id: string
  stage: string
  sub_slice: string
  lifecycle_status: string
  status: string
  dependency: string
  evidence: string
  verified_at: string
}

export interface DashboardOwnerWork {
  session: string
  session_status: string
  goal_status: string
  goal: string
  slice_id: string | null
  current_work: string
  next_action: string
}

export interface DashboardQueueItem {
  status: string
  work_item: string
  why_it_matters: string
  next_action: string
  clears_when: string
  verified_at: string
  stage_id: string | null
  pr_numbers: number[]
  association_state: 'valid' | 'missing' | 'invalid'
}

export interface DashboardStage {
  stage_id: string
  stage: string
  purpose: string
  next_outcome: string
  scope: string
  status: string
  status_detail: string
  stage_status: string
  owner_work: DashboardOwnerWork[]
  manager_queue: DashboardQueueItem[]
}

export interface DashboardSession {
  session: string
  session_status: string
  goal_status: string
  goal: string
  stage_id: string | null
  slice_id: string | null
  current_work: string
  next_action: string
  branch: string
  worktree: string
  pr: string | null
  pr_number: number | null
  pr_base: string | null
  pr_head: string | null
  blocker: string
  clears_when: string
  notes: string
  verified_at: string | null
  legacy_card: boolean
}

export interface DashboardSnapshot {
  generated_at: string
  roadmap: DashboardSource & {
    source: string
    revision: string | null
    stages: DashboardStage[]
    status_counts: Record<string, number | null>
    cross_stage_work: DashboardOwnerWork[]
    unassigned_work: DashboardOwnerWork[]
    cross_stage_queue: DashboardQueueItem[]
    unassigned_queue: DashboardQueueItem[]
  }
  work_slices: DashboardSource & {
    status_counts: Record<string, number | null> | null
    items: DashboardSlice[]
    cross_stage_items: DashboardSlice[]
  }
  sessions: DashboardSource & {
    summary: string
    status_counts: Record<string, number | null>
    items: DashboardSession[]
  }
  manager_queue: DashboardSource & {
    status_counts: Record<string, number | null>
    items: DashboardQueueItem[]
    unassigned: DashboardQueueItem[]
    completed: Array<{ work_item: string; verified_at: string }>
  }
  design_questions: DashboardSource & {
    items: Array<{ question: string; details: string; consequence: string; recommendation: string }>
  }
  sources: {
    roadmap_revision: string | null
    generated_at: string
    work_slices_modified_at: string | null
    sessions_roster_modified_at: string | null
    manager_queue_modified_at: string | null
    design_questions_modified_at: string | null
  }
}

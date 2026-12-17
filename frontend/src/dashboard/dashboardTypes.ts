export interface DashboardWarning {
  code: string
  message: string
}

export interface DashboardSlice {
  slice_id: string
  sub_slice: string
  status: string
  current_goal: string
  assigned_session?: string
  blocker?: string
  evidence?: string
}

export interface DashboardStage {
  stage_id: string
  stage: string
  scope: string
  evidence?: string
  status?: string
  stage_status: string
  status_counts?: Record<string, number | null>
  slice_counts?: Record<string, number | null>
  slices: DashboardSlice[]
}

export interface DashboardQueueItem {
  status: string
  work_item: string
  why_it_matters: string
  next_action: string
  clears_when: string
  verified_at?: string
}

export interface DashboardCompletedItem {
  work_item: string
  verified_at: string
}

export interface DashboardSource {
  available: boolean
  freshness?: string
  warnings?: DashboardWarning[]
}

export interface DashboardSnapshot {
  generated_at?: string
  roadmap: DashboardSource & {
    source?: string
    revision?: string
    stages: DashboardStage[]
    status_counts?: Record<string, number | null>
    cross_stage_slices?: DashboardSlice[]
  }
  work_slices: DashboardSource & { cross_stage_items?: DashboardSlice[] }
  sessions: DashboardSource & {
    summary?: string
    items: Array<{ session: string; status: string; focus: string; verified_at?: string }>
  }
  manager_queue: DashboardSource & {
    status_counts?: Record<string, number | null>
    items: DashboardQueueItem[]
    completed: DashboardCompletedItem[]
  }
  design_questions: DashboardSource & {
    items: Array<{ question: string; details: string; consequence: string; recommendation: string }>
  }
  sources: { sessions_roster_modified_at?: string }
}

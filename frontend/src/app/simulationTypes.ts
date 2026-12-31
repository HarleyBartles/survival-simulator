import type { PlaybackEvent } from '../eventPlayback'
import type { MapConnection, MapLocation } from '../floorUtils'

export interface Person {
  id: number | string
  code?: string
  name: string
  role: string
  floor: number
  location_id: string
  location_name: string
  needs: Record<string, number>
  activity?: { kind?: string; status?: string; stage?: string; target?: string; remaining_seconds?: number; wait_reason?: string; route?: Array<{ to: string }>; route_index?: number }
  conditions?: { wet?: boolean }
  age?: number | null
  intention_label?: string
  party_code?: string
  staff_profile?: { title?: string; department?: string; reports_to?: { name: string } }
  staff_schedule?: { status?: string; next_shift_at?: number | null; next_shift_label?: string; duty_state?: string; shift_label?: string; break_available?: boolean; next_break_start?: number; next_break_end?: number }
  staff_task?: { code?: string; label?: string; meaning?: string; status?: string; room?: string; target?: string; review_at?: number }
  staff_task_offers?: Array<{ id: string; meaning: string; target?: string; candidate_count: number; offered_by_name: string; offer_expires_at?: number }>
  room_visit?: { id: string; visit_id?: number; person_id?: number; room: string; status: string; role: string; response?: string; requested_at: number; deadline_at?: number; requester_name?: string; latest_outcome?: { outcome: string } }
  water_journey?: { id: number; status: string; source_location_code: string; started_at: number; deadline_at?: number | null; remaining_seconds: number }
  meal_service_wait?: { id: number; status: 'travelling' | 'waiting'; started_at: number; deadline_at: number; service_open_at: number; remaining_seconds: number }
  latest_water_outcome?: { journey_id: number; status: 'arrived' | 'complete' | 'interrupted' | 'failed'; source_location_code: string; completed_at?: number | null }
  recreation_episode?: { id: number; status: 'travelling' | 'watching'; room_code: string; deadline_at: number; remaining_seconds: number }
  latest_recreation_outcome?: { episode_id: number; activity_code: 'watch_tv'; room_code: string; completed_at: number }
}

export interface MapGeometry { x: number; y: number; width: number; height: number }
export interface MarkerGrid { slots: Array<{ x: number; y: number }>; overflow_count: number; display_count: number; marker_radius: number; selected_marker_radius: number }
export interface SimulationLocation extends MapLocation {
  name: string
  occupant_capacity: number
  activities?: string[]
  map_geometry?: MapGeometry
  marker_grid?: MarkerGrid
}
export interface SimulationConnection extends MapConnection {
  door: { x: number; y: number; axis: 'horizontal' | 'vertical' }
}
export interface Decision { id: number; status: string; claim_is_stale?: boolean; claim_age_seconds?: number; error_code?: string; person_name?: string; attempt_count?: number }
export interface DecisionSignal {
  boundary_sequence: number
  current_decision_id?: number | null
  owner_name?: string
  previous_applied_decision_id?: number | null
}
export interface SimulationRun {
  id: number
  execution_version?: string
  available_person_choice?: boolean
  status: string
  worker_lease?: { status: 'unclaimed' | 'active' | 'expired'; heartbeat_at: string | null; expires_at: string | null }
  observation_end_seconds?: number | null
  observation_window_ended?: boolean
  scenario: string
  seed: number | string
  bootstrap_ruleset: string
  provider: string
  meal_slot_capacity: number
  meal_preparation_seconds: number
  meal_eating_seconds: number
  guest_room_cleaning_seconds: number
  clock: string
  day: number
  simulation_time: number
  revision: number
  counts: { people: number; events: number; activities: number; evidence: number }
  guest_counts?: { expected: number; present: number; pending_arrivals: number }
  pending_decisions: Decision[]
  people: Person[]
  locations: SimulationLocation[]
  connections: SimulationConnection[]
  events: PlaybackEvent[]
  staff_tasks: Array<{ id: number; label: string; meaning: string; status: string; target?: string; offered_to_id?: number; offered_by_name?: string; offered_to_name?: string; offer_expires_at?: number; owner_name?: string; available_at?: number }>
  decision_input_signals: DecisionSignal[]
  meal_service?: {
    unresolved_orders: number
    orders: { served: number; cancelled: number }
    preparations: { preparing: number }
    seats: Array<{ location_code: string; location_name: string; occupants: string[]; in_use: number; capacity: number }>
    active_preparations: Array<{ code: string; location: string; cook_name: string; slot_number: number; remaining_seconds: number; status: string }>
    active_eating?: Array<{ code: string; person_name: string; remaining_seconds: number }>
    seated_wait_reviews?: Array<{ code: string; person_name: string; elapsed_seconds: number; review_in_seconds: number }>
  }
  reception_service?: {
    queued: number
    in_service: number
    capacity: number
    service_seconds: number
    requests: Record<string, number>
    guest_check_in?: { scheduled: number; arrived: number; waiting: number; servicing: number; paused: number; travelling: number; checked_in: number }
  }
}

export interface RunSummary { id: number; clock: string; status: string }
export interface EventHistory {
  runId: number | null
  events: PlaybackEvent[]
  limit: number
  hasOlder: boolean | null
  loading: boolean
}
export interface EventPlayback {
  runId: number | null
  events: readonly PlaybackEvent[]
  cursorSequence: number | null
  playing: boolean
}
export interface EventHistory {
  runId: number | null
  events: PlaybackEvent[]
  limit: number
  hasOlder: boolean | null
  loading: boolean
}
export interface EventPlayback {
  runId: number | null
  events: readonly PlaybackEvent[]
  cursorSequence: number | null
  playing: boolean
}
export interface HistoryRecord {
  id?: string | number
  kind?: string
  code?: string
  status?: string
  answer?: { option_id?: string }
  response?: string | { result?: string; status?: string; effective_at?: number; message?: string }
  role?: string
  room?: string
  requested_at?: number
  service_window?: string
  source?: string
  source_event_sequence?: number
  learned_at?: number
  effective_at?: number
  corrects_event_sequence?: number
  subject_id?: string | number
  subject_kind?: string
  predicate?: string
  value?: unknown
  evidence?: Array<Record<string, string | number | boolean | null>>
  latest_outcome?: { outcome: string; time: number }
  observed_busy?: number
  observed_queue_ahead?: number
  queued_at?: number
  service_started_at?: number
  remaining_seconds?: number
  ready_at?: number
  served_at?: number
  activity_status?: string
  service_location?: string
  causal_decision_id?: number
  causal_event_sequence?: number
  response_event_sequence?: number
  question_code?: string
  attempt_count?: number
  claim_is_stale?: boolean
  claim_age_seconds?: number
  provider_evidence?: { attempts?: Array<{ provider: string; model?: string; outcome: string; elapsed_ms?: number; usage?: { input_tokens?: number; output_tokens?: number } }>; winner?: { provider?: string; model?: string }; resolution?: string }
  reasons?: string[]
  error_code?: string
  fallback_ready?: boolean
  started_at?: number
  time?: number
  sequence?: number
  clock?: string
  person_name?: string
  floor?: number
  is_pressure_deferral_event?: boolean
  is_staff_task_offer_event?: boolean
  activity_code?: string
  created_sequence?: number
  selected_option?: { label?: string }
  repeat_count?: number
  review_at?: number | null
  event_sequence?: number
  default?: boolean
  label?: string
  [key: string]: unknown
}

export interface MealHistoryRecord extends HistoryRecord {
  service_window: string
  status: string
  requested_at: number
  activity_status: string
}
export interface ReceptionHistoryRecord extends HistoryRecord {
  question_code: string
  status: string
  queued_at: number
  observed_queue_ahead: number
  response?: { result?: string; status?: string; effective_at?: number; message?: string } | string
}
export interface UnderstandingRecord extends HistoryRecord {
  subject_kind: string
  subject_id: string | number
  predicate: string
  effective_at: number
  evidence: Array<Record<string, string | number | boolean | null>>
}
export interface EvidenceRecord extends HistoryRecord {
  subject_kind: string
  subject_id: string | number
  predicate: string
  learned_at: number
  effective_at: number
}
export interface MealScheduleCommunicationRecord {
  sender_code: string
  sender_name: string
  recipient_code: string
  communicated_at: number
  source_event_sequence: number
  meal_service_windows: Record<string, { start_seconds: number; end_seconds: number }>
}
export interface DecisionHistoryRecord extends HistoryRecord {
  reasons: string[]
  provider_evidence?: { attempts?: Array<{ provider: string; model?: string; outcome: string; elapsed_ms?: number; usage?: { input_tokens?: number; output_tokens?: number } }>; winner?: { provider?: string; model?: string }; resolution?: string }
}
export interface ActivityHistoryRecord extends HistoryRecord { kind: string; started_at: number }
export interface PersonEventHistoryRecord extends HistoryRecord { kind: string; time: number; sequence: number }

export interface PersonDetail extends Record<string, unknown> {
  id: number | string
  room_visit?: { id: string; visit_id?: number; person_id?: number; room: string; status: string; role: string; response?: string; requested_at: number; deadline_at?: number; requester_name?: string; latest_outcome?: { outcome: string } }
  meal_history: MealHistoryRecord[]
  reception_service_history: ReceptionHistoryRecord[]
  meal_schedule_communications?: MealScheduleCommunicationRecord[]
  known_understanding: UnderstandingRecord[]
  known_evidence: EvidenceRecord[]
  pressure_deferrals: Record<string, { repeat_count: number; review_at?: number | null }>
  decision_history: DecisionHistoryRecord[]
  activities: ActivityHistoryRecord[]
  events: PersonEventHistoryRecord[]
  room_visits: Array<HistoryRecord & { room: string; status: string; role: string; response: string; requested_at: number }>
  guest_check_in?: { status: 'arrived' | 'waiting' | 'servicing' | 'paused' | 'travelling' | 'checked_in' | 'expired'; wait_deadline?: number; service_deadline?: number; travel_deadline?: number } | null
  history_has_older?: Record<string, boolean>
  meal_seat_wait?: { status: string; people_ahead: number; deadline_at: number; remaining_seconds: number; service_window?: string }
  meal_service_wait?: { id: number; status: 'travelling' | 'waiting'; started_at: number; deadline_at: number; service_open_at: number; remaining_seconds: number }
  fatigue_profile?: { growth_per_hour: number; tolerance: number; recovery_seconds: number } | null
  sleep?: { kind: string; status: string; selected_at: number; predicted_wake_at: number; wake_at: number | null; wake_reason: string; door_dnd: boolean } | null
}

export interface HistoryPage { records: HistoryRecord[]; has_older: boolean }

export type Run = {
  id: string; status: string; version: number; time: number; start_time_seconds: number; duration: number; last_moment: number | null;
  summary: Record<string, number>; resources: Record<string, number | boolean>;
  error: null | { request_id: string; code: string; message: string; attempts: number };
  parent: string | null; pause_requested: boolean; stop_requested: boolean;
  worker?: SystemHealth['worker']; decision_phase?: string; pending_decisions?: number;
  open_moment_sequence?: number | null;
  answered_decisions?: number; decision_reasons?: {person_id: string; reasons: string[]}[];
  recent_boundaries?: {sequence: number; game_time: number; game_seconds: number; wall_seconds: number | null; decision_count: number}[];
  recent_wait_reviews?: {person_id: string; person_name: string; time: number; reason: string; duration_seconds: number | null}[];
  repeated_short_waits?: {person_id: string; person_name: string; time: number; reason: string; duration_seconds: number | null}[];
};
export type SystemHealth = {
  status: string;
  ready: boolean;
  worker: { available: boolean; online: boolean; compatible: boolean; required_version: number;
    supported_snapshot_versions: number[]; state: string; last_seen: string | null; run_id: string | null };
};
export type Occupant = { id: string; name: string; role: string; health: string; infection: string };
export type Location = { id: string; kind: string; occupants: Occupant[] };
export type Connection = { from: string; to: string; door: string | null };
export type SimEvent = { id: string; moment: number; kind: string; actors: string[]; location: string | null; data: Record<string, unknown> };
export type PersonDecision = { request_id: string; moment_sequence: number; request: unknown; answer: unknown };
export type PersonDetails = {
  person: { id: string; name: string; role: string; location: string; [key: string]: unknown };
  related_people: { person_id: string; name: string; role: string; relationship_role: string | null; care_role: string | null; trust: number | null; importance: number | null; description: string | null }[];
  clock: { start_time_seconds: number; elapsed_seconds: number };
  decisions: PersonDecision[];
  next_decision_cursor: number | null;
};

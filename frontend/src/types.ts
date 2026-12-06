export type Run = {
  id: string; status: string; time: number; duration: number; last_moment: number | null;
  summary: Record<string, number>; resources: Record<string, number | boolean>;
  error: null | { request_id: string; code: string; message: string; attempts: number };
  parent: string | null; pause_requested: boolean; stop_requested: boolean;
};
export type Occupant = { id: string; name: string; role: string; health: string; infection: string };
export type Location = { id: string; kind: string; occupants: Occupant[] };
export type Connection = { from: string; to: string; door: string | null };
export type SimEvent = { id: string; moment: number; kind: string; actors: string[]; location: string; data: Record<string, unknown> };
export type PersonDecision = { request_id: string; moment_sequence: number; request: unknown; answer: unknown };
export type PersonDetails = {
  person: { id: string; name: string; role: string; location: string; [key: string]: unknown };
  decisions: PersonDecision[];
  next_decision_cursor: number | null;
};

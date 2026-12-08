import type { Connection, Location, PersonDetails, Run, SimEvent, SystemHealth } from './types';

async function parse<T>(response: Response): Promise<T> {
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.error || `Request failed (${response.status})`);
  return body as T;
}
async function get<T>(url: string): Promise<T> { return parse<T>(await fetch(url)); }
async function post<T>(url: string, body: unknown = {}): Promise<T> {
  await fetch('/api/csrf/');
  const token = document.cookie.split('; ').find(value => value.startsWith('csrftoken='))?.split('=')[1] ?? '';
  return parse<T>(await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-CSRFToken': decodeURIComponent(token) }, body: JSON.stringify(body) }));
}
const root = (id: string) => `/api/runs/${encodeURIComponent(id)}/`;
export const api = {
  roadmapProgress: () => get<RoadmapProgress>('/api/roadmap-progress/'),
  health: () => get<SystemHealth>('/api/health/'),
  list: () => get<{runs: Run[]}>('/api/runs/'),
  create: (seed: number) => post<Run>('/api/runs/', {seed}),
  run: (id: string) => get<Run>(root(id)),
  locations: (id: string) => get<{locations: Location[]; connections: Connection[]}>(`${root(id)}locations/`),
  person: (id: string, personId: string, before?: number) => get<PersonDetails>(`${root(id)}people/${encodeURIComponent(personId)}/${before === undefined ? '' : `?before=${before}`}`),
  events: (id: string, cursor?: number) => get<{events: SimEvent[]; next_cursor: number | null}>(`${root(id)}events/${cursor ? `?cursor=${cursor}` : ''}`),
  control: (id: string, action: string) => post<Run>(`${root(id)}${action}/`),
  announce: (id: string, kind: string, text: string) => post(`${root(id)}announcements/`, {kind, text}),
  fork: (id: string, sequence: number) => post<Run>(`${root(id)}fork/`, {sequence}),
};

export type RoadmapProgress = {
  plans: {id:string; title:string; status:string; path:string|null; paths?:string[]; missing_paths?:string[]; plan_file_status:'present'|'missing'|'not_planned'; tasks:{text:string;complete:boolean}[]; task_complete:number; task_total:number}[];
  plan_complete:number; plan_total:number; task_complete:number; task_total:number;
};

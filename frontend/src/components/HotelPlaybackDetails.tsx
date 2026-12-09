import {scenarioClockWithSeconds} from '../clock';

type Activity = {kind:string; label?:string; activity?:string; origin?:string; destination?:string; status:string; ends_at:number} | null;
type WorkTask = {id:string; type:string; purpose:string; room_id?:string; location_id?:string; status:string;
  owner_id:string|null; progress_seconds:number; duration_seconds:number; due_at:number; review_at:number|null;
  waiting_reason?:string|null; result?:Record<string,unknown>|null;
  last_outcome?:{status?:string; reason?:string|null; time?:number}|null} | null;

export function NeedDetails({needs}: {needs?:Record<string, number>}) {
  if (!needs) return null;
  return <><h4>Needs</h4><ul>{Object.entries(needs).map(([need,value]) =>
    <li key={need}>{need.replaceAll('_',' ')} · {Math.round(value)}</li>)}</ul></>;
}

export function ActivityDetails({activity, startTime}: {activity:Activity; startTime:number}) {
  if (!activity) return null;
  const label = activity.kind === 'travel'
    ? `Travelling from ${(activity.origin ?? '').replaceAll('_',' ')} to ${(activity.destination ?? '').replaceAll('_',' ')}`
    : activity.label ?? (activity.kind === 'recreation'
      ? String(activity.activity ?? 'leisure activity').replaceAll('_',' ')
      : activity.kind.replaceAll('_',' '));
  return <><h4>Activity</h4><p>{label}<br/><small>{activity.status} · until {scenarioClockWithSeconds(startTime, activity.ends_at)}</small></p></>;
}

export function WorkTaskDetails({task}: {task:WorkTask}) {
  if (!task) return null;
  const progress = Math.max(0, Math.min(task.duration_seconds, task.progress_seconds));
  const location = task.location_id ?? task.room_id ?? 'unknown location';
  const outcome = task.last_outcome ?? task.result;
  return <><h4>Work task</h4><p>{task.purpose}<br/>
    <small>{task.status.replaceAll('_',' ')} · {location.replaceAll('_',' ')} · {progress} / {task.duration_seconds} seconds</small></p>
    {task.waiting_reason&&<p><small>{task.waiting_reason}</small></p>}
    {outcome&&<p><small>Last outcome: {String(outcome.status??'recorded').replaceAll('_',' ')}
      {outcome.reason?` · ${String(outcome.reason).replaceAll('_',' ')}`:''}</small></p>}
    <progress aria-label="Work task progress" max={task.duration_seconds} value={progress}/></>;
}

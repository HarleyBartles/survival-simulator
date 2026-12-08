import {scenarioClockWithSeconds} from '../clock';

type Activity = {kind:string; label?:string; activity?:string; origin?:string; destination?:string; status:string; ends_at:number} | null;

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

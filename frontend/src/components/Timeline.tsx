import type { SimEvent } from '../types';
import { scenarioClock } from '../clock';

function familySummary(event: SimEvent, people: Map<string, string>) {
  const value = (key: string) => typeof event.data[key] === 'string' ? event.data[key] as string : '';
  const names = (ids: unknown) => Array.isArray(ids)
    ? ids.map(id => typeof id === 'string' ? people.get(id) ?? id : '').filter(Boolean).join(', ')
    : '';
  const actorNames = names(event.actors);
  const destination = value('destination').replaceAll('_', ' ');
  const room = value('room_id').replaceAll('_', ' ');
  const visitors = names(event.data.visitor_ids);
  const hosts = names(event.actors.filter(id => !Array.isArray(event.data.visitor_ids)
    || !event.data.visitor_ids.includes(id)));
  const purpose = value('purpose').replaceAll('_', ' ');
  const location = typeof event.location === 'string'
    ? event.location.replaceAll('_', ' ') : '';
  const statedReason = value('stated_reason');
  const roomCleaning = room || 'the assigned room';
  const taskWorker = people.get(value('worker_id')) ?? (value('worker_id') || 'a housekeeper');
  const managerName = people.get(event.actors[0]) ?? event.actors[0] ?? 'The manager';
  if (event.kind === 'guest_service_request_delivered')
    return `${people.get(value('requester_id')) ?? actorNames} requested room cleaning for ${roomCleaning}.`;
  if (event.kind === 'guest_service_request_forwarded')
    return `${people.get(event.actors[0]) ?? event.actors[0] ?? 'Reception'} forwarded the room-cleaning request for ${roomCleaning} to ${people.get(event.actors[1]) ?? 'the manager'}.`;
  if (event.kind === 'guest_service_request_forward_failed')
    return `The room-cleaning request for ${roomCleaning} was not forwarded because the manager was unavailable.`;
  if (event.kind === 'guest_service_request_expired')
    return `The room-cleaning request for ${roomCleaning} expired without a manager response.`;
  if (event.kind === 'manager_task_created_and_offered')
    return `${managerName} created a cleaning task for ${roomCleaning} and offered it to ${taskWorker}.`;
  if (event.kind === 'manager_task_linked_and_offered')
    return `${managerName} linked the request to an existing cleaning task for ${roomCleaning} and offered it to ${taskWorker}.`;
  if (event.kind === 'manager_task_linked_to_active_task')
    return `${actorNames} linked the room-cleaning request for ${roomCleaning} to an active task.`;
  if (event.kind === 'manager_guest_request_declined')
    return `${actorNames} declined the room-cleaning request for ${roomCleaning}.`;
  if (event.kind === 'manager_guest_request_deferred')
    return `${actorNames} deferred the room-cleaning request for ${roomCleaning}.`;
  if (event.kind === 'staff_task_offer_accepted')
    return `${people.get(event.actors[0]) ?? actorNames} accepted the cleaning task for ${roomCleaning}.`;
  if (event.kind === 'staff_task_offer_declined')
    return `${people.get(event.actors[0]) ?? actorNames} declined the cleaning task for ${roomCleaning}.`;
  if (event.kind === 'staff_task_offer_deferred')
    return `${people.get(event.actors[0]) ?? actorNames} deferred the cleaning task for ${roomCleaning}.`;
  if (event.kind === 'work_task_completed' && value('task_id').startsWith('clean-'))
    return `${actorNames} completed room cleaning in ${roomCleaning}.`;
  if (event.kind === 'room_access_requested') {
    const action = purpose === 'emergency shelter' ? 'asked for emergency shelter' : 'asked to visit';
    return `${visitors || actorNames} ${action} in ${room}.`
      + (statedReason ? ` They reported: ${statedReason}` : '');
  }
  if (event.kind === 'room_access_admitted') return `${hosts || 'A resident'} admitted ${visitors} to ${room} for ${purpose}.`;
  if (event.kind === 'room_access_refused') return `${hosts || 'A resident'} refused ${visitors} entry to ${room}.`;
  if (event.kind === 'room_access_expired') return `The request to enter ${room} expired without access.`;
  if (event.kind === 'room_access_entered') return `${actorNames} entered ${room} for ${purpose}.`;
  if (event.kind === 'room_access_exited') return `${actorNames} left ${room}.`
    + (event.data.visit_closed === true ? ' The visit permission ended.' : '');
  if (event.kind === 'staff_room_entered') return `${actorNames} entered ${room} for assigned ${purpose}.`;
  if (event.kind === 'security_room_entered') return `${actorNames} entered ${room} after observing an immediate threat.`;
  if (event.kind === 'family_travel_proposed') return `Family trip proposed to ${destination}.`;
  if (event.kind === 'family_child_response') {
    const response = value('response');
    const label = response === 'family_travel:follow' ? 'agreed to go'
      : response === 'family_travel:hesitate' ? 'asked the guardian to reconsider'
        : response === 'family_travel:refuse' ? 'refused the trip'
          : response.startsWith('family_travel:negotiate:')
            ? `proposed going to ${response.split(':').at(-1)?.replaceAll('_', ' ')}`
            : 'chose an independent response';
    return `${actorNames} ${label}.`;
  }
  if (event.kind === 'family_guardian_reviewed') {
    const choice = value('choice');
    const left = names(event.data.left_at_origin);
    return `${actorNames} chose to ${choice.replace('family_travel:', '').replaceAll('_', ' ')}.`
      + (left ? ` Staying behind: ${left}.` : ' Everyone willing traveled together.');
  }
  if (event.kind === 'family_travel_started') return `Family travel to ${destination} started with ${actorNames}.`;
  if (event.kind === 'family_travel_interrupted') return `Family travel interrupted: ${value('reason').replaceAll('_', ' ')}.`;
  if (event.kind === 'family_travel_arrived') return `Family arrived${location ? ` at ${location}` : ''}.`;
  if (event.kind === 'family_help_offered') return `${names(event.actors.slice(0, 1))} offered to help ${names(event.actors.slice(1))}.`;
  if (event.kind === 'family_help_called') return `${actorNames} called for help finding their family.`;
  if (event.kind === 'family_member_separated') return `${actorNames} became separated${location ? ` at ${location}` : ''}.`;
  if (event.kind === 'family_sighting_reported') return `${names(event.actors.slice(0, 1))} heard from ${names(event.actors.slice(1))} that ${names([value('target_person_id')])} was last seen at ${value('location').replaceAll('_', ' ')}.`;
  if (event.kind === 'family_help_refused') return `${names(event.actors.slice(0, 1))} declined an offer of help from ${names(event.actors.slice(1))}.`;
  if (event.kind === 'family_help_offer_expired') return `A help offer for ${names(event.actors.slice(1))} expired before it could be accepted.`;
  if (event.kind === 'family_help_offer_unavailable') return `A help offer for ${names(event.actors.slice(1))} was no longer available.`;
  if (event.kind === 'family_temporary_care_started') return `${names(event.actors.slice(0, 1))} took temporary care of ${names(event.actors.slice(1))}.`;
  if (event.kind === 'family_temporary_care_ended') return `Temporary care ended: ${value('end_reason').replaceAll('_', ' ')}.`;
  if (event.kind === 'family_reunion_search_started') return `${actorNames} started a reunion search toward ${destination}.`;
  if (event.kind === 'family_care_journey_started') return `${actorNames} traveled together to ${destination}.`;
  if (event.kind === 'family_reunited') return `${actorNames} reunited${location ? ` at ${location}` : ''}.`;
  if (event.kind === 'recreation_completed') return `${actorNames} finished ${value('activity').replaceAll('_', ' ')}.`;
  return null;
}

export default function Timeline({events, startTimeSeconds, more, people, selectPerson}: {
  events: SimEvent[]; startTimeSeconds: number; more?: () => void; people: Map<string, string>; selectPerson: (id: string) => void;
}) {
  return <section><h2>Timeline</h2>{events.length === 0 ? <p>No events yet.</p> : <ol>{events.map(event =>
    <li key={event.id}><strong>{scenarioClock(startTimeSeconds, event.moment)}</strong> {familySummary(event, people) ?? event.kind.replaceAll('_', ' ')}{' '}
      {event.location && <>at <a href={`#hotel-location-${event.location}`}>{event.location.replaceAll('_', ' ')}</a>{' '}</>}
      {event.actors.map((actor, index) => <span key={actor}>{index > 0 ? ', ' : ''}
        <button className="timeline-link" onClick={() => selectPerson(actor)}
          aria-label={`View ${people.get(actor) ?? actor}`}>{people.get(actor) ?? actor}</button>
      </span>)}
      {Object.keys(event.data).length > 0 && <details><summary>Details</summary><pre>{JSON.stringify(event.data, null, 2)}</pre></details>}</li>)}</ol>}
    {more && <button onClick={more}>Load more events</button>}</section>;
}

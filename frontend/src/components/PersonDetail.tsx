import type { PersonDetails } from '../types';
import { formatElapsedTime, scenarioClock } from '../clock';

export default function PersonDetail({details, close, onLoadEarlier}: {details: PersonDetails; close: () => void; onLoadEarlier: () => void}) {
  const {person, decisions, related_people: relatedPeople = []} = details;
  const history = Array.isArray(person.history) ? person.history as Record<string, unknown>[] : [];
  const background = history.filter(item => item.provenance === 'generated_background');
  const liveHistory = history.filter(item => item.provenance !== 'generated_background');
  const profileFields = ['traits', 'panic', 'concerns', 'priorities', 'skills', 'health', 'infection', 'needs',
    'knowledge', 'attempts', 'possessions', 'activity', 'known_person_locations', 'known_room_locations',
    'job', 'service_requests', 'task_offers', 'role_task_offers', 'work_tasks',
    'pending_room_access_request_ids', 'room_access_authority', 'family_separations', 'temporary_care'];
  return <section><div className="heading"><h2>{person.name}</h2><button onClick={close}>Close</button></div>
    <p>{person.role}{typeof person.job === 'object' && person.job !== null
      ? ` · ${String((person.job as Record<string, unknown>).title).replaceAll('_', ' ')} · ${String((person.job as Record<string, unknown>).department).replaceAll('_', ' ')}` : ''}
      {typeof person.age === 'number' ? ` · age ${person.age}` : ''}{person.gender ? ` · ${String(person.gender)}` : ''}</p>
    {typeof person.job === 'object' && person.job !== null
      && typeof (person.job as Record<string, unknown>).supervisor_id === 'string'
      && <p>Reports to {relatedPeople.find(relation => relation.person_id === (person.job as Record<string, unknown>).supervisor_id)?.name
        ?? String((person.job as Record<string, unknown>).supervisor_id)}</p>}
    {typeof person.family_role === 'string' && <p>Family role: {person.family_role}</p>}
    {typeof person.temporary_caregiver_id === 'string' && <p>Temporary caregiver: {relatedPeople.find(relation => relation.person_id === person.temporary_caregiver_id)?.name ?? person.temporary_caregiver_id}</p>}
    {typeof person.temporary_care === 'object' && person.temporary_care !== null && <p>Temporary care: {JSON.stringify(person.temporary_care)}</p>}
    <p>{scenarioClock(details.clock.start_time_seconds, details.clock.elapsed_seconds)}
      {' '}· elapsed {formatElapsedTime(details.clock.elapsed_seconds)}</p>
    <p>Location: {String(person.location).replaceAll('_', ' ')}</p>
    {typeof person.bedroom === 'string' && <p>Assigned room: {person.bedroom.replaceAll('_', ' ')}</p>}
    <details open><summary>Family and relationships</summary>
      {Array.isArray(person.guardians) && person.guardians.length > 0 && <p>Guardians: {(person.guardians as string[]).map(id => relatedPeople.find(relation => relation.person_id === id)?.name ?? id).join(', ')}</p>}
      {Array.isArray(person.dependents) && person.dependents.length > 0 && <p>Dependents: {(person.dependents as string[]).map(id => relatedPeople.find(relation => relation.person_id === id)?.name ?? id).join(', ')}</p>}
      {relatedPeople.length > 0 ? <ul>{relatedPeople.map(relation => <li key={relation.person_id}>
        {person.name} → {relation.name}: {relation.relationship_role ?? relation.role}
        {relation.care_role ? ` (${relation.care_role})` : ''}
        {relation.trust !== null ? ` · trust ${relation.trust}` : ''}
        {relation.importance !== null ? ` · importance ${relation.importance}` : ''}
        {relation.description ? ` · ${relation.description}` : ''}
      </li>)}</ul> : <p>No recorded relationships</p>}
    </details>
    <details><summary>Before Day 1, 18:00 ({background.length})</summary>
      {background.length ? <ul>{background.map((item, index) => <li key={String(item.id ?? index)}>{String(item.description ?? item.kind)}</li>)}</ul> : <p>No generated background recorded.</p>}
    </details>
    <details><summary>Simulation history ({liveHistory.length})</summary>
      {liveHistory.length ? <ul>{liveHistory.map((item, index) => <li key={String(item.id ?? index)}>{String(item.description ?? item.kind)}</li>)}</ul> : <p>No simulation events recorded.</p>}
    </details>
    {profileFields.map(key => <details key={key} open={['health', 'needs', 'concerns', 'activity'].includes(key)}><summary>{key[0].toUpperCase() + key.slice(1)}</summary><pre>{JSON.stringify(person[key] ?? null, null, 2)}</pre></details>)}
    <details><summary>Decisions ({decisions.length})</summary><pre>{JSON.stringify(decisions, null, 2)}</pre></details>
    {details.next_decision_cursor !== null && <button onClick={onLoadEarlier}>Load earlier decisions</button>}
  </section>;
}

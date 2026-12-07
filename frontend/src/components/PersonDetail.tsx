import type { PersonDetails } from '../types';
import { scenarioClock } from '../clock';

export default function PersonDetail({details, close, onLoadEarlier}: {details: PersonDetails; close: () => void; onLoadEarlier: () => void}) {
  const {person, decisions} = details;
  return <section><div className="heading"><h2>{person.name}</h2><button onClick={close}>Close</button></div>
    <p>{person.role}</p><p>{scenarioClock(details.clock.start_time_seconds, details.clock.elapsed_seconds)}
      {' '}· elapsed {Math.floor(details.clock.elapsed_seconds / 3600)}h {Math.floor(details.clock.elapsed_seconds % 3600 / 60)}m</p>
    <p>Location: {String(person.location).replaceAll('_', ' ')}</p>
    {['age', 'gender', 'traits', 'panic', 'concerns', 'priorities', 'skills', 'health', 'infection', 'needs', 'relationships', 'knowledge', 'history', 'attempts', 'possessions', 'activity'].map(key =>
      <details key={key} open={['health', 'needs', 'concerns', 'activity', 'panic'].includes(key)}><summary>{key[0].toUpperCase() + key.slice(1)}</summary><pre>{JSON.stringify(person[key] ?? null, null, 2)}</pre></details>)}
    <details><summary>Decisions ({decisions.length})</summary><pre>{JSON.stringify(decisions, null, 2)}</pre></details>
    {details.next_decision_cursor !== null && <button onClick={onLoadEarlier}>Load earlier decisions</button>}
  </section>;
}

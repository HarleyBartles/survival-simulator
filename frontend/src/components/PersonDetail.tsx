import type { PersonDetails } from '../types';

export default function PersonDetail({details, close}: {details: PersonDetails; close: () => void}) {
  const {person, decisions} = details;
  return <section><div className="heading"><h2>{person.name}</h2><button onClick={close}>Close</button></div>
    <p>{person.role}</p><p>Location: {String(person.location).replaceAll('_', ' ')}</p>
    {['traits', 'priorities', 'skills', 'health', 'infection', 'needs', 'relationships', 'knowledge', 'history', 'possessions', 'activity'].map(key =>
      <details key={key} open={['health', 'needs', 'knowledge'].includes(key)}><summary>{key[0].toUpperCase() + key.slice(1)}</summary><pre>{JSON.stringify(person[key] ?? null, null, 2)}</pre></details>)}
    <details><summary>Decisions ({decisions.length})</summary><pre>{JSON.stringify(decisions, null, 2)}</pre></details>
  </section>;
}

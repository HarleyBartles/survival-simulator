import type { SimEvent } from '../types';
import { scenarioClock } from '../clock';

export default function Timeline({events, startTimeSeconds, more, people, selectPerson}: {
  events: SimEvent[]; startTimeSeconds: number; more?: () => void; people: Map<string, string>; selectPerson: (id: string) => void;
}) {
  return <section><h2>Timeline</h2>{events.length === 0 ? <p>No events yet.</p> : <ol>{events.map(event =>
    <li key={event.id}><strong>{scenarioClock(startTimeSeconds, event.moment)}</strong> {event.kind.replaceAll('_', ' ')} at{' '}
      <a href={`#hotel-location-${event.location}`}>{event.location.replaceAll('_', ' ')}</a>{' '}
      {event.actors.map((actor, index) => <span key={actor}>{index > 0 ? ', ' : ''}
        <button className="timeline-link" onClick={() => selectPerson(actor)}
          aria-label={`View ${people.get(actor) ?? actor}`}>{people.get(actor) ?? actor}</button>
      </span>)}
      {Object.keys(event.data).length > 0 && <details><summary>Details</summary><pre>{JSON.stringify(event.data, null, 2)}</pre></details>}</li>)}</ol>}
    {more && <button onClick={more}>Load more events</button>}</section>;
}

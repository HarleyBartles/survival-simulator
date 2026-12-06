import type { SimEvent } from '../types';

export default function Timeline({events, more}: {events: SimEvent[]; more?: () => void}) {
  return <section><h2>Timeline</h2>{events.length === 0 ? <p>No events yet.</p> : <ol>{events.map(event =>
    <li key={event.id}><strong>Day {Math.floor(event.moment / 86400) + 1}</strong> {event.kind.replaceAll('_', ' ')} at {event.location.replaceAll('_', ' ')} {event.actors.join(', ')}
      {Object.keys(event.data).length > 0 && <details><summary>Details</summary><pre>{JSON.stringify(event.data, null, 2)}</pre></details>}</li>)}</ol>}
    {more && <button onClick={more}>Load more events</button>}</section>;
}

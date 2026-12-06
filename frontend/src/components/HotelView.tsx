import type { Location } from '../types';

export default function HotelView({locations, selectPerson}: {locations: Location[]; selectPerson: (id: string) => void}) {
  const occupied = locations.filter(location => location.occupants.length > 0);
  return <section><h2>Hotel locations</h2>{occupied.length === 0 && <p>No people in the hotel area.</p>}
    {occupied.map(location => <div className="location" key={location.id}><h3>{location.id.replaceAll('_', ' ')} <small>({location.occupants.length})</small></h3>
      <ul>{location.occupants.map(person => <li key={person.id}><button className="person" onClick={() => selectPerson(person.id)}>{person.name} <small>({person.infection})</small></button></li>)}</ul></div>)}
    <details><summary>Empty locations ({locations.length - occupied.length})</summary><p>{locations.filter(place => !place.occupants.length).map(place => place.id.replaceAll('_', ' ')).join(', ')}</p></details>
  </section>;
}

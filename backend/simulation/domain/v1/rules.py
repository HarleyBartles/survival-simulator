"""Advance the world to the next scheduled event or requested boundary."""

from copy import deepcopy

from .senses import accessible_first_step, perceived_signals
from .randomness import snapshot
from .events import make_event
from ..ownership import transition_state


def advance_world(state, until, rng):
    if until < state['time']:
        raise ValueError('Cannot advance backwards')
    result = transition_state(state)
    due = [item['time'] for item in result['scheduled_events'] if item['time'] <= until]
    boundary = min(due, default=until)
    # Do not jump over the first fatal need threshold when the caller asks to
    # advance a long interval. This also creates a point for other actors to react.
    for person in result['people'].values():
        if person.get('escaped') or person['health'] == 'dead' or person['infection']['status'] in ('turned', 'inactive'):
            continue
        for need, hourly in [('hunger', 10), ('thirst', 15)]:
            remaining = result['configuration'][f'fatal_{need}'] - person['needs'][need]
            hours = max(0, (remaining + hourly - 1) // hourly)
            seconds = max(0, hours * 3600 - person.get('need_elapsed', 0))
            boundary = min(boundary, state['time'] + seconds)
    if boundary < state['time']:
        raise ValueError('Scheduled event is in the past')
    elapsed = boundary - state['time']
    for person in result['people'].values():
        if person.get('escaped') or person['health'] == 'dead' or person['infection']['status'] in ('turned', 'inactive'):
            continue
        hours, person['need_elapsed'] = divmod(person.get('need_elapsed', 0) + elapsed, 3600)
        for need, hourly in [('hunger', 10), ('thirst', 15), ('fatigue', 5)]:
            person['needs'][need] += hours * hourly
    if result['resources']['power']:
        result['resources']['fuel_seconds'] = max(0, result['resources']['fuel_seconds'] - elapsed)
        result['resources']['fuel_hours'] = (result['resources']['fuel_seconds'] + 3599) // 3600
    result['time'] = boundary
    ready = [item for item in result['scheduled_events'] if item['time'] == boundary]
    ready.sort(key=lambda item: 0 if item['kind'] == 'zombie_inactive' else 1)
    result['scheduled_events'] = [item for item in result['scheduled_events'] if item['time'] != boundary]
    events = []
    for person in result['people'].values():
        if person.get('escaped') or person['health'] == 'dead' or person['infection']['status'] in ('turned', 'inactive'):
            continue
        cause = next((need for need in ('thirst', 'hunger') if person['needs'][need] >= result['configuration'][f'fatal_{need}']), None)
        if cause:
            person['health'] = 'dead'
            result['scheduled_events'] = [future for future in result['scheduled_events'] if future.get('person_id') != person['id']]
            ready = [future for future in ready if future.get('person_id') != person['id']]
            events.append(make_event(result, 'died', [person['id']], person['location'], {'cause': cause}))
    for item in ready:
        if item['kind'] == 'restraint_released':
            person = result['people'][item['person_id']]
            if person['infection']['status'] == 'turned' and person.get('restrained'):
                person['restrained'] = False
                result['scheduled_events'].append({'time': boundary + 30, 'kind': 'zombie_attack',
                                                   'person_id': person['id']})
                events.append(make_event(result, 'restraint_released', [person['id']], person['location'], {}))
            continue
        if item['kind'] == 'outside_update':
            result['outside'].update(item['changes'])
            events.append(make_event(result, 'outside_conditions_changed', [], 'road', deepcopy(item['changes'])))
            continue
        if item['kind'] == 'power_lost':
            result['resources']['power'] = False
            result['resources']['fuel_seconds'] = 0
            result['resources']['fuel_hours'] = 0
            events.append(make_event(result, 'power_lost', [], 'service', {}))
            continue
        if item['kind'] == 'condition_clear':
            person = result['people'].get(item.get('person_id'))
            payload = item.get('payload', item)
            condition = (payload.get('condition'), payload.get('source_event_id'))
            if not person or not any((entry.get('kind'), entry.get('source_event_id')) == condition
                                     for entry in person.get('conditions', [])):
                continue
            person['conditions'] = [entry for entry in person['conditions']
                                    if (entry.get('kind'), entry.get('source_event_id')) != condition]
            sequence = result.get('event_sequence', 0) + 1
            result['event_sequence'] = sequence
            event = {'id': f'event-{sequence}', 'moment': boundary,
                     'kind': 'condition_cleared', 'actors': [person['id']],
                     'location': person['location'], 'data': {
                         'condition': condition[0], 'source_event_id': condition[1],
                         'reason': payload.get('reason')}}
            from ..v4.history import record_person_history
            record_person_history(person, event, 'condition_cleared', payload.get('reason'))
            events.append(event)
            continue
        if item['kind'] == 'zombie_inactive':
            person = result['people'][item['person_id']]
            if person['infection']['status'] == 'turned':
                person['infection']['status'] = 'inactive'
                result['scheduled_events'] = [future for future in result['scheduled_events']
                                              if not (future['kind'] == 'zombie_attack'
                                                      and future['person_id'] == person['id'])]
                events.append(make_event(result, 'zombie_inactive', [person['id']], person['location'], {}))
            continue
        if item['kind'] == 'zombie_attack':
            attacker = result['people'][item['person_id']]
            if attacker['infection']['status'] != 'turned' or attacker.get('restrained'):
                continue
            targets = [p for p in result['people'].values()
                       if p['location'] == attacker['location'] and not p.get('escaped') and not p.get('hidden') and p['health'] != 'dead'
                       and p['infection']['status'] == 'uninfected']
            if targets:
                target = rng.choice(targets)
                config = result['configuration']
                turn_at = boundary + rng.randint(config['turn_min_seconds'], config['turn_max_seconds'])
                target['infection'] = {'status': 'bitten', 'turn_at': turn_at}
                target['health'] = 'injured'
                target['knowledge'].append({'kind': 'bitten', 'subject': target['id'],
                                            'claim': f"{attacker['id']} bit me",
                                            'source': 'experienced', 'time': boundary})
                result['scheduled_events'].append({'time': turn_at, 'kind': 'turn', 'person_id': target['id']})
                events.append(make_event(result, 'bitten', [attacker['id'], target['id']], attacker['location'], {}))
            else:
                signals = perceived_signals(result, attacker['location'])
                local_strength = sum(signals[attacker['location']].values())
                targets_by_strength = sorted(signals, key=lambda place: (
                    -(signals[place]['sound'] + signals[place]['light']), place))
                for place in targets_by_strength:
                    if place == attacker['location'] or sum(signals[place].values()) <= local_strength:
                        continue
                    step = accessible_first_step(result, attacker['location'], place)
                    if step:
                        origin = attacker['location']
                        attacker['location'] = step
                        events.append(make_event(result, 'zombie_moved', [attacker['id']], step,
                                                 {'from': origin, 'towards': place}))
                        break
            result['scheduled_events'].append({'time': boundary + 300, 'kind': 'zombie_attack',
                                               'person_id': attacker['id']})
            continue
        if item['kind'] != 'turn':
            raise ValueError(f"Unsupported scheduled event: {item['kind']}")
        person = result['people'][item['person_id']]
        if person['infection']['status'] != 'bitten':
            continue
        person['infection'] = {'status': 'turned'}
        event = make_event(result, 'turned', [person['id']], person['location'], {})
        events.append(event)
        for witness in result['people'].values():
            if witness['id'] != person['id'] and witness['location'] == person['location']:
                witness['knowledge'].append({'kind': 'observed_turning', 'subject': person['id'],
                                             'claim': f"{person['id']} suddenly changed and became dangerous",
                                             'source': 'witnessed', 'time': boundary})
        result['scheduled_events'].append({'time': boundary + 30, 'kind': 'zombie_attack',
                                           'person_id': person['id']})
        result['scheduled_events'].append({'time': boundary + result['configuration']['zombie_active_seconds'],
                                           'kind': 'zombie_inactive', 'person_id': person['id']})
    result['random_state'] = snapshot(rng)
    return result, events

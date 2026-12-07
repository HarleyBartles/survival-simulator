"""Knowledge-bounded decision context for version-2 people."""

from copy import deepcopy

PUBLIC_LOCATIONS = {
    'lobby', 'reception', 'lounge', 'restaurant', 'stairs', 'corridor_1', 'corridor_2',
    'car_park', 'road', 'boundary',
}
ROLE_LOCATIONS = {
    'manager': {'kitchen', 'staff', 'service'},
    'receptionist': set(),
    'kitchen': {'kitchen', 'staff'},
    'restaurant': {'restaurant', 'kitchen'},
    'housekeeping': {'service', 'staff'} | {f'bedroom_{index}' for index in range(1, 41)},
    'maintenance': {'service', 'staff'},
    'security': {'staff', 'service'} | {f'bedroom_{index}' for index in range(1, 41)},
    'first_aid': {'staff', 'kitchen', 'restaurant'},
}


def known_places_for(state, person):
    known = PUBLIC_LOCATIONS | ROLE_LOCATIONS.get(person['role'], set())
    if person.get('bedroom'):
        known.add(person['bedroom'])
    return sorted(location for location in known if location in state['locations'])


def perceive_v2(state, person_id, include_attempt_summaries=True):
    person = state['people'][person_id]
    location = state['locations'][person['location']]
    people_here = []
    for other in state['people'].values():
        if (other['id'] == person_id or other['location'] != person['location']
                or other.get('escaped') or other.get('hidden')):
            continue
        people_here.append({'id': other['id'], 'name': other['name'], 'role': other['role'],
                            'health': other['health']})
    attempt_summaries = []
    if include_attempt_summaries:
        seen = set()
        for attempt in person['attempts']:
            key = (attempt.get('intention_id'), attempt.get('approach'), attempt.get('target'))
            if key not in seen:
                seen.add(key)
                attempt_summaries.append(summarize_attempts(person['attempts'], *key))
    return {'person': {'id': person_id, 'name': person['name'], 'role': person['role'],
                       'traits': deepcopy(person['traits']), 'skills': list(person['skills']),
                       'priorities': list(person['priorities']), 'needs': deepcopy(person['needs']),
                       'health': person['health']},
            'location': {'id': location['id'], 'kind': location['kind'],
                         'light': location['light'], 'noise': location['noise']},
            'people_here': people_here, 'known_locations': list(person['known_locations']),
            'known_connections': deepcopy(person['known_connections']),
            'knowledge': deepcopy(person['knowledge']), 'intention': deepcopy(person['intention']),
            'paused_intention': deepcopy(person['paused_intention']),
            'approach': deepcopy(person['approach']), 'activity': deepcopy(person['activity']),
            'attempts': attempt_summaries,
            'observations': deepcopy(person.get('pending_observations', []))}


def perceive_v4(state, person_id):
    context = perceive_v2(state, person_id, include_attempt_summaries=False)
    person = state['people'][person_id]
    profile = context['person']
    profile.update({'panic': person.get('panic', 0),
                    'traits': deepcopy(person.get('traits', {}))})
    if 'age' in person:
        profile['age'] = person['age']
    if 'gender' in person:
        profile['gender'] = person['gender']
    history = []
    for item in person.get('history', []):
        history.append({**deepcopy(item), 'id': item.get('id') or f"history-{item.get('event_id', 'background')}",
                        'kind': item.get('kind') or item.get('description', 'recorded activity'),
                        'participants': deepcopy(item.get('participants', item.get('actors', []))),
                        'provenance': item.get('provenance',
                                               'simulation' if item.get('event_id') else 'generated_background')})
    context.update({
        'clock': {'start_time_seconds': state['configuration']['start_time_seconds'],
                  'elapsed_seconds': state['time']},
        'decision_reasons': list(person.get('decision_reasons', [])),
        'attempts': deepcopy(person.get('attempts', [])),
        'relationships': deepcopy(person.get('relationships', [])),
        'known_person_locations': deepcopy(person.get('known_person_locations', {})),
        'concerns': deepcopy(person.get('concerns', [])),
        'history': history,
        'last_break': next((deepcopy(item) for item in reversed(person.get('attempts', []))
                            if item.get('approach') in ('rest_here', 'find_room')),
                           {'status': 'unknown', 'reason': 'No recorded rest activity is available'}),
    })
    return context

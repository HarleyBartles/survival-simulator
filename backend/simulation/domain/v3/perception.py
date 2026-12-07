"""Knowledge-bounded decision context for version-2 people."""

from copy import deepcopy

from .intentions import summarize_attempts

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


def perceive_v2(state, person_id):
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
    for attempt in person['attempts']:
        key = (attempt.get('intention_id'), attempt.get('approach'), attempt.get('target'))
        if key not in [(item['intention_id'], item['approach'], item['target']) for item in attempt_summaries]:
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


def perceive_v3(state, person_id):
    context = perceive_v2(state, person_id)
    context['decision_reasons'] = list(state['people'][person_id].get('decision_reasons', []))
    return context

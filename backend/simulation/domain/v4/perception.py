"""Knowledge-bounded decision context for version-2 people."""

from copy import deepcopy

from .intentions import available_decisions_v4, summarize_attempts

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
    intention_ids = {item.get('id') for item in (person.get('intention'), person.get('paused_intention'))
                     if item and item.get('id')}
    activity = person.get('activity') or {}
    activity_ids = {activity.get('id')} if activity.get('id') else set()
    relevant_people = {item.get('person_id') for item in person.get('relationships', [])
                       if item.get('person_id')}
    relevant_refs = set()
    for choice in available_decisions_v4(state, person_id):
        target = choice.get('target')
        if target:
            relevant_refs.add(target)
            if target in state['people']:
                relevant_people.add(target)
    pending = person.get('pending_observations', [])
    pending_event_ids = {item.get('event_id') for item in pending if item.get('event_id')}
    pending_people = {actor for item in pending for actor in item.get('actors', [])}
    relevant_people.update(pending_people)

    relevant_history = []
    for index, item in enumerate(person.get('history', [])):
        participants = set(item.get('participants', item.get('actors', [])))
        time = item.get('time')
        if (item.get('event_id') in pending_event_ids
                or item.get('intention_id') in intention_ids
                or item.get('activity_id') in activity_ids
                or item.get('target') in relevant_refs
                or participants.intersection(relevant_people)
                or (time == state['time'] and person.get('decision_reasons'))):
            relevant_history.append((index, item))
    history_truncated = len(relevant_history) > 20
    relevant_history = relevant_history[-20:]
    history = []
    for _, item in relevant_history:
        history.append({**deepcopy(item), 'id': item.get('id') or f"history-{item.get('event_id', 'background')}",
                        'kind': item.get('kind') or item.get('description', 'recorded activity'),
                        'participants': deepcopy(item.get('participants', item.get('actors', []))),
                        'provenance': item.get('provenance',
                                               'simulation' if item.get('event_id') else 'generated_background')})

    relevant_attempts = []
    for index, attempt in enumerate(person.get('attempts', [])):
        if (attempt.get('intention_id') in intention_ids
                or attempt.get('target') in relevant_refs
                or attempt.get('target') in relevant_people
                or ('approach_outcome' in person.get('decision_reasons', [])
                    and index == len(person.get('attempts', [])) - 1)):
            relevant_attempts.append((index, attempt))
    selected_attempts = relevant_attempts[-20:]
    attempt_summaries = []
    grouped_attempts = set()
    for _, attempt in selected_attempts:
        key = (attempt.get('intention_id'), attempt.get('approach'), attempt.get('target'))
        if key in grouped_attempts:
            continue
        grouped_attempts.add(key)
        summary = summarize_attempts(person['attempts'], *key)
        summary['outcomes_truncated'] = len(summary['outcomes']) > 20
        summary['outcomes'] = summary['outcomes'][-20:]
        attempt_summaries.append(summary)
    context['attempts'] = attempt_summaries
    context.update({
        'clock': {'start_time_seconds': state['configuration']['start_time_seconds'],
                  'elapsed_seconds': state['time']},
        'decision_reasons': list(person.get('decision_reasons', [])),
        'relationships': deepcopy(person.get('relationships', [])),
        'known_companion_locations': [
            {'person_id': target, 'location': location}
            for target, location in sorted(person.get('known_person_locations', {}).items())
            if location is not None
            and any(item.get('person_id') == target and item.get('kind') == 'companion'
                    for item in person.get('relationships', []))
        ],
        'concerns': deepcopy(person.get('concerns', [])),
        'wait': deepcopy(person.get('activity') if (person.get('activity') or {}).get('kind') == 'wait' else None),
        'history': history,
        'selected_history_ids': [item['id'] for item in history],
        'history_truncated': history_truncated,
        'activity_history': [{**deepcopy(attempt), 'id': f'attempt-{index}'}
                             for index, attempt in selected_attempts],
        'selected_attempt_ids': [f'attempt-{index}' for index, _ in selected_attempts],
        'activity_history_truncated': len(relevant_attempts) > 20,
        'last_break': next((deepcopy(item) for item in reversed(person.get('attempts', []))
                            if item.get('approach') in ('rest_here', 'find_room')),
                           {'status': 'unknown', 'reason': 'No recorded rest activity is available'}),
    })
    return context

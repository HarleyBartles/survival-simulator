"""Intention selection, structured approaches and durable attempt summaries."""

from copy import deepcopy


def _new_intention(person, kind, reason, rng):
    related = [item['person_id'] for item in person['relationships'] if item['kind'] == 'companion']
    target = rng.choice(related) if kind == 'companionship' and related else None
    return {'id': f"intent-{person['id']}-1", 'kind': kind, 'target': target,
            'status': 'active', 'started_at': 0, 'reason': reason}


def assign_initial_intentions(state, rng):
    staff_defaults = {
        'manager': ['road_information', 'safety'],
        'receptionist': ['road_information', 'help'],
        'kitchen': ['food_water', 'duty'],
        'restaurant': ['food_water', 'duty'],
        'housekeeping': ['duty', 'safety'],
        'maintenance': ['duty', 'help'],
        'security': ['safety', 'duty'],
        'first_aid': ['help', 'duty'],
    }
    guest_kinds = ['rest', 'food_water', 'companionship', 'road_information', 'safety']
    for person in state['people'].values():
        if person['role'] == 'guest':
            kind = rng.choice(guest_kinds)
            reason = {
                'rest': 'Tired from travel and the storm delay',
                'food_water': 'Get something to eat or drink',
                'companionship': 'Spend time with someone they care about',
                'road_information': 'Find out whether the road is open',
                'safety': 'Feel secure while the storm passes',
            }[kind]
        else:
            kind = rng.choice(staff_defaults[person['role']])
            reason = 'Respond to current hotel responsibilities'
        person['intention'] = _new_intention(person, kind, reason, rng)


def summarize_attempts(attempts, intention_id, approach, target):
    matching = [entry for entry in attempts
                if entry.get('intention_id') == intention_id
                and entry.get('approach') == approach and entry.get('target') == target]
    outcomes = [entry.get('outcome') for entry in matching]
    return {'intention_id': intention_id, 'approach': approach, 'target': target,
            'attempt_count': len(matching),
            'last_attempt_at': matching[-1].get('time') if matching else None,
            'last_outcome': outcomes[-1] if outcomes else None,
            'failed_delivery_count': sum(outcome not in ('delivered', 'completed') for outcome in outcomes),
            'successful_delivery_count': sum(outcome in ('delivered', 'completed') for outcome in outcomes),
            'outcomes': outcomes,
            'observed_change': matching[-1].get('observed_change') if matching else None}


def available_decisions_v2(state, person_id):
    person = state['people'][person_id]
    intention = person.get('intention')
    if not intention or person.get('escaped') or person['health'] == 'dead' or person['infection']['status'] in ('turned', 'inactive'):
        return []
    known = set(person['known_locations'])
    location = person['location']
    approaches = []

    def add(approach, target, label):
        if target is None or target in known or target in state['people']:
            approaches.append({'id': f"approach:{approach}:{target or 'self'}",
                               'label': label, 'kind': 'approach', 'approach': approach, 'target': target})

    kind = intention['kind']
    if kind == 'road_information':
        if 'reception' in known:
            add('ask_reception', 'reception', 'Ask at reception about the road')
        for other in state['people'].values():
            if other['id'] != person_id and other['location'] == location and other['health'] != 'dead':
                add('ask_person', other['id'], f"Ask {other['name']} what they know")
        if 'car_park' in known:
            add('observe_outside', 'car_park', 'Look outside for clues')
    elif kind == 'food_water':
        if 'restaurant' in known:
            add('seek_food', 'restaurant', 'Look for food or water')
        if 'reception' in known:
            add('ask_reception', 'reception', 'Ask staff where supplies are')
    elif kind == 'rest':
        add('rest_here', location, 'Rest here')
        if person.get('bedroom') and person['bedroom'] in known:
            add('find_room', person['bedroom'], 'Go to their room to rest')
    elif kind == 'companionship':
        target = intention.get('target')
        if target in state['people']:
            add('meet_companion', target, f"Find {state['people'][target]['name']}")
        add('ask_companion', target or location, 'Talk with someone they care about')
    elif kind in ('help', 'duty'):
        add('ask_reception', 'reception' if 'reception' in known else location, 'Check for someone who needs help')
        if 'staff' in known:
            add('check_first_aid', 'staff', 'Check the first aid supplies')
    elif kind == 'safety':
        add('stay_safe', location, 'Stay in a secure place')
        if person.get('bedroom') in known:
            add('find_room', person['bedroom'], 'Go to their room')
    else:
        add('wait', location, 'Wait and reassess')
    approaches.extend([
        {'id': 'wait', 'label': 'Wait before trying again', 'kind': 'wait'},
        {'id': 'change', 'label': 'Choose a different intention', 'kind': 'change'},
        {'id': 'abandon', 'label': 'Abandon this intention', 'kind': 'abandon'},
    ])
    return deepcopy(approaches)

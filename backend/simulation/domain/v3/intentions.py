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


def available_decisions_v3(state, person_id):
    person = state['people'][person_id]
    intention = person.get('intention')
    if person.get('escaped') or person['health'] == 'dead' or person['infection']['status'] in ('turned', 'inactive'):
        return []
    activity = person.get('activity') or {}
    interrupted = bool(person.get('pending_observations'))
    if activity.get('kind') in ('wait', 'rest') and activity.get('ends_at', 0) > state['time'] and not interrupted:
        return []
    if activity.get('status') == 'travelling' and not person.get('pending_observations'):
        return []
    known = set(person['known_locations'])
    location = person['location']
    approaches = []

    def add(approach, target, label):
        if target is None or target in known or target in state['people']:
            approaches.append({'id': f"approach:{approach}:{target or 'self'}",
                               'label': label, 'kind': 'approach', 'approach': approach, 'target': target})

    kind = intention['kind'] if intention and intention.get('status') == 'active' else None
    if kind == 'road_information':
        if 'reception' in known:
            _add_if_retryable(state, person, approaches, 'ask_reception', 'reception',
                              'Ask at reception about the road')
        for other in state['people'].values():
            if (other['id'] != person_id and other['location'] == location and other['health'] != 'dead'
                    and not other.get('hidden') and not other.get('escaped')):
                _add_if_retryable(state, person, approaches, 'ask_person', other['id'],
                                  f"Ask {other['name']} what they know")
        if 'car_park' in known:
            _add_if_retryable(state, person, approaches, 'observe_outside', 'car_park',
                              'Look outside for clues')
    elif kind == 'food_water':
        if 'restaurant' in known:
            _add_if_retryable(state, person, approaches, 'seek_food', 'restaurant', 'Look for food or water')
        if 'reception' in known:
            _add_if_retryable(state, person, approaches, 'ask_reception', 'reception', 'Ask staff where supplies are')
    elif kind == 'rest':
        add('rest_here', location, 'Rest here')
        if person.get('bedroom') and person['bedroom'] in known:
            add('find_room', person['bedroom'], 'Go to their room to rest')
    elif kind == 'companionship':
        target = intention.get('target')
        if (target in state['people'] and state['people'][target]['location'] == location
                and not state['people'][target].get('hidden') and not state['people'][target].get('escaped')):
            _add_if_retryable(state, person, approaches, 'meet_companion', target,
                              f"Find {state['people'][target]['name']}")
            _add_if_retryable(state, person, approaches, 'ask_companion', target,
                              'Talk with someone they care about')
    elif kind in ('help', 'duty'):
        _add_if_retryable(state, person, approaches, 'ask_reception',
                          'reception' if 'reception' in known else location,
                          'Check for someone who needs help')
        if 'staff' in known:
            add('check_first_aid', 'staff', 'Check the first aid supplies')
    elif kind == 'safety':
        add('stay_safe', location, 'Stay in a secure place')
        if person.get('bedroom') in known:
            add('find_room', person['bedroom'], 'Go to their room')
    elif kind == 'leave':
        if 'boundary' in known:
            _add_if_retryable(state, person, approaches, 'start_escape', 'boundary', 'Try to leave the hotel')
    if not person.get('hidden'):
        approaches.append({'id': 'hide', 'label': 'Hide quietly', 'kind': 'action'})
    for other in state['people'].values():
        if (other['id'] == person_id or other['location'] != location or other.get('escaped')
                or other.get('hidden') or other['health'] == 'dead'):
            continue
        if other['infection']['status'] == 'turned':
            approaches.append({'id': f"defend:{other['id']}",
                               'label': f"Defend against {other['name']}", 'kind': 'action'})
            if not other.get('restrained'):
                approaches.append({'id': f"restrain:{other['id']}",
                                   'label': f"Restrain {other['name']}", 'kind': 'action'})
        elif other['health'] == 'injured' and 'first_aid_kit' in person['possessions']:
            approaches.append({'id': f"treat:{other['id']}",
                               'label': f"Treat {other['name']}", 'kind': 'action'})
    if kind is None:
        for new_kind in ('rest', 'food_water', 'companionship', 'road_information', 'safety', 'help', 'leave'):
            approaches.append({'id': f'new_intention:{new_kind}', 'label': f'Focus on {new_kind.replace("_", " ")}',
                               'kind': 'intention_change', 'intention_kind': new_kind})
    else:
        if activity.get('kind') not in ('travel', 'wait', 'rest'):
            approaches.append({'id': 'wait', 'label': 'Wait before trying again', 'kind': 'wait'})
        for new_kind in ('rest', 'food_water', 'companionship', 'road_information', 'safety', 'help', 'leave'):
            if new_kind != kind:
                approaches.append({'id': f'change:{new_kind}', 'label': f'Change focus to {new_kind.replace("_", " ")}',
                                   'kind': 'intention_change', 'intention_kind': new_kind})
        approaches.append({'id': 'abandon', 'label': 'Abandon this intention', 'kind': 'abandon'})
        if (person.get('last_approach_result') or {}).get('outcome') in ('delivered', 'completed'):
            approaches.append({'id': 'complete', 'label': 'Treat the intention as complete', 'kind': 'complete'})
    if (person.get('activity') or {}).get('status') in ('travelling', 'interrupted'):
        approaches.append({'id': 'continue', 'label': 'Continue with the current plan', 'kind': 'continue'})
        if activity.get('kind') == 'travel' and not person.get('paused_intention'):
            approaches.append({'id': 'pause', 'label': 'Pause this intention', 'kind': 'pause'})
    if person.get('paused_intention'):
        if intention and intention.get('status') == 'active':
            approaches.append({'id': 'resume_paused:abandon_active',
                               'label': 'Resume the paused intention and abandon the current one',
                               'kind': 'resume'})
        else:
            approaches.append({'id': 'resume_paused', 'label': 'Resume the paused intention', 'kind': 'resume'})
        approaches.append({'id': 'abandon_paused', 'label': 'Abandon the paused intention', 'kind': 'abandon_paused'})
        for new_kind in ('rest', 'food_water', 'companionship', 'road_information', 'safety', 'help', 'leave'):
            if new_kind != kind:
                approaches.append({'id': f'change:{new_kind}:replace_paused',
                                   'label': f'Change focus to {new_kind.replace("_", " ")} and replace the paused goal',
                                   'kind': 'intention_change', 'intention_kind': new_kind,
                                   'paused_slot': 'replace'})
    if any(item.get('kind') == 'announcement' for item in person.get('pending_observations', [])):
        approaches.extend([{'id': 'announcement:comply', 'label': 'Follow the request in the announcement',
                            'kind': 'announcement_response'},
                           {'id': 'announcement:decline', 'label': 'Do not follow the request',
                            'kind': 'announcement_response'}])
    if person['knowledge']:
        for other in state['people'].values():
            if (other['id'] != person_id and other['location'] == location
                    and not other.get('escaped') and not other.get('hidden')):
                approaches.append({'id': f"approach:tell_person:{other['id']}",
                                   'label': f"Tell {other['name']} what they know", 'kind': 'approach',
                                   'approach': 'tell_person', 'target': other['id']})
    return deepcopy(approaches)


def _add_if_retryable(state, person, options, approach, target, label):
    intention_id = person.get('intention', {}).get('id')
    summary = summarize_attempts(person['attempts'], intention_id, approach, target)
    if summary['attempt_count']:
        last_time = summary['last_attempt_at']
        changed = (any(item.get('time', -1) > last_time for item in person['knowledge'])
                   or any(item.get('time', -1) > last_time
                          for item in person.get('pending_observations', [])))
        if state['time'] - last_time < state['configuration']['repeat_wait_seconds'] and not changed:
            return
    options.append({'id': f'approach:{approach}:{target}', 'label': label, 'kind': 'approach',
                    'approach': approach, 'target': target})

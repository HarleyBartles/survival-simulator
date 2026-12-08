"""Record perceived, local interruptions and version-2 public announcements."""

from copy import deepcopy

MATERIAL_EVENTS = {'turned', 'bitten', 'zombie_moved', 'died', 'power_lost', 'restraint_released',
                   'attacker_stopped', 'attacker_restrained', 'defence_failed', 'restraint_failed'}


def capture_observations(state, events):
    for event in events:
        if event['kind'] == 'offering_started':
            for observer_id in event.get('data', {}).get('observed_by', []):
                observer = state['people'].get(observer_id)
                if (not observer or observer.get('escaped') or observer.get('hidden')
                        or observer['health'] == 'dead'
                        or observer.get('infection', {}).get('status') in ('turned', 'inactive')
                        or observer['location'] != event['location']):
                    continue
                observation = {'event_id': event['id'], 'kind': 'offering_started',
                               'time': event['moment'], 'location': event['location'],
                               'actors': list(event.get('actors', [])),
                               'offering_id': event['data']['offering_id'],
                               'description': f"{state['people'][event['actors'][0]]['name']} "
                               f"started to {event['data']['label']}"}
                from .history import record_person_history
                record_person_history(observer, event, 'observed_offering_started',
                                      event['data']['label'])
        if event['kind'] == 'bitten' and event.get('actors'):
            bitten_id = event['actors'][-1]
            bitten_person = state['people'][bitten_id]
            for item in bitten_person['knowledge']:
                if item.get('kind') == 'bitten' and item.get('time') == event['moment']:
                    item['visibility'] = 'private'
        if event['kind'] == 'travel_started':
            traveler = next(iter(event.get('actors', [])), None)
            for person in state['people'].values():
                if (not traveler or person['id'] == traveler or person.get('escaped')
                        or person['health'] == 'dead' or person.get('hidden')
                        or person['location'] != event['location']
                        or (person.get('activity') or {}).get('status') == 'travelling'):
                    continue
                journey_id = (event.get('data') or {}).get('group_journey_id')
                if (journey_id and
                        (person.get('activity') or {}).get('group_journey_id') == journey_id):
                    continue
                relation = any(item.get('person_id') == traveler and item.get('kind') == 'companion'
                               for item in person.get('relationships', []))
                family_relation = (
                    isinstance(person.get('known_person_locations', {}).get(traveler), dict)
                    and (traveler in person.get('guardians', [])
                         or traveler in person.get('dependents', [])))
                if relation:
                    known = person.setdefault('known_person_locations', {})
                    if isinstance(known.get(traveler), dict):
                        known[traveler] = {'person_id': traveler, 'location': event['location'],
                                           'observed_at': event['moment'], 'source_id': event['id'],
                                           'source_kind': 'observed_departure'}
                    else:
                        known[traveler] = event['location']
                if family_relation and isinstance(person.get('known_person_locations', {}).get(traveler), dict):
                    person['known_person_locations'][traveler] = {
                        'person_id': traveler, 'location': event['location'],
                        'observed_at': event['moment'], 'source_id': event['id'],
                        'source_kind': 'observed_family_departure'}
                    person.setdefault('family_separations', {})[traveler] = {
                        'person_id': traveler, 'last_seen_at': event['moment'],
                        'last_seen_location': event['location'], 'source_id': event['id'],
                        'source_kind': 'observed_family_departure'}
                    from ..v1.events import make_event
                    events.append(make_event(state, 'family_member_separated', [person['id'], traveler],
                                             event['location'], {'source_event_id': event['id'],
                                                                 'person_id': traveler,
                                                                 'last_seen_location': event['location']}))
                expected = any(item.get('kind') == 'companion_expectation'
                               and item.get('person_id') == traveler
                               and item.get('place') == person['location']
                               for item in person.get('knowledge', []))
                if not ((expected and relation) or family_relation):
                    continue
                from .history import record_person_history
                record_person_history(person, event, 'companion_departed')
                observation = {'event_id': event['id'], 'kind': 'travel_started',
                               'time': event['moment'], 'location': event['location'],
                               'actors': list(event.get('actors', [])),
                               'destination': event.get('data', {}).get('destination'),
                               'description': 'A companion was observed leaving'}
                person.setdefault('pending_observations', []).append(observation)
                person['next_decision_at'] = event['moment']
                activity = person.get('activity')
                if activity and activity.get('status') in ('travelling', 'active'):
                    if activity.get('group_journey_id'):
                        from .travel import _interrupt_group_journey
                        events.extend(_interrupt_group_journey(
                            state, activity['group_journey_id'], 'member_observed_departure'))
                        continue
                    activity['status'] = 'interrupted'
                    activity['interrupted_at'] = event['moment']
                    activity['interruption_event_id'] = event['id']
                    if activity.get('kind') == 'wait':
                        activity['end_reason'] = 'interruption'
            continue
        if event['kind'] not in MATERIAL_EVENTS and event['kind'] != 'travel_arrived':
            continue
        for person in state['people'].values():
            if event['kind'] == 'travel_arrived':
                activity = person.get('activity') or {}
                if (person['id'] in event.get('actors', []) or person['location'] != event['location']
                        or person['health'] == 'dead' or person.get('escaped') or person.get('hidden')
                        or activity.get('status') == 'travelling'):
                    continue
                journey_id = (event.get('data') or {}).get('group_journey_id')
                if (journey_id and
                        (person.get('activity') or {}).get('group_journey_id') == journey_id):
                    continue
                arriving_id = event.get('actors', [None])[0]
                if any(item.get('person_id') == arriving_id and item.get('kind') == 'companion'
                       for item in person.get('relationships', [])):
                    known = person.setdefault('known_person_locations', {})
                    if isinstance(known.get(arriving_id), dict):
                        known[arriving_id] = {'person_id': arriving_id, 'location': event['location'],
                                              'observed_at': event['moment'], 'source_id': event['id'],
                                              'source_kind': 'observed_arrival'}
                    else:
                        known[arriving_id] = event['location']
                    person.setdefault('family_separations', {}).pop(arriving_id, None)
                wait = person.get('activity') or {}
                arriving_person = state['people'].get(event.get('actors', [None])[0])
                expected = wait.get('target')
                eligible = (expected == arriving_person.get('id') if arriving_person and expected not in
                            ('receptionist', None) else bool(arriving_person and
                            (expected is None or (expected == 'receptionist'
                             and arriving_person.get('role') in ('manager', 'receptionist')))))
                if wait.get('kind') == 'wait' and wait.get('wait_kind') == 'person' and not eligible:
                    # An unrelated arrival remains observable, but does not fulfil this wait condition.
                    pass
                observation = {'event_id': event['id'], 'kind': 'person_arrived',
                               'time': event['moment'], 'location': event['location'],
                               'actors': list(event.get('actors', [])),
                               'description': 'Someone arrived here'}
                from .history import record_person_history
                record_person_history(person, event, 'person_arrived')
                person.setdefault('pending_observations', []).append(observation)
                person['next_decision_at'] = event['moment']
                activity = person.get('activity')
                if (activity and activity.get('kind') == 'wait' and activity.get('wait_kind') == 'person'
                        and eligible):
                    if activity.get('place') == event['location']:
                        activity['condition_observed_at'] = event['moment']
                        activity['end_reason'] = 'condition_observed'
                elif activity and activity.get('status') in ('travelling', 'active'):
                    if activity.get('group_journey_id'):
                        from .travel import _interrupt_group_journey
                        events.extend(_interrupt_group_journey(
                            state, activity['group_journey_id'], 'member_observed_arrival'))
                        continue
                    activity['status'] = 'interrupted'
                    activity['interrupted_at'] = event['moment']
                    activity['interruption_event_id'] = event['id']
                continue
            is_bitten_person = event['kind'] == 'bitten' and event['actors'][-1:] == [person['id']]
            if (person['id'] in event['actors'] and not is_bitten_person) or person['health'] == 'dead' or person.get('escaped'):
                continue
            if any(item.get('event_id') == event['id'] for item in person['history']):
                from .history import record_person_history
                record_person_history(person, event, event['kind'], event.get('data', {}).get('outcome'))
                observation = {
                    'event_id': event['id'], 'kind': event['kind'], 'time': event['moment'],
                    'location': event['location'], 'actors': list(event['actors']),
                    'description': event['kind'].replace('_', ' '),
                    **({'target': event['data']['target']} if event.get('data', {}).get('target') else {}),
                    **({'destination': event['data']['destination']} if event.get('data', {}).get('destination') else {}),
                }
                person.setdefault('pending_observations', []).append(observation)
                activity = person.get('activity')
                if activity and activity.get('status') in ('travelling', 'active'):
                    if activity.get('group_journey_id'):
                        from .travel import _interrupt_group_journey
                        events.extend(_interrupt_group_journey(
                            state, activity['group_journey_id'], 'member_observed_event'))
                        continue
                    activity['status'] = 'interrupted'
                    activity['interrupted_at'] = event['moment']
                    activity['interruption_event_id'] = event['id']
                    if activity.get('kind') == 'wait':
                        activity['end_reason'] = 'interruption'
                    if activity.get('kind') == 'travel':
                        activity['progress_seconds'] = min(
                            activity['ends_at'] - activity['started_at'],
                            max(0, event['moment'] - activity['started_at']))
    return state


def apply_announcement_v4(state, message):
    if not isinstance(message, dict) or message.get('kind') not in ('warning', 'observation', 'request', 'intention'):
        raise ValueError('Announcement requires a supported message kind')
    text = message.get('text')
    if not isinstance(text, str) or not text.strip() or len(text) > 1000:
        raise ValueError('Announcement text must contain 1 to 1000 characters')
    if not state['resources']['power'] or not state['announcement']['working']:
        from ...services import RunStateError
        raise RunStateError('The announcement system is unavailable')
    result = deepcopy(state)
    speaker_locations = set(result['announcement']['speaker_locations'])
    recipients = []
    for person in result['people'].values():
        if (person['location'] not in speaker_locations or person.get('escaped') or person['health'] == 'dead'
                or person['infection']['status'] in ('turned', 'inactive')):
            continue
        recipients.append(person['id'])
        person['knowledge'].append({'kind': message['kind'], 'claim': text,
                                    'source': 'public_announcement', 'time': result['time']})
    result['event_sequence'] += 1
    event = {'id': f"event-{result['event_sequence']}", 'moment': result['time'],
             'kind': 'announcement', 'actors': [], 'location': 'reception',
             'data': {'message': deepcopy(message), 'recipients': recipients}}
    for person_id in recipients:
        person = result['people'][person_id]
        person['history'].append({'event_id': event['id'], 'time': result['time'],
                                  'description': 'Heard a public announcement', 'actors': []})
        person.setdefault('pending_observations', []).append({
            'event_id': event['id'], 'kind': 'announcement', 'time': result['time'],
            'location': person['location'], 'actors': [], 'claim': text,
        })
        person['next_decision_at'] = result['time']
    return result, event

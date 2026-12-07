"""Record perceived, local interruptions and version-2 public announcements."""

from copy import deepcopy

MATERIAL_EVENTS = {'turned', 'bitten', 'zombie_moved', 'died', 'power_lost', 'restraint_released'}


def capture_observations(state, events):
    for event in events:
        if event['kind'] == 'bitten' and event.get('actors'):
            bitten_id = event['actors'][-1]
            bitten_person = state['people'][bitten_id]
            for item in bitten_person['knowledge']:
                if item.get('kind') == 'bitten' and item.get('time') == event['moment']:
                    item['visibility'] = 'private'
        if event['kind'] not in MATERIAL_EVENTS:
            continue
        for person in state['people'].values():
            is_bitten_person = event['kind'] == 'bitten' and event['actors'][-1:] == [person['id']]
            if (person['id'] in event['actors'] and not is_bitten_person) or person['health'] == 'dead' or person.get('escaped'):
                continue
            if any(item.get('event_id') == event['id'] for item in person['history']):
                observation = {
                    'event_id': event['id'], 'kind': event['kind'], 'time': event['moment'],
                    'location': event['location'], 'actors': list(event['actors']),
                    'description': event['kind'].replace('_', ' '),
                }
                person.setdefault('pending_observations', []).append(observation)
                activity = person.get('activity')
                if activity and activity.get('status') in ('travelling', 'active'):
                    activity['status'] = 'interrupted'
                    activity['interrupted_at'] = event['moment']
                    activity['interruption_event_id'] = event['id']
                    if activity.get('kind') == 'travel':
                        activity['progress_seconds'] = min(
                            activity['ends_at'] - activity['started_at'],
                            max(0, event['moment'] - activity['started_at']))
    return state


def apply_announcement_v3(state, message):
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

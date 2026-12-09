"""Record perceived, local interruptions and version-2 public announcements."""

from copy import deepcopy
from hashlib import sha256

from ..v1.events import make_event

MATERIAL_EVENTS = {'turned', 'bitten', 'zombie_moved', 'died', 'power_lost', 'restraint_released',
                   'attacker_stopped', 'attacker_restrained', 'defence_failed', 'restraint_failed'}
IMMEDIATE_DANGER_EVENTS = {'turned', 'bitten', 'zombie_moved', 'died', 'restraint_released',
                           'defence_failed', 'restraint_failed'}


def _power_dependent_offering(state, observer):
    activity = observer.get('activity') or {}
    if activity.get('kind') != 'offering' or activity.get('status') != 'active':
        return None
    return next((offering for offering in state.get('location_offerings', [])
                 if offering.get('id') == activity.get('offering_id')
                 and offering.get('requires_power')), None)


def _material_event_is_decision_relevant(state, observer, event):
    kind = event['kind']
    if kind in IMMEDIATE_DANGER_EVENTS:
        return True
    if kind == 'power_lost':
        return _power_dependent_offering(state, observer) is not None
    if kind not in ('attacker_stopped', 'attacker_restrained'):
        return False
    target = (event.get('data') or {}).get('target')
    return any(concern.get('kind') == 'local_threat'
               and concern.get('status') == 'active'
               and concern.get('subject') == target
               for concern in observer.get('concerns', []))


def _person_waits_for(observer, other, location):
    activity = observer.get('activity') or {}
    if (activity.get('kind') != 'wait' or activity.get('wait_kind') != 'person'
            or activity.get('place') != location):
        return False
    expected = activity.get('target')
    return (expected is None or expected == other['id']
            or (expected == 'receptionist' and other.get('role') in ('manager', 'receptionist')))


def _family_related(observer, other):
    return (other['id'] in observer.get('guardians', [])
            or other['id'] in observer.get('dependents', [])
            or observer['id'] in other.get('guardians', [])
            or observer['id'] in other.get('dependents', []))


def _motion_relevance(observer, other, event):
    if (event['kind'] == 'travel_arrived'
            and _person_waits_for(observer, other, event['location'])):
        return 'expected_arrival'
    activity = observer.get('activity') or {}
    if (event['kind'] == 'travel_started' and activity.get('kind') == 'wait'
            and activity.get('wait_kind') == 'person'
            and activity.get('place') == event['location']
            and activity.get('target') == other['id']):
        return 'expected_departure'
    intention = observer.get('intention') or {}
    if (intention.get('status') == 'active' and intention.get('kind') == 'companionship'
            and intention.get('target') == other['id']):
        return 'companionship_intention'
    if other['id'] in observer.get('family_separations', {}):
        return 'family_reunion'
    if event['kind'] == 'travel_started' and _family_related(observer, other):
        return 'family_separation_created'
    if any(item.get('kind') == 'companion_expectation'
           and item.get('person_id') == other['id']
           and item.get('place') == event['location']
           for item in observer.get('knowledge', [])):
        return 'companion_expectation'
    return None


def _motion_notice_chance(observer, observer_count, relevance, configuration):
    if relevance in ('expected_arrival', 'expected_departure'):
        return 1.0
    activity = observer.get('activity') or {}
    attention_fraction = (configuration.get('motion_active_attention_fraction', 0.5)
                          if activity.get('status') == 'active' else 1.0)
    base_salience = configuration.get('motion_observation_base_salience', 1.0)
    multiplier = configuration.get('motion_relevant_salience_multiplier', 3.0)
    event_salience = base_salience * (multiplier if relevance else 1.0)
    return min(1.0, event_salience * attention_fraction / max(1, observer_count))


def _motion_notice_roll(state, event, person_id):
    key = f"{state.get('seed', 0)}:{event['id']}:{person_id}".encode()
    return int.from_bytes(sha256(key).digest()[:8], 'big') / 2**64


def _observers_for_motion(state, event):
    data = event.setdefault('data', {})
    if isinstance(data.get('observed_by'), list):
        return set(data['observed_by'])
    actors = set(event.get('actors', []))
    candidates = [person for person in state['people'].values()
                  if person['id'] not in actors and not person.get('escaped')
                  and person['health'] != 'dead' and not person.get('hidden')
                  and person['location'] == event['location']
                  and person.get('infection', {}).get('status') not in ('turned', 'inactive')
                  and (person.get('activity') or {}).get('status') != 'travelling']
    observer_count = len(candidates)
    observed_by = []
    other_id = next(iter(actors), None)
    other = state['people'].get(other_id)
    for observer in candidates:
        relevance = _motion_relevance(observer, other, event) if other else None
        chance = _motion_notice_chance(observer, observer_count, relevance,
                                       state.get('configuration', {}))
        if _motion_notice_roll(state, event, observer['id']) < chance:
            observed_by.append(observer['id'])
    data['observed_by'] = sorted(observed_by)
    return set(observed_by)


def _resolve_motion_observations(state, events):
    resolutions = {}
    for event in events:
        if event['kind'] not in ('travel_started', 'travel_arrived'):
            continue
        observed_by = _observers_for_motion(state, event)
        other_id = next(iter(event.get('actors', [])), None)
        other = state['people'].get(other_id)
        relevance = {person_id: _motion_relevance(state['people'][person_id], other, event)
                     for person_id in observed_by if other}
        resolutions[event['id']] = {'observers': observed_by, 'relevance': relevance}
    return resolutions


def capture_observations(state, events, *, work_delta=None):
    motion_observations = _resolve_motion_observations(state, events)
    for event in events:
        if work_delta is not None:
            for actor_id in event.get('actors', []):
                work_delta.record_person_changed(actor_id)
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
                if work_delta is not None:
                    work_delta.record_passive_observation(observer_id, event['id'])
        if event['kind'] == 'bitten' and event.get('actors'):
            bitten_id = event['actors'][-1]
            bitten_person = state['people'][bitten_id]
            for item in bitten_person['knowledge']:
                if item.get('kind') == 'bitten' and item.get('time') == event['moment']:
                    item['visibility'] = 'private'
        if event['kind'] == 'travel_started':
            traveler = next(iter(event.get('actors', [])), None)
            other = state['people'].get(traveler)
            resolution = motion_observations[event['id']]
            observed_by = resolution['observers']
            for person in state['people'].values():
                if (not traveler or person['id'] == traveler or person.get('escaped')
                        or person['health'] == 'dead' or person.get('hidden')
                        or person['location'] != event['location']
                        or person['id'] not in observed_by
                        or (person.get('activity') or {}).get('status') == 'travelling'):
                    continue
                journey_id = (event.get('data') or {}).get('group_journey_id')
                if (journey_id and
                        (person.get('activity') or {}).get('group_journey_id') == journey_id):
                    continue
                relation = any(item.get('person_id') == traveler and item.get('kind') == 'companion'
                               for item in person.get('relationships', []))
                family_relation = bool(other and _family_related(person, other))
                from .history import record_person_history
                record_person_history(person, event, 'observed_departure')
                if relation or family_relation:
                    known = person.setdefault('known_person_locations', {})
                    if isinstance(known.get(traveler), dict):
                        known[traveler] = {'person_id': traveler, 'location': event['location'],
                                           'observed_at': event['moment'], 'source_id': event['id'],
                                           'source_kind': 'observed_departure'}
                    elif relation:
                        known[traveler] = event['location']
                if family_relation:
                    person.setdefault('family_separations', {})[traveler] = {
                        'person_id': traveler, 'last_seen_at': event['moment'],
                        'last_seen_location': event['location'], 'source_id': event['id'],
                        'source_kind': 'observed_family_departure'}
                    events.append(make_event(state, 'family_member_separated', [person['id'], traveler],
                                             event['location'], {'source_event_id': event['id'],
                                                                 'person_id': traveler,
                                                                 'last_seen_location': event['location']}))
                relevance = resolution['relevance'].get(person['id'])
                if relevance is None:
                    if work_delta is not None:
                        work_delta.record_passive_observation(person['id'], event['id'])
                    continue
                if work_delta is not None:
                    work_delta.record_decision_wakeup(
                        person['id'], 'perceived_event', event['id'])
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
        resolution = motion_observations.get(event['id'], {})
        observed_by = resolution.get('observers', set())
        for person in state['people'].values():
            if event['kind'] == 'travel_arrived':
                activity = person.get('activity') or {}
                if (person['id'] in event.get('actors', []) or person['location'] != event['location']
                        or person['health'] == 'dead' or person.get('escaped') or person.get('hidden')
                        or person['id'] not in observed_by
                        or activity.get('status') == 'travelling'):
                    continue
                journey_id = (event.get('data') or {}).get('group_journey_id')
                if (journey_id and
                        (person.get('activity') or {}).get('group_journey_id') == journey_id):
                    continue
                arriving_id = event.get('actors', [None])[0]
                arriving_person = state['people'].get(arriving_id)
                if not arriving_person:
                    continue
                relation = any(item.get('person_id') == arriving_id and item.get('kind') == 'companion'
                               for item in person.get('relationships', []))
                family_relation = _family_related(person, arriving_person)
                relevance = resolution['relevance'].get(person['id'])
                from .history import record_person_history
                record_person_history(person, event, 'observed_arrival')
                if relation or family_relation:
                    known = person.setdefault('known_person_locations', {})
                    if isinstance(known.get(arriving_id), dict):
                        known[arriving_id] = {'person_id': arriving_id, 'location': event['location'],
                                              'observed_at': event['moment'], 'source_id': event['id'],
                                              'source_kind': 'observed_arrival'}
                    elif relation:
                        known[arriving_id] = event['location']
                if family_relation:
                    person.setdefault('family_separations', {}).pop(arriving_id, None)
                if relevance is None:
                    if work_delta is not None:
                        work_delta.record_passive_observation(person['id'], event['id'])
                    continue
                if work_delta is not None:
                    work_delta.record_decision_wakeup(
                        person['id'], 'perceived_event', event['id'])
                observation = {'event_id': event['id'], 'kind': 'person_arrived',
                               'time': event['moment'], 'location': event['location'],
                               'actors': list(event.get('actors', [])),
                               'description': 'Someone arrived here'}
                person.setdefault('pending_observations', []).append(observation)
                person['next_decision_at'] = event['moment']
                if relevance == 'expected_arrival':
                    if activity.get('place') == event['location']:
                        activity['condition_observed_at'] = event['moment']
                        activity['end_reason'] = 'condition_observed'
                elif activity.get('status') in ('travelling', 'active'):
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
                if not _material_event_is_decision_relevant(state, person, event):
                    if work_delta is not None:
                        work_delta.record_passive_observation(person['id'], event['id'])
                    continue
                if work_delta is not None:
                    work_delta.record_decision_wakeup(
                        person['id'], 'perceived_event', event['id'])
                observation = {
                    'event_id': event['id'], 'kind': event['kind'], 'time': event['moment'],
                    'location': event['location'], 'actors': list(event['actors']),
                    'description': event['kind'].replace('_', ' '),
                    **({'target': event['data']['target']} if event.get('data', {}).get('target') else {}),
                    **({'destination': event['data']['destination']} if event.get('data', {}).get('destination') else {}),
                }
                person.setdefault('pending_observations', []).append(observation)
                person['next_decision_at'] = event['moment']
                if event['kind'] == 'power_lost':
                    offering = _power_dependent_offering(state, person)
                    if offering:
                        activity = person['activity']
                        activity.update({'status': 'interrupted', 'interrupted_at': event['moment'],
                                         'end_reason': 'power_lost'})
                        person['activity'] = None
                        person['approach'] = None
                        events.append(make_event(
                            state, 'offering_interrupted', [person['id']], person['location'],
                            {'activity_id': activity['id'], 'offering_id': offering['id'],
                             'source_event_id': event['id'], 'reason': 'power_lost',
                             'progress_seconds': activity.get('progress_seconds', 0),
                             'benefit_applied': deepcopy(activity.get('benefit_applied', {}))}))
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

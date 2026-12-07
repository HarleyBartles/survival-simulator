"""Execute structured, knowledge-bounded approaches and record their outcomes."""

from copy import deepcopy

from ..v1.events import make_event
from .schedule import schedule_event
from .travel import start_leg


def _shareable_claim(person, topic=None):
    return next((item['claim'] for item in reversed(person['knowledge'])
                 if item.get('claim') and item.get('visibility') != 'private'
                 and (topic is None or item.get('topic') == topic)), None)


def _confirmed_road_report(claim):
    text = (claim or '').lower()
    if any(term in text for term in ('may ', 'might ', 'possibly', 'perhaps', 'unknown',
                                     'no confirmed update', "don't know", 'do not know')):
        return False
    return any(term in text for term in ('road is open', 'road is blocked', 'road is closed',
                                         'road is impassable', 'road is not open',
                                         "road isn't open", 'road isn’t open'))


def _start_activity(state, person_id, kind, duration, rng=None):
    person = state['people'][person_id]
    activity_id = f"activity-{person_id}-{state['event_sequence'] + 1}"
    activity = {'id': activity_id, 'kind': kind, 'started_at': state['time'],
                'ends_at': state['time'] + duration, 'status': 'active',
                'progress_seconds': 0, 'benefit_applied': 0}
    person['activity'] = activity
    person['next_decision_at'] = activity['ends_at']
    schedule_event(state, activity['ends_at'], 'activity_end', person_id,
                   {'activity_id': activity_id, 'kind': kind})
    event = make_event(state, 'activity_started', [person_id], person['location'], deepcopy(activity))
    from .history import record_person_history
    record_person_history(person, event, f"{kind}_started")
    return state, [event]


def start_approach(state, person_id, approach, target, rng):
    person = state['people'][person_id]
    intention = person.get('intention') or {}
    kind = intention.get('kind')
    person['approach'] = {'id': f"approach-{person_id}-{state['event_sequence'] + 1}",
                          'kind': approach, 'target': target,
                          'intention_id': intention.get('id'), 'chosen_at': state['time']}
    if target in state['people']:
        if state['people'][target]['location'] != person['location']:
            known_value = person.get('known_person_locations', {}).get(target)
            known_location = known_value.get('location') if isinstance(known_value, dict) else known_value
            if (approach == 'meet_companion' and known_location
                    and known_location in person['known_locations']):
                person['approach']['known_location'] = known_location
                if known_location == person['location']:
                    return _start_activity(state, person_id, 'interaction',
                                           state['configuration']['interaction_seconds'], rng)
                result, events = start_leg(state, person_id, known_location, 'normal', rng)
                result['people'][person_id]['approach'] = deepcopy(person['approach'])
                result['people'][person_id]['activity']['approach_id'] = person['approach']['id']
                return result, events
            return complete_approach(state, person_id, rng)
    elif target in state['locations'] and person['location'] != target:
        result, events = start_leg(state, person_id, target, 'normal', rng)
        result['people'][person_id]['approach'] = deepcopy(person['approach'])
        result['people'][person_id]['activity']['approach_id'] = person['approach']['id']
        return result, events
    if approach == 'find_room' and person['location'] == target:
        return _start_activity(state, person_id, 'rest', state['configuration']['rest_seconds'], rng)
    if approach in ('rest_here', 'find_room'):
        return _start_activity(state, person_id, 'rest', state['configuration']['rest_seconds'], rng)
    if approach == 'seek_food' and person['location'] == target:
        return complete_approach(state, person_id, rng)
    return _start_activity(state, person_id, 'interaction', state['configuration']['interaction_seconds'], rng)


def complete_approach(state, person_id, rng=None):
    person = state['people'][person_id]
    approach = person.get('approach')
    if not approach:
        return state, []
    activity = person.get('activity') or {}
    if activity.get('kind') == 'eating':
        if activity['ends_at'] > state['time']:
            return state, []
        resource = 'food' if state['resources']['food'] > 0 else 'water_litres'
        if state['resources'][resource] > 0:
            state['resources'][resource] -= 1
            need = 'hunger' if resource == 'food' else 'thirst'
            person['needs'][need] = max(0, person['needs'][need] - (100 - activity.get('benefit_applied', 0)))
            outcome, detail = 'completed', {'resource': resource}
        else:
            outcome, detail = 'unavailable', {}
        person['activity'] = None
    elif activity.get('kind') == 'rest':
        if person['activity']['ends_at'] > state['time']:
            return state, []
        person['needs']['fatigue'] = max(0, person['needs']['fatigue'] - (30 - activity.get('benefit_applied', 0)))
        person['activity'] = None
        outcome, detail = 'completed', {'activity': activity['kind']}
    else:
        if activity.get('kind') == 'interaction' and activity['ends_at'] > state['time']:
            return state, []
        kind, target = approach['kind'], approach['target']
        if kind == 'find_room' and person['location'] == target:
            return _start_activity(state, person_id, 'rest', state['configuration']['rest_seconds'], rng)
        outcome, detail = 'completed', {}
        if kind == 'ask_reception':
            available_staff = [other for other in state['people'].values()
                          if other['location'] == 'reception' and other['role'] in ('manager', 'receptionist')
                          and other['health'] != 'dead' and not other.get('hidden')
                          and other['infection']['status'] not in ('turned', 'inactive')]
            staff = next((other for other in available_staff
                          if _shareable_claim(other, topic='road')), None) or next(iter(available_staff), None)
            if not staff:
                outcome = 'unattended'
            else:
                road_claim = _shareable_claim(staff, topic='road')
                claim = road_claim or 'Staff have no confirmed update about the road.'
                confirmed = _confirmed_road_report(road_claim)
                person['knowledge'].append({'kind': 'reported', 'claim': claim,
                                            'source': staff['id'], 'time': state['time'], 'topic': 'road'})
                outcome, detail = 'delivered', {'source': staff['id'], 'claim': claim,
                                                'topic': 'road', 'confirmed': confirmed}
        elif kind in ('ask_person', 'ask_companion', 'meet_companion'):
            other = state['people'].get(target)
            if (not other or other['location'] != person['location'] or other.get('escaped')
                    or other.get('hidden')):
                outcome = 'unattended'
            else:
                claim = _shareable_claim(other)
                if claim:
                    person['knowledge'].append({'kind': 'reported', 'claim': claim,
                                                'source': other['id'], 'time': state['time']})
                    detail = {'source': other['id'], 'claim': claim}
                    outcome = 'delivered'
                else:
                    outcome = 'unhelpful_answer'
            if kind == 'meet_companion' and other:
                if outcome == 'unattended':
                    known_value = person.get('known_person_locations', {}).get(target)
                    fallback = known_value.get('location') if isinstance(known_value, dict) else known_value
                    place = approach.get('known_location') or fallback
                    if place == person['location']:
                        known_locations = person.setdefault('known_person_locations', {})
                        if isinstance(known_locations.get(target), dict):
                            known_locations[target] = {**known_locations[target], 'location': None,
                                                        'observed_at': state['time'],
                                                        'source_kind': 'failed_search'}
                        else:
                            known_locations[target] = None
                        person['knowledge'].append({'kind': 'observation', 'target': target,
                                                    'claim': f"Could not find {other['name']} at their last known location.",
                                                    'source': 'witnessed', 'time': state['time'],
                                                    'place': place})
                elif outcome in ('delivered', 'unhelpful_answer'):
                    known_locations = person.setdefault('known_person_locations', {})
                    existing = known_locations.get(target)
                    if isinstance(existing, dict):
                        known_locations[target] = {**existing, 'location': person['location'],
                                                   'observed_at': state['time'],
                                                   'source_kind': 'direct_interaction'}
                    else:
                        known_locations[target] = person['location']
        elif kind == 'tell_person':
            other = state['people'].get(target)
            claim = next((item['claim'] for item in reversed(person['knowledge']) if item.get('claim')), None)
            if (not other or other['location'] != person['location'] or other.get('escaped')
                    or other.get('hidden') or not claim):
                outcome = 'not_delivered'
            else:
                other['knowledge'].append({'kind': 'reported', 'claim': claim,
                                           'source': person_id, 'time': state['time'],
                                           'visibility': 'shared'})
                detail = {'recipient': other['id'], 'claim': claim}
                outcome = 'delivered'
        elif kind == 'observe_outside':
            if person['location'] != 'car_park':
                outcome = 'not_observable'
            else:
                claim = ('I can see that the road is blocked.' if state['outside']['road_blocked']
                         else 'From here, the road appears passable.')
                person['knowledge'].append({'kind': 'observation', 'claim': claim,
                                            'source': 'witnessed', 'time': state['time'], 'topic': 'road'})
                detail = {'claim': claim}
        elif kind == 'seek_food':
            resource = 'food' if state['resources']['food'] > 0 else 'water_litres'
            if person['location'] != 'restaurant' or state['resources'][resource] <= 0:
                outcome = 'unavailable'
            else:
                return _start_activity(state, person_id, 'eating',
                                       state['configuration']['eating_seconds'], rng)
        elif kind == 'check_first_aid':
            if person['location'] != 'staff' or state['resources']['first_aid_kits'] <= 0:
                outcome = 'unavailable'
            else:
                person['possessions'].append('first_aid_kit')
                state['resources']['first_aid_kits'] -= 1
        elif kind == 'start_escape':
            outcome = 'completed'
        elif kind in ('stay_safe', 'wait'):
            outcome = 'completed'
        person['activity'] = None
    attempt = {'intention_id': approach['intention_id'], 'approach': approach['kind'],
               'target': approach['target'], 'time': state['time'], 'outcome': outcome,
               'observed_change': detail.get('claim') or detail.get('reason')}
    person['attempts'].append(attempt)
    person['last_approach_result'] = deepcopy(attempt)
    person['approach'] = None
    if outcome in ('delivered', 'completed') and approach['kind'] in (
            'rest_here', 'find_room', 'seek_food', 'stay_safe', 'start_escape'):
        person['intention']['status'] = 'completed'
        person['intention']['ended_at'] = state['time']
        person['intention']['end_reason'] = f"Approach {approach['kind']} completed"
    if (outcome == 'delivered' and approach['kind'] == 'ask_reception'
            and (person.get('intention') or {}).get('kind') == 'road_information'
            and detail.get('topic') == 'road'
            and detail.get('confirmed') is True):
        person['intention'].update({'status': 'completed', 'ended_at': state['time'],
                                    'end_reason': 'Received a confirmed road report'})
    person['next_decision_at'] = state['time']
    event_kind = 'approach_completed' if outcome in ('delivered', 'completed') else 'approach_failed'
    actors = [person_id]
    if detail.get('recipient'):
        actors.append(detail['recipient'])
    event = make_event(state, event_kind, actors, person['location'],
                       {'intention_id': attempt['intention_id'], 'approach': attempt['approach'],
                        'target': attempt['target'],
                        'outcome': outcome, **detail})
    if approach['kind'] == 'meet_companion':
        known = person.setdefault('known_person_locations', {}).get(approach['target'])
        if isinstance(known, dict):
            known['source_id'] = event['id']
            known['observed_at'] = state['time']
            known['source_kind'] = ('searched_without_finding'
                                    if outcome == 'unattended' else 'direct_interaction')
        if outcome in ('delivered', 'unhelpful_answer'):
            person.setdefault('family_separations', {}).pop(approach['target'], None)
    from .history import record_person_history
    record_person_history(person, event, attempt['approach'], outcome)
    if detail.get('recipient'):
        recipient = state['people'][detail['recipient']]
        observation = {'event_id': event['id'], 'kind': 'message_received', 'time': state['time'],
                       'location': person['location'], 'actors': [person_id],
                       'description': 'Received a shared message'}
        recipient.setdefault('pending_observations', []).append(observation)
        from .history import record_person_history
        record_person_history(recipient, event, 'message_received', 'delivered')
        recipient['next_decision_at'] = state['time']
        activity = recipient.get('activity')
        if activity and activity.get('status') in ('travelling', 'active'):
            activity['status'] = 'interrupted'
            activity['interrupted_at'] = state['time']
            activity['interruption_event_id'] = event['id']
            if activity.get('kind') == 'travel':
                activity['progress_seconds'] = min(
                    activity['ends_at'] - activity['started_at'],
                    max(0, state['time'] - activity['started_at']))
    activity_events = []
    if person.get('intention') and person['intention'].get('status') == 'completed':
        person['approach'] = None
        state, activity_events = _start_activity(state, person_id, 'downtime',
                                                 state['configuration']['downtime_seconds'], rng)
    return state, [event, *activity_events]

"""Execute structured, knowledge-bounded approaches and record their outcomes."""

from copy import deepcopy

from ..v1.events import make_event
from .schedule import schedule_event
from .travel import start_leg


def _shareable_claim(person):
    return next((item['claim'] for item in reversed(person['knowledge'])
                 if item.get('claim') and item.get('visibility') != 'private'), None)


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
    return state, [make_event(state, 'activity_started', [person_id], person['location'], deepcopy(activity))]


def start_approach(state, person_id, approach, target, rng):
    person = state['people'][person_id]
    kind = person['intention']['kind']
    person['approach'] = {'id': f"approach-{person_id}-{state['event_sequence'] + 1}",
                          'kind': approach, 'target': target,
                          'intention_id': person['intention']['id'], 'chosen_at': state['time']}
    if target in state['people']:
        if state['people'][target]['location'] != person['location']:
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
            staff = next((other for other in state['people'].values()
                          if other['location'] == 'reception' and other['role'] in ('manager', 'receptionist')
                          and other['health'] != 'dead' and not other.get('hidden')
                          and other['infection']['status'] not in ('turned', 'inactive')), None)
            if not staff:
                outcome = 'unattended'
            else:
                claim = _shareable_claim(staff) or 'Staff have no confirmed update about the road.'
                person['knowledge'].append({'kind': 'reported', 'claim': claim,
                                            'source': staff['id'], 'time': state['time']})
                outcome, detail = 'delivered', {'source': staff['id'], 'claim': claim}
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
                                            'source': 'witnessed', 'time': state['time']})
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
    person['next_decision_at'] = state['time']
    event_kind = 'approach_completed' if outcome in ('delivered', 'completed') else 'approach_failed'
    actors = [person_id]
    if detail.get('recipient'):
        actors.append(detail['recipient'])
    event = make_event(state, event_kind, actors, person['location'],
                       {'intention_id': attempt['intention_id'], 'approach': attempt['approach'],
                        'target': attempt['target'],
                        'outcome': outcome, **detail})
    if detail.get('recipient'):
        recipient = state['people'][detail['recipient']]
        observation = {'event_id': event['id'], 'kind': 'message_received', 'time': state['time'],
                       'location': person['location'], 'actors': [person_id],
                       'description': 'Received a shared message'}
        recipient.setdefault('pending_observations', []).append(observation)
        recipient['history'].append({'event_id': event['id'], 'time': state['time'],
                                     'description': observation['description'], 'actors': [person_id]})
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
    if person['intention'].get('status') == 'completed':
        person['approach'] = None
        state, activity_events = _start_activity(state, person_id, 'downtime',
                                                 state['configuration']['downtime_seconds'], rng)
    return state, [event, *activity_events]

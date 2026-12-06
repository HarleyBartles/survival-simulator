"""Execute structured, knowledge-bounded approaches and record their outcomes."""

from copy import deepcopy

from ..v1.events import make_event
from .travel import start_leg


def _shareable_claim(person):
    return next((item['claim'] for item in reversed(person['knowledge'])
                 if item.get('claim') and item.get('visibility') != 'private'), None)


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
        person['activity'] = {'id': f"activity-{person_id}-{state['event_sequence'] + 1}",
                              'kind': 'rest', 'started_at': state['time'],
                              'ends_at': state['time'] + 3600, 'status': 'active'}
        return state, [make_event(state, 'activity_started', [person_id], person['location'],
                                  deepcopy(person['activity']))]
    if approach in ('rest_here', 'find_room'):
        person['activity'] = {'id': f"activity-{person_id}-{state['event_sequence'] + 1}",
                              'kind': 'rest', 'started_at': state['time'],
                              'ends_at': state['time'] + 3600, 'status': 'active'}
        return state, [make_event(state, 'activity_started', [person_id], person['location'],
                                  deepcopy(person['activity']))]
    return complete_approach(state, person_id, rng)


def complete_approach(state, person_id, rng=None):
    person = state['people'][person_id]
    approach = person.get('approach')
    if not approach:
        return state, []
    if (person.get('activity') or {}).get('kind') == 'rest':
        if person['activity']['ends_at'] > state['time']:
            return state, []
        person['needs']['fatigue'] = max(0, person['needs']['fatigue'] - 30)
        person['activity'] = None
        outcome, detail = 'completed', {'activity': 'rest'}
    else:
        kind, target = approach['kind'], approach['target']
        if kind == 'find_room' and person['location'] == target:
            person['activity'] = {'id': f"activity-{person_id}-{state['event_sequence'] + 1}",
                                  'kind': 'rest', 'started_at': state['time'],
                                  'ends_at': state['time'] + 3600, 'status': 'active'}
            return state, [make_event(state, 'activity_started', [person_id], person['location'],
                                      deepcopy(person['activity']))]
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
                state['resources'][resource] -= 1
                need = 'hunger' if resource == 'food' else 'thirst'
                person['needs'][need] = max(0, person['needs'][need] - 100)
                outcome, detail = 'completed', {'resource': resource}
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
    event = make_event(state, event_kind, [person_id], person['location'],
                       {'intention_id': attempt['intention_id'], 'approach': attempt['approach'],
                        'target': attempt['target'],
                        'outcome': outcome, **detail})
    return state, [event]

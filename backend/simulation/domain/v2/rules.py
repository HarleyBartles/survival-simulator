"""Resolve version-2 decisions and advance to the next meaningful boundary."""

from copy import deepcopy

from ..randomness import restore, snapshot as save_random_state
from ..v1.events import make_event
from .approaches import complete_approach, start_approach
from .intentions import available_decisions_v2
from .interruptions import apply_announcement_v2, capture_observations
from .scheduler import has_eligible_actor_v2
from .travel import advance_v2

INTENTION_REASONS = {
    'rest': 'Rest and recover', 'food_water': 'Find food or water',
    'companionship': 'Spend time with someone they care about',
    'road_information': 'Find out whether the road is open', 'safety': 'Find a safer place',
    'help': 'Help someone who needs it', 'leave': 'Try to leave the hotel',
}


def _cancel_travel(state, person, reason):
    activity = person.get('activity')
    events = []
    if activity and activity.get('status') == 'travelling':
        activity['status'] = 'cancelled'
        events.append(make_event(state, 'travel_interrupted', [person['id']], person['location'],
                                 {'activity_id': activity['id'], 'reason': reason}))
    person['activity'] = None
    person['approach'] = None
    return events


def _new_intention(state, person, kind):
    return {'id': f"intent-{person['id']}-{state['time']}-{state['event_sequence'] + 1}",
            'kind': kind, 'target': None, 'status': 'active', 'started_at': state['time'],
            'reason': INTENTION_REASONS.get(kind, 'Respond to the current situation')}


def _change_intention(state, person, kind, replace_paused=False):
    current = person.get('intention')
    if current and current.get('status') == 'active':
        if person.get('paused_intention') and replace_paused:
            person['paused_intention']['status'] = 'abandoned'
            person['paused_intention']['ended_at'] = state['time']
            person['paused_intention']['end_reason'] = 'Replaced in the paused intention slot'
            person['paused_intention'] = None
        if person.get('paused_intention'):
            current['status'] = 'abandoned'
            current['ended_at'] = state['time']
            current['end_reason'] = 'Changed intention while the paused slot was occupied'
        else:
            current['status'] = 'paused'
            person['paused_intention'] = current
    person['intention'] = _new_intention(state, person, kind)
    person['approach'] = None
    person['next_decision_at'] = state['time'] + 1


def _resolve_one(state, person_id, option_id, rng, offered_options):
    person = state['people'][person_id]
    if option_id == 'hide':
        events = _cancel_travel(state, person, 'hid')
        person['hidden'] = True
        person['pending_observations'] = []
        person['next_decision_at'] = state['time'] + 1
        events.append(make_event(state, 'hid', [person_id], person['location'], {}))
        return state, events
    if option_id.startswith(('defend:', 'restrain:', 'treat:')):
        visibility_events = []
        if person.get('hidden'):
            person['hidden'] = False
            visibility_events.append(make_event(state, 'left_hiding', [person_id], person['location'], {}))
        action, target_id = option_id.split(':', 1)
        target = state['people'].get(target_id)
        reachable = bool(target and target['location'] == person['location'] and not target.get('escaped'))
        if action == 'defend':
            reachable = reachable and target['infection']['status'] == 'turned'
            if reachable and rng.randrange(100) < state['configuration']['defence_success_percent']:
                target['infection']['status'] = 'inactive'
                state['scheduled_events'] = [event for event in state['scheduled_events']
                                             if not (event.get('person_id') == target_id
                                                     and event['kind'] in ('zombie_attack', 'zombie_inactive'))]
                kind = 'attacker_stopped'
            else:
                kind = 'defence_failed'
        elif action == 'restrain':
            reachable = reachable and target['infection']['status'] == 'turned' and not target.get('restrained')
            if reachable and rng.randrange(100) < state['configuration']['restraint_success_percent']:
                target['restrained'] = True
                state['scheduled_events'] = [event for event in state['scheduled_events']
                                             if not (event.get('person_id') == target_id
                                                     and event['kind'] == 'zombie_attack')]
                state['scheduled_events'].append({'time': state['time'] + state['configuration']['restraint_seconds'],
                                                  'kind': 'restraint_released', 'person_id': target_id})
                kind = 'attacker_restrained'
            else:
                kind = 'restraint_failed'
        else:
            reachable = reachable and target['health'] == 'injured' and 'first_aid_kit' in person['possessions']
            if reachable:
                person['possessions'].remove('first_aid_kit')
                target['health'] = 'healthy'
                relation = next((item for item in target['relationships'] if item['person_id'] == person_id), None)
                if relation is None:
                    target['relationships'].append({'person_id': person_id, 'kind': 'acquaintance', 'trust': 2})
                else:
                    relation['trust'] = min(10, relation['trust'] + 1)
                kind = 'injury_treated'
            else:
                kind = 'treatment_unavailable'
        person['next_decision_at'] = state['time'] + 1
        return state, [*visibility_events,
                       make_event(state, kind, [person_id], person['location'], {'target': target_id})]
    if option_id.startswith('approach:'):
        option = next(item for item in offered_options if item['id'] == option_id)
        events = _cancel_travel(state, person, 'approach_changed')
        stays_hidden = option['approach'] in ('rest_here', 'stay_safe') or (
            option['approach'] == 'find_room' and option['target'] == person['location'])
        if person.get('hidden') and not stays_hidden:
            person['hidden'] = False
            events.append(make_event(state, 'left_hiding', [person_id], person['location'], {}))
        person['pending_observations'] = []
        state, started = start_approach(state, person_id, option['approach'], option['target'], rng)
        return state, [*events, *started]
    if option_id == 'continue':
        if not person.get('activity') or person['activity'].get('status') not in ('travelling', 'interrupted'):
            raise ValueError('There is no activity to continue')
        person['activity']['status'] = 'travelling'
        person['pending_observations'] = []
        person['next_decision_at'] = person['activity']['ends_at']
        return state, [make_event(state, 'interruption_response', [person_id], person['location'],
                                  {'choice': 'continue', 'activity_id': person['activity']['id']})]
    if option_id == 'pause':
        if person.get('paused_intention'):
            raise ValueError('The paused intention slot is occupied; choose a replacement intention explicitly')
        events = _cancel_travel(state, person, 'intention_paused')
        if person.get('intention'):
            person['intention']['status'] = 'paused'
            person['paused_intention'] = person['intention']
        person['intention'] = None
        person['pending_observations'] = []
        person['next_decision_at'] = state['time'] + 1
        events.append(make_event(state, 'intention_paused', [person_id], person['location'], {}))
        return state, events
    if option_id.startswith('change:') or option_id.startswith('new_intention:'):
        parts = option_id.split(':')
        kind = parts[1]
        replace_paused = len(parts) > 2 and parts[2] == 'replace_paused'
        events = _cancel_travel(state, person, 'intention_changed')
        _change_intention(state, person, kind, replace_paused)
        person['pending_observations'] = []
        events.append(make_event(state, 'intention_changed', [person_id], person['location'],
                                 {'kind': kind, 'intention_id': person['intention']['id']}))
        return state, events
    if option_id == 'abandon':
        events = _cancel_travel(state, person, 'intention_abandoned')
        if person.get('intention'):
            person['intention'].update({'status': 'abandoned', 'ended_at': state['time'],
                                        'end_reason': 'Person chose to abandon the intention'})
        person['intention'] = None
        person['next_decision_at'] = state['time'] + 1
        events.append(make_event(state, 'intention_abandoned', [person_id], person['location'], {}))
        return state, events
    if option_id.startswith('resume_paused:'):
        current = person.get('intention')
        if current and current.get('status') == 'active':
            current.update({'status': 'abandoned', 'ended_at': state['time'],
                            'end_reason': 'Abandoned to resume the paused intention'})
        person['intention'] = person['paused_intention']
        person['paused_intention'] = None
        person['intention']['status'] = 'active'
        person['pending_observations'] = []
        person['next_decision_at'] = state['time'] + 1
        return state, [make_event(state, 'intention_resumed', [person_id], person['location'],
                                  {'intention_id': person['intention']['id']})]
    if option_id == 'resume_paused':
        person['intention'] = person['paused_intention']
        person['paused_intention'] = None
        person['intention']['status'] = 'active'
        person['pending_observations'] = []
        person['next_decision_at'] = state['time'] + 1
        return state, [make_event(state, 'intention_resumed', [person_id], person['location'],
                                  {'intention_id': person['intention']['id']})]
    if option_id == 'abandon_paused':
        person['paused_intention'].update({'status': 'abandoned', 'ended_at': state['time'],
                                           'end_reason': 'Person chose to abandon the paused intention'})
        person['paused_intention'] = None
        person['pending_observations'] = []
        person['next_decision_at'] = state['time'] + 1
        return state, [make_event(state, 'intention_abandoned', [person_id], person['location'],
                                  {'paused': True})]
    if option_id == 'wait':
        recent = [item['time'] for item in person['attempts']
                  if item['intention_id'] == (person.get('intention') or {}).get('id')]
        remaining_wait = state['configuration']['repeat_wait_seconds']
        if recent:
            remaining_wait = max(1, remaining_wait - (state['time'] - max(recent)))
        person['activity'] = {'id': f"activity-{person_id}-{state['event_sequence'] + 1}", 'kind': 'wait',
                              'started_at': state['time'],
                              'ends_at': state['time'] + remaining_wait,
                              'status': 'active'}
        person['pending_observations'] = []
        person['next_decision_at'] = person['activity']['ends_at']
        return state, [make_event(state, 'activity_started', [person_id], person['location'],
                                  deepcopy(person['activity']))]
    if option_id == 'complete':
        person['intention'].update({'status': 'completed', 'ended_at': state['time'],
                                    'end_reason': 'Person accepted the current outcome'})
        person['next_decision_at'] = state['time'] + 1
        return state, [make_event(state, 'intention_completed', [person_id], person['location'],
                                  {'intention_id': person['intention']['id']})]
    if option_id.startswith('announcement:'):
        choice = option_id.split(':', 1)[1]
        person['pending_observations'] = [item for item in person.get('pending_observations', [])
                                          if item.get('kind') != 'announcement']
        person['next_decision_at'] = state['time'] + 1
        return state, [make_event(state, 'announcement_response', [person_id], person['location'],
                                  {'choice': choice})]
    raise ValueError(f'Unsupported version-2 decision: {option_id}')


def resolve_decisions_v2(snapshot, answers, rng):
    offered = {person_id: available_decisions_v2(snapshot, person_id)
               for person_id in snapshot['people']}
    for answer in answers:
        if not any(item['id'] == answer['option_id']
                   for item in offered.get(answer['person_id'], [])):
            raise ValueError('Decision was not offered for this frozen person state')
    state = deepcopy(snapshot)
    events = []
    for answer in sorted(answers, key=lambda item: item['person_id']):
        person_id, option_id = answer['person_id'], answer['option_id']
        state, emitted = _resolve_one(state, person_id, option_id, rng, offered[person_id])
        events.extend(emitted)
    state['random_state'] = save_random_state(rng)
    return state, events


def evolve_moment_v2(snapshot, decisions):
    rng = restore(snapshot['random_state'])
    state, events = resolve_decisions_v2(snapshot, [
        {'person_id': decision.request['person_id'], 'option_id': decision.answer['option_id']}
        for decision in decisions], rng)
    duration = state['configuration']['duration_seconds']
    boundary = min(state['time'] + state['configuration']['routine_step_seconds'], duration)
    state, world_events = advance_v2(state, boundary, rng)
    events.extend(world_events)
    return state, events

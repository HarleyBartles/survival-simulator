"""Resolve version-4 decisions and advance to the next meaningful boundary."""

from copy import deepcopy

from ..randomness import restore, snapshot as save_random_state
from ..v1.events import make_event
from .approaches import _start_activity, complete_approach, start_approach
from .intentions import available_decisions_v4, known_companion_targets
from .interruptions import capture_observations
from .travel import advance_v4
from .schedule import next_boundary
from .schedule import remove_events, schedule_event
from ..ownership import OwnedSimulationState, transition_state

INTENTION_REASONS = {
    'rest': 'Rest and recover', 'food_water': 'Find food or water',
    'companionship': 'Spend time with someone they care about',
    'road_information': 'Find out whether the road is open', 'safety': 'Find a safer place',
    'help': 'Help someone who needs it', 'leave': 'Try to leave the hotel',
}


def _cancel_travel(state, person, reason):
    activity = person.get('activity')
    events = []
    partial = {}
    if activity:
        interrupted = deepcopy(activity)
        if activity.get('kind') == 'eating' and activity.get('progress_seconds', 0) > 0:
            resource = 'food' if state['resources']['food'] > 0 else 'water_litres'
            if state['resources'][resource] > 0:
                state['resources'][resource] -= 1
                need = 'hunger' if resource == 'food' else 'thirst'
                duration = max(1, activity['ends_at'] - activity['started_at'])
                benefit = min(100, 100 * activity['progress_seconds'] // duration)
                person['needs'][need] = max(0, person['needs'][need] - benefit)
                partial = {'outcome': 'partial', 'resource': resource, 'benefit': benefit}
            else:
                partial = {'outcome': 'unavailable'}
            if person.get('approach'):
                approach = person['approach']
                attempt = {'intention_id': approach['intention_id'], 'approach': approach['kind'],
                           'target': approach['target'], 'time': state['time'],
                           **partial, 'observed_change': reason}
                person['attempts'].append(attempt)
                person['last_approach_result'] = deepcopy(attempt)
        activity['status'] = 'cancelled'
        event_kind = 'travel_interrupted' if activity.get('kind') == 'travel' else 'activity_interrupted'
        event = make_event(state, event_kind, [person['id']], person['location'],
                           {'activity_id': activity['id'], 'kind': activity.get('kind'), 'reason': reason,
                            'activity': interrupted, **partial})
        if activity.get('kind') == 'wait':
            activity['end_reason'] = reason
            from .history import record_person_history
            record_person_history(person, event, 'wait_ended', reason)
        events.append(event)
    person['activity'] = None
    person['approach'] = None
    return events


def _new_intention(state, person, kind, rng):
    companions = known_companion_targets(state, person) if kind == 'companionship' else []
    target = rng.choice(companions) if kind == 'companionship' and companions else None
    return {'id': f"intent-{person['id']}-{state['time']}-{state['event_sequence'] + 1}",
            'kind': kind, 'target': target, 'status': 'active', 'started_at': state['time'],
            'reason': INTENTION_REASONS.get(kind, 'Respond to the current situation')}


def _change_intention(state, person, kind, rng, replace_paused=False):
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
    person['intention'] = _new_intention(state, person, kind, rng)
    person['approach'] = None
    person['next_decision_at'] = state['time']


def _start_wait(state, person, option):
    bases = state['configuration']['wait_review_base_seconds']
    wait_kind = option['wait_kind']
    patience = person.get('traits', {}).get('patience', 5)
    review_seconds = int(bases[wait_kind] * (0.5 + patience / 10) + 0.5)
    activity_id = f"activity-{person['id']}-{state['event_sequence'] + 1}"
    activity = {'id': activity_id, 'owner': person['id'], 'kind': 'wait',
                'wait_kind': wait_kind, 'purpose': option['purpose'],
                'target': option.get('target'), 'place': option['place'],
                'condition': ({'kind': 'person_at_place', 'target': option.get('target'),
                               'place': option['place']} if wait_kind == 'person'
                              else {'kind': 'reassess_safety_at_review', 'place': option['place']}),
                'expectation': deepcopy(option['expectation']),
                'intention_id': person.get('intention', {}).get('id'),
                'started_at': state['time'], 'review_at': state['time'] + review_seconds,
                'ends_at': state['time'] + review_seconds, 'status': 'active', 'reviews': 0}
    person['activity'] = activity
    person['pending_observations'] = []
    person['next_decision_at'] = activity['review_at']
    schedule_event(state, activity['review_at'], 'activity_end', person['id'],
                   {'activity_id': activity_id, 'kind': 'wait_review'})
    event = make_event(state, 'activity_started', [person['id']], person['location'], deepcopy(activity))
    from .history import record_person_history
    record_person_history(person, event, 'wait_started')
    return event


def _continue_wait(state, person):
    activity = person['activity']
    bases = state['configuration']['wait_review_base_seconds']
    patience = person.get('traits', {}).get('patience', 5)
    seconds = int(bases[activity['wait_kind']] * (0.5 + patience / 10) + 0.5)
    activity.update({'status': 'active', 'review_at': state['time'] + seconds,
                     'ends_at': state['time'] + seconds, 'reviews': activity.get('reviews', 0) + 1,
                     'last_review_at': state['time']})
    person['next_decision_at'] = activity['review_at']
    person['pending_observations'] = []
    schedule_event(state, activity['review_at'], 'activity_end', person['id'],
                   {'activity_id': activity['id'], 'kind': 'wait_review'})
    event = make_event(state, 'wait_continued', [person['id']], person['location'],
                       {'activity_id': activity['id'], 'started_at': activity['started_at'],
                        'review_at': activity['review_at'], 'wait_kind': activity['wait_kind']})
    from .history import record_person_history
    record_person_history(person, event, 'wait_continued')
    return event


def _resolve_one(state, person_id, option_id, rng, offered_options):
    person = state['people'][person_id]
    if option_id == 'hide':
        events = _cancel_travel(state, person, 'hid')
        person['hidden'] = True
        person['pending_observations'] = []
        person['next_decision_at'] = state['time']
        events.append(make_event(state, 'hid', [person_id], person['location'], {}))
        return state, events
    if option_id.startswith(('defend:', 'restrain:', 'treat:')):
        activity_events = _cancel_travel(state, person, 'responded_to_threat')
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
                remove_events(state, target_id, ('zombie_attack', 'zombie_inactive'))
                kind = 'attacker_stopped'
            else:
                kind = 'defence_failed'
        elif action == 'restrain':
            reachable = reachable and target['infection']['status'] == 'turned' and not target.get('restrained')
            if reachable and rng.randrange(100) < state['configuration']['restraint_success_percent']:
                target['restrained'] = True
                remove_events(state, target_id, ('zombie_attack',))
                schedule_event(state, state['time'] + state['configuration']['restraint_seconds'],
                               'restraint_released', target_id)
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
        person['next_decision_at'] = state['time']
        person['pending_observations'] = []
        return state, [*activity_events, *visibility_events,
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
        state, started = start_approach(state, person_id, option['approach'], option['target'], rng,
                                        selected_option=option)
        return state, [*events, *started]
    if option_id == 'continue':
        if not person.get('activity') or person['activity'].get('status') not in ('travelling', 'interrupted'):
            raise ValueError('There is no activity to continue')
        person['activity']['status'] = 'travelling' if person['activity'].get('kind') == 'travel' else 'active'
        person['pending_observations'] = []
        person['next_decision_at'] = person['activity']['ends_at']
        return state, [make_event(state, 'interruption_response', [person_id], person['location'],
                                  {'choice': 'continue', 'activity_id': person['activity']['id']})]
    if option_id == 'wait_continue':
        if not person.get('activity') or person['activity'].get('kind') != 'wait':
            raise ValueError('There is no purposeful wait to continue')
        return state, [_continue_wait(state, person)]
    if option_id == 'pause':
        if person.get('paused_intention'):
            raise ValueError('The paused intention slot is occupied; choose a replacement intention explicitly')
        events = _cancel_travel(state, person, 'intention_paused')
        if person.get('intention'):
            person['intention']['status'] = 'paused'
            person['paused_intention'] = person['intention']
        person['intention'] = None
        person['pending_observations'] = []
        person['next_decision_at'] = state['time']
        events.append(make_event(state, 'intention_paused', [person_id], person['location'], {}))
        return state, events
    if option_id.startswith('change:') or option_id.startswith('new_intention:'):
        parts = option_id.split(':')
        kind = parts[1]
        replace_paused = len(parts) > 2 and parts[2] == 'replace_paused'
        events = _cancel_travel(state, person, 'intention_changed')
        _change_intention(state, person, kind, rng, replace_paused)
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
        state, downtime = _start_activity(state, person_id, 'downtime',
                                          state['configuration']['downtime_seconds'], rng)
        events.append(make_event(state, 'intention_abandoned', [person_id], person['location'], {}))
        return state, [*events, *downtime]
    if option_id.startswith('resume_paused:'):
        events = _cancel_travel(state, person, 'paused_intention_resumed')
        current = person.get('intention')
        if current and current.get('status') == 'active':
            current.update({'status': 'abandoned', 'ended_at': state['time'],
                            'end_reason': 'Abandoned to resume the paused intention'})
        person['intention'] = person['paused_intention']
        person['paused_intention'] = None
        person['intention']['status'] = 'active'
        person['pending_observations'] = []
        person['next_decision_at'] = state['time']
        events.append(make_event(state, 'intention_resumed', [person_id], person['location'],
                                 {'intention_id': person['intention']['id']}))
        return state, events
    if option_id == 'resume_paused':
        events = _cancel_travel(state, person, 'paused_intention_resumed')
        person['intention'] = person['paused_intention']
        person['paused_intention'] = None
        person['intention']['status'] = 'active'
        person['pending_observations'] = []
        person['next_decision_at'] = state['time']
        events.append(make_event(state, 'intention_resumed', [person_id], person['location'],
                                 {'intention_id': person['intention']['id']}))
        return state, events
    if option_id == 'abandon_paused':
        person['paused_intention'].update({'status': 'abandoned', 'ended_at': state['time'],
                                           'end_reason': 'Person chose to abandon the paused intention'})
        person['paused_intention'] = None
        person['pending_observations'] = []
        person['next_decision_at'] = state['time']
        return state, [make_event(state, 'intention_abandoned', [person_id], person['location'],
                                  {'paused': True})]
    if option_id.startswith('wait:'):
        option = next(item for item in offered_options if item['id'] == option_id)
        cancelled = _cancel_travel(state, person, 'wait_started')
        return state, [*cancelled, _start_wait(state, person, option)]
    if option_id == 'complete':
        events = _cancel_travel(state, person, 'intention_completed')
        person['intention'].update({'status': 'completed', 'ended_at': state['time'],
                                    'end_reason': 'Person accepted the current outcome'})
        person['pending_observations'] = []
        state, downtime = _start_activity(state, person_id, 'downtime',
                                          state['configuration']['downtime_seconds'], rng)
        return state, [*events, make_event(state, 'intention_completed', [person_id], person['location'],
                                            {'intention_id': person['intention']['id']}), *downtime]
    if option_id.startswith('announcement:'):
        choice = option_id.split(':', 1)[1]
        person['pending_observations'] = [item for item in person.get('pending_observations', [])
                                          if item.get('kind') != 'announcement']
        person['next_decision_at'] = state['time']
        return state, [make_event(state, 'announcement_response', [person_id], person['location'],
                                  {'choice': choice})]
    raise ValueError(f'Unsupported version-4 decision: {option_id}')


def resolve_decisions_v4(snapshot, answers, rng, *, options_for=available_decisions_v4,
                         resolve_one=_resolve_one, work_delta=None,
                         decision_request_ids=None):
    offered = {person_id: options_for(snapshot, person_id)
               for person_id in snapshot['people']}
    if isinstance(snapshot, OwnedSimulationState):
        offered = deepcopy(offered)
    for answer in answers:
        if not any(item['id'] == answer['option_id']
                   for item in offered.get(answer['person_id'], [])):
            raise ValueError('Decision was not offered for this frozen person state')
    state = transition_state(snapshot)
    events = []
    for answer in sorted(answers, key=lambda item: item['person_id']):
        person_id, option_id = answer['person_id'], answer['option_id']
        state, emitted = resolve_one(state, person_id, option_id, rng, offered[person_id])
        request_id = (decision_request_ids or {}).get(person_id)
        if request_id:
            for event in emitted:
                data = event.setdefault('data', {})
                data['decision_request_id'] = request_id
                data['decision_option_id'] = option_id
        state['people'][person_id]['decision_reasons'] = []
        if work_delta is not None:
            work_delta.record_person_changed(person_id)
        events.extend(emitted)
    capture_observations(state, events, work_delta=work_delta)
    state['random_state'] = save_random_state(rng)
    return state, events


def evolve_moment_v4(snapshot, decisions, *, options_for=available_decisions_v4,
                     resolve_one=_resolve_one, advance=advance_v4, work_delta=None,
                     record_decision_provenance=False):
    schedule_before = deepcopy(snapshot.get('schedule', [])) if work_delta is not None else None
    previous_time = snapshot['time']
    previous_same_time_count = snapshot.get('same_time_boundary_count', 0)
    previous_due_reasons = None
    if isinstance(snapshot, OwnedSimulationState):
        previous_due_reasons = sorted({reason for person in snapshot['people'].values()
                                       if person.get('next_decision_at', 0) <= previous_time
                                       for reason in person.get('decision_reasons', [])})
    rng = restore(snapshot['random_state'])
    state, events = resolve_decisions_v4(snapshot, [
        {'person_id': decision.request['person_id'], 'option_id': decision.answer['option_id']}
        for decision in decisions], rng, options_for=options_for, resolve_one=resolve_one,
        work_delta=work_delta,
        decision_request_ids=({decision.request['person_id']: decision.request_id
                               for decision in decisions}
                              if record_decision_provenance else None))
    from .scheduler import has_due_decision_v4
    immediate_follow_up = has_due_decision_v4(state, options_for=options_for)
    boundary = state['time'] if immediate_follow_up else next_boundary(state)
    if work_delta is None:
        state, world_events = advance(state, boundary, rng)
    else:
        state, world_events = advance(state, boundary, rng, work_delta=work_delta)
    events.extend(world_events)
    if work_delta is not None:
        work_delta.record_schedule_changes(schedule_before, state.get('schedule', []))
    if state['time'] == previous_time:
        count = previous_same_time_count + 1
        limit = state['configuration'].get('same_time_boundary_limit', 100)
        if count > limit:
            reasons = previous_due_reasons
            if reasons is None:
                reasons = sorted({reason for person in snapshot['people'].values()
                                  if person.get('next_decision_at', 0) <= state['time']
                                  for reason in person.get('decision_reasons', [])})
            raise ValueError(f"same-time decision cycle at t={state['time']} exceeded {limit}; "
                             f"reasons={reasons}")
        state['same_time_boundary_count'] = count
    else:
        state['same_time_boundary_count'] = 0
    return state, events

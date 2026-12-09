"""Version-fourteen simulation rules for offerings and shared staff tasks."""

from copy import deepcopy

from ..v4.approaches import _start_activity, complete_approach as complete_approach_v4
from ..v4.rules import _cancel_travel, _resolve_one, evolve_moment_v4
from ..v4.travel import _known_route, advance_v4, start_leg
from ..v1.events import make_event
from ..v8.family_travel import resolve_family_option
from ..v8.intentions import cancel_invalid_family_travel_requests
from ..v9.family_care import reconcile_family_care, resolve_care_option
from .relationships import apply_recorded_updates
from .intentions import (_has_feasible_intention_step,
                         available_decisions_v14)
from .tasks import (TASK_REVIEW_DELAY_SECONDS, activate_due_tasks, claim_task,
                    complete_task, defer_task, pause_task, release_task, resume_task,
                    start_task, claim_reception_post, release_reception_post,
                    deliver_guest_service_request, forward_guest_service_request,
                    expire_guest_service_requests, manager_offer_guest_request,
                    resolve_manager_request, link_manager_request_to_active_task,
                    respond_to_manager_task_offer, review_deferred_guest_service_requests)


def _start_offering(state, person_id, offering_id):
    person = state['people'][person_id]
    offering = next((item for item in state.get('location_offerings', [])
                     if item['id'] == offering_id), None)
    known = {item.get('offering_id') for item in person.get('known_offerings', [])}
    if not offering or offering_id not in known or person['location'] != offering['location_id']:
        raise ValueError('Offering is no longer known or available at this location')
    if offering['access'] == 'assigned_room' and person.get('bedroom') != person['location']:
        raise ValueError('Offering requires the assigned bedroom')
    if offering['access'] == 'staff_only' and person.get('role') == 'guest':
        raise ValueError('Offering is restricted to hotel staff')
    resources = state['resources']
    amenities = set(state['locations'][person['location']].get('amenities', []))
    missing_equipment = set(offering.get('equipment_requirements', [])).difference(amenities)
    missing = [name for name, amount in offering['resource_costs'].items()
               if resources.get(name, 0) < amount]
    if (offering.get('requires_power') and not resources.get('power')) or missing or missing_equipment:
        reason = ('power' if offering.get('requires_power') and not resources.get('power')
                  else 'resource' if missing else 'equipment')
        person.setdefault('offering_observations', {})[offering_id] = {
            'status': 'unavailable', 'observed_at': state['time']}
        event = make_event(state, 'offering_unavailable', [person_id], person['location'],
                           {'offering_id': offering_id, 'reason': reason})
        attempt = {'intention_id': (person.get('intention') or {}).get('id'),
                   'approach': 'use_offering', 'target': person['location'],
                   'offering_id': offering_id, 'time': state['time'],
                   'outcome': 'unavailable', 'observed_change': reason}
        person.setdefault('attempts', []).append(attempt)
        person['last_approach_result'] = deepcopy(attempt)
        person.setdefault('pending_observations', []).append({
            'event_id': event['id'], 'kind': 'offering_unavailable', 'time': state['time'],
            'location': person['location'], 'offering_id': offering_id})
        person['next_decision_at'] = state['time']
        return state, [event]
    for name, amount in offering['resource_costs'].items():
        resources[name] -= amount
    state, events = _start_activity(state, person_id, 'offering', offering['duration_seconds'])
    addressed_needs = set(offering['effects'])
    remaining_observations = []
    for observation in person.get('pending_observations', []):
        if observation.get('kind') != 'urgent_need' or not observation.get('needs'):
            remaining_observations.append(observation)
            continue
        remaining_needs = [need for need in observation['needs'] if need not in addressed_needs]
        if remaining_needs:
            updated = deepcopy(observation)
            updated['needs'] = remaining_needs
            if isinstance(updated.get('values'), dict):
                updated['values'] = {need: value for need, value in updated['values'].items()
                                     if need in remaining_needs}
            remaining_observations.append(updated)
    person['pending_observations'] = remaining_observations
    activity = person['activity']
    activity.update({'offering_id': offering_id, 'label': offering['activity'],
                     'purpose': offering['purpose'], 'effects': deepcopy(offering['effects']),
                     'benefit_applied': {need: 0 for need in offering['effects']}})
    person['approach'] = {'id': activity['id'], 'kind': 'use_offering',
                          'intention_id': (person.get('intention') or {}).get('id'),
                          'offering_id': offering_id, 'target': person['location']}
    present = [other['id'] for other in state['people'].values()
               if other['id'] != person_id and other.get('location') == person['location']
               and not other.get('hidden') and not other.get('escaped')
               and other.get('health') != 'dead'
               and other.get('infection', {}).get('status') not in ('turned', 'inactive')]
    events[0]['kind'] = 'offering_started'
    events[0]['data'].update({'offering_id': offering_id, 'label': offering['activity'],
                              'participant_ids': [person_id], 'observed_by': present,
                              'outcome': 'started'})
    return state, events


def complete_approach_v14(state, person_id, rng=None, *, complete_role_duty_fn=None):
    person = state['people'][person_id]
    approach = person.get('approach') or {}
    activity = person.get('activity') or {}
    if (approach.get('kind') == 'role_task_travel'
            and complete_role_duty_fn is not None):
        if (person.get('location') != approach.get('target')
                or activity and (activity.get('kind') != 'travel'
                                 or activity.get('ends_at', 0) > state['time'])):
            return state, []
        return complete_role_duty_fn(state, approach['task_id'], person_id, mode='arrive')
    if approach.get('kind') == 'work_task':
        if activity.get('kind') != 'work_task' or activity.get('ends_at', 0) > state['time']:
            return state, []
        task_id = approach['task_id']
        task = state.get('work_tasks', {}).get(task_id) or {}
        if task.get('progress_seconds', 0) < task.get('duration_seconds', 1):
            return state, []
        person['activity'] = None
        person['approach'] = None
        person['next_decision_at'] = state['time']
        if (task.get('source', {}).get('kind') == 'role_duty_schedule'
                and complete_role_duty_fn is not None):
            return complete_role_duty_fn(state, task_id, person_id)
        person.setdefault('decision_reasons', []).append('work_task_completed')
        return complete_task(state, task_id, person_id)
    if approach.get('kind') == 'use_offering' and activity.get('kind') != 'offering':
        return _start_offering(state, person_id, approach['offering_id'])
    return complete_approach_v4(state, person_id, rng)


def _start_cleaning_on_entry(state, events):
    started = []
    for event in events:
        kind = event.get('kind')
        if kind not in ('staff_room_entered', 'room_access_entered'):
            continue
        person_id = next(iter(event.get('actors', [])), None)
        person = state['people'].get(person_id) if person_id else None
        request = state.get('room_access_requests', {}).get(
            event.get('data', {}).get('request_id')) if kind == 'room_access_entered' else None
        task_id = ((request or {}).get('work_task_id')
                   if request else (person or {}).get('room_access_entry_task_id'))
        task = state.get('work_tasks', {}).get(task_id) if task_id else None
        if (not person or not task or person.get('location') != task.get('room_id')
                or task.get('owner_id') != person_id or task.get('status') not in ('claimed', 'paused')):
            continue
        task_event = start_task(state, task_id, person_id, event['id'])
        remaining = max(1, task['duration_seconds'] - task.get('progress_seconds', 0))
        state, activity_events = _start_activity(state, person_id, 'work_task', remaining)
        activity = state['people'][person_id]['activity']
        activity.update({'task_id': task_id, 'started_progress_seconds': task.get('progress_seconds', 0),
                         'progress_seconds': task.get('progress_seconds', 0),
                         'purpose': task['purpose'], 'room_id': task['room_id']})
        state['people'][person_id]['approach'] = {
            'id': activity['id'], 'kind': 'work_task', 'task_id': task_id,
            'target': task['room_id'],
            'intention_id': (person.get('intention') or {}).get('id')}
        state['people'][person_id].pop('room_access_entry_task_id', None)
        activity_events[0]['data'].update({'task_id': task_id, 'purpose': task['purpose']})
        started.extend([task_event, *activity_events])
    return started


def _pause_owned_task_for_other_choice(state, person_id, option):
    if option.get('id') == 'continue':
        return
    if option.get('kind') in {'work_task_claim', 'work_task_key_entry',
                              'work_task_resume', 'work_task_release', 'work_task_defer'}:
        return
    if (option.get('kind') == 'work_task_offer_response'
            and option.get('response') in ('decline', 'defer')):
        return
    person = state['people'][person_id]
    task_id = person.get('active_work_task_id')
    task = state.get('work_tasks', {}).get(task_id)
    if not task or task.get('owner_id') != person_id \
            or task.get('status') not in ('claimed', 'in_progress'):
        return
    event = pause_task(state, task_id, person_id,
                       f"selected_{option.get('kind', 'another_choice')}")
    state.setdefault('_pending_task_events', []).append(event)
    for request in state.get('room_access_requests', {}).values():
        if request.get('work_task_id') != task_id or request.get('status') != 'pending':
            continue
        request['status'] = 'cancelled'
        request['cancelled_at'] = state['time']
        state['_pending_task_events'].append(make_event(
            state, 'room_access_cancelled', [person_id], request['room_id'],
            {'request_id': request['id'], 'work_task_id': task_id,
             'reason': 'worker_paused_task'}))
    person.pop('room_access_trip', None)


def _release_reception_post_for_other_choice(state, person_id, option):
    if option.get('kind') in {'reception_post_claim', 'guest_service_request',
                              'receptionist_request_response', 'receptionist_forward_request',
                              'receptionist_request_acknowledge'}:
        return
    event = release_reception_post(state, person_id,
                                   f"selected_{option.get('kind', 'another_choice')}")
    if event:
        state.setdefault('_pending_task_events', []).append(event)


def advance_v14(state, until, rng, *, work_delta=None, complete_role_duty_fn=None,
                decision_options_for=None):
    state, activated = activate_due_tasks(state, work_delta=work_delta)
    complete_approach = lambda current, person_id, randomizer: complete_approach_v14(
        current, person_id, randomizer, complete_role_duty_fn=complete_role_duty_fn)
    state, advanced = advance_v4(state, until, rng, complete_approach_fn=complete_approach,
                                  work_delta=work_delta,
                                  decision_options_for=decision_options_for)
    state, due = activate_due_tasks(state, work_delta=work_delta)
    request_reviews = review_deferred_guest_service_requests(state)
    expired = expire_guest_service_requests(state)
    return state, [*activated, *advanced, *due, *request_reviews, *expired]


def _review_delay(state, person):
    patience = person.get('traits', {}).get('patience', 5)
    base = state['configuration']['wait_review_base_seconds']['person']
    return int(base * (0.5 + patience / 10) + 0.5)


def _room_corridor(state, room_id):
    return next((edge['from'] for edge in state['connections']
                 if edge['to'] == room_id
                 and state['locations'][edge['from']]['kind'].startswith('corridor')), None)


def _create_room_request(state, person_id, option, *, work_delta=None):
    person = state['people'][person_id]
    room_id = option['room_id']
    sequence = state.get('room_access_sequence', 0) + 1
    request_id = f"room-access-{person_id}-{state['time']}-{sequence}"
    expires_at = state['time'] + _review_delay(state, person)
    residents_present = [other for other in state['people'].values()
                         if other.get('bedroom') == room_id and other['location'] == room_id
                         and other.get('age', 18) >= 13
                         and not other.get('hidden') and other.get('health') != 'dead'
                         and other.get('infection', {}).get('status') not in ('turned', 'inactive')]
    adults = [other for other in residents_present if other.get('age', 18) >= 18]
    eligible_hosts = sorted(other['id'] for other in (adults or residents_present))
    requested_host = option.get('room_access_host_id')
    if requested_host:
        hosts = [requested_host] if any(other['id'] == requested_host
                                        for other in residents_present) else []
    else:
        hosts = eligible_hosts[:1]
    request = {'id': request_id, 'room_id': room_id, 'requester_id': person_id,
               'visitor_ids': list(option.get('visitor_ids', [person_id])),
               'purpose': option.get('purpose', 'social_visit'), 'requested_at': state['time'],
               'expires_at': expires_at, 'host_ids': hosts, 'responses': {}, 'status': 'pending',
               'source_id': option.get('source_id', (person.get('intention') or {}).get('id')),
               'work_task_id': option.get('work_task_id'),
               'stated_reason': option.get('stated_reason') or
               (person.get('intention') or {}).get('reason', 'Would like to visit'),
               'family_member_ids': list(option.get('family_member_ids', [])),
               'room_access_host_id': option.get('room_access_host_id')}
    state['room_access_requests'][request_id] = request
    state['room_access_sequence'] = sequence
    person.setdefault('pending_room_access_request_ids', []).append(request_id)
    activity_id = f"activity-{person_id}-room-request-{sequence}"
    person['activity'] = {'id': activity_id, 'owner': person_id, 'kind': 'wait',
                          'wait_kind': 'person',
                          'purpose': f"Wait for a resident to respond: {request['stated_reason']}",
                          'target': hosts[0] if hosts else None, 'place': person['location'],
                          'condition': {'kind': 'room_access_response', 'request_id': request_id},
                          'expectation': {'event': 'resident_admits_or_refuses'},
                          'intention_id': (person.get('intention') or {}).get('id'),
                          'started_at': state['time'], 'review_at': expires_at,
                          'ends_at': expires_at, 'status': 'active', 'reviews': 0}
    person['next_decision_at'] = expires_at
    for visitor_id in request['visitor_ids']:
        if visitor_id == person_id or visitor_id not in state['people']:
            continue
        if work_delta is not None:
            work_delta.record_person_changed(visitor_id)
        visitor = state['people'][visitor_id]
        visitor.setdefault('pending_room_access_request_ids', []).append(request_id)
        visitor['activity'] = {'id': f"activity-{visitor_id}-room-request-{sequence}",
                               'owner': visitor_id, 'kind': 'wait', 'wait_kind': 'person',
                               'purpose': 'Stay with your guardian while they wait for an answer',
                               'target': person_id, 'place': visitor['location'],
                               'condition': {'kind': 'room_access_response', 'request_id': request_id},
                               'expectation': {'event': 'resident_admits_or_refuses'},
                               'intention_id': (visitor.get('intention') or {}).get('id'),
                               'started_at': state['time'], 'review_at': expires_at,
                               'ends_at': expires_at, 'status': 'active', 'reviews': 0}
        visitor['next_decision_at'] = expires_at
    event = make_event(state, 'room_access_requested', list(request['visitor_ids']),
                       person['location'], {'request_id': request_id, 'room_id': room_id,
                                            'purpose': request['purpose'],
                                            'visitor_ids': list(request['visitor_ids']),
                                            'stated_reason': request['stated_reason'],
                                            'expires_at': expires_at,
                                            'work_task_id': request.get('work_task_id')})
    for host_id in hosts:
        host = state['people'][host_id]
        host.setdefault('pending_room_access_request_ids', []).append(request_id)
        host.setdefault('pending_observations', []).append({
            'event_id': event['id'], 'kind': 'room_access_requested', 'time': state['time'],
            'location': room_id, 'actors': list(request['visitor_ids']),
            'description': 'Someone at your door asked to visit',
        })
        host['decision_reasons'] = list(dict.fromkeys(
            [*host.get('decision_reasons', []), 'room_access_request']))
        host['next_decision_at'] = state['time']
        if work_delta is not None:
            work_delta.record_decision_wakeup(host_id, 'room_access_request', event['id'])
    return event


def _resolve_room_access(state, person_id, option, rng, *, work_delta=None):
    person = state['people'][person_id]
    if option['kind'] in ('room_access_work', 'security_room_entry'):
        room_id = option['room_id']
        route = _known_route(state, person, room_id)
        if route is None:
            raise ValueError('Guest room is no longer reachable from known routes')
        if option['kind'] == 'room_access_work':
            if (person.get('role') not in ('housekeeping', 'manager')
                    or (person.get('intention') or {}).get('kind') != 'duty'
                    or room_id not in person.get('known_room_locations', {})):
                raise ValueError('Work-room access is not available to this person')
            authority = {'kind': 'work_access', 'room_id': room_id,
                         'source_event_id': option['id']}
        else:
            observed = next((item for item in person.get('pending_observations', [])
                             if item.get('event_id') == option.get('source_event_id')
                             and item.get('location') == room_id
                             and item.get('kind') in {'turned', 'bitten', 'zombie_attack', 'defence_failed'}
                             and 0 <= state['time'] - item.get('time', state['time']) <= 300), None)
            if (person.get('role') != 'security' or room_id not in person.get('known_room_locations', {})
                    or not observed):
                raise ValueError('Security entry requires a current directly observed room threat')
            authority = {'kind': 'observed_immediate_threat', 'room_id': room_id,
                         'source_event_id': option['source_event_id']}
        state['people'][person_id]['room_access_authority'] = authority
        state, events = start_leg(state, person_id, room_id, 'normal', rng, route=route)
        state['people'][person_id]['room_access_authority'] = authority
        return state, events
    if option['kind'] == 'room_access_request':
        corridor = option['corridor_id']
        if person['location'] != corridor:
            route = _known_route(state, person, corridor)
            if route is None:
                raise ValueError('Room door is no longer reachable from known routes')
            state, events = start_leg(state, person_id, corridor, 'normal', rng, route=route)
            state['people'][person_id]['room_access_trip'] = deepcopy(option)
            return state, events
        return state, [_create_room_request(state, person_id, option, work_delta=work_delta)]
    if option['kind'] == 'room_access_response':
        request = state.get('room_access_requests', {}).get(option['request_id'])
        if (not request or request.get('status') != 'pending'
                or request.get('expires_at', 0) <= state['time']
                or person_id not in request.get('host_ids', [])
                or person.get('location') != request.get('room_id')
                or person.get('age', 18) < 13):
            raise ValueError('Room visit request is no longer available to this resident')
        visitor = state['people'].get(request.get('requester_id'))
        if (not visitor or visitor.get('location') != _room_corridor(state, request['room_id'])
                or visitor.get('hidden') or visitor.get('health') == 'dead'
                or visitor.get('infection', {}).get('status') in ('turned', 'inactive')):
            request['status'] = 'expired'
            request['expired_at'] = state['time']
            event = make_event(state, 'room_access_expired', request.get('visitor_ids', []),
                               request['room_id'], {'request_id': request['id'],
                                                    'room_id': request['room_id'],
                                                    'reason': 'visitor_unavailable'})
            return state, [event]
        visitor['activity'] = None
        for visitor_id in request.get('visitor_ids', []):
            if visitor_id != request.get('requester_id') and visitor_id in state['people']:
                state['people'][visitor_id]['activity'] = None
                state['people'][visitor_id]['next_decision_at'] = state['time']
        request['responses'][person_id] = option['response']
        request['status'] = {'admit': 'admitted', 'refuse': 'refused',
                             'later': 'deferred'}[option['response']]
        request['responded_at'] = state['time']
        if request['status'] == 'deferred':
            request['review_at'] = state['time'] + TASK_REVIEW_DELAY_SECONDS
        visitor = state['people'][request['requester_id']]
        visitor['next_decision_at'] = state['time']
        visitor['decision_reasons'] = list(dict.fromkeys(
            [*visitor.get('decision_reasons', []), 'room_access_response']))
        if request['status'] == 'admitted':
            grant_id = f"room-grant-{request['id']}"
            request['grant_id'] = grant_id
            state['room_access_grants'][grant_id] = {
                'id': grant_id, 'request_id': request['id'], 'room_id': request['room_id'],
                'visitor_ids': list(request['visitor_ids']), 'purpose': request['purpose'],
                'work_task_id': request.get('work_task_id'),
                'started_at': state['time'], 'status': 'active',
            }
        kind = {'admitted': 'room_access_admitted', 'refused': 'room_access_refused',
                'deferred': 'room_access_return_requested'}[request['status']]
        event = make_event(state, kind, [person_id, *request['visitor_ids']], request['room_id'],
                           {'request_id': request['id'], 'room_id': request['room_id'],
                            'visitor_ids': list(request['visitor_ids']),
                            'purpose': request['purpose'],
                            'work_task_id': request.get('work_task_id'),
                            **({'review_at': request['review_at']}
                               if request['status'] == 'deferred' else {})})
        response_events = [event]
        if request.get('purpose') == 'work_access' and request.get('work_task_id') \
                and request['status'] in ('refused', 'deferred'):
            _, task_events = defer_task(
                state, request['work_task_id'],
                'occupant_refused' if request['status'] == 'refused' else 'occupant_requested_later',
                request.get('review_at', state['time'] + TASK_REVIEW_DELAY_SECONDS),
                actor_id=person_id, requested_by=request['requester_id'])
            task_events[0]['data']['request_id'] = request['id']
            task_events[0]['data']['response_event_id'] = event['id']
            response_events.extend(task_events)
        if request['status'] == 'admitted':
            travel_events = []
            for visitor_id in request['visitor_ids']:
                visitor = state['people'].get(visitor_id)
                if (not visitor or visitor.get('location') != _room_corridor(state, request['room_id'])
                        or (visitor.get('activity') or {}).get('status') == 'travelling'):
                    continue
                route = _known_route(state, visitor, request['room_id'])
                if route is None:
                    continue
                state, started = start_leg(state, visitor_id, request['room_id'], 'normal', rng, route=route)
                state['people'][visitor_id]['room_access_entry_request_id'] = request['id']
                travel_events.extend(started)
            return state, [*response_events, *travel_events]
        return state, response_events
    return None


def _complete_room_access_arrivals(state, events, *, work_delta=None):
    emitted = []
    for event in events:
        if event.get('kind') == 'family_travel_arrived':
            family_request = state.get('family_travel_requests', {}).get(
                (event.get('data') or {}).get('request_id')) or {}
            room_id = family_request.get('room_access_room_id')
            journey = state.get('family_journeys', {}).get(
                (event.get('data') or {}).get('journey_id')) or {}
            member_ids = journey.get('member_ids', [])
            corridor = family_request.get('destination')
            if (family_request.get('purpose') == 'room_access' and room_id and member_ids
                    and not family_request.get('room_access_request_id')
                    and all(state['people'][member_id]['location'] == corridor
                            for member_id in member_ids)):
                guardian_id = family_request['guardian_id']
                visitor_ids = [guardian_id, *(member_id for member_id in member_ids
                                               if member_id != guardian_id
                                               and state['people'][member_id].get('age', 18) < 13
                                               and guardian_id in state['people'][member_id].get('guardians', []))]
                for member_id in member_ids:
                    member = state['people'][member_id]
                    member.setdefault('known_locations', [])
                    if room_id not in member['known_locations']:
                        member['known_locations'].append(room_id)
                    member.setdefault('known_room_locations', {})[room_id] = {
                        'room_id': room_id, 'source_id': event['id'],
                        'source_kind': 'observed_at_door', 'observed_at': state['time']}
                    for edge in state['connections']:
                        if {edge['from'], edge['to']} == {corridor, room_id}:
                            known = {'from': edge['from'], 'to': edge['to']}
                            if known not in member.setdefault('known_connections', []):
                                member['known_connections'].append(known)
                option = {'room_id': room_id, 'corridor_id': corridor,
                          'visitor_ids': visitor_ids,
                          'purpose': family_request.get('room_access_purpose', 'social_visit'),
                          'source_id': event['id'], 'stated_reason': family_request.get('stated_reason'),
                          'room_access_host_id': family_request.get('room_access_host_id'),
                          'family_member_ids': member_ids}
                request_event = _create_room_request(state, guardian_id, option,
                                                     work_delta=work_delta)
                request_id = request_event['data']['request_id']
                family_request['room_access_request_id'] = request_id
                emitted.append(request_event)
            continue
        if event.get('kind') != 'travel_arrived':
            continue
        for person_id in event.get('actors', []):
            person = state['people'][person_id]
            trip = person.get('room_access_trip')
            if trip and person['location'] == trip['corridor_id']:
                person.pop('room_access_trip', None)
                emitted.append(_create_room_request(state, person_id, trip,
                                                    work_delta=work_delta))
    return emitted


def _expire_room_requests(state, *, work_delta=None):
    events = []
    for request in state.get('room_access_requests', {}).values():
        if request.get('status') != 'pending' or request.get('expires_at', 0) > state['time']:
            continue
        request['status'] = 'expired'
        request['expired_at'] = state['time']
        visitor = state['people'].get(request.get('requester_id'))
        if visitor:
            visitor['next_decision_at'] = state['time']
            visitor['decision_reasons'] = list(dict.fromkeys(
                [*visitor.get('decision_reasons', []), 'room_access_request_expired']))
        for visitor_id in request.get('visitor_ids', []):
            if visitor_id != request.get('requester_id') and visitor_id in state['people']:
                state['people'][visitor_id]['activity'] = None
                state['people'][visitor_id]['next_decision_at'] = state['time']
        event = make_event(state, 'room_access_expired', request.get('visitor_ids', []),
                           request['room_id'], {'request_id': request['id'],
                                                'room_id': request['room_id'],
                                                'work_task_id': request.get('work_task_id'),
                                                'outcome': 'no_response'})
        request['expiry_event_id'] = event['id']
        events.append(event)
        if work_delta is not None:
            for visitor_id in request.get('visitor_ids', []):
                work_delta.record_decision_wakeup(visitor_id, 'room_access_request_expired', event['id'])
    return events


def evolve_moment_v14(snapshot, decisions, *, work_delta=None,
                      record_decision_provenance=False, additional_options_for=None,
                      decision_options_for=None, resolve_additional_option=None,
                      complete_role_duty_fn=None):
    def resolve_one_v14(state, person_id, option_id, rng, offered):
        option = next(item for item in offered if item['id'] == option_id)
        if resolve_additional_option is not None:
            additional = resolve_additional_option(state, person_id, option, rng)
            if additional is not None:
                return additional
        person = state['people'][person_id]
        _pause_owned_task_for_other_choice(state, person_id, option)
        _release_reception_post_for_other_choice(state, person_id, option)
        if option.get('kind') == 'reception_post_claim':
            return claim_reception_post(state, person_id)
        if option.get('kind') == 'guest_service_request':
            return deliver_guest_service_request(state, person_id, option['recipient_id'],
                                                 option['room_id'], option['id'])
        if option.get('kind') == 'receptionist_forward_request':
            return forward_guest_service_request(state, option['request_id'], person_id,
                                                 option['manager_id'])
        if option.get('kind') == 'manager_guest_request_offer':
            return manager_offer_guest_request(
                state, person_id, option['request_id'], option['worker_id'],
                existing_task_id=option.get('task_id'), source_option_id=option['id'])
        if option.get('kind') == 'manager_guest_request_link_existing':
            return link_manager_request_to_active_task(
                state, person_id, option['request_id'], option['task_id'], option['id'])
        if option.get('kind') in ('manager_guest_request_decline', 'manager_guest_request_defer'):
            action = 'decline' if option['kind'].endswith('decline') else 'defer'
            return resolve_manager_request(state, person_id, option['request_id'], action, option['id'])
        if option.get('kind') == 'work_task_offer_response':
            state, events = respond_to_manager_task_offer(
                state, option['offer_id'], person_id, option['response'])
            if option['response'] != 'accept' or not events or events[0]['kind'] == 'staff_task_offer_response_rejected':
                return state, events
            task = state['work_tasks'][option['task_id']]
            worker = state['people'][person_id]
            trip = {'room_id': task['room_id'], 'corridor_id': option['corridor_id'],
                    'visitor_ids': [person_id], 'purpose': 'work_access',
                    'work_task_id': task['id'], 'source_id': events[0]['id'],
                    'stated_reason': task['purpose']}
            if worker['location'] == option['corridor_id']:
                events.append(_create_room_request(state, person_id, trip,
                                                   work_delta=work_delta))
                return state, events
            route = _known_route(state, worker, option['corridor_id'])
            if route is None:
                raise ValueError('Assigned task corridor is no longer reachable')
            worker['room_access_trip'] = trip
            state, travel_events = start_leg(state, person_id, option['corridor_id'],
                                             'normal', rng, route=route)
            return state, [*events, *travel_events]
        if option.get('kind') == 'work_task_claim':
            state, events = claim_task(state, option['task_id'], person_id)
            if events[0]['kind'] != 'work_task_claimed':
                return state, events
            person = state['people'][person_id]
            person['active_work_task_id'] = option['task_id']
            trip = {'room_id': option['room_id'], 'corridor_id': option['corridor_id'],
                    'visitor_ids': [person_id], 'purpose': 'work_access',
                    'work_task_id': option['task_id'], 'source_id': events[0]['id'],
                    'stated_reason': option['label']}
            if person['location'] == option['corridor_id']:
                events.append(_create_room_request(state, person_id, trip,
                                                   work_delta=work_delta))
                return state, events
            route = _known_route(state, person, option['corridor_id'])
            if route is None:
                raise ValueError('Housekeeping task corridor is no longer reachable')
            person['room_access_trip'] = trip
            state, travel_events = start_leg(state, person_id, option['corridor_id'],
                                             'normal', rng, route=route)
            return state, [*events, *travel_events]
        if option.get('kind') == 'work_task_resume':
            person = state['people'][person_id]
            task = state.get('work_tasks', {}).get(option['task_id'])
            activity = person.get('activity') or {}
            if not task or task.get('owner_id') != person_id:
                raise ValueError('Only the task owner may resume work')
            if task.get('status') == 'paused':
                transition = resume_task(state, task['id'], person_id)
                if person.get('location') == task.get('room_id'):
                    started_task = start_task(state, task['id'], person_id, transition['id'])
                    remaining = max(1, task['duration_seconds'] - task.get('progress_seconds', 0))
                    state, started = _start_activity(state, person_id, 'work_task', remaining, rng)
                    person['activity'].update({'task_id': task['id'],
                                              'started_progress_seconds': task.get('progress_seconds', 0),
                                              'progress_seconds': task.get('progress_seconds', 0),
                                              'purpose': task['purpose'], 'room_id': task['room_id']})
                    person['approach'] = {'id': person['activity']['id'], 'kind': 'work_task',
                                          'task_id': task['id'], 'target': task['room_id'],
                                          'intention_id': (person.get('intention') or {}).get('id')}
                    started[0]['data'].update({'task_id': task['id'], 'purpose': task['purpose']})
                    return state, [transition, started_task, *started]
                corridor = _room_corridor(state, task['room_id'])
                if not corridor:
                    raise ValueError('Paused task room has no known corridor')
                trip = {'room_id': task['room_id'], 'corridor_id': corridor,
                        'visitor_ids': [person_id], 'purpose': 'work_access',
                        'work_task_id': task['id'], 'source_id': transition['id'],
                        'stated_reason': task['purpose']}
                if person['location'] == corridor:
                    return state, [transition, _create_room_request(
                        state, person_id, trip, work_delta=work_delta)]
                route = _known_route(state, person, corridor)
                if route is None:
                    raise ValueError('Paused task corridor is no longer reachable')
                person['room_access_trip'] = trip
                state, started = start_leg(state, person_id, corridor, 'normal', rng, route=route)
                return state, [transition, *started]
            if (task.get('status') != 'in_progress'
                    or activity.get('kind') != 'work_task' or activity.get('status') != 'interrupted'
                    or person.get('location') != task.get('room_id')):
                raise ValueError('Interrupted cleaning is no longer available to resume')
            transition = resume_task(state, task['id'], person_id)
            remaining = max(1, task['duration_seconds'] - task.get('progress_seconds', 0))
            state, started = _start_activity(state, person_id, 'work_task', remaining, rng)
            activity = state['people'][person_id]['activity']
            activity.update({'task_id': task['id'],
                             'started_progress_seconds': task.get('progress_seconds', 0),
                             'progress_seconds': task.get('progress_seconds', 0),
                             'purpose': task['purpose'], 'room_id': task['room_id']})
            state['people'][person_id]['approach'] = {
                'id': activity['id'], 'kind': 'work_task', 'task_id': task['id'],
                'target': task['room_id'],
                'intention_id': (person.get('intention') or {}).get('id')}
            started[0]['data'].update({'task_id': task['id'], 'purpose': task['purpose']})
            return state, [transition, *started]
        if option.get('kind') == 'work_task_defer':
            person = state['people'][person_id]
            task = state.get('work_tasks', {}).get(option['task_id'])
            if (not task or task.get('owner_id') != person_id
                    or task['id'] not in (person.get('active_work_task_id'),
                                          person.get('paused_work_task_id'))
                    or option.get('review_at', 0) <= state['time']
                    or not option.get('reason')):
                raise ValueError('Only the task owner may defer work to a future review time')
            cancelled = []
            request_events = []
            if person.get('active_work_task_id') == task['id']:
                cancelled = _cancel_travel(state, person, 'work_task_deferred')
            for request in state.get('room_access_requests', {}).values():
                if (request.get('work_task_id') == task['id']
                        and request.get('status') == 'pending'):
                    request['status'] = 'cancelled'
                    request['cancelled_at'] = state['time']
                    request_events.append(make_event(
                        state, 'room_access_cancelled', [person_id], request['room_id'],
                        {'request_id': request['id'], 'work_task_id': task['id'],
                         'reason': 'worker_deferred_task'}))
            trip = person.get('room_access_trip') or {}
            if trip.get('work_task_id') == task['id']:
                person.pop('room_access_trip', None)
            if person.get('room_access_entry_task_id') == task['id']:
                person.pop('room_access_entry_task_id', None)
                person.pop('room_access_authority', None)
            state, deferred = defer_task(state, task['id'], option['reason'],
                                         option['review_at'], actor_id=person_id)
            return state, [*cancelled, *request_events, *deferred]
        if option.get('kind') == 'work_task_release':
            task = state.get('work_tasks', {}).get(option['task_id'])
            if (not task or task.get('owner_id') != person_id
                    or task.get('id') not in (person.get('active_work_task_id'),
                                              person.get('paused_work_task_id'))):
                raise ValueError('Only the active task owner may release work')
            cancelled = _cancel_travel(state, person, 'work_task_released')
            for request in state.get('room_access_requests', {}).values():
                if (request.get('work_task_id') == task['id']
                        and request.get('status') == 'pending'):
                    request['status'] = 'cancelled'
                    request['cancelled_at'] = state['time']
            state, released = release_task(state, task['id'], person_id,
                                           'worker_chose_to_release')
            return state, [*cancelled, *released]
        if option.get('kind') == 'work_task_key_entry':
            person = state['people'][person_id]
            task = state.get('work_tasks', {}).get(option['task_id'])
            request = state.get('room_access_requests', {}).get(option['request_id'])
            if (person.get('role') != 'housekeeping' or not task
                    or task.get('status') != 'claimed' or task.get('owner_id') != person_id
                    or person.get('active_work_task_id') != task.get('id')
                    or not request or request.get('status') != 'expired'
                    or request.get('requester_id') != person_id
                    or request.get('work_task_id') != task.get('id')
                    or request.get('room_id') != task.get('room_id')
                    or not request.get('expiry_event_id')):
                raise ValueError('Silent-room key entry requires this worker’s expired task request')
            if any(item.get('room_id') == task['room_id'] and item.get('status') == 'refused'
                   and person_id in item.get('visitor_ids', [])
                   for item in state.get('room_access_requests', {}).values()):
                raise ValueError('An observed refusal blocks work-key entry')
            route = _known_route(state, person, task['room_id'])
            if route is None:
                raise ValueError('Task room is no longer reachable from known routes')
            person['room_access_authority'] = {
                'kind': 'work_access', 'room_id': task['room_id'],
                'source_event_id': request.get('expiry_event_id')}
            person['room_access_entry_task_id'] = task['id']
            person['approach'] = {'id': f"approach-{person_id}-work-{task['id']}",
                                  'kind': 'work_task', 'task_id': task['id'],
                                  'target': task['room_id'],
                                  'intention_id': (person.get('intention') or {}).get('id')}
            state, travel_events = start_leg(state, person_id, task['room_id'], 'normal',
                                             rng, route=route)
            selected = make_event(state, 'work_key_entry_selected', [person_id], person['location'],
                                  {'task_id': task['id'], 'request_id': request['id'],
                                   'silence_event_id': request.get('expiry_event_id'),
                                   'room_id': task['room_id']})
            return state, [selected, *travel_events]
        if option.get('kind') == 'offering_use':
            return _start_offering(state, person_id, option['offering_id'])
        if option.get('kind') == 'offering_travel':
            person = state['people'][person_id]
            route = _known_route(state, person, option['destination'])
            if route is None:
                raise ValueError('Offering destination is no longer reachable on known routes')
            person['approach'] = {'id': f"approach-{person_id}-{state['event_sequence'] + 1}",
                                  'kind': 'use_offering', 'target': option['destination'],
                                  'intention_id': (person.get('intention') or {}).get('id'),
                                  'offering_id': option['offering_id'], 'purpose': 'offering'}
            return start_leg(state, person_id, option['destination'], 'normal', rng, route=route)
        if option.get('kind') == 'family_travel_proposal' and option.get('purpose') == 'room_access':
            state, events = resolve_family_option(state, person_id, option, rng)
            proposed = next(event for event in events if event.get('kind') == 'family_travel_proposed')
            request = state['family_travel_requests'][proposed['data']['request_id']]
            request['room_access_room_id'] = option['room_access_room_id']
            request['room_access_host_id'] = option.get('room_access_host_id')
            request['room_access_purpose'] = option.get('room_access_purpose', 'social_visit')
            request['stated_reason'] = option.get('stated_reason')
            return state, events
        result = _resolve_room_access(state, person_id, option, rng, work_delta=work_delta)
        if result is not None:
            return result
        if option.get('kind') == 'recreation_travel':
            destination = option['destination']
            route = _known_route(state, state['people'][person_id], destination)
            if route is None:
                raise ValueError('Leisure destination is no longer reachable from known routes')
            state, events = start_leg(state, person_id, destination, 'normal', rng, route=route)
            state['people'][person_id]['leisure_destination'] = destination
            return state, events
        if option.get('kind') == 'recreation':
            state, events = _start_activity(state, person_id, 'recreation',
                                            option['duration_seconds'], rng)
            activity = state['people'][person_id]['activity']
            activity.update({'activity': option['activity'], 'purpose': 'chosen leisure activity'})
            events[0]['data'].update({'activity': option['activity'], 'purpose': activity['purpose']})
            return state, events
        if option.get('kind') == 'family_travel_proposal' and option.get('purpose') == 'leisure':
            state, events = resolve_family_option(state, person_id, option, rng)
            proposed = next(event for event in events if event.get('kind') == 'family_travel_proposed')
            state['family_travel_requests'][proposed['data']['request_id']]['purpose'] = 'leisure'
            return state, events
        if option.get('kind') == 'family_travel_proposal' and option.get('purpose') == 'temporary_care':
            care = state['people'][person_id].get('temporary_care') or {}
            child_id = option.get('care_child_id')
            child = state['people'].get(child_id)
            if (care.get('status') != 'active' or care.get('id') != option.get('care_id')
                    or care.get('child_id') != child_id or not child
                    or child['location'] != state['people'][person_id]['location']):
                raise ValueError('The temporary-care group is no longer together')
            search_destination = option.get('care_search_destination')
            if search_destination:
                known = child.get('known_person_locations', {}).get(care.get('original_guardian_id'))
                if not isinstance(known, dict) or known.get('location') != search_destination:
                    raise ValueError('The original guardian location is no longer in the child’s knowledge')
            return resolve_family_option(state, person_id, option, rng)
        result = resolve_care_option(state, person_id, option, rng)
        if result is not None:
            return result
        result = resolve_family_option(state, person_id, option, rng)
        if result is not None:
            return result
        state, events = _resolve_one(state, person_id, option_id, rng, offered)
        if option.get('kind') in ('intention_change', 'resume'):
            person = state['people'][person_id]
            intention = person.get('intention') or {}
            if (intention.get('status') == 'active'
                    and not _has_feasible_intention_step(
                        state, person, intention.get('kind'), intention.get('target'))):
                review_seconds = max(1, int(state['configuration']['intention_review_seconds']))
                review_at = state['time'] + review_seconds
                person['next_decision_at'] = review_at
                events.append(make_event(
                    state, 'decision_review_deferred', [person_id], person['location'],
                    {'intention_id': intention.get('id'), 'review_at': review_at,
                     'reason': 'no_feasible_next_step'}))
        return state, events

    snapshot, cancellation_events = cancel_invalid_family_travel_requests(snapshot)
    def options_for(state, person_id):
        if decision_options_for is not None:
            return decision_options_for(state, person_id)
        options = available_decisions_v14(state, person_id)
        return (options + additional_options_for(state, person_id)
                if additional_options_for is not None else options)

    advance = lambda current, until, rng, **kwargs: advance_v14(
        current, until, rng, complete_role_duty_fn=complete_role_duty_fn,
        decision_options_for=options_for, **kwargs)
    state, events = evolve_moment_v4(snapshot, decisions, options_for=options_for,
                                     resolve_one=resolve_one_v14, advance=advance,
                                     work_delta=work_delta,
                                     record_decision_provenance=record_decision_provenance)
    pending_task_events = state.pop('_pending_task_events', [])
    events = [*pending_task_events, *cancellation_events, *events]
    care_events = []
    for event in events:
        if event.get('kind') != 'family_travel_started':
            continue
        request = state.get('family_travel_requests', {}).get(event.get('data', {}).get('request_id')) or {}
        if request.get('purpose') == 'leisure':
            state['people'][request['guardian_id']]['leisure_destination'] = request['destination']
        elif request.get('purpose') == 'temporary_care':
            caregiver = state['people'][request['guardian_id']]
            care = caregiver.get('temporary_care') or {}
            if care.get('status') != 'active' or care.get('id') != request.get('care_id'):
                continue
            care['last_search_at'] = state['time']
            care['search_destination'] = request.get('care_search_destination')
            journey = state['family_journeys'].get(event.get('data', {}).get('journey_id')) or {}
            kind = ('family_reunion_search_started' if care.get('search_destination')
                    else 'family_care_journey_started')
            care_events.append(make_event(state, kind,
                                          journey.get('member_ids', event['actors']),
                                          request['origin'], {'care_id': care['id'],
                                                              'journey_id': journey.get('id'),
                                                              'destination': request['destination']}))
    events.extend(care_events)
    events.extend(_complete_room_access_arrivals(state, events, work_delta=work_delta))
    events.extend(_start_cleaning_on_entry(state, events))
    events.extend(_expire_room_requests(state, work_delta=work_delta))
    for event in events:
        if event.get('kind') == 'family_travel_started':
            request = state.get('family_travel_requests', {}).get(event.get('data', {}).get('request_id')) or {}
            if request.get('purpose') == 'leisure':
                state['people'][request['guardian_id']]['leisure_destination'] = request['destination']
        if event.get('kind') != 'travel_arrived':
            continue
        for person_id in event.get('actors', []):
            person = state['people'][person_id]
            if person.get('leisure_destination') == event.get('location'):
                person.pop('leisure_destination', None)
                reasons = person.setdefault('decision_reasons', [])
                if 'leisure_arrived' not in reasons:
                    reasons.append('leisure_arrived')
    for person in state['people'].values():
        for relationship in person.get('relationships', []):
            relationship.setdefault('importance', 0.5)
            relationship.setdefault('importance_source', 'neutral_initialization')
    apply_recorded_updates(state, decisions, events)
    reconcile_family_care(state, events)
    if work_delta is not None:
        for event in events:
            task_id = (event.get('data') or {}).get('task_id')
            if task_id is not None:
                work_delta.record_task_change(task_id, event['id'], event['kind'])
    return state, events

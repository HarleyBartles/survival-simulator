"""Version-twelve simulation wrapper for data-driven hotel offerings."""

from copy import deepcopy

from ..v4.approaches import _start_activity, complete_approach as complete_approach_v4
from ..v4.rules import _resolve_one, evolve_moment_v4
from ..v4.travel import _known_route, advance_v4, start_leg
from ..v1.events import make_event
from ..v8.family_travel import resolve_family_option
from ..v8.intentions import cancel_invalid_family_travel_requests
from ..v9.family_care import reconcile_family_care, resolve_care_option
from .relationships import apply_recorded_updates
from .intentions import available_decisions_v12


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


def complete_approach_v12(state, person_id, rng=None):
    person = state['people'][person_id]
    approach = person.get('approach') or {}
    activity = person.get('activity') or {}
    if approach.get('kind') == 'use_offering' and activity.get('kind') != 'offering':
        return _start_offering(state, person_id, approach['offering_id'])
    return complete_approach_v4(state, person_id, rng)


def advance_v12(state, until, rng):
    return advance_v4(state, until, rng, complete_approach_fn=complete_approach_v12)


def _review_delay(state, person):
    patience = person.get('traits', {}).get('patience', 5)
    base = state['configuration']['wait_review_base_seconds']['person']
    return int(base * (0.5 + patience / 10) + 0.5)


def _room_corridor(state, room_id):
    return next((edge['from'] for edge in state['connections']
                 if edge['to'] == room_id
                 and state['locations'][edge['from']]['kind'].startswith('corridor')), None)


def _create_room_request(state, person_id, option):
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
    hosts = sorted(other['id'] for other in (adults or residents_present))
    request = {'id': request_id, 'room_id': room_id, 'requester_id': person_id,
               'visitor_ids': list(option.get('visitor_ids', [person_id])),
               'purpose': option.get('purpose', 'social_visit'), 'requested_at': state['time'],
               'expires_at': expires_at, 'host_ids': hosts, 'responses': {}, 'status': 'pending',
               'source_id': option.get('source_id', (person.get('intention') or {}).get('id')),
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
                                            'expires_at': expires_at})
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
    return event


def _resolve_room_access(state, person_id, option, rng):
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
        return state, [_create_room_request(state, person_id, option)]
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
        request['status'] = 'admitted' if option['response'] == 'admit' else 'refused'
        request['responded_at'] = state['time']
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
                'started_at': state['time'], 'status': 'active',
            }
        kind = 'room_access_admitted' if request['status'] == 'admitted' else 'room_access_refused'
        event = make_event(state, kind, [person_id, *request['visitor_ids']], request['room_id'],
                           {'request_id': request['id'], 'room_id': request['room_id'],
                            'visitor_ids': list(request['visitor_ids']),
                            'purpose': request['purpose']})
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
            return state, [event, *travel_events]
        return state, [event]
    return None


def _complete_room_access_arrivals(state, events):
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
                request_event = _create_room_request(state, guardian_id, option)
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
                emitted.append(_create_room_request(state, person_id, trip))
    return emitted


def _expire_room_requests(state):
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
        events.append(make_event(state, 'room_access_expired', request.get('visitor_ids', []),
                                 request['room_id'], {'request_id': request['id'],
                                                      'room_id': request['room_id']}))
    return events


def evolve_moment_v12(snapshot, decisions):
    def resolve_one_v12(state, person_id, option_id, rng, offered):
        option = next(item for item in offered if item['id'] == option_id)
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
        result = _resolve_room_access(state, person_id, option, rng)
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
        return result if result is not None else _resolve_one(state, person_id, option_id, rng, offered)

    snapshot, cancellation_events = cancel_invalid_family_travel_requests(snapshot)
    state, events = evolve_moment_v4(snapshot, decisions, options_for=available_decisions_v12,
                                     resolve_one=resolve_one_v12, advance=advance_v12)
    events = [*cancellation_events, *events]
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
    events.extend(_complete_room_access_arrivals(state, events))
    events.extend(_expire_room_requests(state))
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
    return state, events

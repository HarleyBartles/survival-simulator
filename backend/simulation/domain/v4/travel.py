"""Serializable timed movement over a person's known hotel connections."""

from collections import deque
from copy import deepcopy
from fractions import Fraction
from math import prod

from ..v1.events import make_event
from ..ownership import transition_state
from ..v1.rules import advance_world
from ..randomness import snapshot
from .interruptions import capture_observations
from .schedule import next_need_boundary


def _edge(state, origin, destination):
    return next((edge for edge in state['connections']
                 if edge['from'] == origin and edge['to'] == destination), None)


def _known_route(state, person, destination, excluded=()):
    origin = person['location']
    if origin == destination:
        return []
    known = {(edge['from'], edge['to']) for edge in person['known_connections']}
    blocked = set(excluded)
    queue = deque([(origin, [])])
    visited = {origin}
    while queue:
        location, path = queue.popleft()
        for start, end in sorted(known):
            if start != location or (start, end) in blocked or end in visited:
                continue
            next_path = path + [end]
            if end == destination:
                return next_path
            visited.add(end)
            queue.append((end, next_path))
    return None


def _condition_factor(state, person, pace):
    config = state['configuration']
    factors = [config['travel_pace_percent'][pace]]
    if person['health'] == 'injured':
        factors.append(config['travel_injured_percent'])
    if person['needs']['fatigue'] >= config['travel_fatigue_threshold']:
        factors.append(config['travel_fatigue_percent'])
    return Fraction(prod(factors), 100 ** len(factors))


def _travel_duration(state, person, origin, destination, pace):
    config = state['configuration']
    kinds = {state['locations'][origin]['kind'], state['locations'][destination]['kind']}
    if 'bedroom' in kinds:
        base = config['travel_base_seconds']['bedroom_edge']
    elif kinds == {'lobby', 'stairs'}:
        base = config['travel_base_seconds']['lobby_stairs_edge']
    elif 'stairs' in kinds and 'corridor' in kinds:
        base = config['travel_base_seconds']['corridor_stairs_edge']
    elif kinds & {'car_park', 'road', 'boundary'}:
        base = config['travel_base_seconds']['outdoor_edge']
    else:
        base = config['travel_base_seconds']['public_edge']
    duration = base * _condition_factor(state, person, pace)
    return max(1, (duration.numerator + duration.denominator - 1) // duration.denominator)


def _start_next_leg(state, person_id, target, pace, remaining, excluded=(), *, trust_group_route=False):
    person = state['people'][person_id]
    origin = person['location']
    if not remaining:
        route = _known_route(state, person, target, excluded)
        if route is None:
            raise ValueError(f'No known route from {origin} to {target}')
        remaining = route
    if not remaining:
        raise ValueError('Person is already at the travel destination')
    destination, *tail = remaining
    if (not trust_group_route
            and (origin, destination) not in {(item['from'], item['to']) for item in person['known_connections']}):
        raise ValueError('Travel edge is not in this person’s known map')
    if _edge(state, origin, destination) is None:
        raise ValueError('Known travel edge is absent from the hotel topology')
    visibility_events = []
    if person.get('hidden'):
        person['hidden'] = False
        visibility_events.append(make_event(state, 'left_hiding', [person_id], origin, {}))
    activity_id = f"travel-{person_id}-{state['event_sequence'] + 1}"
    duration = _travel_duration(state, person, origin, destination, pace)
    activity = {'id': activity_id, 'kind': 'travel', 'origin': origin,
                'destination': destination, 'target': target, 'started_at': state['time'],
                'ends_at': state['time'] + duration, 'pace': pace, 'status': 'travelling',
                'progress_seconds': 0,
                'route_remaining': tail, 'blocked_edges': [list(edge) for edge in excluded],
                'condition_factor': list(_condition_factor(state, person, pace).as_integer_ratio())}
    person['activity'] = activity
    event = make_event(state, 'travel_started', [person_id], origin, deepcopy(activity))
    return state, [*visibility_events, event]


def start_leg(state, person_id, destination, pace='normal', rng=None, *, route=None,
              trust_group_route=False):
    if pace not in state['configuration']['travel_pace_percent']:
        raise ValueError(f'Unknown travel pace: {pace}')
    result = transition_state(state)
    person = result['people'][person_id]
    if person.get('activity') and person['activity'].get('status') == 'travelling':
        raise ValueError('Person is already travelling')
    if route is None and destination not in person['known_locations']:
        raise ValueError('Travel destination is not known to this person')
    route = _known_route(result, person, destination) if route is None else list(route)
    if (route is None or (route and route[-1] != destination)
            or any(_edge(result, origin, end) is None
                   for origin, end in zip([person['location'], *route[:-1]], route))):
        raise ValueError('No known route to the destination')
    return _start_next_leg(result, person_id, destination, pace, route,
                           trust_group_route=trust_group_route)


def _blocked_edge(state, person, origin, destination):
    if origin == 'road' and destination == 'boundary' and state['outside']['road_blocked']:
        return 'road_blocked'
    edge = _edge(state, origin, destination)
    if edge is None:
        return None
    if state.get('version') in (11, 12, 13, 14):
        from ..v11.room_access import room_entry_denied
        denied = room_entry_denied(state, person['id'], origin, destination)
        if denied:
            return denied
    door_id = edge.get('door')
    if not door_id:
        return None
    door = state['doors'][door_id]
    if door.get('barricaded'):
        return door_id
    if (state.get('version') in (11, 12, 13, 14)
            and state['locations'].get(destination, {}).get('kind') == 'bedroom'):
        return None
    if door.get('locked') and not door.get('open'):
        inside = state['locations'][origin]['kind'] == 'bedroom'
        if not (inside and door.get('opens_from_inside')) and door_id not in person['possessions'] and 'master_key' not in person['possessions']:
            return door_id
    return None


def _valid_traveller(person):
    return (not person.get('escaped') and person['health'] != 'dead'
            and person['infection']['status'] not in ('turned', 'inactive'))


def _interrupt_group_journey(state, journey_id, reason, obstacle=None):
    journey = state.get('family_journeys', {}).get(journey_id)
    if not journey or journey.get('status') != 'travelling':
        return []
    journey['status'] = 'interrupted'
    journey['ended_at'] = state['time']
    journey['reason'] = reason
    if obstacle:
        journey['obstacle'] = obstacle
    request = state.get('family_travel_requests', {}).get(journey.get('request_id'))
    if request:
        request['status'] = 'interrupted'
    events = []
    guardian = state['people'][journey['guardian_id']]
    approach = deepcopy(guardian.get('approach') or {})
    for person_id in journey['member_ids']:
        person = state['people'][person_id]
        activity = person.get('activity') or {}
        if activity.get('group_journey_id') == journey_id:
            activity['status'] = 'cancelled'
            person['activity'] = None
            person['approach'] = None
            person['next_decision_at'] = state['time']
            person.setdefault('pending_observations', []).append(
                {'kind': 'family_travel_interrupted', 'time': state['time'],
                 'location': person['location'], 'actors': list(journey['member_ids'])})
    attempt = None
    if reason == 'route_blocked' and approach:
        attempt = {'approach_id': approach.get('id'), 'intention_id': approach.get('intention_id'),
                   'approach': approach.get('kind'), 'target': approach.get('target'),
                   'time': state['time'], 'outcome': 'blocked', 'observed_change': obstacle,
                   **{key: deepcopy(approach[key]) for key in
                      ('inquiry_id', 'inquiry_source_id', 'inquiry_created_at') if key in approach}}
        guardian.setdefault('attempts', []).append(attempt)
        guardian['last_approach_result'] = deepcopy(attempt)
    event = make_event(state, 'family_travel_interrupted', journey['member_ids'],
                       guardian['location'],
                       {'journey_id': journey_id, 'request_id': journey['request_id'],
                        'reason': reason, **({'obstacle': obstacle} if obstacle else {}),
                        **({'approach': attempt['approach'], 'target': attempt['target'],
                            'outcome': 'blocked',
                            **{key: attempt[key] for key in
                               ('inquiry_id', 'inquiry_source_id', 'inquiry_created_at') if key in attempt}}
                           if attempt else {})})
    for person_id in journey['member_ids']:
        for observation in state['people'][person_id].get('pending_observations', []):
            if (observation.get('kind') == 'family_travel_interrupted'
                    and observation.get('time') == state['time']
                    and observation.get('actors') == list(journey['member_ids'])
                    and 'event_id' not in observation):
                observation['event_id'] = event['id']
    if attempt:
        guardian['approach'] = None
        guardian['next_decision_at'] = state['time']
    events.append(event)
    return events


def _reschedule_changed_travel(state):
    events = []
    for person_id, person in sorted(state['people'].items()):
        activity = person.get('activity')
        if not activity or activity.get('status') != 'travelling':
            continue
        current = _condition_factor(state, person, activity['pace'])
        previous = Fraction(*activity.get('condition_factor', [1, 1]))
        if current == previous:
            continue
        remaining = max(0, activity['ends_at'] - state['time'])
        revised = Fraction(remaining) * current / previous
        activity['ends_at'] = state['time'] + (revised.numerator + revised.denominator - 1) // revised.denominator
        activity['condition_factor'] = list(current.as_integer_ratio())
        events.append(make_event(state, 'travel_rescheduled', [person_id], person['location'],
                                 {'activity_id': activity['id'], 'reason': 'condition_changed',
                                  'remaining_seconds': activity['ends_at'] - state['time'],
                                  'new_arrival': activity['ends_at']}))
    return events


def _accrue_activity_progress(state, boundary):
    for person in state['people'].values():
        activity = person.get('activity') or {}
        if activity.get('kind') == 'travel' and activity.get('status') == 'travelling':
            duration = max(1, activity['ends_at'] - activity['started_at'])
            activity['progress_seconds'] = min(duration, max(0, boundary - activity['started_at']))
            continue
        if activity.get('kind') == 'offering' and activity.get('status') == 'active':
            duration = max(1, activity['ends_at'] - activity['started_at'])
            progress = min(duration, max(0, boundary - activity['started_at']))
            activity['progress_seconds'] = max(activity.get('progress_seconds', 0), progress)
            for need, total in activity.get('effects', {}).items():
                accrued = int(total * progress / duration)
                previous = activity['benefit_applied'].get(need, 0)
                delta = accrued - previous
                person['needs'][need] = max(0, person['needs'][need] + delta)
                activity['benefit_applied'][need] = accrued
            continue
        if activity.get('kind') == 'work_task' and activity.get('status') == 'active' \
                and state.get('version') in (13, 14):
            if state['version'] == 14:
                from ..v14.tasks import record_task_progress
            else:
                from ..v13.tasks import record_task_progress
            duration = max(1, activity['ends_at'] - activity['started_at'])
            elapsed = min(duration, max(0, boundary - activity['started_at']))
            progress = activity.get('started_progress_seconds', 0) + elapsed
            activity['progress_seconds'] = max(activity.get('progress_seconds', 0), progress)
            record_task_progress(state, activity['task_id'], activity['progress_seconds'])
            continue
        if activity.get('kind') not in ('rest', 'eating') or activity.get('status') != 'active':
            continue
        duration = max(1, activity['ends_at'] - activity['started_at'])
        progress = min(duration, max(0, boundary - activity['started_at']))
        activity['progress_seconds'] = max(activity.get('progress_seconds', 0), progress)
        if activity['kind'] == 'rest':
            benefit = min(30, 30 * activity['progress_seconds'] // duration)
            accrued = benefit - activity.get('benefit_applied', 0)
            person['needs']['fatigue'] = max(0, person['needs']['fatigue'] - accrued)
            activity['benefit_applied'] = benefit


def _advance_elapsed(state, until):
    if until < state['time']:
        raise ValueError('Cannot advance backwards')
    result = transition_state(state)
    elapsed = until - result['time']
    from .pressure import advance_pressure
    advance_pressure(result, elapsed)
    for person in result['people'].values():
        if (person.get('escaped') or person['health'] == 'dead'
                or person['infection']['status'] in ('turned', 'inactive')):
            continue
        hours, person['need_elapsed'] = divmod(person.get('need_elapsed', 0) + elapsed, 3600)
        rates = result['configuration'].get(
            'need_rates_per_hour', {'hunger': 10, 'thirst': 15, 'fatigue': 5})
        for need, hourly in rates.items():
            if need in person.get('needs', {}):
                updated = person['needs'][need] + hours * hourly
                person['needs'][need] = min(100, updated) if need == 'recreation' else updated
    if result['resources']['power']:
        result['resources']['fuel_seconds'] = max(0, result['resources']['fuel_seconds'] - elapsed)
        result['resources']['fuel_hours'] = (result['resources']['fuel_seconds'] + 3599) // 3600
    result['time'] = until
    return result, []


def _resolve_arrival(state, person_id, rng):
    person = state['people'][person_id]
    activity = person['activity']
    group_journey_id = activity.get('group_journey_id')
    if not _valid_traveller(person):
        if group_journey_id:
            return _interrupt_group_journey(state, group_journey_id, 'member_unable_to_travel')
        activity['status'] = 'cancelled'
        return [make_event(state, 'travel_interrupted', [person_id], person['location'],
                           {'activity_id': activity['id'], 'reason': 'person_unable_to_travel'})]
    origin, destination, target = activity['origin'], activity['destination'], activity['target']
    obstacle = _blocked_edge(state, person, origin, destination)
    if obstacle:
        if group_journey_id:
            return _interrupt_group_journey(state, group_journey_id, 'route_blocked', obstacle)
        activity['status'] = 'interrupted'
        event = make_event(state, 'travel_interrupted', [person_id], origin,
                           {'activity_id': activity['id'],
                            'reason': ('room_access_denied' if obstacle == 'room_access_denied'
                                       else 'route_blocked'),
                            'observed_obstacle': obstacle, 'destination': destination})
        excluded = [tuple(edge) for edge in activity.get('blocked_edges', [])] + [(origin, destination)]
        route = _known_route(state, person, target, excluded)
        if route:
            state, starts = _start_next_leg(state, person_id, target, activity['pace'], route, excluded)
            if person.get('approach'):
                person['activity']['approach_id'] = person['approach']['id']
            return [event, *starts]
        person['pending_observations'] = person.get('pending_observations', []) + [
            {'kind': 'route_blocked', 'time': state['time'], 'target': target,
             'obstacle': obstacle, 'activity_id': activity['id']}]
        approach = person.get('approach')
        if approach:
            attempt = {'intention_id': approach['intention_id'], 'approach': approach['kind'],
                       'target': approach['target'], 'time': state['time'], 'outcome': 'blocked',
                       'observed_change': obstacle,
                       **{key: deepcopy(approach[key]) for key in
                          ('inquiry_id', 'inquiry_source_id', 'inquiry_created_at') if key in approach}}
            person['attempts'].append(attempt)
            person['last_approach_result'] = deepcopy(attempt)
            person['approach'] = None
            person['next_decision_at'] = state['time']
            failed = make_event(state, 'approach_failed', [person_id], origin,
                                {'intention_id': attempt['intention_id'],
                                 'approach': attempt['approach'], 'target': attempt['target'],
                                 'outcome': 'blocked', 'observed_obstacle': obstacle,
                                 **{key: attempt[key] for key in
                                    ('inquiry_id', 'inquiry_source_id', 'inquiry_created_at')
                                    if key in attempt}})
            return [event, failed]
        return [event]
    edge = _edge(state, origin, destination)
    door_id = edge.get('door') if edge else None
    can_open_door = bool(door_id and (
        door_id in person['possessions'] or 'master_key' in person['possessions']
        or (state['locations'][origin]['kind'] == 'bedroom'
            and state['doors'][door_id].get('opens_from_inside'))))
    if state.get('version') in (11, 12, 13, 14) and door_id:
        if state['locations'].get(destination, {}).get('kind') == 'bedroom':
            from ..v11.room_access import can_enter_room
            can_open_door = can_enter_room(state, person_id, destination)
        if state['locations'].get(origin, {}).get('kind') == 'bedroom':
            can_open_door = True
    secured_door_state = deepcopy(state['doors'][door_id]) if state.get('version') in (11, 12, 13, 14) and door_id else None
    if can_open_door:
        door = state['doors'][door_id]
        door['open'] = True
        door['locked'] = False
    person['location'] = destination
    if secured_door_state is not None:
        state['doors'][door_id].clear()
        state['doors'][door_id].update(secured_door_state)
    if destination in ('car_park', 'road') and state['outside']['storm'] and rng.randrange(100) < state['configuration']['storm_travel_injury_percent']:
        person['health'] = 'injured'
        injury = make_event(state, 'storm_injury', [person_id], destination, {})
        person['pending_observations'].append({'event_id': injury['id'], 'kind': 'health_change',
                                               'time': state['time'], 'location': destination,
                                               'actors': [person_id], 'description': 'Travel injury'})
        person['next_decision_at'] = state['time']
    else:
        injury = None
    activity['status'] = 'arrived'
    event = make_event(state, 'travel_arrived', [person_id], destination,
                       {'activity_id': activity['id'], 'origin': origin,
                        'destination': destination, 'target': target,
                        'started_at': activity['started_at'], 'arrived_at': state['time'],
                        'pace': activity['pace'],
                        **({'door_id': door_id,
                            'door_state_after_passage': deepcopy(state['doors'][door_id])}
                           if state.get('version') in (11, 12, 13, 14) and door_id else {}),
                        **({'group_journey_id': group_journey_id} if group_journey_id else {})})
    access_event = None
    if state.get('version') in (11, 12, 13, 14) and door_id:
        origin_kind = state['locations'][origin]['kind']
        destination_kind = state['locations'][destination]['kind']
        authority = person.get('room_access_authority') or {}
        if (destination_kind == 'bedroom' and origin_kind != 'bedroom'
                and authority.get('room_id') == destination):
            if authority.get('kind') == 'work_access':
                event_kind = 'staff_room_entered'
            else:
                event_kind = 'security_room_entered'
            access_event = make_event(state, event_kind, [person_id], destination,
                                      {'room_id': destination, 'purpose': authority['kind'],
                                           'movement_event_id': event['id'],
                                       'source_event_id': authority.get('source_event_id'),
                                       'role': person.get('role')})
            source_id = authority.get('source_event_id')
            if authority.get('kind') == 'observed_immediate_threat':
                person['pending_observations'] = [item for item in person.get('pending_observations', [])
                                                  if item.get('event_id') != source_id]
            person.pop('room_access_authority', None)
        elif destination_kind == 'bedroom' and origin_kind != 'bedroom':
            request_id = person.pop('room_access_entry_request_id', None)
            request = state.get('room_access_requests', {}).get(request_id)
            if request and person_id in request.get('visitor_ids', []):
                grant = state.get('room_access_grants', {}).get(request.get('grant_id'))
                if grant:
                    grant.setdefault('entered_visitor_ids', [])
                    if person_id not in grant['entered_visitor_ids']:
                        grant['entered_visitor_ids'].append(person_id)
                access_event = make_event(state, 'room_access_entered', [person_id], destination,
                                          {'request_id': request_id, 'room_id': destination,
                                           'purpose': request['purpose'],
                                           'movement_event_id': event['id']})
        elif origin_kind == 'bedroom' and destination_kind != 'bedroom':
            grant = next((item for item in state.get('room_access_grants', {}).values()
                          if item.get('status') == 'active' and item.get('room_id') == origin
                          and person_id in item.get('visitor_ids', [])), None)
            if grant:
                grant.setdefault('exited_visitor_ids', [])
                if person_id not in grant['exited_visitor_ids']:
                    grant['exited_visitor_ids'].append(person_id)
                still_entering_or_inside = any(
                    visitor_id not in grant['exited_visitor_ids']
                    and (state['people'][visitor_id]['location'] == origin
                         or ((state['people'][visitor_id].get('activity') or {}).get('status') == 'travelling'
                             and (state['people'][visitor_id].get('activity') or {}).get('target') == origin))
                    for visitor_id in grant.get('visitor_ids', []) if visitor_id in state['people'])
                grant_closed = not still_entering_or_inside
                if grant_closed:
                    grant['status'] = 'expired'
                    grant['ended_at'] = state['time']
                request = state.get('room_access_requests', {}).get(grant.get('request_id'))
                if request and grant_closed:
                    request['status'] = 'completed'
                    request['completed_at'] = state['time']
                access_event = make_event(state, 'room_access_exited', [person_id], origin,
                                          {'request_id': grant.get('request_id'),
                                           'room_id': origin, 'purpose': grant['purpose'],
                                           'movement_event_id': event['id'],
                                           'visit_closed': grant_closed})
    remaining = activity.get('route_remaining', [])
    if destination == 'boundary' and target == 'boundary':
        person['escaped'] = True
        person['activity'] = None
        state['scheduled_events'] = [item for item in state['scheduled_events'] if item.get('person_id') != person_id]
        if person.get('approach'):
            from .approaches import complete_approach
            state, completed = complete_approach(state, person_id, rng)
            return [*([injury] if injury else []), event, *([access_event] if access_event else []), *completed]
    elif destination == target:
        person['activity'] = None
    else:
        person['activity'] = None
        state, next_events = _start_next_leg(state, person_id, target, activity['pace'], remaining,
                                             [tuple(edge) for edge in activity.get('blocked_edges', [])],
                                             trust_group_route=bool(group_journey_id))
        if group_journey_id:
            state['people'][person_id]['activity']['group_journey_id'] = group_journey_id
            for next_event in next_events:
                if next_event['kind'] == 'travel_started' and person_id in next_event['actors']:
                    next_event['data']['group_journey_id'] = group_journey_id
        if person.get('approach'):
            person['activity']['approach_id'] = person['approach']['id']
        return [*([injury] if injury else []), event, *([access_event] if access_event else []), *next_events]
    return [*([injury] if injury else []), event, *([access_event] if access_event else [])]


def _advance_without_routine(state, until, rng, *, complete_approach_fn=None, work_delta=None,
                            decision_options_for=None):
    if until < state['time']:
        raise ValueError('Cannot advance backwards')
    if complete_approach_fn is None:
        from .approaches import complete_approach as complete_approach_fn
    result = transition_state(state)
    events = _reschedule_changed_travel(result)
    while result['time'] < until or any(item['time'] <= result['time'] for item in result['scheduled_events']):
        activities = [person['activity']['ends_at'] for person in result['people'].values()
                      if person.get('activity') and person['activity'].get('ends_at', 0) > result['time']]
        scheduled = [item['time'] for item in result['scheduled_events'] if item['time'] <= until]
        need_boundary = next_need_boundary(result)
        needs = [need_boundary] if need_boundary is not None and need_boundary <= until else []
        decisions = [person['next_decision_at'] for person in result['people'].values()
                     if result['time'] < person.get('next_decision_at', 0) <= until
                     and not person.get('activity')]
        routine = min(until, result['time'] + result['configuration']['routine_step_seconds'])
        boundary = min([until, routine, *activities, *scheduled, *decisions, *needs])
        previous_time = result['time']
        previous_needs = {person_id: deepcopy(person['needs'])
                          for person_id, person in result['people'].items()}
        due_world = [item for item in result['scheduled_events'] if item['time'] == boundary]
        result['scheduled_events'] = [item for item in result['scheduled_events'] if item['time'] != boundary]
        result, physical = _advance_elapsed(result, boundary)
        _accrue_activity_progress(result, boundary)
        thresholds = result['configuration'].get('urgent_need_thresholds', {})
        for person_id, person in sorted(result['people'].items()):
            crossed = [need for need, threshold in thresholds.items()
                       if previous_needs[person_id][need] < threshold <= person['needs'][need]]
            if crossed:
                event = make_event(result, 'urgent_need', [person_id], person['location'],
                                   {'needs': crossed, 'values': {need: person['needs'][need] for need in crossed}})
                person['pending_observations'].append({'event_id': event['id'], 'kind': 'urgent_need',
                                                       'time': boundary, 'location': person['location'],
                                                       'actors': [person_id], 'needs': crossed})
                person['next_decision_at'] = boundary
                if work_delta is not None:
                    work_delta.record_decision_wakeup(person_id, 'urgent_need', event['id'])
                events.append(event)
        events.extend(_reschedule_changed_travel(result))
        arrivals_at_boundary = []
        for person_id, person in sorted(result['people'].items()):
            activity = person.get('activity')
            if activity and activity.get('status') == 'travelling' and activity['ends_at'] == boundary:
                arrivals = _resolve_arrival(result, person_id, rng)
                arrivals_at_boundary.extend(arrivals)
        capture_observations(result, arrivals_at_boundary, work_delta=work_delta)
        events.extend(arrivals_at_boundary)
        group_ends = {}
        for person in result['people'].values():
            activity = person.get('activity') or {}
            if activity.get('status') == 'travelling' and activity.get('group_journey_id'):
                journey_id = activity['group_journey_id']
                group_ends[journey_id] = max(group_ends.get(journey_id, 0), activity['ends_at'])
        for person in result['people'].values():
            activity = person.get('activity') or {}
            journey_id = activity.get('group_journey_id')
            if activity.get('status') == 'travelling' and journey_id in group_ends:
                activity['ends_at'] = group_ends[journey_id]
        for journey_id, journey in result.get('family_journeys', {}).items():
            if journey.get('status') == 'travelling' and all(
                    (result['people'][person_id].get('activity') or {}).get('group_journey_id') != journey_id
                    and result['people'][person_id]['location'] == journey['destination']
                    for person_id in journey['member_ids']):
                journey['status'] = 'arrived'
                journey['ended_at'] = boundary
                events.append(make_event(result, 'family_travel_arrived', journey['member_ids'],
                                         journey['destination'],
                                         {'journey_id': journey_id, 'request_id': journey['request_id']}))
        due_activities = [(person_id, person) for person_id, person in sorted(result['people'].items())
                          if (person.get('activity')
                              and (person['activity'].get('kind') in ('wait', 'rest', 'interaction', 'eating', 'downtime', 'recreation', 'offering')
                                   or result.get('version') in (13, 14)
                                   and person['activity'].get('kind') == 'work_task')
                              and person['activity']['ends_at'] == boundary)]
        competing_meals = [entry for entry in due_activities if entry[1]['activity'].get('kind') == 'eating']
        rng.shuffle(competing_meals)
        activity_order = iter([entry[0] for entry in due_activities if entry not in competing_meals]
                              + [entry[0] for entry in competing_meals])
        by_id = {person_id: person for person_id, person in due_activities}
        for person_id in activity_order:
            person = by_id[person_id]
            activity = person['activity']
            if activity['ends_at'] == boundary:
                if activity['kind'] == 'wait':
                    activity['status'] = 'review_due'
                    activity['end_reason'] = 'review_due'
                    activity['reviewed_at'] = boundary
                    person['next_decision_at'] = boundary
                    if 'wait_review' not in person.setdefault('decision_reasons', []):
                        person['decision_reasons'].append('wait_review')
                    event = make_event(result, 'wait_review_due', [person_id], person['location'],
                                       {'activity_id': activity['id'], 'kind': 'wait',
                                        'started_at': activity['started_at'], 'review_at': boundary})
                    from .history import record_person_history
                    record_person_history(person, event, 'wait_review', 'review_due')
                    events.append(event)
                    if work_delta is not None:
                        work_delta.record_decision_wakeup(person_id, 'wait_review', event['id'])
                elif activity['kind'] == 'downtime':
                    person['activity'] = None
                    person['next_decision_at'] = boundary
                    person.setdefault('decision_reasons', []).append('downtime_expired')
                    event = make_event(result, 'activity_completed', [person_id], person['location'],
                                       {'activity_id': activity['id'], 'kind': 'downtime'})
                    events.append(event)
                    if work_delta is not None:
                        work_delta.record_decision_wakeup(person_id, 'downtime_expired', event['id'])
                elif activity['kind'] == 'recreation':
                    person['activity'] = None
                    person['next_decision_at'] = boundary
                    person.setdefault('decision_reasons', []).append('recreation_completed')
                    event = make_event(result, 'recreation_completed', [person_id], person['location'],
                                       {'activity_id': activity['id'],
                                        'activity': activity.get('activity'),
                                        'started_at': activity.get('started_at'),
                                        'ends_at': activity.get('ends_at')})
                    events.append(event)
                    if work_delta is not None:
                        work_delta.record_decision_wakeup(person_id, 'recreation_completed', event['id'])
                else:
                    result, completed = complete_approach_fn(result, person_id, rng)
                    events.extend(completed)
                    if work_delta is not None:
                        work_delta.record_person_changed(person_id)
        result['scheduled_events'].extend(due_world)
        result, world_events = advance_world(result, boundary, rng)
        capture_observations(result, world_events, work_delta=work_delta)
        events.extend(physical)
        events.extend(world_events)
        for person_id, person in sorted(result['people'].items()):
            if person.get('approach') and not person.get('activity') and _valid_traveller(person):
                result, completed = complete_approach_fn(result, person_id, rng)
                events.extend(completed)
        result['random_state'] = snapshot(rng)
        from .scheduler import prepare_decisions_v2, prepare_decisions_v4
        requests = (prepare_decisions_v4(result, options_for=decision_options_for)
                    if decision_options_for is not None else prepare_decisions_v2(result))
        if requests:
            break
        if boundary == until or (boundary == previous_time and not physical):
            break
    return result, events


def advance_v2(state, until, rng, *, complete_approach_fn=None, work_delta=None,
                decision_options_for=None):
    return _advance_without_routine(state, until, rng,
                                    complete_approach_fn=complete_approach_fn,
                                    work_delta=work_delta,
                                    decision_options_for=decision_options_for)


def advance_v4(state, until, rng, *, complete_approach_fn=None, work_delta=None,
                decision_options_for=None):
    """Advance through scheduled boundaries without the version-two routine tick."""
    from .schedule import schedule_event

    result = transition_state(state)
    result['scheduled_events'] = []
    for event in result.pop('schedule', []):
        if event['kind'] == 'activity_end':
            continue
        result['scheduled_events'].append({'time': event['time'], 'kind': event['kind'],
                                           **({'person_id': event['subject']} if event.get('subject') else {}),
                                           **deepcopy(event.get('payload', {})),
                                           '_schedule_id': event['id']})
    result['configuration']['routine_step_seconds'] = max(1, until - result['time'])
    result, events = advance_v2(result, until, rng,
                                complete_approach_fn=complete_approach_fn,
                                work_delta=work_delta,
                                decision_options_for=decision_options_for)
    legacy = result.pop('scheduled_events', [])
    result['schedule'] = []
    for event in legacy:
        subject = event.get('person_id')
        payload = {key: value for key, value in event.items()
                   if key not in ('time', 'kind', 'person_id', '_schedule_id')}
        if event.get('_schedule_id'):
            result['schedule'].append({'id': event['_schedule_id'], 'time': event['time'],
                                       'kind': event['kind'], 'subject': subject, 'payload': payload})
        else:
            schedule_event(result, event['time'], event['kind'], subject, payload)
    for person_id, person in result['people'].items():
        activity = person.get('activity') or {}
        if activity.get('ends_at', result['time']) > result['time']:
            schedule_event(result, activity['ends_at'], 'activity_end', person_id,
                           {'activity_id': activity['id'], 'kind': activity['kind']})
    return result, events

"""Serializable family travel requests for the version-eight scenario."""

from copy import deepcopy

from ..v1.events import make_event
from ..ownership import transition_state
from ..v4.interruptions import MATERIAL_EVENTS
from ..v4.travel import _known_route, _travel_duration, start_leg


REQUEST_INVALIDATING_EVENTS = MATERIAL_EVENTS | {'zombie_attack'}


def _request_is_current(state, person_id, request):
    guardian = state['people'].get(request.get('guardian_id'))
    child = state['people'].get(person_id)
    origin = request.get('origin')
    if not guardian or not child or not origin:
        return False
    if (guardian.get('location') != origin or child.get('location') != origin
            or guardian.get('escaped') or child.get('escaped')
            or guardian.get('health') == 'dead' or child.get('health') == 'dead'
            or child.get('hidden')
            or guardian.get('infection', {}).get('status') in ('turned', 'inactive')
            or child.get('infection', {}).get('status') in ('turned', 'inactive')):
        return False
    if request.get('guardian_id') not in child.get('guardians', []):
        return False
    if any(observation.get('kind') in REQUEST_INVALIDATING_EVENTS
           for participant_id in (guardian['id'], person_id)
           for observation in state['people'][participant_id].get('pending_observations', [])):
        return False
    return person_id in request.get('response_ids', [])


def _guardian_request_is_current(state, request):
    origin = request.get('origin')
    for participant_id in request.get('participant_ids', []):
        participant = state['people'].get(participant_id)
        if (not participant or participant.get('location') != origin or participant.get('escaped')
                or participant.get('health') == 'dead' or participant.get('hidden')
                or participant.get('infection', {}).get('status') in ('turned', 'inactive')
                or any(observation.get('kind') in REQUEST_INVALIDATING_EVENTS
                       for observation in participant.get('pending_observations', []))):
            return False
    return True


def _family_request_is_current(state, request):
    if not _guardian_request_is_current(state, request):
        return False
    return all(_request_is_current(state, child_id, request)
               for child_id in request.get('response_ids', []))


def present_dependents(state, guardian_id):
    """Return available dependent children who are present with their guardian."""
    people = state['people']
    guardian = people[guardian_id]
    pending_request_statuses = {'awaiting_child_responses', 'awaiting_guardian_review',
                                'ready_to_travel'}
    reserved_ids = {
        person_id
        for request in state.get('family_travel_requests', {}).values()
        if (request.get('status') in pending_request_statuses
            and _family_request_is_current(state, request))
        for person_id in request.get('participant_ids', [])
    }
    reserved_ids.update(
        person_id
        for journey in state.get('family_journeys', {}).values()
        if journey.get('status') == 'travelling'
        for person_id in journey.get('member_ids', [])
    )
    if (guardian.get('escaped') or guardian.get('health') == 'dead'
            or guardian.get('infection', {}).get('status') in ('turned', 'inactive')):
        return []

    present = []
    for child_id in guardian.get('dependents', []):
        child = people.get(child_id)
        if not child:
            continue
        activity = child.get('activity') or {}
        if (child.get('age', 18) >= 18 or guardian_id not in child.get('guardians', [])
                or child.get('escaped') or child.get('hidden') or child.get('health') == 'dead'
                or child.get('infection', {}).get('status') in ('turned', 'inactive')
                or child.get('location') != guardian.get('location')
                or activity.get('status') == 'travelling' or child_id in reserved_ids):
            continue
        present.append(child_id)
    return sorted(set(present))


def child_travel_options(person, request):
    """Build age-banded response IDs; only teens receive engine-approved alternatives."""
    age = person.get('age')
    if isinstance(age, bool) or not isinstance(age, int) or age < 0 or age >= 18:
        return []
    if age < 7:
        return []
    options = ['family_travel:follow']
    if age >= 13:
        alternatives = sorted(set(request.get('alternate_destinations', [])))
        options.extend(f'family_travel:negotiate:{destination}' for destination in alternatives
                       if isinstance(destination, str) and destination != request.get('destination'))
    options.extend(['family_travel:hesitate', 'family_travel:refuse'])
    if age >= 13:
        options.append('family_travel:independent')
    return options


def begin_family_travel_request(state, guardian_id, destination, selected_approach, selected_option=None):
    """Persist a deterministic travel request without moving people or using RNG."""
    guardian = state['people'][guardian_id]
    if destination not in guardian.get('known_locations', []):
        raise ValueError('Family travel destination is not known to the guardian')
    if destination not in state.get('locations', {}):
        raise ValueError('Family travel destination is not in the hotel topology')

    result = transition_state(state)
    sequence = result.get('family_travel_sequence', 0) + 1
    request_id = f"family-travel-{guardian_id}-{state['time']}-{sequence}"
    dependent_ids = present_dependents(result, guardian_id)
    automatic_ids = [person_id for person_id in dependent_ids
                     if result['people'][person_id]['age'] <= 6]
    response_ids = [person_id for person_id in dependent_ids
                    if result['people'][person_id]['age'] >= 7]
    request = {
        'id': request_id,
        'guardian_id': guardian_id,
        'destination': destination,
        'origin': guardian['location'],
        'selected_approach': selected_approach,
        'selected_option': {key: deepcopy(selected_option[key]) for key in
                            ('topic', 'inquiry_id', 'inquiry_reason', 'offering_id', 'purpose',
                             'inquiry_source_id', 'inquiry_created_at')
                            if selected_option and key in selected_option},
        'participant_ids': [guardian_id, *dependent_ids],
        'automatically_included_ids': automatic_ids,
        'response_ids': response_ids,
        'responses': {},
        'status': 'awaiting_child_responses' if response_ids else 'ready_to_travel',
        'created_at': state['time'],
    }
    result.setdefault('family_travel_requests', {})[request_id] = request
    result['family_travel_sequence'] = sequence
    return result, deepcopy(request)


def _start_group_journey(state, request, member_ids, rng):
    member_ids = sorted(set(member_ids))
    guardian_id = request['guardian_id']
    if guardian_id not in member_ids:
        raise ValueError('Guardian must travel with the family group')
    origin, destination = request['origin'], request['destination']
    if any(state['people'][person_id]['location'] != origin for person_id in member_ids):
        raise ValueError('Every group member must still be at the request origin')
    moving_members = [person_id for person_id in member_ids if person_id != guardian_id
                      and (state['people'][person_id].get('activity') or {}).get('status') == 'travelling']
    member_ids = [person_id for person_id in member_ids if person_id not in moving_members]
    guardian = state['people'][guardian_id]
    if (guardian.get('activity') or {}).get('status') == 'travelling':
        from ..v4.rules import _cancel_travel
        state_events = _cancel_travel(state, guardian, 'family_travel_selected_during_travel')
    else:
        state_events = []
    route = _known_route(state, state['people'][guardian_id], destination)
    if route is None:
        raise ValueError('Guardian must know a route to the destination')

    from ..v4.approaches import start_approach
    option = {**deepcopy(request.get('selected_option') or {}),
              'approach': request['selected_approach'],
              'target': request.get('selected_target', destination)}
    state, events = start_approach(state, guardian_id, option['approach'], option['target'], rng,
                                   selected_option=option)
    events = [*state_events, *events]
    # start_approach returns a copied state, so reacquire the request before
    # persisting journey status into that copy.
    request = state['family_travel_requests'][request['id']]
    journey_id = f"family-journey-{request['id']}"
    guardian_activity = state['people'][guardian_id].get('activity') or {}
    if guardian_activity.get('kind') != 'travel':
        raise ValueError('Guardian approach did not start a travel activity')
    guardian_activity['group_journey_id'] = journey_id
    for event in events:
        if event['kind'] == 'travel_started' and guardian_id in event['actors']:
            event['data']['group_journey_id'] = journey_id
    for person_id in member_ids:
        if person_id == guardian_id:
            continue
        member = state['people'][person_id]
        member['approach'] = {
            'id': f"approach-{person_id}-family-{request['id']}",
            'kind': 'travel_to',
            'target': destination,
            'chosen_at': state['time'],
            'intention_id': (member.get('intention') or {}).get('id'),
        }
        state, started = start_leg(state, person_id, destination, guardian_activity['pace'], rng,
                                   route=route, trust_group_route=True)
        request = state['family_travel_requests'][request['id']]
        activity = state['people'][person_id]['activity']
        activity['group_journey_id'] = journey_id
        for event in started:
            if event['kind'] == 'travel_started' and person_id in event['actors']:
                event['data']['group_journey_id'] = journey_id
        events.extend(started)

    end_at = max(state['people'][person_id]['activity']['ends_at'] for person_id in member_ids)
    for person_id in member_ids:
        state['people'][person_id]['activity']['ends_at'] = end_at
    journey = {'id': journey_id, 'request_id': request['id'], 'guardian_id': guardian_id,
               'member_ids': member_ids, 'destination': destination,
               'route': list(route), 'status': 'travelling',
               'started_at': state['time']}
    state.setdefault('family_journeys', {})[journey_id] = journey
    request['status'] = 'travelling'
    request['journey_id'] = journey_id
    request['not_joining_ids'] = sorted(set(request.get('not_joining_ids', []))
                                        | set(moving_members))
    for person_id in moving_members:
        activity = state['people'][person_id].get('activity') or {}
        events.append(make_event(
            state, 'family_travel_member_not_joining', [guardian_id, person_id], origin,
            {'request_id': request['id'], 'journey_id': journey_id,
             'person_id': person_id, 'reason': 'already_travelling',
             'existing_activity_id': activity.get('id'),
             'existing_destination': activity.get('target')}))
    events.append(make_event(state, 'family_travel_started', member_ids, origin,
                             {'request_id': request['id'], 'journey_id': journey_id,
                              'destination': destination, 'route': journey['route']}))
    return state, events


def _record_child_response(state, request, person_id, option_id, rng):
    response = {'option_id': option_id}
    if option_id.startswith('family_travel:negotiate:'):
        response['alternate_destination'] = option_id.rsplit(':', 1)[-1]
    request.setdefault('responses', {})[person_id] = response
    child = state['people'][person_id]
    child['next_decision_at'] = state['time']
    child['pending_observations'] = []
    response_event = make_event(state, 'family_child_response', [person_id], child['location'],
                                {'request_id': request['id'], 'response': option_id})
    all_answered = all(child_id in request['responses'] for child_id in request['response_ids'])
    if not all_answered:
        request['status'] = 'awaiting_child_responses'
    else:
        dissent = any(item['option_id'] != 'family_travel:follow'
                      for item in request['responses'].values())
        if dissent:
            request['status'] = 'awaiting_guardian_review'
            guardian = state['people'][request['guardian_id']]
            guardian['next_decision_at'] = state['time']
            guardian['pending_observations'] = []
        else:
            request['status'] = 'ready_to_travel'
            willing = [request['guardian_id'], *request['automatically_included_ids'],
                       *request['response_ids']]
            state, emitted = _start_group_journey(state, request, willing, rng)
            return state, [response_event, *emitted]
    return state, [response_event]


def resolve_family_option(state, person_id, option, rng):
    """Resolve one offered family option. Return None for shared v4 choices."""
    option_id = option['id']
    if option.get('kind') == 'family_travel_proposal':
        state, request = begin_family_travel_request(
            state, person_id, option['destination'], option['selected_approach'],
            selected_option=option.get('selected_option'))
        request = state['family_travel_requests'][request['id']]
        request['selected_target'] = option['selected_target']
        request['alternate_destinations'] = sorted(set(option.get('alternate_destinations', [])))
        additional_ids = sorted(set(option.get('additional_participant_ids', []))
                                - set(request['participant_ids']))
        for additional_id in additional_ids:
            participant = state['people'].get(additional_id)
            if (not participant or participant.get('location') != request['origin']
                    or participant.get('escaped') or participant.get('hidden')
                    or participant.get('health') == 'dead'
                    or participant.get('infection', {}).get('status') in ('turned', 'inactive')):
                raise ValueError('Additional family traveler is no longer present and able to travel')
        request['participant_ids'] = [*request['participant_ids'], *additional_ids]
        request['automatically_included_ids'] = sorted(set(request['automatically_included_ids'])
                                                        | set(additional_ids))
        for key in ('purpose', 'care_id', 'care_child_id', 'care_search_destination',
                    'room_access_room_id', 'room_access_host_id',
                    'room_access_purpose', 'stated_reason'):
            if key in option:
                request[key] = option[key]
        events = [make_event(state, 'family_travel_proposed', [person_id], request['origin'],
                             {'request_id': request['id'], 'destination': request['destination'],
                              'participants': request['participant_ids'],
                              **({'purpose': request['purpose']} if request.get('purpose') else {})})]
        for child_id in request['response_ids']:
            child = state['people'][child_id]
            child['next_decision_at'] = state['time']
            observations = child.setdefault('pending_observations', [])
            if not any(item.get('kind') == 'family_travel_request'
                       and item.get('request_id') == request['id'] for item in observations):
                observations.append({
                    'event_id': events[0]['id'], 'kind': 'family_travel_request',
                    'request_id': request['id'], 'time': state['time'],
                    'location': request['origin'], 'guardian_id': person_id,
                    'destination': request['destination'],
                    'description': 'A guardian asked whether to travel together',
                })
        if request['status'] == 'ready_to_travel':
            state, started = _start_group_journey(state, request, request['participant_ids'], rng)
            events.extend(started)
        return state, events
    if not option_id.startswith('family_travel:'):
        return None
    request = state.get('family_travel_requests', {}).get(option.get('request_id'))
    if not request:
        raise ValueError('Family travel request no longer exists')
    if option.get('kind') == 'family_travel_response':
        return _record_child_response(state, request, person_id, option_id, rng)
    if option_id == 'family_travel:stay_with_dependents':
        request['status'] = 'cancelled'
        guardian = state['people'][person_id]
        responses = [{'person_id': child_id, 'choice': response['option_id']}
                     for child_id, response in sorted(request.get('responses', {}).items())]
        attempt = {
            'intention_id': (guardian.get('intention') or {}).get('id'),
            'approach': request['selected_approach'],
            'target': request.get('selected_target') or request['destination'],
            'time': state['time'], 'outcome': 'family_disagreement',
            'observed_change': {'child_responses': responses,
                                'guardian_choice': 'stay_with_dependents'},
        }
        guardian.setdefault('attempts', []).append(attempt)
        guardian['last_approach_result'] = deepcopy(attempt)
        return state, [make_event(state, 'family_travel_cancelled', [person_id], request['origin'],
                                  {'request_id': request['id'], 'reason': 'guardian_stayed',
                                   'attempt': deepcopy(attempt)})]
    if option_id.startswith('family_travel:accept_alternate_destination:'):
        destination = option_id.rsplit(':', 1)[-1]
        request['destination'] = destination
        request['selected_approach'] = 'travel_to'
        request['selected_target'] = destination
        request['selected_option'] = {}
        if request.get('care_search_destination') != destination:
            request['care_search_destination'] = None
    willing = [request['guardian_id'], *request['automatically_included_ids']]
    willing.extend(child_id for child_id, response in request['responses'].items()
                    if (response.get('option_id') == 'family_travel:follow'
                        or response.get('alternate_destination') == request['destination']))
    request['status'] = 'ready_to_travel'
    review_event = make_event(state, 'family_guardian_reviewed', [person_id], request['origin'],
                              {'request_id': request['id'], 'choice': option_id,
                               'left_at_origin': sorted(set(request['participant_ids']) - set(willing))})
    state, events = _start_group_journey(state, request, willing, rng)
    return state, [review_event, *events]

"""Version-eight family travel choices layered over the shared intention engine."""

from copy import deepcopy

from ..v1.events import make_event
from ..v4.interruptions import MATERIAL_EVENTS
from ..v4.intentions import available_decisions_v4
from .family_travel import child_travel_options, present_dependents


ACTIVE_REQUEST_STATES = {'awaiting_child_responses', 'awaiting_guardian_review'}
REQUEST_INVALIDATING_EVENTS = MATERIAL_EVENTS | {'zombie_attack'}


def _request_for(state, person_id):
    return next((request for request in reversed(list(
                    state.get('family_travel_requests', {}).values()))
                 if request.get('status') in ACTIVE_REQUEST_STATES
                 and (request.get('guardian_id') == person_id
                      or person_id in request.get('response_ids', []))
                 and _family_request_is_current(state, request)), None)


def _response_options(person, request):
    labels = {
        'family_travel:follow': 'Go with your guardian',
        'family_travel:hesitate': 'Ask your guardian to reconsider or explain',
        'family_travel:refuse': 'Stay here and refuse this trip',
        'family_travel:independent': 'Make your own choice about what to do',
    }
    options = []
    for option_id in child_travel_options(person, request):
        if option_id.startswith('family_travel:negotiate:'):
            destination = option_id.rsplit(':', 1)[-1]
            label = f'Ask to go to {destination} instead'
        else:
            label = labels[option_id]
        options.append({'id': option_id, 'label': label,
                        'kind': 'family_travel_response', 'request_id': request['id']})
    return options


def _review_options(request):
    options = [
        {'id': 'family_travel:proceed_with_willing_members',
         'label': 'Go with the children who agreed', 'kind': 'family_travel_review',
         'request_id': request['id']},
        {'id': 'family_travel:stay_with_dependents',
         'label': 'Stay with the children and reconsider the trip', 'kind': 'family_travel_review',
         'request_id': request['id']},
    ]
    proposed = sorted({response.get('alternate_destination')
                       for response in request.get('responses', {}).values()
                       if response.get('alternate_destination')})
    for destination in proposed:
        options.append({'id': f'family_travel:accept_alternate_destination:{destination}',
                        'label': f'Go to {destination} instead', 'kind': 'family_travel_review',
                        'request_id': request['id'], 'destination': destination})
    return options


def _travel_destination(state, person, option):
    if option.get('kind') != 'approach':
        return None
    target = option.get('target')
    if target in state.get('locations', {}):
        return target if target != person.get('location') else None
    if option.get('approach') == 'meet_companion' and target in state.get('people', {}):
        known_value = person.get('known_person_locations', {}).get(target)
        known_location = known_value.get('location') if isinstance(known_value, dict) else known_value
        return known_location if known_location and known_location != person.get('location') else None
    return None


def _proposal(state, person, option, destination):
    from ..v4.travel import _known_route
    dependents = present_dependents(state, person['id'])
    negotiating_children = [state['people'][child_id] for child_id in dependents
                           if state['people'][child_id].get('age', 18) >= 13]
    alternatives = set(person.get('known_locations', [])) - {person.get('location'), destination}
    for child in negotiating_children:
        alternatives.intersection_update(child.get('known_locations', []))
    alternatives = sorted(place for place in alternatives
                          if _known_route(state, person, place) is not None)
    return {'id': f"family_travel:propose:{option['id']}", 'label': option['label'],
            'kind': 'family_travel_proposal', 'destination': destination,
            'alternate_destinations': alternatives,
            'source_option_id': option['id'], 'selected_approach': option.get('approach'),
            'selected_target': option.get('target')}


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


def cancel_invalid_family_travel_requests(state):
    """Persist invalidation before ordinary decisions can clear its evidence."""
    result = deepcopy(state)
    events = []
    for request in result.get('family_travel_requests', {}).values():
        if (request.get('status') not in ACTIVE_REQUEST_STATES
                or _family_request_is_current(result, request)):
            continue
        request['status'] = 'cancelled'
        request['cancelled_at'] = result['time']
        request['cancellation_reason'] = 'request_invalidated'
        events.append(make_event(result, 'family_travel_cancelled',
                                 request.get('participant_ids', []), request.get('origin'),
                                 {'request_id': request['id'], 'reason': 'request_invalidated'}))
    return result, events


def available_decisions_v8(state, person_id):
    person = state['people'][person_id]
    request = _request_for(state, person_id)
    if request and request.get('guardian_id') == person_id:
        if (request.get('status') == 'awaiting_guardian_review'
                and _guardian_request_is_current(state, request)):
            return _review_options(request)
        return []
    if (request and request.get('status') == 'awaiting_guardian_review'
            and person_id in request.get('responses', {})):
        return []
    if request and request.get('status') == 'awaiting_child_responses':
        if (_request_is_current(state, person_id, request)
                and person_id not in request.get('responses', {})):
            return _response_options(person, request)
        return []

    options = available_decisions_v4(state, person_id)
    if person.get('role') != 'guest':
        return options

    dependents = present_dependents(state, person_id)
    if dependents:
        result = []
        for option in options:
            destination = _travel_destination(state, person, option)
            result.append(_proposal(state, person, option, destination) if destination else option)
        return result

    if person.get('age', 18) <= 6:
        return [option for option in options if _travel_destination(state, person, option) is None]
    return options

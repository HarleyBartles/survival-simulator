"""Version-nine simulation wrapper for sourced care state."""

from ..v4.rules import _resolve_one, evolve_moment_v4
from ..v8.family_travel import resolve_family_option
from ..v4.approaches import _start_activity
from ..v4.travel import _known_route, start_leg
from ..v1.events import make_event
from .family_care import reconcile_family_care, resolve_care_option
from .intentions import available_decisions_v9
from .relationships import apply_recorded_updates
from ..v8.intentions import cancel_invalid_family_travel_requests


def evolve_moment_v9(snapshot, decisions):
    def resolve_one_v9(state, person_id, option_id, rng, offered):
        option = next(item for item in offered if item['id'] == option_id)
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
            request = state['family_travel_requests'][proposed['data']['request_id']]
            request['purpose'] = 'leisure'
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
    state, events = evolve_moment_v4(snapshot, decisions, options_for=available_decisions_v9,
                                     resolve_one=resolve_one_v9)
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
            care_event_kind = ('family_reunion_search_started' if care.get('search_destination')
                               else 'family_care_journey_started')
            care_events.append(make_event(state, care_event_kind,
                                          journey.get('member_ids', event['actors']),
                                          request['origin'], {'care_id': care['id'],
                                                              'journey_id': journey.get('id'),
                                                              'destination': request['destination']}))
    events.extend(care_events)
    for event in events:
        if event.get('kind') != 'travel_arrived':
            continue
        for person_id in event.get('actors', []):
            person = state['people'][person_id]
            if person.get('leisure_destination') != event.get('location'):
                continue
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

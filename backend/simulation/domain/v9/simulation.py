"""Version-nine simulation wrapper for sourced care state."""

from ..v4.rules import _resolve_one, evolve_moment_v4
from ..v8.family_travel import resolve_family_option
from ..v4.approaches import _start_activity
from .family_care import reconcile_family_care, resolve_care_option
from .intentions import available_decisions_v9
from .relationships import apply_recorded_updates
from ..v8.intentions import cancel_invalid_family_travel_requests


def evolve_moment_v9(snapshot, decisions):
    def resolve_one_v9(state, person_id, option_id, rng, offered):
        option = next(item for item in offered if item['id'] == option_id)
        if option.get('kind') == 'recreation':
            state, events = _start_activity(state, person_id, 'recreation',
                                            option['duration_seconds'], rng)
            activity = state['people'][person_id]['activity']
            activity.update({'activity': option['activity'], 'purpose': 'chosen leisure activity'})
            events[0]['data'].update({'activity': option['activity'], 'purpose': activity['purpose']})
            return state, events
        result = resolve_care_option(state, person_id, option, rng)
        if result is not None:
            return result
        result = resolve_family_option(state, person_id, option, rng)
        return result if result is not None else _resolve_one(state, person_id, option_id, rng, offered)

    snapshot, cancellation_events = cancel_invalid_family_travel_requests(snapshot)
    state, events = evolve_moment_v4(snapshot, decisions, options_for=available_decisions_v9,
                                     resolve_one=resolve_one_v9)
    events = [*cancellation_events, *events]
    for person in state['people'].values():
        for relationship in person.get('relationships', []):
            relationship.setdefault('importance', 0.5)
            relationship.setdefault('importance_source', 'neutral_initialization')
    apply_recorded_updates(state, decisions, events)
    reconcile_family_care(state, events)
    return state, events

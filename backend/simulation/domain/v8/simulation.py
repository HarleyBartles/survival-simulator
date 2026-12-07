"""Version-7 deterministic wrapper for recorded relationship weight updates."""

from ..v4.rules import _resolve_one, evolve_moment_v4
from .family_travel import resolve_family_option
from .intentions import available_decisions_v8, cancel_invalid_family_travel_requests
from .relationships import apply_recorded_updates


def evolve_moment_v8(snapshot, decisions):
    def resolve_one(state, person_id, option_id, rng, offered):
        option = next(item for item in offered if item['id'] == option_id)
        resolved = resolve_family_option(state, person_id, option, rng)
        return resolved if resolved is not None else _resolve_one(
            state, person_id, option_id, rng, offered)

    snapshot, cancellation_events = cancel_invalid_family_travel_requests(snapshot)
    state, events = evolve_moment_v4(snapshot, decisions, options_for=available_decisions_v8,
                                     resolve_one=resolve_one)
    events = [*cancellation_events, *events]
    for person in state['people'].values():
        for relationship in person.get('relationships', []):
            relationship.setdefault('importance', 0.5)
            relationship.setdefault('importance_source', 'neutral_initialization')
    apply_recorded_updates(state, decisions, events)
    return state, events

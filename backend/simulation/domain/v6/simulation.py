"""Version-6 deterministic wrapper for recorded relationship weight updates."""

from ..v4.rules import evolve_moment_v4
from .relationships import apply_recorded_updates


def evolve_moment_v6(snapshot, decisions):
    state, events = evolve_moment_v4(snapshot, decisions)
    for person in state['people'].values():
        for relationship in person.get('relationships', []):
            relationship.setdefault('importance', 0.5)
            relationship.setdefault('importance_source', 'neutral_initialization')
    apply_recorded_updates(state, decisions, events)
    return state, events

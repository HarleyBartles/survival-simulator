"""Version-6 metadata on the established deterministic hotel scenario."""

from ..v4.scenario import generate_scenario_v4
from .person_state import CONTEXT_SEMANTICS_VERSION


def generate_scenario_v6(seed):
    state = generate_scenario_v4(seed)
    state['version'] = 6
    state['configuration']['context_semantics_version'] = CONTEXT_SEMANTICS_VERSION
    for person in state['people'].values():
        for relationship in person.get('relationships', []):
            relationship['importance'] = 0.5
            relationship['importance_source'] = 'neutral_initialization'
    return state

"""Version-5 run metadata on the established deterministic hotel scenario."""

from ..v4.scenario import generate_scenario_v4
from .person_state import CONTEXT_SEMANTICS_VERSION


def generate_scenario_v5(seed):
    state = generate_scenario_v4(seed)
    state['version'] = 5
    state['configuration']['context_semantics_version'] = CONTEXT_SEMANTICS_VERSION
    return state

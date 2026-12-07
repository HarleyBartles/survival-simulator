"""Version-5 decision preparation around the established v4 scheduling rules."""

from ..v4.scheduler import has_eligible_actor_v4, prepare_decisions_v4
from .perception import perceive_v5
from .person_state import CONTEXT_SEMANTICS_VERSION, DECISION_CONTEXT_MODE, SIMULATION_VERSION


def prepare_decisions_v5(state):
    requests = prepare_decisions_v4(state)
    for request in requests:
        request.update({
            'simulation_version': SIMULATION_VERSION,
            'context_semantics_version': CONTEXT_SEMANTICS_VERSION,
            'decision_context_mode': DECISION_CONTEXT_MODE,
            'context': perceive_v5(state, request['person_id']),
        })
    return requests


def has_eligible_actor_v5(state):
    return has_eligible_actor_v4(state)

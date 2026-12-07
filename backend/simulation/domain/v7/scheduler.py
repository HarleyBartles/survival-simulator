"""Version-7 decision preparation with direct Choice semantics."""

from ..v4.scheduler import has_eligible_actor_v4, prepare_decisions_v4
from .perception import perceive_v7
from .person_state import CONTEXT_SEMANTICS_VERSION, DECISION_CONTEXT_MODE, SIMULATION_VERSION


def prepare_decisions_v7(state):
    requests = prepare_decisions_v4(state)
    for request in requests:
        request.update({'simulation_version': SIMULATION_VERSION,
                        'context_semantics_version': CONTEXT_SEMANTICS_VERSION,
                        'decision_context_mode': DECISION_CONTEXT_MODE,
                        'context': perceive_v7(state, request['person_id'])})
    return requests


def has_eligible_actor_v7(state):
    return has_eligible_actor_v4(state)

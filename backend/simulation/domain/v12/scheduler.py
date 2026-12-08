"""Version-twelve decision scheduling and offering-aware context projection."""

from ..v4.scheduler import has_eligible_actor_v4, prepare_decisions_v4
from .intentions import available_decisions_v12
from .perception import perceive_v12
from .person_state import CONTEXT_SEMANTICS_VERSION, DECISION_CONTEXT_MODE, SIMULATION_VERSION


def prepare_decisions_v12(state):
    requests = prepare_decisions_v4(state, options_for=available_decisions_v12)
    for request in requests:
        request.update({'simulation_version': SIMULATION_VERSION,
                        'context_semantics_version': CONTEXT_SEMANTICS_VERSION,
                        'decision_context_mode': DECISION_CONTEXT_MODE,
                        'context': perceive_v12(state, request['person_id'])})
    return requests


def has_eligible_actor_v12(state):
    return has_eligible_actor_v4(state)

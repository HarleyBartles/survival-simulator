"""Version-fifteen wrapper for decision-to-event provenance."""

from contextlib import contextmanager

from .v14.intentions import available_decisions_v14
from .v14.perception import perceive_v14
from .v14.relationships import build_relationship_update_requests, validate_weight_update
from .v14.scenario import generate_scenario_v14
from .v14.scheduler import has_eligible_actor_v14, prepare_decisions_v14
from .v14.simulation import evolve_moment_v14

SIMULATION_VERSION = 15


@contextmanager
def _v14_state(state):
    original = state['version']
    state['version'] = 14
    try:
        yield state
    finally:
        state['version'] = original


def generate_scenario_v15(seed):
    state = generate_scenario_v14(seed)
    state['version'] = SIMULATION_VERSION
    return state


def available_decisions_v15(state, person_id):
    with _v14_state(state):
        return available_decisions_v14(state, person_id)


def perceive_v15(state, person_id, options=None):
    with _v14_state(state):
        context = perceive_v14(state, person_id, options)
    contract = context.get('decision_contract')
    if isinstance(contract, dict):
        contract['simulation_version'] = SIMULATION_VERSION
    return context


def prepare_decisions_v15(state, person_ids=None):
    with _v14_state(state):
        requests = prepare_decisions_v14(state, person_ids)
    for request in requests:
        request['simulation_version'] = SIMULATION_VERSION
        contract = (request.get('context') or {}).get('decision_contract')
        if isinstance(contract, dict):
            contract['simulation_version'] = SIMULATION_VERSION
    return requests


def has_eligible_actor_v15(state):
    with _v14_state(state):
        return has_eligible_actor_v14(state)


def evolve_moment_v15(snapshot, decisions, *, work_delta=None, additional_options_for=None,
                      resolve_additional_option=None, complete_role_duty_fn=None):
    with _v14_state(snapshot):
        state, events = evolve_moment_v14(
            snapshot, decisions, work_delta=work_delta,
            record_decision_provenance=True,
            additional_options_for=additional_options_for,
            resolve_additional_option=resolve_additional_option,
            complete_role_duty_fn=complete_role_duty_fn)
    state['version'] = SIMULATION_VERSION
    return state, events


def build_relationship_update_requests_v15(snapshot, resolved_state, decisions, events):
    with _v14_state(snapshot), _v14_state(resolved_state):
        return build_relationship_update_requests(snapshot, resolved_state, decisions, events)


validate_weight_update_v15 = validate_weight_update


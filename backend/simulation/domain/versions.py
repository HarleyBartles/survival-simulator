"""Resolve immutable scenario generators by recorded world version."""


def _version_8():
    from .v8.intentions import available_decisions_v8
    from .v4.rules import evolve_moment_v4
    from .v4.interruptions import apply_announcement_v4
    from .v8.person_state import CONTEXT_SEMANTICS_VERSION, DECISION_CONTEXT_MODE, SIMULATION_VERSION
    from .v8.perception import perceive_v8
    from .v8.scenario import generate_scenario_v8
    from .v8.scheduler import prepare_decisions_v8, has_eligible_actor_v8
    from .v8.simulation import evolve_moment_v8
    return {'available_actions': available_decisions_v8, 'perceive': perceive_v8,
            'prepare_decisions': prepare_decisions_v8, 'scenario': generate_scenario_v8,
            'evolve_moment': evolve_moment_v8, 'has_eligible_actor': has_eligible_actor_v8,
            'apply_announcement': apply_announcement_v4,
            'simulation_version': SIMULATION_VERSION,
            'context_semantics_version': CONTEXT_SEMANTICS_VERSION,
            'decision_context_mode': DECISION_CONTEXT_MODE}


def _version_9():
    from .v9.intentions import available_decisions_v9
    from .v4.interruptions import apply_announcement_v4
    from .v9.person_state import CONTEXT_SEMANTICS_VERSION, DECISION_CONTEXT_MODE, SIMULATION_VERSION
    from .v9.perception import perceive_v9
    from .v9.relationships import build_relationship_update_requests, validate_weight_update
    from .v9.scenario import generate_scenario_v9
    from .v9.scheduler import prepare_decisions_v9, has_eligible_actor_v9
    from .v9.simulation import evolve_moment_v9
    return {'available_actions': available_decisions_v9, 'perceive': perceive_v9,
            'prepare_decisions': prepare_decisions_v9, 'scenario': generate_scenario_v9,
            'evolve_moment': evolve_moment_v9, 'has_eligible_actor': has_eligible_actor_v9,
            'apply_announcement': apply_announcement_v4,
            'build_relationship_update_requests': build_relationship_update_requests,
            'validate_weight_update': validate_weight_update,
            'simulation_version': SIMULATION_VERSION,
            'context_semantics_version': CONTEXT_SEMANTICS_VERSION,
            'decision_context_mode': DECISION_CONTEXT_MODE}


def _version_12():
    from .v12.intentions import available_decisions_v12
    from .v4.interruptions import apply_announcement_v4
    from .v12.person_state import CONTEXT_SEMANTICS_VERSION, DECISION_CONTEXT_MODE, SIMULATION_VERSION
    from .v12.perception import perceive_v12
    from .v12.relationships import build_relationship_update_requests, validate_weight_update
    from .v12.scenario import generate_scenario_v12
    from .v12.scheduler import prepare_decisions_v12, has_eligible_actor_v12
    from .v12.simulation import evolve_moment_v12
    return {'available_actions': available_decisions_v12, 'perceive': perceive_v12,
            'prepare_decisions': prepare_decisions_v12, 'scenario': generate_scenario_v12,
            'evolve_moment': evolve_moment_v12, 'has_eligible_actor': has_eligible_actor_v12,
            'apply_announcement': apply_announcement_v4,
            'build_relationship_update_requests': build_relationship_update_requests,
            'validate_weight_update': validate_weight_update,
            'simulation_version': SIMULATION_VERSION,
            'context_semantics_version': CONTEXT_SEMANTICS_VERSION,
            'decision_context_mode': DECISION_CONTEXT_MODE}


def _version_13():
    from .v13.intentions import available_decisions_v13
    from .v4.interruptions import apply_announcement_v4
    from .v13.person_state import CONTEXT_SEMANTICS_VERSION, DECISION_CONTEXT_MODE, SIMULATION_VERSION
    from .v13.perception import perceive_v13
    from .v13.relationships import build_relationship_update_requests, validate_weight_update
    from .v13.scenario import generate_scenario_v13
    from .v13.scheduler import prepare_decisions_v13, has_eligible_actor_v13
    from .v13.simulation import evolve_moment_v13
    return {'available_actions': available_decisions_v13, 'perceive': perceive_v13,
            'prepare_decisions': prepare_decisions_v13, 'scenario': generate_scenario_v13,
            'evolve_moment': evolve_moment_v13, 'has_eligible_actor': has_eligible_actor_v13,
            'apply_announcement': apply_announcement_v4,
            'build_relationship_update_requests': build_relationship_update_requests,
            'validate_weight_update': validate_weight_update,
            'simulation_version': SIMULATION_VERSION,
            'context_semantics_version': CONTEXT_SEMANTICS_VERSION,
            'decision_context_mode': DECISION_CONTEXT_MODE}

def _version_14():
    from .v14.intentions import available_decisions_v14
    from .v4.interruptions import apply_announcement_v4
    from .v14.person_state import CONTEXT_SEMANTICS_VERSION, DECISION_CONTEXT_MODE, SIMULATION_VERSION
    from .v14.perception import perceive_v14
    from .v14.relationships import build_relationship_update_requests, validate_weight_update
    from .v14.scenario import generate_scenario_v14
    from .v14.scheduler import prepare_decisions_v14, has_eligible_actor_v14
    from .v14.simulation import evolve_moment_v14
    return {'available_actions': available_decisions_v14, 'perceive': perceive_v14,
            'prepare_decisions': prepare_decisions_v14, 'scenario': generate_scenario_v14,
            'evolve_moment': evolve_moment_v14, 'has_eligible_actor': has_eligible_actor_v14,
            'apply_announcement': apply_announcement_v4,
            'build_relationship_update_requests': build_relationship_update_requests,
            'validate_weight_update': validate_weight_update,
            'simulation_version': SIMULATION_VERSION,
            'context_semantics_version': CONTEXT_SEMANTICS_VERSION,
            'decision_context_mode': DECISION_CONTEXT_MODE}


def _version_15():
    from .v15 import (available_decisions_v15, build_relationship_update_requests_v15,
                      evolve_moment_v15, generate_scenario_v15, has_eligible_actor_v15,
                      perceive_v15, prepare_decisions_v15, validate_weight_update_v15)
    from .v14.person_state import CONTEXT_SEMANTICS_VERSION, DECISION_CONTEXT_MODE
    from .v15 import SIMULATION_VERSION
    return {'available_actions': available_decisions_v15, 'perceive': perceive_v15,
            'prepare_decisions': prepare_decisions_v15, 'scenario': generate_scenario_v15,
            'evolve_moment': evolve_moment_v15, 'has_eligible_actor': has_eligible_actor_v15,
            'apply_announcement': _version_14()['apply_announcement'],
            'build_relationship_update_requests': build_relationship_update_requests_v15,
            'validate_weight_update': validate_weight_update_v15,
            'simulation_version': SIMULATION_VERSION,
            'context_semantics_version': CONTEXT_SEMANTICS_VERSION,
            'decision_context_mode': DECISION_CONTEXT_MODE}


def _version_17():
    from .v17_contract import CONTEXT_SEMANTICS_VERSION, SIMULATION_VERSION
    from .v17 import (available_decisions_v17,
                      build_relationship_update_requests_v17, evolve_moment_v17,
                      generate_scenario_v17, has_eligible_actor_v17, perceive_v17,
                      prepare_decisions_v17, validate_weight_update_v17)
    from .v14.person_state import DECISION_CONTEXT_MODE
    return {'available_actions': available_decisions_v17, 'perceive': perceive_v17,
            'prepare_decisions': prepare_decisions_v17, 'scenario': generate_scenario_v17,
            'evolve_moment': evolve_moment_v17, 'has_eligible_actor': has_eligible_actor_v17,
            'apply_announcement': _version_14()['apply_announcement'],
            'build_relationship_update_requests': build_relationship_update_requests_v17,
            'validate_weight_update': validate_weight_update_v17,
            'simulation_version': SIMULATION_VERSION,
            'context_semantics_version': CONTEXT_SEMANTICS_VERSION,
            'decision_context_mode': DECISION_CONTEXT_MODE}


def _version_18():
    from .v18_contract import CONTEXT_SEMANTICS_VERSION, SIMULATION_VERSION
    from .v18 import (available_decisions_v18,
                      build_relationship_update_requests_v18, evolve_moment_v18,
                      generate_scenario_v18, has_eligible_actor_v18, perceive_v18,
                      prepare_decisions_v18, validate_weight_update_v18)
    from .v14.person_state import DECISION_CONTEXT_MODE
    return {'available_actions': available_decisions_v18, 'perceive': perceive_v18,
            'prepare_decisions': prepare_decisions_v18, 'scenario': generate_scenario_v18,
            'evolve_moment': evolve_moment_v18, 'has_eligible_actor': has_eligible_actor_v18,
            'apply_announcement': _version_14()['apply_announcement'],
            'build_relationship_update_requests': build_relationship_update_requests_v18,
            'validate_weight_update': validate_weight_update_v18,
            'simulation_version': SIMULATION_VERSION,
            'context_semantics_version': CONTEXT_SEMANTICS_VERSION,
            'decision_context_mode': DECISION_CONTEXT_MODE}


from .v15 import SIMULATION_VERSION as VERSION_15
from .v17_contract import SIMULATION_VERSION as VERSION_17
from .v18_contract import SIMULATION_VERSION as CURRENT_SIMULATION_VERSION

VERSION_REGISTRY = {14: _version_14, VERSION_15: _version_15,
                    VERSION_17: _version_17,
                    CURRENT_SIMULATION_VERSION: _version_18}
SUPPORTED_SIMULATION_VERSIONS = tuple(VERSION_REGISTRY)


def _handler_for_version(version):
    if not isinstance(version, int) or isinstance(version, bool):
        raise ValueError(f'Unsupported snapshot version: {version}')
    if version not in VERSION_REGISTRY:
        raise ValueError(f'Unsupported snapshot version: {version}')
    try:
        return VERSION_REGISTRY[version]()
    except KeyError as error:
        raise ValueError(f'Unsupported snapshot version: {version}') from error


def functions_for_version(version):
    return _handler_for_version(version)


def scenario_for_version(version, seed):
    return _handler_for_version(version)['scenario'](seed)

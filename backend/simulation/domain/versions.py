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


def _version_11():
    from .v11.intentions import available_decisions_v11
    from .v4.interruptions import apply_announcement_v4
    from .v11.person_state import CONTEXT_SEMANTICS_VERSION, DECISION_CONTEXT_MODE, SIMULATION_VERSION
    from .v11.perception import perceive_v11
    from .v11.relationships import build_relationship_update_requests, validate_weight_update
    from .v11.scenario import generate_scenario_v11
    from .v11.scheduler import prepare_decisions_v11, has_eligible_actor_v11
    from .v11.simulation import evolve_moment_v11
    return {'available_actions': available_decisions_v11, 'perceive': perceive_v11,
            'prepare_decisions': prepare_decisions_v11, 'scenario': generate_scenario_v11,
            'evolve_moment': evolve_moment_v11, 'has_eligible_actor': has_eligible_actor_v11,
            'apply_announcement': apply_announcement_v4,
            'build_relationship_update_requests': build_relationship_update_requests,
            'validate_weight_update': validate_weight_update,
            'simulation_version': SIMULATION_VERSION,
            'context_semantics_version': CONTEXT_SEMANTICS_VERSION,
            'decision_context_mode': DECISION_CONTEXT_MODE}


VERSION_REGISTRY = {11: _version_11}
CURRENT_SIMULATION_VERSION = max(VERSION_REGISTRY)
SUPPORTED_SIMULATION_VERSIONS = tuple(VERSION_REGISTRY)


def _handler_for_version(version):
    if not isinstance(version, int) or isinstance(version, bool):
        raise ValueError(f'Unsupported snapshot version: {version}')
    if version != CURRENT_SIMULATION_VERSION:
        raise ValueError(f'Unsupported snapshot version: {version}')
    try:
        return VERSION_REGISTRY[version]()
    except KeyError as error:
        raise ValueError(f'Unsupported snapshot version: {version}') from error


def functions_for_version(version):
    return _handler_for_version(version)


def scenario_for_version(version, seed):
    return _handler_for_version(version)['scenario'](seed)

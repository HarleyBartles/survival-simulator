"""Resolve immutable scenario generators by recorded world version."""


def _version_5():
    from .v4.intentions import available_decisions_v4
    from .v4.rules import evolve_moment_v4
    from .v4.interruptions import apply_announcement_v4
    from .v5.person_state import CONTEXT_SEMANTICS_VERSION, DECISION_CONTEXT_MODE, SIMULATION_VERSION
    from .v5.perception import perceive_v5
    from .v5.scenario import generate_scenario_v5
    from .v5.scheduler import prepare_decisions_v5, has_eligible_actor_v5
    return {'available_actions': available_decisions_v4, 'perceive': perceive_v5,
            'prepare_decisions': prepare_decisions_v5, 'scenario': generate_scenario_v5,
            'evolve_moment': evolve_moment_v4, 'has_eligible_actor': has_eligible_actor_v5,
            'apply_announcement': apply_announcement_v4,
            'simulation_version': SIMULATION_VERSION,
            'context_semantics_version': CONTEXT_SEMANTICS_VERSION,
            'decision_context_mode': DECISION_CONTEXT_MODE}


VERSION_REGISTRY = {5: _version_5}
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

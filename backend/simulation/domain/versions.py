"""Resolve immutable scenario generators by recorded world version."""


def _version_1():
    from .v1.actions import available_actions
    from .v1.perception import perceive
    from .v1.actions import resolve_actions
    from .v1.scenario import generate_scenario_v1
    from .v1.scheduler import prepare_decisions
    from .v1.rules import advance_world
    from .v1.scheduler import action_duration
    return {'available_actions': available_actions, 'perceive': perceive,
            'prepare_decisions': prepare_decisions, 'scenario': generate_scenario_v1,
            'resolve_actions': resolve_actions, 'advance_world': advance_world,
            'action_duration': action_duration}


def _version_2():
    from .v2.intentions import available_decisions_v2
    from .v2.perception import perceive_v2
    from .v2.scenario import generate_scenario_v2
    from .v2.scheduler import prepare_decisions_v2
    from .v2.rules import evolve_moment_v2
    from .v2.scheduler import has_eligible_actor_v2
    from .v2.interruptions import apply_announcement_v2
    return {'available_actions': available_decisions_v2, 'perceive': perceive_v2,
            'prepare_decisions': prepare_decisions_v2, 'scenario': generate_scenario_v2,
            'evolve_moment': evolve_moment_v2, 'has_eligible_actor': has_eligible_actor_v2,
            'apply_announcement': apply_announcement_v2}


def _version_3():
    from .v3.intentions import available_decisions_v3
    from .v3.perception import perceive_v3
    from .v3.scenario import generate_scenario_v3
    from .v3.scheduler import prepare_decisions_v3
    from .v3.rules import evolve_moment_v3
    from .v3.scheduler import has_eligible_actor_v3
    from .v3.interruptions import apply_announcement_v3
    return {'available_actions': available_decisions_v3, 'perceive': perceive_v3,
            'prepare_decisions': prepare_decisions_v3, 'scenario': generate_scenario_v3,
            'evolve_moment': evolve_moment_v3, 'has_eligible_actor': has_eligible_actor_v3,
            'apply_announcement': apply_announcement_v3}


VERSION_REGISTRY = {1: _version_1, 2: _version_2, 3: _version_3}
CURRENT_SIMULATION_VERSION = max(VERSION_REGISTRY)
SUPPORTED_SIMULATION_VERSIONS = tuple(VERSION_REGISTRY)


def _handler_for_version(version):
    if not isinstance(version, int) or isinstance(version, bool):
        raise ValueError(f'Unsupported snapshot version: {version}')
    try:
        return VERSION_REGISTRY[version]()
    except KeyError as error:
        raise ValueError(f'Unsupported snapshot version: {version}') from error


def functions_for_version(version):
    return _handler_for_version(version)


def scenario_for_version(version, seed):
    return _handler_for_version(version)['scenario'](seed)

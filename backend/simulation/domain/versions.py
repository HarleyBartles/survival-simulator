"""Resolve immutable scenario generators by recorded world version."""


def functions_for_version(version):
    if not isinstance(version, int) or isinstance(version, bool):
        raise ValueError(f'Unsupported snapshot version: {version}')
    if version == 1:
        from .v1.actions import available_actions
        from .v1.perception import perceive
        from .v1.scheduler import prepare_decisions
        return {'available_actions': available_actions, 'perceive': perceive,
                'prepare_decisions': prepare_decisions}
    if version == 2:
        from .v2.intentions import available_decisions_v2
        from .v2.perception import perceive_v2
        from .v2.scheduler import prepare_decisions_v2
        return {'available_actions': available_decisions_v2, 'perceive': perceive_v2,
                'prepare_decisions': prepare_decisions_v2}
    raise ValueError(f'Unsupported snapshot version: {version}')


def scenario_for_version(version, seed):
    if not isinstance(version, int) or isinstance(version, bool):
        raise ValueError(f'Unsupported snapshot version: {version}')
    if version == 1:
        from .v1.scenario import generate_scenario_v1
        return generate_scenario_v1(seed)
    if version == 2:
        from .v2.scenario import generate_scenario_v2
        return generate_scenario_v2(seed)
    raise ValueError(f'Unsupported snapshot version: {version}')

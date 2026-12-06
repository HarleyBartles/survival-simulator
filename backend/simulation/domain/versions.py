"""Resolve immutable scenario generators by recorded world version."""


def scenario_for_version(version, seed):
    if version == 1:
        from .v1.scenario import generate_scenario_v1
        return generate_scenario_v1(seed)
    if version == 2:
        from .v2.scenario import generate_scenario_v2
        return generate_scenario_v2(seed)
    raise ValueError(f'Unsupported snapshot version: {version}')

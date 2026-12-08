"""Deterministic initial states for simulation timing evaluations."""

from copy import deepcopy

from simulation.domain.versions import scenario_for_version


SIMULATION_VERSION = 13
DEFAULT_SEED = 61308
DEFAULT_HORIZON_SECONDS = 2 * 60 * 60


def build_calm_hotel_scenario(seed=DEFAULT_SEED, horizon_seconds=DEFAULT_HORIZON_SECONDS):
    if not isinstance(horizon_seconds, int) or isinstance(horizon_seconds, bool) or horizon_seconds <= 0:
        raise ValueError('The timing evaluation horizon must be a positive integer number of seconds')
    state = deepcopy(scenario_for_version(SIMULATION_VERSION, seed))
    state['configuration']['duration_seconds'] = horizon_seconds
    return state

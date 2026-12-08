"""Deterministic initial states for simulation timing evaluations."""

from copy import deepcopy
from random import Random

from simulation.domain.versions import scenario_for_version
from simulation.domain.v4.schedule import schedule_event
from simulation.domain.v4.travel import start_leg


SIMULATION_VERSION = 13
DEFAULT_SEED = 61308
DEFAULT_HORIZON_SECONDS = 2 * 60 * 60


def build_calm_hotel_scenario(seed=DEFAULT_SEED, horizon_seconds=DEFAULT_HORIZON_SECONDS):
    if not isinstance(horizon_seconds, int) or isinstance(horizon_seconds, bool) or horizon_seconds <= 0:
        raise ValueError('The timing evaluation horizon must be a positive integer number of seconds')
    state = deepcopy(scenario_for_version(SIMULATION_VERSION, seed))
    state['configuration']['duration_seconds'] = horizon_seconds
    return state


def build_encounter_scenario(seed=DEFAULT_SEED, horizon_seconds=60,
                             turn_at=23, movement_end_at=27):
    """Build a two-person turning and movement encounter at close deadlines."""
    if not isinstance(horizon_seconds, int) or isinstance(horizon_seconds, bool) or horizon_seconds <= 0:
        raise ValueError('The timing evaluation horizon must be a positive integer number of seconds')
    if not (0 < turn_at < movement_end_at < horizon_seconds):
        raise ValueError('Encounter deadlines must be ordered inside the evaluation horizon')

    state = deepcopy(scenario_for_version(SIMULATION_VERSION, seed))
    turner_id, mover_id = 'person_1', 'person_2'
    turner = deepcopy(state['people'][turner_id])
    mover = deepcopy(state['people'][mover_id])
    state['people'] = {turner_id: turner, mover_id: mover}
    state['time'] = 0
    state['configuration']['duration_seconds'] = horizon_seconds
    state['schedule'] = []
    state['schedule_sequence'] = 0
    state['work_tasks'] = {}
    state['room_access_requests'] = {}
    state['room_access_grants'] = {}

    for person in (turner, mover):
        person['location'] = 'lobby'
        person['activity'] = None
        person['approach'] = None
        person['intention'] = {'kind': 'safety', 'status': 'active'}
        person['paused_intention'] = None
        person['next_decision_at'] = horizon_seconds
        person['decision_reasons'] = []
        person['pending_observations'] = []
        person['history'] = []
        person['relationships'] = []
        person['guardians'] = []
        person['dependents'] = []
        person['family_separations'] = {}
        person['family_id'] = None
        person['family_role'] = None
        person['temporary_care'] = None

    turner['health'] = 'healthy'
    turner['infection'] = {'status': 'bitten', 'turn_at': turn_at}
    mover['health'] = 'healthy'
    mover['infection'] = {'status': 'uninfected'}

    schedule_event(state, turn_at, 'turn', turner_id)
    state, _ = start_leg(state, mover_id, 'reception', 'normal', Random(seed),
                         route=['reception'], trust_group_route=True)
    state['people'][mover_id]['activity']['ends_at'] = movement_end_at
    return state

"""Seeded version-2 hotel setup and person-specific place knowledge."""

from copy import deepcopy

from .intentions import assign_initial_intentions
from .perception import known_places_for
from ..randomness import restore, snapshot
from ..v1.scenario import generate_scenario_v1


def generate_scenario_v2(seed):
    state = generate_scenario_v1(seed)
    state['version'] = 2
    state['configuration'].update({
        'travel_base_seconds': {'bedroom_edge': 20, 'corridor_stairs_edge': 60,
                                'lobby_stairs_edge': 45, 'public_edge': 20, 'outdoor_edge': 60},
        'travel_pace_percent': {'normal': 100, 'hurry': 75, 'cautious': 150},
        'travel_injured_percent': 150,
        'travel_fatigue_threshold': 100,
        'travel_fatigue_percent': 225,
        'repeat_wait_seconds': 900,
        'routine_step_seconds': 300,
    })
    rng = restore(state['random_state'])
    for person in state['people'].values():
        person['known_locations'] = known_places_for(state, person)
        known = set(person['known_locations'])
        person['known_connections'] = [
            {'from': edge['from'], 'to': edge['to']}
            for edge in state['connections']
            if edge['from'] in known and edge['to'] in known
        ]
        person['intention'] = None
        person['paused_intention'] = None
        person['approach'] = None
        person['activity'] = None
        person['attempts'] = []
    assign_initial_intentions(state, rng)
    state['random_state'] = snapshot(rng)
    return deepcopy(state)

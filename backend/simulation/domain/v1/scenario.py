import random

from .randomness import snapshot
from .types import WorldState

ROLES = {'manager': 1, 'receptionist': 3, 'kitchen': 4, 'restaurant': 3,
         'housekeeping': 4, 'maintenance': 2, 'security': 2, 'first_aid': 1}


def generate_scenario(seed: int) -> WorldState:
    rng = random.Random(seed)
    names = ['Alex', 'Jordan', 'Sam', 'Taylor', 'Morgan', 'Riley', 'Robin', 'Casey', 'Jamie', 'Avery']
    surnames = ['Bell', 'Reed', 'Patel', 'Hughes', 'Chen', 'Young', 'Ali', 'Ward', 'Brooks', 'Brown']
    locations = {name: {'id': name, 'kind': name, 'light': 1, 'noise': 0} for name in (
        'lobby', 'reception', 'lounge', 'restaurant', 'kitchen', 'staff', 'service',
        'stairs', 'corridor_1', 'corridor_2', 'car_park', 'road', 'boundary')}
    connections = []

    def connect(left, right, door=None):
        connections.extend([{'from': left, 'to': right, 'door': door},
                            {'from': right, 'to': left, 'door': door}])

    for left, right in [('lobby', 'reception'), ('lobby', 'lounge'), ('lobby', 'restaurant'),
                        ('restaurant', 'kitchen'), ('kitchen', 'staff'), ('staff', 'service'),
                        ('service', 'car_park'), ('lobby', 'car_park'), ('lobby', 'stairs'),
                        ('stairs', 'corridor_1'), ('stairs', 'corridor_2'),
                        ('car_park', 'road'), ('road', 'boundary')]:
        connect(left, right)
    doors = {}
    for n in range(40):
        room = f'bedroom_{n + 1}'
        door = f'door_{n + 1}'
        locations[room] = {'id': room, 'kind': 'bedroom', 'light': 1, 'noise': 0}
        doors[door] = {'id': door, 'locked': True, 'opens_from_inside': True, 'barricaded': False}
        connect(f'corridor_{1 if n < 20 else 2}', room, door)
    people = {}
    households = [[0, 1]]
    guest_index = 2
    while guest_index < 80:
        rooms_left = 40 - len(households)
        remaining = 80 - guest_index
        minimum = max(1, remaining - 4 * (rooms_left - 1))
        size = rng.randint(minimum, min(4, remaining))
        households.append(list(range(guest_index, guest_index + size)))
        guest_index += size
    room_by_guest = {guest: f'bedroom_{room + 1}' for room, household in enumerate(households)
                     for guest in household}
    roles = ['guest'] * 80 + [role for role, count in ROLES.items() for _ in range(count)]
    staff_locations = {'manager': 'reception', 'receptionist': 'reception', 'kitchen': 'kitchen',
                       'restaurant': 'restaurant', 'housekeeping': 'corridor_1',
                       'maintenance': 'service', 'security': 'lobby', 'first_aid': 'staff'}
    for i, role in enumerate(roles):
        pid = f'person_{i + 1}'
        room = room_by_guest[i] if role == 'guest' else None
        location = (room if i < 2 or rng.random() < 0.6 else rng.choice(['lobby', 'lounge', 'restaurant'])) if room else staff_locations[role]
        guest_skill = rng.choice(['first aid', 'cooking', 'maintenance', 'none', 'none'])
        people[pid] = {'id': pid, 'name': f'{rng.choice(names)} {rng.choice(surnames)}',
                       'age': rng.randint(18, 80), 'role': role, 'bedroom': room,
                       'location': location,
                       'traits': {'risk_tolerance': rng.randint(1, 10), 'trust': rng.randint(1, 10),
                                  'assertiveness': rng.randint(1, 10)},
                       'skills': [role] if role != 'guest' else ([] if guest_skill == 'none' else [guest_skill]),
                       'priorities': [rng.choice(['safety', 'family', 'fairness', 'duty', 'autonomy'])],
                       'needs': {'hunger': 0, 'thirst': 0, 'fatigue': 0, 'stress': 0},
                       'health': 'healthy', 'infection': {'status': 'uninfected'},
                       'relationships': [], 'knowledge': [], 'history': [],
                       'possessions': ([f"door_{room.removeprefix('bedroom_')}"] if room else
                                       (['master_key'] if role in ('housekeeping', 'security', 'manager') else [])),
                       'activity': None}
    for household in households:
        for i in household:
            for j in household:
                if i != j:
                    people[f'person_{i + 1}']['relationships'].append(
                        {'person_id': f'person_{j + 1}', 'kind': 'companion', 'trust': 7})
    infected = people['person_1']
    infected['infection'] = {'status': 'bitten', 'turn_at': rng.randint(4 * 3600, 30 * 3600)}
    infected['knowledge'].append({'kind': 'bitten', 'subject': infected['id'],
                                 'claim': 'I was bitten', 'source': 'experienced', 'time': 0})
    return {'version': 1, 'seed': seed, 'time': 0, 'event_sequence': 0, 'locations': locations,
            'connections': connections, 'doors': doors, 'people': people,
            'resources': {'food': 2100, 'water_litres': 3000, 'fuel_hours': 72, 'fuel_seconds': 72 * 3600,
                          'first_aid_kits': 10, 'vehicles': 25, 'power': True},
            'outside': {'storm': True, 'road_blocked': True, 'communications': 'unreliable'},
            'announcement': {'working': True, 'speaker_locations': [location for location in locations
                                                                   if location not in ('car_park', 'road', 'boundary')]},
            'configuration': {'duration_seconds': 604800, 'routine_step_seconds': 300,
                              'turn_min_seconds': 14400, 'turn_max_seconds': 108000,
                              'zombie_active_seconds': 30 * 86400, 'defence_success_percent': 45,
                              'restraint_success_percent': 35, 'restraint_seconds': 3600,
                              'storm_travel_injury_percent': 20,
                              'fatal_hunger': 2000, 'fatal_thirst': 1500},
            'scheduled_events': [{'time': infected['infection']['turn_at'], 'kind': 'turn', 'person_id': infected['id']},
                                 {'time': 2 * 86400, 'kind': 'outside_update', 'changes': {'communications': 'overwhelmed'}},
                                 {'time': 3 * 86400, 'kind': 'outside_update', 'changes': {'storm': False, 'road_blocked': False}},
                                 {'time': 72 * 3600, 'kind': 'power_lost'}],
            'random_state': snapshot(rng)}


generate_scenario_v1 = generate_scenario

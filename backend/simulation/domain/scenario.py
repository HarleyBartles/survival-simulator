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
    roles = ['guest'] * 80 + [role for role, count in ROLES.items() for _ in range(count)]
    staff_locations = {'manager': 'reception', 'receptionist': 'reception', 'kitchen': 'kitchen',
                       'restaurant': 'restaurant', 'housekeeping': 'corridor_1',
                       'maintenance': 'service', 'security': 'lobby', 'first_aid': 'staff'}
    for i, role in enumerate(roles):
        pid = f'person_{i + 1}'
        room = f'bedroom_{i // 2 + 1}' if role == 'guest' else None
        people[pid] = {'id': pid, 'name': f'{rng.choice(names)} {rng.choice(surnames)}',
                       'age': rng.randint(18, 80), 'role': role, 'bedroom': room,
                       'location': room if role == 'guest' else staff_locations[role],
                       'traits': {'risk_tolerance': rng.randint(1, 10), 'trust': rng.randint(1, 10),
                                  'assertiveness': rng.randint(1, 10)},
                       'skills': [role] if role != 'guest' else [], 'priorities': ['safety'],
                       'needs': {'hunger': 0, 'thirst': 0, 'fatigue': 0, 'stress': 0},
                       'health': 'healthy', 'infection': {'status': 'uninfected'},
                       'relationships': [], 'knowledge': [], 'history': [], 'possessions': [],
                       'activity': None}
    for i in range(0, 80, 2):
        a, b = people[f'person_{i + 1}'], people[f'person_{i + 2}']
        a['relationships'].append({'person_id': b['id'], 'kind': 'companion', 'trust': 7})
        b['relationships'].append({'person_id': a['id'], 'kind': 'companion', 'trust': 7})
    infected = people['person_1']
    infected['infection'] = {'status': 'bitten', 'turn_at': rng.randint(4 * 3600, 30 * 3600)}
    return {'version': 1, 'seed': seed, 'time': 0, 'locations': locations,
            'connections': connections, 'doors': doors, 'people': people,
            'resources': {'food': 2100, 'water_litres': 3000, 'fuel_hours': 72,
                          'first_aid_kits': 10, 'vehicles': 25, 'power': True},
            'outside': {'storm': True, 'road_blocked': True, 'communications': 'unreliable'},
            'configuration': {'duration_seconds': 604800, 'routine_step_seconds': 300,
                              'turn_min_seconds': 14400, 'turn_max_seconds': 108000},
            'scheduled_events': [{'time': infected['infection']['turn_at'], 'kind': 'turn', 'person_id': infected['id']}],
            'random_state': snapshot(rng)}

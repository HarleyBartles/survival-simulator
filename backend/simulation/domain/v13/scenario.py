"""Seeded initial state for location offerings and leisure pressure."""

from copy import deepcopy
from random import Random

from ..v12.scenario import generate_scenario_v12
from .offerings import location_offerings
from .person_state import CONTEXT_SEMANTICS_VERSION
from .tasks import scheduled_housekeeping_tasks


def generate_scenario_v13(seed):
    state = generate_scenario_v12(seed)
    state['version'] = 13
    state['configuration']['context_semantics_version'] = CONTEXT_SEMANTICS_VERSION
    state['configuration']['intention_review_seconds'] = 300
    state['work_tasks'] = scheduled_housekeeping_tasks(state)
    for person in state['people'].values():
        if person.get('role') == 'housekeeping':
            intention = person.get('intention') or {}
            intention.update({'kind': 'duty', 'target': None,
                              'reason': 'Complete scheduled room-cleaning duties'})
            person['intention'] = intention
    state['configuration']['need_rates_per_hour'] = {
        'hunger': 60, 'thirst': 35, 'fatigue': 5, 'recreation': 3}
    state['configuration'].update({
        'motion_observation_base_salience': 1.0,
        'motion_relevant_salience_multiplier': 3.0,
        'motion_active_attention_fraction': 0.5,
    })
    state['configuration']['urgent_need_thresholds']['recreation'] = 30
    rooms = sorted(room_id for room_id, location in state['locations'].items()
                   if location.get('kind') == 'bedroom')
    state['location_offerings'] = location_offerings(rooms)
    for location_id, amenities in {
            'restaurant': ['meal_service', 'water_service'],
            'lounge': ['water_service', 'television', 'games'],
            'staff': ['staff_seating']}.items():
        state['locations'][location_id]['amenities'] = amenities
    for room_id in rooms:
        state['locations'][room_id]['amenities'] = ['bed', 'books']

    public = [item for item in state['location_offerings'] if item['access'] == 'public']
    by_location = {}
    for offering in state['location_offerings']:
        by_location.setdefault(offering['location_id'], []).append(offering)
    # Needs are a second deterministic stream so adding their draws cannot
    # perturb the scenario's established relationships, rooms or later events.
    rng = Random(seed ^ 0x6B0FF3)
    for person in state['people'].values():
        person['needs'].update({
            'hunger': rng.randint(200, 450), 'thirst': rng.randint(100, 300),
            'fatigue': rng.randint(0, 15), 'recreation': rng.randint(0, 10),
        })
        known = [(item, 'hotel_orientation') for item in public]
        if person.get('role') == 'guest' and person.get('bedroom'):
            known.extend((item, 'assigned_room') for item in by_location[person['bedroom']])
        if person.get('role') != 'guest':
            known.extend((item, 'staff_orientation') for item in by_location['staff'])
        person['known_offerings'] = [
            {'offering_id': item['id'], 'source': source, 'observed_at': 0}
            for item, source in known
        ]
        person['offering_observations'] = {}
    return deepcopy(state)

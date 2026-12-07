"""Seeded initial state for the current event-driven hotel simulation."""

from copy import deepcopy

from ..v2.scenario import generate_scenario_v2
from ..randomness import restore, snapshot


def generate_scenario_v4(seed):
    state = generate_scenario_v2(seed)
    state['version'] = 4
    state['configuration']['start_time_seconds'] = 18 * 60 * 60
    rng = restore(state['random_state'])
    state['configuration'].update({
        'rest_seconds': 3600,
        'eating_seconds': 1200,
        'downtime_seconds': 600,
        'interaction_seconds': 30,
        'same_time_boundary_limit': 100,
        'wait_review_base_seconds': {'person': 600, 'information': 1200, 'safety': 3600},
        'concern_severity': {'missing_companion': 3, 'local_threat': 3, 'important_information': 1},
    })
    legacy = state.pop('scheduled_events')
    state['schedule'] = []
    state['schedule_sequence'] = 0
    from .schedule import schedule_event
    for event in legacy:
        subject = event.get('person_id')
        payload = {key: value for key, value in event.items() if key not in ('time', 'kind', 'person_id')}
        schedule_event(state, event['time'], event['kind'], subject, payload)
    for person in state['people'].values():
        person['traits']['patience'] = rng.randint(1, 10)
        person['traits']['composure'] = rng.randint(1, 10)
        person['panic'] = 0
        person['panic_fixed'] = 0
        person['panic_remainder'] = 0
        person['panic_recovery_remainder'] = 0
        person['concerns'] = []
        if person.get('intention', {}).get('kind') == 'companionship' and not person.get('intention', {}).get('target'):
            replacement = rng.choice(('rest', 'food_water', 'road_information', 'safety'))
            person['intention'].update({
                'kind': replacement,
                'reason': {'rest': 'Tired from travel and the storm delay',
                           'food_water': 'Get something to eat or drink',
                           'road_information': 'Find out whether the road is open',
                           'safety': 'Feel secure while the storm passes'}[replacement],
            })
        person['next_decision_at'] = state['time']
        person['decision_reasons'] = ['initial_approach']
    state['random_state'] = snapshot(rng)
    return deepcopy(state)

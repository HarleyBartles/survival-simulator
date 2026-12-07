"""Seeded initial state for the current event-driven hotel simulation."""

from copy import deepcopy

from ..v2.scenario import generate_scenario_v2


def generate_scenario_v3(seed):
    state = generate_scenario_v2(seed)
    state['version'] = 3
    state['configuration'].update({
        'rest_seconds': 3600,
        'eating_seconds': 1200,
        'downtime_seconds': 600,
        'interaction_seconds': 30,
        'same_time_boundary_limit': 100,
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
        person['next_decision_at'] = state['time']
        person['decision_reasons'] = ['initial_approach']
    return deepcopy(state)

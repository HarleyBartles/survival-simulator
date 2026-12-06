"""Build decision requests for people whose activities or circumstances changed."""

from .actions import available_actions
from .perception import perceive


def prepare_decisions(state):
    requests = []
    for person_id, person in state['people'].items():
        if person.get('next_decision_at', 0) > state['time']:
            continue
        options = available_actions(state, person_id)
        if options:
            requests.append({'person_id': person_id, 'moment': state['time'],
                             'context': perceive(state, person_id), 'options': options})
    return requests


def action_duration(action):
    if action in ('stay', 'rest'):
        return 3600
    if action == 'observe' or action.startswith('infer:'):
        return 900
    return 300

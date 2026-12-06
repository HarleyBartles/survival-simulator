"""Prepare one frozen, person-specific version-2 decision barrier."""

from .intentions import available_decisions_v2
from .perception import perceive_v2


def prepare_decisions_v2(state):
    requests = []
    for person_id, person in state['people'].items():
        interrupted = bool(person.get('pending_observations'))
        if person.get('next_decision_at', 0) > state['time'] and not interrupted:
            continue
        activity = person.get('activity') or {}
        if activity.get('status') == 'travelling' and not interrupted:
            continue
        if (activity.get('kind') in ('wait', 'rest') and activity.get('ends_at', 0) > state['time']
                and not interrupted):
            continue
        options = available_decisions_v2(state, person_id)
        if options:
            requests.append({'person_id': person_id, 'moment': state['time'],
                             'context': perceive_v2(state, person_id), 'options': options})
    return requests


def has_eligible_actor_v2(state):
    return any(not person.get('escaped') and person['health'] != 'dead'
               and person['infection']['status'] not in ('turned', 'inactive')
               for person in state['people'].values())

"""Deterministic person-specific concerns and panic accumulation."""

from copy import deepcopy


THREAT_OBSERVATIONS = {'turned', 'bitten', 'zombie_moved', 'died'}


def sync_concerns(state, person_ids=None):
    people = (state['people'].values() if person_ids is None
              else (state['people'][person_id] for person_id in person_ids))
    for person in people:
        active = {item['id']: item for item in person.setdefault('concerns', [])
                  if item.get('status') == 'active'}
        for observation in person.get('pending_observations', []):
            kind = observation.get('kind')
            if kind == 'travel_started':
                traveler = next(iter(observation.get('actors', [])), None)
                expected = any(item.get('kind') == 'companion_expectation'
                               and item.get('person_id') == traveler
                               and item.get('place') == person['location']
                               for item in person.get('knowledge', []))
                relation = any(item.get('person_id') == traveler and item.get('kind') == 'companion'
                               for item in person.get('relationships', []))
                concern_id = f"missing_companion:{traveler}"
                if expected and relation and concern_id not in active:
                    concern = {'id': concern_id, 'kind': 'missing_companion', 'subject': traveler,
                               'reason': 'A companion was expected here and was observed leaving',
                               'started_at': observation['time'], 'status': 'active',
                               'evidence': [observation['event_id']]}
                    person['concerns'].append(concern)
                    active[concern_id] = concern
            elif kind == 'person_arrived':
                arrived = next(iter(observation.get('actors', [])), None)
                concern_id = f"missing_companion:{arrived}"
                concern = active.get(concern_id)
                if concern:
                    concern.update({'status': 'resolved', 'resolved_at': observation['time'],
                                    'resolution': 'The companion was personally observed arriving',
                                    'evidence': [*concern.get('evidence', []), observation['event_id']]})
                    active.pop(concern_id, None)
            elif kind in ('attacker_stopped', 'attacker_restrained'):
                subject = observation.get('target')
                for concern in list(active.values()):
                    if concern.get('kind') == 'local_threat' and concern.get('subject') == subject:
                        concern.update({'status': 'resolved', 'resolved_at': observation['time'],
                                        'resolution': 'The observed threat was stopped',
                                        'evidence': [*concern.get('evidence', []), observation['event_id']]})
                        active.pop(concern['id'], None)
            elif kind in THREAT_OBSERVATIONS:
                subject = observation.get('target') or next(iter(observation.get('actors', [])), None)
                concern_id = f"local_threat:{subject}"
                if concern_id not in active:
                    concern = {'id': concern_id, 'kind': 'local_threat', 'subject': subject,
                               'reason': 'A threat was personally observed and its cause is not yet understood',
                               'started_at': observation['time'], 'status': 'active',
                               'evidence': [observation['event_id']]}
                    person['concerns'].append(concern)
                    active[concern_id] = concern
        intention = person.get('intention') or {}
        if intention.get('kind') == 'road_information' and intention.get('status') == 'active':
            concern_id = f"important_information:{intention.get('id')}"
            answered = any(item.get('topic') == 'road' for item in person.get('knowledge', []))
            existing = next((item for item in person['concerns'] if item.get('id') == concern_id), None)
            if answered and existing and existing.get('status') == 'active':
                existing.update({'status': 'resolved', 'resolved_at': state['time'],
                                 'resolution': 'Relevant road information was received'})
            elif not answered and concern_id not in active:
                concern = {'id': concern_id, 'kind': 'important_information', 'subject': 'road',
                           'reason': 'The person is seeking road information and has no relevant answer',
                           'started_at': state['time'], 'status': 'active', 'evidence': []}
                person['concerns'].append(concern)
                active[concern_id] = concern


def advance_pressure(state, elapsed_seconds):
    """Accrue fixed-point panic. This function never schedules a decision."""
    if not isinstance(elapsed_seconds, int) or elapsed_seconds < 0:
        raise ValueError('Pressure elapsed time must be a nonnegative integer')
    if elapsed_seconds == 0:
        return state
    sync_concerns(state)
    severities = state['configuration']['concern_severity']
    for person in state['people'].values():
        if person.get('escaped') or person['health'] == 'dead':
            continue
        severity = sum(severities.get(item['kind'], 0) for item in person.get('concerns', [])
                       if item.get('status') == 'active')
        composure = person.get('traits', {}).get('composure', 5)
        if severity:
            rate = min(200, severity * (11 - composure))
            numerator = rate * elapsed_seconds + person.get('panic_remainder', 0)
            change, person['panic_remainder'] = divmod(numerator, 60)
            person['panic_fixed'] = min(10000, person.get('panic_fixed', 0) + change)
        else:
            numerator = elapsed_seconds + person.get('panic_recovery_remainder', 0)
            change, person['panic_recovery_remainder'] = divmod(numerator, 6)
            person['panic_fixed'] = max(0, person.get('panic_fixed', 0) - change)
        if person['panic_fixed'] in (0, 10000):
            person['panic_remainder'] = 0
            person['panic_recovery_remainder'] = 0
        person['panic'] = person['panic_fixed'] / 100
    return state

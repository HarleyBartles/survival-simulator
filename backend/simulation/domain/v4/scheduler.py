"""Prepare person-specific decisions only at meaningful decision boundaries."""

from .intentions import available_decisions_v4
from .perception import perceive_v4


def _reasons_for(person, state):
    reasons = list(person.get('decision_reasons', []))
    observations = person.get('pending_observations', [])
    for observation in observations:
        kind = observation.get('kind', 'new_observation')
        reason = 'urgent_need' if kind == 'urgent_need' else 'announcement' if kind == 'announcement' else 'perceived_event'
        if reason not in reasons:
            reasons.append(reason)
    activity = person.get('activity') or {}
    if activity and activity.get('ends_at', state['time'] + 1) <= state['time']:
        reasons.append('wait_review' if activity.get('kind') == 'wait' else 'activity_completed')
    if person.get('last_approach_result') and person.get('next_decision_at', 0) <= state['time']:
        reasons.append('approach_outcome')
    if not person.get('intention') and person.get('next_decision_at', 0) <= state['time']:
        reasons.append('choose_intention')
    if person.get('next_decision_at', 0) <= state['time'] and not reasons:
        reasons.append('pursue_intention')
    return list(dict.fromkeys(reasons))


def eligible_options_v4(state, person_id, *, options_for=available_decisions_v4):
    person = state['people'][person_id]
    interrupted = bool(person.get('pending_observations'))
    if person.get('next_decision_at', 0) > state['time'] and not interrupted:
        return None
    activity = person.get('activity') or {}
    if activity.get('status') == 'travelling' and not interrupted:
        return None
    if (activity.get('kind') in ('wait', 'rest') and activity.get('ends_at', 0) > state['time']
            and not interrupted):
        return None
    options = options_for(state, person_id)
    return options if options else None


def has_due_decision_v4(state, *, options_for=available_decisions_v4):
    return any(eligible_options_v4(state, person_id, options_for=options_for) is not None
               for person_id in state['people'])


def prepare_decisions_v4(state, *, options_for=available_decisions_v4, person_ids=None):
    from .pressure import sync_concerns
    sync_concerns(state, person_ids)
    requests = []
    selected_people = (state['people'].items() if person_ids is None
                       else ((person_id, state['people'][person_id]) for person_id in person_ids))
    for person_id, person in selected_people:
        options = eligible_options_v4(state, person_id, options_for=options_for)
        if options is None:
            continue
        person['decision_reasons'] = _reasons_for(person, state)
        requests.append({'person_id': person_id, 'moment': state['time'],
                         'decision_context_mode': 'jev_score_v1',
                         'context': perceive_v4(state, person_id), 'options': options})
    return requests


def prepare_decisions_v2(state):
    return prepare_decisions_v4(state)


def has_eligible_actor_v4(state):
    return any(not person.get('escaped') and person['health'] != 'dead'
               and person['infection']['status'] not in ('turned', 'inactive')
               for person in state['people'].values())

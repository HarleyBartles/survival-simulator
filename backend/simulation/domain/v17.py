"""Version-seventeen adapter for the hotel bootstrap and grounded choices."""

from contextlib import contextmanager
from copy import deepcopy

from .v14.intentions import available_decisions_v14
from .v14.perception import perceive_v14
from .v14.relationships import build_relationship_update_requests, validate_weight_update
from .v14.scheduler import has_eligible_actor_v14, prepare_decisions_v14
from .v14.simulation import evolve_moment_v14
from .v17_contract import CONTEXT_SEMANTICS_VERSION, SIMULATION_VERSION
from .v17_bootstrap import generate_bootstrap_scenario


@contextmanager
def _v14_state(state):
    original = state['version']
    original_semantics = state['configuration'].get('context_semantics_version')
    state['version'] = 14
    state['configuration']['context_semantics_version'] = 'hotel-person-state-v14'
    try:
        yield state
    finally:
        state['version'] = original
        state['configuration']['context_semantics_version'] = original_semantics


def generate_scenario_v17(seed):
    return generate_bootstrap_scenario(seed)


def available_decisions_v17(state, person_id):
    with _v14_state(state):
        options = available_decisions_v14(state, person_id)
    person = state['people'][person_id]
    has_perceived_danger = any(
        concern.get('status') == 'active' and concern.get('kind') == 'local_threat'
        for concern in person.get('concerns', [])) or any(
            observation.get('kind') in ('bitten', 'turned', 'zombie_moved', 'died')
            for observation in person.get('pending_observations', []))
    if has_perceived_danger:
        danger_filtered = options
    else:
        danger_filtered = [
            option for option in options
            if option.get('id') != 'hide'
            and option.get('id') != 'wait:safety:place'
            and not (option.get('kind') == 'intention_change'
                     and option.get('intention_kind') == 'safety')
        ]
    offerings = {item['id']: item for item in state.get('location_offerings', [])}
    meal_threshold = min((item['need_thresholds'].get('hunger', 0)
                          for item in offerings.values()
                          if item.get('purpose') == 'hunger'), default=0)
    rest_threshold = min((item['need_thresholds'].get('fatigue', 0)
                          for item in offerings.values()
                          if item.get('purpose') == 'rest'), default=0)
    needs = person.get('needs', {})
    eligible = [option for option in danger_filtered
                if not (option.get('kind') == 'intention_change'
                        and ((option.get('intention_kind') == 'food_water'
                              and needs.get('hunger', 0) < meal_threshold)
                             or (option.get('intention_kind') == 'rest'
                                 and needs.get('fatigue', 0) < rest_threshold)))]
    if person.get('intention') and person['intention'].get('status') == 'active':
        return eligible

    offering_map = {item['id']: item for item in state.get('location_offerings', [])}
    combined = []
    paired_activity_ids = set()
    paired_intentions = set()
    for option in eligible:
        if option.get('kind') not in ('offering_use', 'offering_travel'):
            continue
        offering = offering_map.get(option.get('offering_id'))
        if not offering:
            continue
        intention_kind = {'hunger': 'food_water', 'thirst': 'food_water',
                          'rest': 'rest'}.get(offering.get('purpose'))
        if intention_kind is None:
            continue
        combined.append({
            **deepcopy(option),
            'id': f"intention_activity:{intention_kind}:{offering['id']}",
            'kind': 'intention_activity',
            'label': f"{option['label']} to {intention_kind.replace('_', ' ')}",
            'intention_kind': intention_kind,
            'activity_option_id': option['id'],
            'purpose': offering.get('purpose'),
        })
        paired_activity_ids.add(option['id'])
        paired_intentions.add(intention_kind)
    eligible = [option for option in eligible
                if option.get('id') not in paired_activity_ids
                and not (option.get('kind') == 'intention_change'
                         and option.get('intention_kind') in paired_intentions)]
    return [*eligible, *combined]


def perceive_v17(state, person_id, options=None):
    with _v14_state(state):
        context = perceive_v14(state, person_id, options)
    person = state['people'][person_id]
    context['person']['conditions'] = [
        {'kind': condition['kind'], 'started_at': condition.get('started_at'),
         'clock_domain': condition.get('clock_domain')}
        for condition in person.get('conditions', [])
        if condition.get('kind') == 'wet'
    ]
    context['clock']['bootstrap_time_seconds'] = state['bootstrap']['handoff_time']
    context['clock']['bootstrap_clock_domain'] = state['bootstrap']['clock_domain']
    for item in context.get('history', []):
        if item.get('provenance') == 'bootstrap':
            item['clock_domain'] = state['bootstrap']['clock_domain']
    if person.get('role') != 'guest':
        context['person']['shift'] = deepcopy(person.get('shift'))
        context['person']['duty_status'] = person.get('duty_status')
    contract = context.get('decision_contract')
    if isinstance(contract, dict):
        contract['id'] = CONTEXT_SEMANTICS_VERSION
        contract['simulation_version'] = SIMULATION_VERSION
        contract['fields']['person.conditions.wet'] = {
            'type': 'condition flag',
            'effect': 'increases physical discomfort without creating a separate need or forcing an action',
            'started_at_unit': 'day-one seconds since midnight before live start',
        }
        contract['fields']['history[].provenance'] = {
            'values': ['generated_background', 'generated_baseline', 'bootstrap', 'simulation'],
            'effect': 'distinguishes generated background, initial baseline facts, simulated pre-start history, and live simulation events',
        }
        contract['fields']['history[].clock_domain'] = {
            'value': 'day_one_seconds_before_live_start',
            'effect': 'bootstrap history times use day-one seconds since midnight, not live elapsed seconds',
        }
        contract['fields']['clock'] = {
            'elapsed_seconds': 'live simulation elapsed seconds from the 18:00 handoff',
            'bootstrap_time_seconds': 'day-one seconds since midnight represented by this live state',
        }
        contract['fields']['person.shift'] = {
            'type': 'staff shift record',
            'time_unit': 'live elapsed seconds from 18:00',
            'effect': 'describes this staff member shift timing and status',
        }
        contract['fields']['person.duty_status'] = {
            'values': ['on_shift', 'off_shift', 'scheduled'],
            'effect': 'describes this staff member duty status; it does not force an action',
        }
    return context


def prepare_decisions_v17(state, person_ids=None):
    with _v14_state(state):
        requests = prepare_decisions_v14(state, person_ids)
    for request in requests:
        request['options'] = available_decisions_v17(state, request['person_id'])
        request['context'] = perceive_v17(state, request['person_id'], request['options'])
        request['simulation_version'] = SIMULATION_VERSION
        request['context_semantics_version'] = CONTEXT_SEMANTICS_VERSION
        contract = (request.get('context') or {}).get('decision_contract')
        if isinstance(contract, dict):
            contract['id'] = CONTEXT_SEMANTICS_VERSION
            contract['simulation_version'] = SIMULATION_VERSION
    return requests


def has_eligible_actor_v17(state):
    with _v14_state(state):
        return has_eligible_actor_v14(state)


def evolve_moment_v17(snapshot, decisions, *, work_delta=None,
                      additional_options_for=None, resolve_additional_option=None,
                      complete_role_duty_fn=None, decision_options_for=None):
    working = deepcopy(snapshot)
    from types import SimpleNamespace
    translated = []
    selected_choices = {}
    for decision in decisions:
        selected_id = (decision.answer or {}).get('option_id')
        choice = next((option for option in (decision.request or {}).get('options', [])
                       if option.get('id') == selected_id
                       and option.get('kind') == 'intention_activity'), None)
        if not choice:
            translated.append(decision)
            continue
        person = working['people'][decision.request['person_id']]
        intention_kind = choice['intention_kind']
        person['intention'] = {
            'id': f"intent-{person['id']}-{working['time']}-initial",
            'kind': intention_kind, 'target': None, 'status': 'active',
            'started_at': working['time'],
            'reason': f"Pursue {intention_kind.replace('_', ' ')} by {choice.get('purpose', 'an available activity')}",
        }
        selected_choices[decision.request_id] = selected_id
        answer = deepcopy(decision.answer)
        answer['option_id'] = choice['activity_option_id']
        translated.append(SimpleNamespace(request_id=decision.request_id,
                                           request=decision.request, answer=answer))
    with _v14_state(working):
        state, events = evolve_moment_v14(
            working, translated, work_delta=work_delta,
            record_decision_provenance=True,
            additional_options_for=additional_options_for,
            decision_options_for=decision_options_for,
            resolve_additional_option=resolve_additional_option,
            complete_role_duty_fn=complete_role_duty_fn)
    for event in events:
        data = event.get('data') or {}
        request_id = data.get('decision_request_id')
        if request_id in selected_choices:
            data['decision_option_id'] = selected_choices[request_id]
            data['intention_id'] = state['people'][event['actors'][0]]['intention']['id']
            event['data'] = data
    state['version'] = SIMULATION_VERSION
    state['configuration']['context_semantics_version'] = CONTEXT_SEMANTICS_VERSION
    return state, events


def build_relationship_update_requests_v17(snapshot, resolved_state, decisions, events):
    with _v14_state(snapshot), _v14_state(resolved_state):
        return build_relationship_update_requests(snapshot, resolved_state, decisions, events)


validate_weight_update_v17 = validate_weight_update

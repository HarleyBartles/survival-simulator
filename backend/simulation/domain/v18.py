"""Version-eighteen staff organization and duties over v17."""

from contextlib import contextmanager
from copy import deepcopy

from . import v17
from . import v18_tasks as role_tasks
from .v4.scheduler import prepare_decisions_v4
from .v14.person_state import DECISION_CONTEXT_MODE
from .v17_contract import CONTEXT_SEMANTICS_VERSION as V17_CONTEXT_SEMANTICS_VERSION
from .v18_contract import CONTEXT_SEMANTICS_VERSION, SIMULATION_VERSION


_JOB_BY_ROLE = {
    'manager': ('hotel', 'hotel_manager'),
    'receptionist': ('reception', 'receptionist'),
    'kitchen': ('kitchen', 'cook'),
    'restaurant': ('restaurant', 'restaurant_server'),
    'housekeeping': ('housekeeping', 'housekeeper'),
    'maintenance': ('maintenance', 'maintenance_technician'),
    'security': ('security', 'security_officer'),
    'first_aid': ('medical', 'first_aid_attendant'),
}


@contextmanager
def _v17_state(state):
    original = state['version']
    original_semantics = state.get('configuration', {}).get('context_semantics_version')
    state['version'] = v17.SIMULATION_VERSION
    state['configuration']['context_semantics_version'] = V17_CONTEXT_SEMANTICS_VERSION
    try:
        yield state
    finally:
        state['version'] = original
        state['configuration']['context_semantics_version'] = original_semantics


def _staff_by_role(state, role):
    return sorted((person for person in state['people'].values()
                   if person.get('role') == role), key=lambda person: person['id'])


def _normalize_pressure_contract(context, state):
    """Keep v18's pressure thresholds and rates on the same scales as person needs."""
    contract = context.get('decision_contract')
    if not isinstance(contract, dict):
        return
    config = state['configuration']
    scales = {
        'hunger': config['fatal_hunger'],
        'thirst': config['fatal_thirst'],
        'fatigue': config['travel_fatigue_threshold'],
        'recreation': 100,
    }
    raw_thresholds = contract['thresholds']['urgent_need']
    raw_rates = config['need_rates_per_hour']
    contract['thresholds'] = {
        'urgent_need': {name: round(raw_thresholds[name] / scales[name], 3)
                        for name in scales},
        'fatal_need': {'hunger': 1.0, 'thirst': 1.0},
        'travel_fatigue': 1.0,
    }
    contract['need_rates_per_hour'] = {
        name: round(raw_rates[name] / scales[name], 3) for name in scales
    }
    contract['fields']['thresholds'] = {
        'range': [0, 1],
        'unit': 'normalized need pressure',
        'effect': ('Urgent thresholds offer a reason to reconsider choices; fatal hunger or thirst and '
                   'fatigue travel penalties are applied by the engine.'),
    }
    contract['fields']['intention'] = {
        'null_means': 'No active goal has been chosen at the 18:00 bootstrap handoff.',
        'meaning': "A person's current declared goal, with any target and status shown in the context.",
        'choice_semantics': ('An intention_activity option names a goal and a concrete feasible activity; '
                             'choosing it records the goal and starts that activity in one response. '
                             'Other intention choices set a goal, and later choices remain limited to '
                             'engine-generated feasible steps.'),
        'effect': 'An intention guides choices but does not make an unavailable activity feasible.',
    }
    contract['fields']['need_rates_per_hour'] = {
        'range': [0, 1],
        'unit': 'normalized need change per game hour',
        'normalization': 'engine rate divided by the corresponding full-scale need value',
        'application': ('The engine accumulates these pressures over simulated time and applies activity '
                        'effects separately; changing pressure alone does not trigger a Jev decision.'),
    }


def _assign_staff_jobs(state):
    manager = next(iter(_staff_by_role(state, 'manager')), None)
    kitchen = _staff_by_role(state, 'kitchen')
    head_chef = kitchen[0] if kitchen else None
    for person in state['people'].values():
        role = person.get('role')
        if role == 'guest':
            continue
        department, title = _JOB_BY_ROLE[role]
        supervisor_id = None
        if role == 'kitchen' and person is head_chef and manager:
            supervisor_id = manager['id']
            title = 'head_chef'
        elif role == 'kitchen' and head_chef:
            supervisor_id = head_chef['id']
        person['job'] = {'department': department, 'title': title,
                         'supervisor_id': supervisor_id}


def generate_scenario_v18(seed):
    state = v17.generate_scenario_v17(seed)
    _assign_staff_jobs(state)
    role_tasks.seed_role_duties(state)
    state['version'] = SIMULATION_VERSION
    state['configuration']['context_semantics_version'] = CONTEXT_SEMANTICS_VERSION
    return state


def available_decisions_v18(state, person_id):
    with _v17_state(state):
        options = v17.available_decisions_v17(state, person_id)
    role_options = role_tasks.options_for_person(state, person_id)
    person = state['people'][person_id]
    activity = person.get('activity') or {}
    if (activity.get('status') == 'active' and activity.get('ends_at', 0) > state['time']
            and any(observation.get('kind') in ('work_task_became_available', 'role_task_offered')
                    for observation in person.get('pending_observations', []))
            and any(option.get('kind') in ('work_task_claim', 'work_task_travel',
                                           'role_task_offer_response', 'role_task_offer')
                    for option in role_options)):
        options.append({'id': 'continue_current_activity', 'kind': 'continue_current_activity',
                        'label': 'Continue the current activity'})
    return options + role_options


def perceive_v18(state, person_id, options=None):
    context = v17.perceive_v17(state, person_id, options)
    _normalize_pressure_contract(context, state)
    person = state['people'][person_id]
    job = person.get('job')
    if job:
        context['person']['job'] = deepcopy(job)
        supervisor = state['people'].get(job.get('supervisor_id'))
        context['supervisor'] = ({'person_id': supervisor['id'],
                                  'name': supervisor['name'],
                                  'job_title': supervisor.get('job', {}).get('title')}
                                 if supervisor else None)
    else:
        context['supervisor'] = None
    context['direct_reports'] = [
        {'person_id': report['id'], 'name': report['name'], 'role': report['role'],
         'job_title': report['job']['title']}
        for report in sorted(state['people'].values(), key=lambda item: item['id'])
        if report.get('job', {}).get('supervisor_id') == person_id
    ]
    context['role_duties'] = [
        {key: deepcopy(task.get(key)) for key in
         ('id', 'type', 'department', 'purpose', 'location_id', 'due_at',
          'priority', 'status', 'duration_seconds', 'progress_seconds', 'source', 'supervisor_id',
          'due_reason')}
        for task in role_tasks.visible_duties_for_person(state, person_id)
    ]
    context['role_task_offers'] = [
        {'offer_id': offer['id'], 'task_id': offer['task_id'],
         'supervisor_id': offer['supervisor_id'], 'status': offer['status'],
         'created_at': offer['created_at'], 'source_event_id': offer['event_id'],
         'task': {key: deepcopy(task.get(key)) for key in
                  ('type', 'purpose', 'department', 'location_id', 'due_at',
                   'priority', 'duration_seconds', 'equipment_requirements', 'source')}}
        for offer in role_tasks.offers_for_person(state, person_id)
        if (task := state.get('work_tasks', {}).get(offer['task_id']))
    ]
    fields = context['decision_contract']['fields']
    if job:
        fields['job'] = {
            'source': 'this staff member\'s assigned organizational profile',
            'fields': 'department, job title and direct supervisor ID',
            'effect': 'Describes responsibility and reporting only; it does not force work.'}
    fields['supervisor'] = {
        'source': 'the staff member\'s assigned direct reporting line',
        'fields': 'supervisor ID, name and job title',
        'effect': 'Identifies who may offer this person work; it conveys no live world state.'}
    fields['direct_reports'] = {
        'source': 'the supervisor\'s assigned direct reporting lines',
        'fields': 'person ID, name, existing role and job title only',
        'effect': 'Identifies direct reports only; does not reveal current state or availability.'}
    fields['role_duties'] = {
        'source': 'the staff member\'s department work list and direct reports\' eligible work lists',
        'fields': 'matching duty task, location, schedule, status and progress',
        'effect': 'Shows role-eligible work facts; a supervisor may offer a task, and the worker chooses.'}
    fields['role_task_offers'] = {
        'source': 'task offers delivered directly by the named supervisor',
        'fields': 'offered task facts, supervisor identity and source event',
        'effect': 'Visible only to the offer recipient; an offer does not assign ownership.'}
    context['decision_contract']['simulation_version'] = SIMULATION_VERSION
    context['decision_contract']['id'] = CONTEXT_SEMANTICS_VERSION
    return context


def prepare_decisions_v18(state, person_ids=None):
    with _v17_state(state):
        requests = prepare_decisions_v4(
            state, options_for=available_decisions_v18, person_ids=person_ids)
    for request in requests:
        request['options'] = available_decisions_v18(state, request['person_id'])
        request['simulation_version'] = SIMULATION_VERSION
        request['context_semantics_version'] = CONTEXT_SEMANTICS_VERSION
        request['decision_context_mode'] = DECISION_CONTEXT_MODE
        request['context'] = perceive_v18(state, request['person_id'], request['options'])
    return requests


def has_eligible_actor_v18(state):
    with _v17_state(state):
        return v17.has_eligible_actor_v17(state)


def evolve_moment_v18(snapshot, decisions, *, work_delta=None):
    with _v17_state(snapshot):
        state, events = v17.evolve_moment_v17(
            snapshot, decisions, work_delta=work_delta,
            decision_options_for=available_decisions_v18,
            resolve_additional_option=role_tasks.resolve_option,
            complete_role_duty_fn=role_tasks.complete_role_duty)
    state['version'] = SIMULATION_VERSION
    state['configuration']['context_semantics_version'] = CONTEXT_SEMANTICS_VERSION
    offer_events = role_tasks.close_relinquished_task_offers(state, events)
    offer_events.extend(role_tasks.process_stale_offers(state))
    events.extend(offer_events)
    if work_delta is not None:
        for event in offer_events:
            task_id = (event.get('data') or {}).get('task_id')
            if task_id:
                work_delta.record_task_change(task_id, event['id'], event['kind'])
    return state, events


def build_relationship_update_requests_v18(snapshot, resolved_state, decisions, events):
    with _v17_state(snapshot), _v17_state(resolved_state):
        return v17.build_relationship_update_requests_v17(snapshot, resolved_state, decisions, events)


validate_weight_update_v18 = v17.validate_weight_update_v17

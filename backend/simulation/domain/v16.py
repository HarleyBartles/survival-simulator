"""Version-sixteen staff organization metadata over the v15 rules."""

from contextlib import contextmanager
from copy import deepcopy

from . import v15
from . import v16_tasks as role_tasks
from .v4.scheduler import has_eligible_actor_v4, prepare_decisions_v4
from .v14.person_state import CONTEXT_SEMANTICS_VERSION, DECISION_CONTEXT_MODE


SIMULATION_VERSION = 16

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
def _v15_state(state):
    original = state['version']
    state['version'] = v15.SIMULATION_VERSION
    try:
        yield state
    finally:
        state['version'] = original


def _staff_by_role(state, role):
    return sorted((person for person in state['people'].values()
                   if person.get('role') == role), key=lambda person: person['id'])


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


def generate_scenario_v16(seed):
    state = v15.generate_scenario_v15(seed)
    _assign_staff_jobs(state)
    role_tasks.seed_role_duties(state)
    state['version'] = SIMULATION_VERSION
    return state


def available_decisions_v16(state, person_id):
    with _v15_state(state):
        options = v15.available_decisions_v15(state, person_id)
    return options + role_tasks.options_for_person(state, person_id)


def perceive_v16(state, person_id, options=None):
    context = v15.perceive_v15(state, person_id, options)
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
    return context


def prepare_decisions_v16(state, person_ids=None):
    with _v15_state(state):
        requests = prepare_decisions_v4(
            state, options_for=available_decisions_v16, person_ids=person_ids)
    for request in requests:
        request['simulation_version'] = SIMULATION_VERSION
        request['context_semantics_version'] = CONTEXT_SEMANTICS_VERSION
        request['decision_context_mode'] = DECISION_CONTEXT_MODE
        request['context'] = perceive_v16(state, request['person_id'], request['options'])
    return requests


def has_eligible_actor_v16(state):
    with _v15_state(state):
        return has_eligible_actor_v4(state)


def evolve_moment_v16(snapshot, decisions, *, work_delta=None):
    with _v15_state(snapshot):
        state, events = v15.evolve_moment_v15(
            snapshot, decisions, work_delta=work_delta,
            additional_options_for=role_tasks.options_for_person,
            resolve_additional_option=role_tasks.resolve_option,
            complete_role_duty_fn=role_tasks.complete_role_duty)
    state['version'] = SIMULATION_VERSION
    offer_events = role_tasks.process_stale_offers(state)
    events.extend(offer_events)
    if work_delta is not None:
        for event in offer_events:
            task_id = (event.get('data') or {}).get('task_id')
            if task_id:
                work_delta.record_task_change(task_id, event['id'], event['kind'])
    return state, events


def build_relationship_update_requests_v16(snapshot, resolved_state, decisions, events):
    with _v15_state(snapshot), _v15_state(resolved_state):
        return v15.build_relationship_update_requests_v15(snapshot, resolved_state, decisions, events)


validate_weight_update_v16 = v15.validate_weight_update_v15

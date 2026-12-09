"""Version-sixteen staff organization metadata over the v15 rules."""

from contextlib import contextmanager
from copy import deepcopy

from . import v15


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
    state['version'] = SIMULATION_VERSION
    return state


def available_decisions_v16(state, person_id):
    with _v15_state(state):
        return v15.available_decisions_v15(state, person_id)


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
    context['decision_contract']['simulation_version'] = SIMULATION_VERSION
    return context


def prepare_decisions_v16(state, person_ids=None):
    with _v15_state(state):
        requests = v15.prepare_decisions_v15(state, person_ids)
    for request in requests:
        request['simulation_version'] = SIMULATION_VERSION
        request['context'] = perceive_v16(state, request['person_id'], request['options'])
    return requests


def has_eligible_actor_v16(state):
    with _v15_state(state):
        return v15.has_eligible_actor_v15(state)


def evolve_moment_v16(snapshot, decisions, *, work_delta=None):
    with _v15_state(snapshot):
        state, events = v15.evolve_moment_v15(snapshot, decisions, work_delta=work_delta)
    state['version'] = SIMULATION_VERSION
    return state, events


def build_relationship_update_requests_v16(snapshot, resolved_state, decisions, events):
    with _v15_state(snapshot), _v15_state(resolved_state):
        return v15.build_relationship_update_requests_v15(snapshot, resolved_state, decisions, events)


validate_weight_update_v16 = v15.validate_weight_update_v15

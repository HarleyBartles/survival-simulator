"""Reusable, version-sixteen staff duty tasks."""

from copy import deepcopy

from .v1.events import make_event
from .v4.approaches import _start_activity
from .v4.travel import _known_route, start_leg


EVENING_DUTIES = (
    {'id': 'duty-meal-preparation', 'type': 'meal_preparation',
     'department': 'kitchen', 'job_titles': ('head_chef', 'cook'),
     'location_id': 'kitchen', 'due_at': 15 * 60, 'duration_seconds': 20 * 60,
     'purpose': 'Prepare an evening batch of meals', 'food_cost': 12,
     'equipment_requirements': ('commercial_kitchen',)},
    {'id': 'duty-restaurant-service', 'type': 'restaurant_service',
     'department': 'restaurant', 'job_titles': ('restaurant_server',),
     'location_id': 'restaurant', 'due_at': 20 * 60, 'duration_seconds': 15 * 60,
     'purpose': 'Set up and serve the evening restaurant', 'food_cost': 0,
     'equipment_requirements': ('meal_service',)},
    {'id': 'duty-facilities-inspection', 'type': 'facilities_inspection',
     'department': 'maintenance', 'job_titles': ('maintenance_technician',),
     'location_id': 'service', 'due_at': 30 * 60, 'duration_seconds': 15 * 60,
     'purpose': "Inspect the hotel's shared systems", 'food_cost': 0,
     'equipment_requirements': ('inspection_tools',)},
    {'id': 'duty-security-patrol', 'type': 'security_patrol',
     'department': 'security', 'job_titles': ('security_officer',),
     'location_id': 'lobby', 'due_at': 30 * 60, 'duration_seconds': 10 * 60,
     'purpose': 'Check the public areas for immediate concerns', 'food_cost': 0,
     'equipment_requirements': ('flashlight',)},
)


def _task_from_template(template, due_at, sequence=1):
    return {
        **deepcopy(template), 'id': f"{template['id']}-{sequence}",
        'source': {'kind': 'role_duty_schedule', 'template_id': template['id']},
        'sequence': sequence, 'due_at': due_at, 'created_at': 0,
        'status': 'scheduled', 'owner_id': None, 'assignee_id': None,
        'supervisor_id': None, 'due_reason': 'scheduled_duty',
        'progress_seconds': 0, 'updates': [], 'result': None,
    }


def seed_role_duties(state):
    state.setdefault('resources', {})['prepared_meals'] = 80
    for offering in state.get('location_offerings', []):
        if offering.get('id') == 'restaurant_meal':
            offering['resource_costs'] = {'prepared_meals': 1}
    for location_id, equipment in {
            'kitchen': ('commercial_kitchen',), 'service': ('inspection_tools',),
            'lobby': ('flashlight',)}.items():
        location = state['locations'][location_id]
        location['amenities'] = list(dict.fromkeys(
            [*location.get('amenities', []), *equipment]))
    for template in EVENING_DUTIES:
        state['work_tasks'][f"{template['id']}-1"] = _task_from_template(
            template, template['due_at'])


def options_for_person(state, person_id):
    person = state['people'][person_id]
    job = person.get('job') or {}
    if (person.get('role') == 'guest' or person.get('health') == 'dead'
            or person.get('infection', {}).get('status') in ('turned', 'inactive')
            or person.get('active_work_task_id') or person.get('paused_work_task_id')):
        return []
    return [
        {'id': f"work_task:{'claim' if person.get('location') == task.get('location_id') else 'travel'}:{task['id']}",
         'label': (task['purpose'] if person.get('location') == task.get('location_id')
                   else f"Go to {task['location_id'].replace('_', ' ')}: {task['purpose']}"),
         'kind': ('work_task_claim' if person.get('location') == task.get('location_id')
                  else 'work_task_travel'),
         'task_id': task['id'], 'task_type': task['type'],
         'location_id': task['location_id'], 'purpose': task['purpose'],
         'duration_seconds': task['duration_seconds'],
         'source': deepcopy(task['source'])}
        for task in sorted(state.get('work_tasks', {}).values(), key=lambda item: item['id'])
        if task.get('source', {}).get('kind') == 'role_duty_schedule'
        and task.get('status') == 'available' and task.get('due_at', 0) <= state['time']
        and task.get('department') == job.get('department')
        and job.get('title') in task.get('job_titles', ())
        and (person.get('location') == task.get('location_id')
             or _known_route(state, person, task.get('location_id')) is not None)
    ]


def _claim(state, person_id, task):
    person = state['people'][person_id]
    if (task.get('status') != 'available' or task.get('owner_id')
            or task.get('department') != (person.get('job') or {}).get('department')
            or (person.get('job') or {}).get('title') not in task.get('job_titles', ())
            or person.get('location') != task.get('location_id')
            or person.get('active_work_task_id') or person.get('paused_work_task_id')):
        reason = ('claimed_at_same_boundary' if task.get('owner_id')
                  else 'duty_no_longer_available')
        event = make_event(state, 'work_task_claim_lost', [person_id],
                           task.get('location_id'), {'task_id': task['id'],
                                                     'task_type': task['type'],
                                                     'owner_id': task.get('owner_id'),
                                                     'reason': reason})
        person.setdefault('pending_observations', []).append({
            'event_id': event['id'], 'kind': event['kind'], 'time': state['time'],
            'location': task.get('location_id'), 'task_id': task['id'],
            'description': 'Another worker claimed the duty first' if task.get('owner_id')
            else 'This duty is no longer available'})
        person['decision_reasons'] = list(dict.fromkeys(
            [*person.get('decision_reasons', []), 'work_task_claim_lost']))
        person['next_decision_at'] = state['time']
        return state, [event]
    task.update({'status': 'in_progress', 'owner_id': person_id,
                 'assignee_id': person_id, 'started_at': state['time'],
                 'supervisor_id': (person.get('job') or {}).get('supervisor_id')})
    person['active_work_task_id'] = task['id']
    person['approach'] = {'id': f"approach-{person_id}-{task['id']}",
                          'kind': 'work_task', 'task_id': task['id'],
                          'target': task['location_id'],
                          'purpose': task['purpose']}
    claim_event = make_event(state, 'work_task_claimed', [person_id], task['location_id'],
                             {'task_id': task['id'], 'task_type': task['type'],
                              'department': task['department'],
                              'supervisor_id': task['supervisor_id'],
                              'source': deepcopy(task['source'])})
    started, activity_events = _start_activity(
        state, person_id, 'work_task', task['duration_seconds'])
    person['activity'].update({'task_id': task['id'], 'purpose': task['purpose'],
                               'location_id': task['location_id'],
                               'started_progress_seconds': 0})
    start_event = make_event(state, 'work_task_started', [person_id], task['location_id'],
                             {'task_id': task['id'], 'task_type': task['type'],
                              'purpose': task['purpose'], 'duration_seconds': task['duration_seconds'],
                              'source_event_id': claim_event['id']})
    task['started_event_id'] = start_event['id']
    task.setdefault('updates', []).append({'time': state['time'], 'actor_id': person_id,
                                            'from': 'available', 'to': 'in_progress',
                                            'source_event_id': claim_event['id']})
    return started, [claim_event, *activity_events, start_event]


def resolve_option(state, person_id, option, rng):
    if option.get('kind') not in ('work_task_claim', 'work_task_travel'):
        return None
    task = state.get('work_tasks', {}).get(option.get('task_id'))
    if not task or task.get('source', {}).get('kind') != 'role_duty_schedule':
        raise ValueError('Selected role duty no longer exists')
    if option.get('kind') == 'work_task_travel':
        person = state['people'][person_id]
        route = _known_route(state, person, task.get('location_id'))
        if (task.get('status') != 'available' or not route
                or task.get('department') != (person.get('job') or {}).get('department')
                or (person.get('job') or {}).get('title') not in task.get('job_titles', ())):
            person['next_decision_at'] = state['time']
            event = make_event(state, 'work_task_travel_unavailable', [person_id],
                               person.get('location'), {'task_id': task['id'],
                                                        'reason': 'task_or_route_unavailable'})
            return state, [event]
        person['approach'] = {'id': f"approach-{person_id}-{task['id']}",
                              'kind': 'role_task_travel', 'task_id': task['id'],
                              'target': task['location_id'], 'purpose': task['purpose']}
        travel_event = make_event(state, 'work_task_travel_started', [person_id],
                                  person.get('location'),
                                  {'task_id': task['id'], 'task_type': task['type'],
                                   'destination': task['location_id'], 'route': route})
        state, events = start_leg(state, person_id, task['location_id'], 'normal', rng,
                                  route=route)
        return state, [travel_event, *events]
    return _claim(state, person_id, task)


def complete_role_duty(state, task_id, person_id, *, mode='complete'):
    if mode == 'arrive':
        task = state.get('work_tasks', {}).get(task_id)
        person = state['people'][person_id]
        if (not task or task.get('status') != 'available'
                or person.get('location') != task.get('location_id')):
            event = make_event(state, 'work_task_claim_lost', [person_id],
                               person.get('location'), {'task_id': task_id,
                                                        'reason': 'task_no_longer_available_at_arrival'})
            person['next_decision_at'] = state['time']
            person.setdefault('pending_observations', []).append({
                'event_id': event['id'], 'kind': event['kind'], 'time': state['time'],
                'location': person.get('location'), 'task_id': task_id,
                'description': 'The duty was no longer available when the worker arrived'})
            return state, [event]
        return _claim(state, person_id, task)
    task = state['work_tasks'][task_id]
    if (task.get('source', {}).get('kind') != 'role_duty_schedule'
            or task.get('owner_id') != person_id
            or task.get('status') != 'in_progress'
            or task.get('progress_seconds', 0) < task['duration_seconds']):
        raise ValueError('Only the owner may complete elapsed role duty work')
    person = state['people'][person_id]
    result = {'kind': task['type'], 'status': 'completed'}
    amenities = set(state['locations'][task['location_id']].get('amenities', []))
    missing_equipment = sorted(set(task.get('equipment_requirements', ())) - amenities)
    if missing_equipment:
        result = {'kind': task['type'], 'status': 'blocked',
                  'reason': 'missing_equipment', 'missing_equipment': missing_equipment}
        task['status'] = 'blocked'
    elif task['type'] == 'meal_preparation':
        amount = task.get('food_cost', 0)
        if state['resources'].get('food', 0) < amount:
            result = {'kind': task['type'], 'status': 'blocked', 'reason': 'insufficient_food'}
            task['status'] = 'blocked'
        else:
            state['resources']['food'] -= amount
            portions = 12
            state['resources']['prepared_meals'] += portions
            result['portions_prepared'] = portions
            task['status'] = 'completed'
    elif task['type'] == 'restaurant_service':
        state.setdefault('hotel_services', {})['restaurant_ready'] = True
        task['status'] = 'completed'
        result['restaurant_ready'] = True
    elif task['type'] == 'facilities_inspection':
        findings = {'power_available': bool(state['resources'].get('power'))}
        person.setdefault('observed_facility_findings', []).append(
            {'time': state['time'], 'task_id': task_id, **findings})
        task['status'] = 'completed'
        result['findings'] = findings
    elif task['type'] == 'security_patrol':
        seen = sorted(other['id'] for other in state['people'].values()
                      if other['id'] != person_id and other.get('location') == person['location']
                      and not other.get('hidden') and not other.get('escaped')
                      and other.get('health') != 'dead'
                      and other.get('infection', {}).get('status') not in ('turned', 'inactive'))
        task['status'] = 'completed'
        result['present_people_observed'] = seen
    task['resolved_at'] = state['time']
    task['resolved_by'] = person_id
    if result['status'] == 'completed':
        task['completed_at'] = state['time']
        task['completed_by'] = person_id
    task['result'] = deepcopy(result)
    task['owner_id'] = None
    person.pop('active_work_task_id', None)
    person['activity'] = None
    person['approach'] = None
    person['next_decision_at'] = state['time']
    reason = 'work_task_completed' if result['status'] == 'completed' else 'work_task_blocked'
    person['decision_reasons'] = list(dict.fromkeys(
        [*person.get('decision_reasons', []), reason]))
    event = make_event(state, 'work_task_completed' if result['status'] == 'completed'
                       else 'work_task_blocked', [person_id], task['location_id'],
                       {'task_id': task_id, 'task_type': task['type'], 'result': result,
                        'supervisor_id': task.get('supervisor_id'),
                        'completion_reason': ('elapsed_duty_completed'
                                              if result['status'] == 'completed'
                                              else result['reason']),
                        'source_event_id': task.get('started_event_id')})
    task['outcome_event_id'] = event['id']
    task.setdefault('updates', []).append({'time': state['time'], 'actor_id': person_id,
                                            'from': 'in_progress', 'to': task['status'],
                                            'outcome_event_id': event['id'], 'result': result})
    if task['status'] == 'completed':
        template = next(item for item in EVENING_DUTIES
                        if item['id'] == task['source']['template_id'])
        next_due = task['due_at'] + 24 * 60 * 60
        if next_due < state['configuration']['duration_seconds']:
            next_task = _task_from_template(template, next_due, task['sequence'] + 1)
            state['work_tasks'][next_task['id']] = next_task
    return state, [event]

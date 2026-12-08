"""Deterministic shared housekeeping task lifecycle for snapshot v13."""

from copy import deepcopy

from ..events import make_event


FIRST_CLEANING_DUE_AT = 15 * 60 * 60
DAILY_CLEANING_SECONDS = 24 * 60 * 60
CLEANING_DURATION_SECONDS = 45 * 60
TASK_REVIEW_DELAY_SECONDS = 4 * 60 * 60


def scheduled_housekeeping_tasks(state):
    rooms = sorted(room_id for room_id, location in state['locations'].items()
                   if location.get('kind') == 'bedroom')
    return {
        f'clean-{room_id}-1': {
            'id': f'clean-{room_id}-1', 'type': 'room_cleaning',
            'source': {'kind': 'housekeeping_schedule', 'schedule_id': 'daily-room-cleaning'},
            'department': 'housekeeping', 'room_id': room_id,
            'purpose': f'Clean {room_id.replace("_", " ")}', 'priority': 0.5,
            'created_at': 0, 'due_at': FIRST_CLEANING_DUE_AT,
            'review_at': None, 'status': 'scheduled', 'assignee_id': None,
            'owner_id': None, 'progress_seconds': 0,
            'duration_seconds': CLEANING_DURATION_SECONDS,
            'sequence': 1, 'updates': [],
        }
        for room_id in rooms
    }


def available_tasks(state, department, now=None):
    moment = state['time'] if now is None else now
    return [task for task in state.get('work_tasks', {}).values()
            if task.get('department') == department
            and (task.get('status') == 'available'
                 or task.get('status') == 'scheduled' and task.get('due_at', 0) <= moment)]


def activate_due_tasks(state, now=None):
    moment = state['time'] if now is None else now
    events = []
    for task in sorted(state.get('work_tasks', {}).values(), key=lambda item: item['id']):
        if task.get('status') != 'scheduled' or task.get('due_at', moment + 1) > moment:
            continue
        task['status'] = 'available'
        task['updated_at'] = moment
        task.setdefault('updates', []).append({'time': moment, 'actor_id': None,
                                               'from': 'scheduled', 'to': 'available',
                                               'reason': 'scheduled_due'})
        events.append(make_event(state, 'work_task_became_available', [], task.get('room_id'),
                                 {'task_id': task['id'], 'department': task['department'],
                                  'task_type': task['type'], 'room_id': task.get('room_id'),
                                  'source': deepcopy(task['source']), 'due_at': task['due_at']}))
    state, reopened = review_deferred_tasks(state, moment)
    events.extend(reopened)
    return state, events


def _transition(state, task, status, kind, actor_id, details):
    task['status'] = status
    task['updated_at'] = state['time']
    update = {'time': state['time'], 'actor_id': actor_id, 'from': details.pop('from'),
              'to': status, **deepcopy(details)}
    task.setdefault('updates', []).append(update)
    event = make_event(state, kind, [actor_id] if actor_id else [], task.get('room_id'),
                       {'task_id': task['id'], 'department': task['department'],
                        'task_type': task['type'], 'room_id': task.get('room_id'),
                        'owner_id': task.get('owner_id'), **deepcopy(details)})
    return event


def claim_task(state, task_id, person_id):
    person = state['people'][person_id]
    if person.get('paused_work_task_id'):
        raise ValueError('Resume, defer or release the paused task before claiming another')
    task = state.get('work_tasks', {}).get(task_id)
    if task and task.get('owner_id') and task.get('owner_id') != person_id:
        event = make_event(state, 'work_task_claim_lost', [person_id], task.get('room_id'),
                           {'task_id': task_id, 'department': task['department'],
                            'task_type': task['type'], 'room_id': task.get('room_id'),
                            'owner_id': task['owner_id'], 'reason': 'claimed_at_same_boundary'})
        person = state['people'][person_id]
        person.setdefault('pending_observations', []).append({
            'event_id': event['id'], 'kind': event['kind'], 'time': state['time'],
            'location': task.get('room_id'), 'task_id': task_id,
            'description': 'Another worker claimed this task first',
        })
        person['next_decision_at'] = state['time']
        return state, [event]
    if not task or task not in available_tasks(state, 'housekeeping'):
        raise ValueError('Task is no longer available')
    if task.get('department') != 'housekeeping':
        raise ValueError('Task is not available to housekeeping')
    previous = task['status']
    task['owner_id'] = person_id
    task['assignee_id'] = person_id
    event = _transition(state, task, 'claimed', 'work_task_claimed', person_id,
                        {'from': previous})
    return state, [event]


def start_task(state, task_id, person_id, source_event_id):
    task = state.get('work_tasks', {}).get(task_id)
    if (not task or task.get('owner_id') != person_id
            or task.get('status') not in ('claimed', 'paused')
            or state['people'][person_id]['location'] != task.get('room_id')):
        raise ValueError('Task can start only for its owner inside its assigned room')
    previous = task['status']
    task['started_at'] = state['time']
    task['completion_source_event_id'] = source_event_id
    return _transition(state, task, 'in_progress', 'work_task_started', person_id,
                       {'from': previous, 'source_event_id': source_event_id})


def record_task_progress(state, task_id, progress_seconds):
    task = state['work_tasks'][task_id]
    task['progress_seconds'] = min(task['duration_seconds'], max(
        task.get('progress_seconds', 0), progress_seconds))


def release_task(state, task_id, person_id, reason):
    task = state['work_tasks'][task_id]
    if task.get('owner_id') != person_id:
        raise ValueError('Only the task owner may release it')
    previous = task['status']
    task['owner_id'] = None
    task['assignee_id'] = None
    task['review_at'] = None
    event = _transition(state, task, 'available', 'work_task_released', person_id,
                        {'from': previous, 'reason': reason,
                         'preserved_progress_seconds': task.get('progress_seconds', 0)})
    person = state['people'][person_id]
    if person.get('active_work_task_id') == task_id:
        person.pop('active_work_task_id', None)
    if person.get('paused_work_task_id') == task_id:
        person.pop('paused_work_task_id', None)
    return state, [event]


def resume_task(state, task_id, person_id):
    task = state['work_tasks'][task_id]
    person = state['people'][person_id]
    if task.get('owner_id') != person_id:
        raise ValueError('Only the task owner may resume work')
    if task.get('status') == 'paused' and person.get('paused_work_task_id') == task_id:
        person.pop('paused_work_task_id', None)
        person['active_work_task_id'] = task_id
        return _transition(state, task, 'claimed', 'work_task_resumed', person_id,
                           {'from': 'paused', 'progress_seconds': task.get('progress_seconds', 0)})
    if (task.get('status') != 'in_progress'
            or person['location'] != task.get('room_id')):
        raise ValueError('Only interrupted cleaning can resume inside its assigned room')
    return _transition(state, task, 'in_progress', 'work_task_resumed', person_id,
                       {'from': 'in_progress', 'progress_seconds': task.get('progress_seconds', 0)})


def pause_task(state, task_id, person_id, reason):
    task = state['work_tasks'][task_id]
    if task.get('owner_id') != person_id or task.get('status') not in ('claimed', 'in_progress'):
        raise ValueError('Only the owner of active work may pause it')
    previous = task['status']
    person = state['people'][person_id]
    if person.get('paused_work_task_id') not in (None, task_id):
        raise ValueError('Resolve the existing paused task before pausing another')
    person.pop('active_work_task_id', None)
    person['paused_work_task_id'] = task_id
    return _transition(state, task, 'paused', 'work_task_paused', person_id,
                       {'from': previous, 'reason': reason,
                        'progress_seconds': task.get('progress_seconds', 0)})


def complete_task(state, task_id, person_id):
    task = state['work_tasks'][task_id]
    if task.get('owner_id') != person_id or task.get('status') != 'in_progress':
        raise ValueError('Only the working owner may complete this task')
    if task.get('progress_seconds', 0) < task['duration_seconds']:
        raise ValueError('Task work duration has not elapsed')
    task['completed_at'] = state['time']
    task['completed_by'] = person_id
    next_due = task['due_at'] + DAILY_CLEANING_SECONDS
    while next_due <= state['time']:
        next_due += DAILY_CLEANING_SECONDS
    sequence = task['sequence'] + 1
    next_id = f"clean-{task['room_id']}-{sequence}"
    next_task = {
        'id': next_id, 'type': task['type'], 'source': deepcopy(task['source']),
        'department': task['department'], 'room_id': task['room_id'],
        'purpose': task['purpose'], 'priority': task['priority'],
        'created_at': state['time'], 'due_at': next_due, 'review_at': None,
        'status': 'scheduled', 'assignee_id': None, 'owner_id': None,
        'progress_seconds': 0, 'duration_seconds': task['duration_seconds'],
        'sequence': sequence, 'updates': [],
    }
    state['work_tasks'][next_id] = next_task
    event = _transition(state, task, 'completed', 'work_task_completed', person_id,
                        {'from': 'in_progress', 'progress_seconds': task['progress_seconds'],
                         'next_task_id': next_id, 'next_due_at': next_due})
    person = state['people'][person_id]
    if person.get('active_work_task_id') == task_id:
        person.pop('active_work_task_id', None)
    return state, [event]


def defer_task(state, task_id, reason, review_at, actor_id=None, *, requested_by=None):
    task = state['work_tasks'][task_id]
    if task.get('owner_id') not in (None, actor_id) and requested_by is None:
        raise ValueError('Only the task owner may defer it')
    previous = task['status']
    former_owner = task.get('owner_id')
    task['owner_id'] = None
    task['assignee_id'] = None
    task['review_at'] = max(state['time'], int(review_at))
    event = _transition(state, task, 'deferred', 'work_task_deferred', actor_id,
                        {'from': previous, 'reason': reason, 'review_at': task['review_at'],
                         'released_owner_id': former_owner})
    for released_id in (former_owner, requested_by):
        if released_id in state['people']:
            person = state['people'][released_id]
            if task_id in (person.get('active_work_task_id'), person.get('paused_work_task_id')):
                person.pop('active_work_task_id', None)
                person.pop('paused_work_task_id', None)
    return state, [event]


def review_deferred_tasks(state, now=None):
    moment = state['time'] if now is None else now
    events = []
    for task in sorted(state.get('work_tasks', {}).values(), key=lambda item: item['id']):
        if task.get('status') != 'deferred' or task.get('review_at', moment + 1) > moment:
            continue
        previous = task['status']
        task['owner_id'] = None
        task['assignee_id'] = None
        task['review_at'] = None
        events.append(_transition(state, task, 'available', 'work_task_available', None,
                                  {'from': previous, 'reason': 'defer_review'}))
    return state, events

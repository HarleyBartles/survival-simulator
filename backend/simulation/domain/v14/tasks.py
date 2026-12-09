"""Deterministic shared housekeeping task lifecycle for snapshot v14."""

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


def claim_reception_post(state, person_id):
    person = state['people'][person_id]
    task = state.get('work_tasks', {}).get('reception-post')
    if (person.get('role') != 'receptionist' or person.get('location') != 'reception'
            or person.get('hidden') or not _is_active(person)):
        raise ValueError('Reception post can only be claimed by a receptionist at reception')
    if not task:
        raise ValueError('Reception post is no longer available')
    if task.get('owner_id'):
        event = make_event(state, 'reception_post_claim_lost', [person_id], 'reception',
                           {'task_id': task['id'], 'owner_id': task['owner_id'],
                            'reason': 'claimed_at_same_boundary'})
        person.setdefault('pending_observations', []).append({
            'event_id': event['id'], 'kind': event['kind'], 'time': state['time'],
            'location': 'reception', 'task_id': task['id'],
            'description': 'Another receptionist took the post first',
        })
        person['next_decision_at'] = state['time']
        person.setdefault('decision_reasons', []).append('reception_post_claim_lost')
        return state, [event]
    if task.get('status') != 'available':
        raise ValueError('Reception post is no longer available')
    task['owner_id'] = person_id
    task['assignee_id'] = person_id
    task['status'] = 'claimed'
    task['updated_at'] = state['time']
    task.setdefault('updates', []).append({'time': state['time'], 'actor_id': person_id,
                                           'from': 'available', 'to': 'claimed'})
    person['next_decision_at'] = state['time'] + max(1, int(
        state['configuration'].get('intention_review_seconds', 300)))
    return state, [make_event(state, 'reception_post_claimed', [person_id], 'reception',
                              {'task_id': task['id'], 'owner_id': person_id})]


def release_reception_post(state, person_id, reason='selected_another_activity'):
    task = state.get('work_tasks', {}).get('reception-post')
    if not task or task.get('owner_id') != person_id:
        return None
    task['owner_id'] = None
    task['assignee_id'] = None
    task['status'] = 'available'
    task['updated_at'] = state['time']
    task.setdefault('updates', []).append({'time': state['time'], 'actor_id': person_id,
                                           'from': 'claimed', 'to': 'available',
                                           'reason': reason})
    return make_event(state, 'reception_post_released', [person_id], 'reception',
                      {'task_id': task['id'], 'reason': reason})


def _is_active(person):
    return bool(person and not person.get('escaped') and person.get('health') != 'dead'
                and person.get('infection', {}).get('status') not in ('turned', 'inactive'))


def _clear_request_observation(person, event_id, now, state):
    if event_id:
        person['pending_observations'] = [item for item in person.get('pending_observations', [])
                                          if item.get('event_id') != event_id]
    if not person.get('pending_observations'):
        person['next_decision_at'] = now + max(1, int(
            state['configuration'].get('intention_review_seconds', 300)))


def deliver_guest_service_request(state, requester_id, receptionist_id, room_id, source_option_id):
    requester = state['people'][requester_id]
    receptionist = state['people'].get(receptionist_id)
    post = state.get('work_tasks', {}).get('reception-post') or {}
    known_room = requester.get('known_room_locations', {}).get(room_id) or {}
    valid = bool(
        requester.get('role') == 'guest' and requester.get('age', 18) >= 13
        and room_id == requester.get('bedroom') and known_room.get('source_kind') == 'assigned_room'
        and requester.get('location') == 'reception' and _is_active(requester)
        and receptionist and receptionist.get('role') == 'receptionist'
        and receptionist.get('location') == 'reception' and _is_active(receptionist)
        and post.get('owner_id') == receptionist_id and post.get('status') == 'claimed'
    )
    if not valid:
        event = make_event(state, 'guest_service_request_not_delivered', [requester_id],
                           'reception', {'recipient_id': receptionist_id, 'room_id': room_id,
                                         'service_type': 'room_cleaning',
                                         'source_option_id': source_option_id,
                                         'reason': 'recipient_or_requester_not_present_and_eligible'})
        requester.setdefault('attempts', []).append({
            'time': state['time'], 'approach': 'guest_service_request',
            'target': receptionist_id, 'room_id': room_id,
            'service_type': 'room_cleaning', 'outcome': 'not_delivered',
            'event_id': event['id'],
        })
        requester['next_decision_at'] = state['time'] + state['configuration']['repeat_wait_seconds']
        return state, [event]

    duplicate = next((request for request in state.get('guest_service_requests', {}).values()
                      if request.get('requester_id') == requester_id
                      and request.get('room_id') == room_id
                      and request.get('service_type') == 'room_cleaning'
                      and request.get('status') in ('at_reception', 'forwarded', 'offered', 'assigned')),
                     None)
    if duplicate:
        event = make_event(state, 'guest_service_request_duplicate_suppressed', [requester_id],
                           'reception', {'request_id': duplicate['id'],
                                         'source_option_id': source_option_id})
        return state, [event]

    sequence = state.get('guest_service_request_sequence', 0) + 1
    request_id = f'guest-request-{sequence:06d}'
    event = make_event(state, 'guest_service_request_delivered', [requester_id, receptionist_id],
                       'reception', {'request_id': request_id, 'requester_id': requester_id,
                                     'recipient_id': receptionist_id,
                                     'service_type': 'room_cleaning', 'room_id': room_id,
                                     'source_option_id': source_option_id})
    state['guest_service_request_sequence'] = sequence
    state.setdefault('guest_service_requests', {})[request_id] = {
        'id': request_id, 'service_type': 'room_cleaning', 'requester_id': requester_id,
        'receptionist_id': receptionist_id, 'manager_id': None, 'room_id': room_id,
        'status': 'at_reception', 'created_at': state['time'],
        'expires_at': state['time'] + TASK_REVIEW_DELAY_SECONDS,
        'source_option_id': source_option_id, 'delivery_event_id': event['id'],
        'manager_forward_event_id': None, 'task_id': None, 'outcome_event_id': None,
    }
    receptionist.setdefault('pending_observations', []).append({
        'event_id': event['id'], 'kind': 'guest_service_request_delivered',
        'time': state['time'], 'location': 'reception', 'request_id': request_id,
        'description': 'A guest asked for their room to be cleaned',
    })
    receptionist['decision_reasons'] = list(dict.fromkeys(
        [*receptionist.get('decision_reasons', []), 'guest_service_request_received']))
    receptionist['next_decision_at'] = state['time']
    requester['next_decision_at'] = state['time'] + max(1, int(
        state['configuration'].get('intention_review_seconds', 300)))
    return state, [event]


def forward_guest_service_request(state, request_id, receptionist_id, manager_id):
    request = state.get('guest_service_requests', {}).get(request_id)
    receptionist = state['people'][receptionist_id]
    manager = state['people'].get(manager_id)
    valid = bool(
        request and request.get('status') == 'at_reception'
        and request.get('receptionist_id') == receptionist_id
        and receptionist.get('role') == 'receptionist' and receptionist.get('location') == 'reception'
        and not receptionist.get('hidden')
        and manager and manager.get('role') == 'manager' and manager.get('location') == 'reception'
        and not manager.get('hidden')
        and _is_active(receptionist) and _is_active(manager)
    )
    if not valid:
        return state, [make_event(state, 'guest_service_request_forward_failed', [receptionist_id],
                                  'reception', {'request_id': request_id, 'manager_id': manager_id,
                                                'reason': 'manager_not_present_or_request_not_available'})]
    request['status'] = 'forwarded'
    request['manager_id'] = manager_id
    event = make_event(state, 'guest_service_request_forwarded', [receptionist_id, manager_id],
                       'reception', {'request_id': request_id,
                                     'requester_id': request['requester_id'],
                                     'room_id': request['room_id'],
                                     'service_type': request['service_type']})
    request['manager_forward_event_id'] = event['id']
    _clear_request_observation(receptionist, request['delivery_event_id'], state['time'], state)
    manager.setdefault('pending_observations', []).append({
        'event_id': event['id'], 'kind': 'guest_service_request_forwarded',
        'time': state['time'], 'location': 'reception', 'request_id': request_id,
        'description': 'Reception forwarded a guest room-cleaning request',
    })
    manager['decision_reasons'] = list(dict.fromkeys(
        [*manager.get('decision_reasons', []), 'guest_service_request_forwarded']))
    manager['next_decision_at'] = state['time']
    return state, [event]


def _manager_knows_housekeeper(manager, worker_id):
    return any(item.get('person_id') == worker_id and item.get('role') == 'housekeeping'
               for item in manager.get('known_staff_roster', []))


def manager_offer_guest_request(state, manager_id, request_id, worker_id,
                                existing_task_id=None, source_option_id=None):
    manager = state['people'][manager_id]
    request = state.get('guest_service_requests', {}).get(request_id)
    worker = state['people'].get(worker_id)
    if (not request or request.get('status') != 'forwarded'
            or request.get('manager_id') != manager_id
            or not worker or worker.get('role') != 'housekeeping'
            or not _manager_knows_housekeeper(manager, worker_id)):
        event = make_event(state, 'manager_task_offer_not_created', [manager_id], None,
                           {'request_id': request_id, 'worker_id': worker_id,
                            'source_option_id': source_option_id,
                            'reason': 'request_or_roster_selection_no_longer_valid'})
        manager['next_decision_at'] = state['time']
        manager.setdefault('decision_reasons', []).append('manager_task_offer_conflict')
        return state, [event]
    if state.get('pending_manager_task_offer_id'):
        raise ValueError('Another manager task offer is still pending')
    if request.get('task_id') and request.get('task_id') in state['work_tasks']:
        existing_task_id = request['task_id']
    task = state.get('work_tasks', {}).get(existing_task_id) if existing_task_id else None
    if task and (task.get('type') != 'room_cleaning'
                 or task.get('room_id') != request.get('room_id')
                 or task.get('status') not in ('scheduled', 'available', 'deferred')
                 or task.get('owner_id') or task.get('assignee_id')):
        event = make_event(state, 'manager_task_offer_not_created', [manager_id], None,
                           {'request_id': request_id, 'task_id': existing_task_id,
                            'worker_id': worker_id, 'source_option_id': source_option_id,
                            'reason': 'selected_room_task_no_longer_open'})
        manager['next_decision_at'] = state['time']
        manager.setdefault('decision_reasons', []).append('manager_task_offer_conflict')
        return state, [event]
    if not task:
        existing = next((item for item in state.get('work_tasks', {}).values()
                         if item.get('type') == 'room_cleaning'
                         and item.get('room_id') == request['room_id']
                         and item.get('status') in ('scheduled', 'available', 'deferred')
                         and not item.get('owner_id') and not item.get('assignee_id')),
                        None)
        if existing:
            event = make_event(state, 'manager_task_offer_not_created', [manager_id], None,
                               {'request_id': request_id, 'task_id': existing['id'],
                                'worker_id': worker_id, 'source_option_id': source_option_id,
                                'reason': 'new_room_task_was_created_at_same_boundary'})
            manager['next_decision_at'] = state['time']
            manager.setdefault('decision_reasons', []).append('manager_task_offer_conflict')
            return state, [event]
        sequence = state.get('manager_task_sequence', 0) + 1
        state['manager_task_sequence'] = sequence
        task_id = f"request-cleaning-{sequence:06d}-{request['room_id']}"
        room_sequence = max((item.get('sequence', 0) for item in state.get('work_tasks', {}).values()
                             if item.get('type') == 'room_cleaning'
                             and item.get('room_id') == request['room_id']), default=0) + 1
        task = {
            'id': task_id, 'type': 'room_cleaning',
            'source': {'kind': 'guest_service_request', 'request_id': request_id},
            'source_request_id': request_id, 'source_request_ids': [request_id],
            'source_event_id': request['manager_forward_event_id'],
            'source_decision_option_id': source_option_id,
            'department': 'housekeeping', 'room_id': request['room_id'],
            'purpose': f"Clean {request['room_id'].replace('_', ' ')} at guest request",
            'priority': 0.5, 'created_at': state['time'], 'due_at': state['time'],
            'review_at': None, 'status': 'available', 'assignee_id': None,
            'owner_id': None, 'progress_seconds': 0,
            'duration_seconds': CLEANING_DURATION_SECONDS, 'sequence': room_sequence, 'updates': [],
        }
        state.setdefault('work_tasks', {})[task_id] = task
        created = True
    else:
        created = False
        task.setdefault('source_request_ids', [])
        if request_id not in task['source_request_ids']:
            task['source_request_ids'].append(request_id)
        task.setdefault('source_request_id', request_id)
        task.setdefault('source_event_id', request['manager_forward_event_id'])
        task['source_decision_option_id'] = source_option_id
        old_due_at = task.get('due_at')
        old_review_at = task.get('review_at')
        if task.get('status') == 'scheduled' and task.get('due_at', state['time']) > state['time']:
            task['due_at'] = state['time']
        if task.get('status') == 'deferred':
            task['due_at'] = state['time']
            task['review_at'] = None
        task['updated_at'] = state['time']
    task['status'] = 'offered'
    task['assignee_id'] = worker_id
    task['owner_id'] = None
    task['manager_id'] = manager_id
    sequence = state.get('manager_task_offer_sequence', 0) + 1
    state['manager_task_offer_sequence'] = sequence
    offer_id = f'manager-offer-{sequence:06d}'
    request.update({'status': 'offered', 'task_id': task['id'], 'offer_id': offer_id})
    task['manager_offer_id'] = offer_id
    offer = {'id': offer_id, 'request_id': request_id, 'task_id': task['id'],
             'manager_id': manager_id, 'worker_id': worker_id, 'status': 'pending',
             'created_at': state['time'], 'source_event_id': request['manager_forward_event_id'],
             'source_decision_option_id': source_option_id, 'event_id': None}
    state.setdefault('manager_task_offers', {})[offer_id] = offer
    state['pending_manager_task_offer_id'] = offer_id
    details = {'offer_id': offer_id, 'request_id': request_id, 'task_id': task['id'],
               'worker_id': worker_id, 'room_id': request['room_id'],
               'source_event_id': request['manager_forward_event_id'],
               'source_option_id': source_option_id}
    if not created:
        details.update({'old_due_at': old_due_at, 'new_due_at': task.get('due_at'),
                        'old_review_at': old_review_at})
    event_kind = 'manager_task_created_and_offered' if created else 'manager_task_linked_and_offered'
    event = make_event(state, event_kind, [manager_id, worker_id], None, details)
    offer['event_id'] = event['id']
    task['assignment_event_id'] = event['id']
    worker.setdefault('pending_observations', []).append({
        'event_id': event['id'], 'kind': 'manager_task_offer', 'time': state['time'],
        'request_id': request_id, 'task_id': task['id'], 'offer_id': offer_id,
        'description': 'The manager offered you a room-cleaning task',
    })
    worker['decision_reasons'] = list(dict.fromkeys(
        [*worker.get('decision_reasons', []), 'manager_task_offer']))
    worker['next_decision_at'] = state['time']
    _clear_request_observation(manager, request.get('manager_forward_event_id'), state['time'], state)
    task.setdefault('updates', []).append({
        'time': state['time'], 'actor_id': manager_id,
        'from': 'available' if created else 'open', 'to': 'offered',
        'offer_id': offer_id, 'assignee_id': worker_id, 'source_request_id': request_id,
    })
    return state, [event]


def resolve_manager_request(state, manager_id, request_id, action, source_option_id):
    manager = state['people'][manager_id]
    request = state.get('guest_service_requests', {}).get(request_id)
    if (not request or request.get('status') != 'forwarded'
            or request.get('manager_id') != manager_id):
        raise ValueError('Manager request is no longer available')
    if action == 'decline':
        request['status'] = 'declined'
        request['decision_option_id'] = source_option_id
        event = make_event(state, 'manager_guest_request_declined', [manager_id], None,
                           {'request_id': request_id, 'room_id': request['room_id'],
                            'source_event_id': request['manager_forward_event_id'],
                            'source_option_id': source_option_id,
                            'reason': 'manager_declined_service_request'})
        request['decision_event_id'] = event['id']
        _clear_request_observation(manager, request.get('manager_forward_event_id'),
                                   state['time'], state)
        return state, [event]
    if action == 'defer':
        review_at = state['time'] + TASK_REVIEW_DELAY_SECONDS
        request.update({'status': 'deferred', 'review_at': review_at,
                        'expires_at': review_at + TASK_REVIEW_DELAY_SECONDS,
                        'decision_option_id': source_option_id})
        event = make_event(state, 'manager_guest_request_deferred', [manager_id], None,
                           {'request_id': request_id, 'room_id': request['room_id'],
                            'review_at': review_at,
                            'source_event_id': request['manager_forward_event_id'],
                            'source_option_id': source_option_id})
        request['decision_event_id'] = event['id']
        _clear_request_observation(manager, request.get('manager_forward_event_id'),
                                   state['time'], state)
        return state, [event]
    raise ValueError(f'Unsupported manager request action: {action}')


def link_manager_request_to_active_task(state, manager_id, request_id, task_id, source_option_id):
    manager = state['people'][manager_id]
    request = state.get('guest_service_requests', {}).get(request_id)
    task = state.get('work_tasks', {}).get(task_id)
    if (not request or request.get('status') != 'forwarded'
            or request.get('manager_id') != manager_id or not task
            or task.get('type') != 'room_cleaning'
            or task.get('room_id') != request.get('room_id')
            or task.get('status') in ('completed', 'cancelled')):
        raise ValueError('Selected active room task is no longer available to link')
    request.update({'status': 'assigned', 'task_id': task_id,
                    'decision_option_id': source_option_id})
    task.setdefault('source_request_ids', [])
    if request_id not in task['source_request_ids']:
        task['source_request_ids'].append(request_id)
    task.setdefault('source_request_id', request_id)
    task.setdefault('source_event_id', request['manager_forward_event_id'])
    task.setdefault('source_decision_option_id', source_option_id)
    task.setdefault('linked_request_event_ids', []).append(request['manager_forward_event_id'])
    event = make_event(state, 'manager_task_linked_to_active_task', [manager_id], None,
                       {'request_id': request_id, 'task_id': task_id,
                        'room_id': request['room_id'],
                        'source_event_id': request['manager_forward_event_id'],
                        'source_option_id': source_option_id})
    request['task_link_event_id'] = event['id']
    _clear_request_observation(manager, request.get('manager_forward_event_id'),
                               state['time'], state)
    return state, [event]


def respond_to_manager_task_offer(state, offer_id, worker_id, action):
    offer = state.get('manager_task_offers', {}).get(offer_id)
    task = state.get('work_tasks', {}).get((offer or {}).get('task_id'))
    worker = state['people'][worker_id]
    if (not offer or offer.get('status') != 'pending'
            or state.get('pending_manager_task_offer_id') != offer_id
            or offer.get('worker_id') != worker_id or not task
            or task.get('assignee_id') != worker_id or task.get('owner_id')
            or worker.get('role') != 'housekeeping'):
        return state, [make_event(state, 'staff_task_offer_response_rejected', [worker_id], None,
                                  {'offer_id': offer_id, 'task_id': (offer or {}).get('task_id'),
                                   'action': action, 'reason': 'offer_not_owned_or_no_longer_pending'})]
    manager_id = offer['manager_id']
    request = state['guest_service_requests'][offer['request_id']]
    if action == 'accept':
        if worker.get('active_work_task_id') or worker.get('paused_work_task_id'):
            return state, [make_event(state, 'staff_task_offer_response_rejected', [worker_id], None,
                                      {'offer_id': offer_id, 'task_id': task['id'],
                                       'action': action, 'reason': 'worker_already_owns_work'})]
        offer['status'] = 'accepted'
        task['status'] = 'available'
        task['assignee_id'] = None
        request['status'] = 'assigned'
        state['pending_manager_task_offer_id'] = None
        accepted = make_event(state, 'staff_task_offer_accepted', [worker_id, manager_id], None,
                              {'offer_id': offer_id, 'request_id': request['id'],
                               'task_id': task['id'], 'room_id': task.get('room_id'),
                               'source_event_id': offer['event_id']})
        _clear_request_observation(worker, offer.get('event_id'), state['time'], state)
        state, claim_events = claim_task(state, task['id'], worker_id)
        worker['active_work_task_id'] = task['id']
        task['acceptance_event_id'] = accepted['id']
        task.setdefault('updates', []).append({
            'time': state['time'], 'actor_id': worker_id, 'from': 'offered', 'to': 'claimed',
            'offer_id': offer_id, 'acceptance_event_id': accepted['id'],
        })
        return state, [accepted, *claim_events]
    if action not in ('decline', 'defer'):
        raise ValueError(f'Unsupported task offer response: {action}')
    offer['status'] = action
    state['pending_manager_task_offer_id'] = None
    request['status'] = 'forwarded'
    task['owner_id'] = None
    task['assignee_id'] = None
    previous = task.get('status')
    if action == 'defer':
        task['status'] = 'deferred'
        task['review_at'] = state['time'] + TASK_REVIEW_DELAY_SECONDS
    else:
        task['status'] = 'available'
        task['review_at'] = None
    response_review_at = task.get('review_at') if action == 'defer' else state['time']
    request['expires_at'] = max(request.get('expires_at', 0),
                                response_review_at + TASK_REVIEW_DELAY_SECONDS)
    task['updated_at'] = state['time']
    event_kind = {'decline': 'staff_task_offer_declined',
                  'defer': 'staff_task_offer_deferred'}[action]
    event = make_event(state, event_kind, [worker_id, manager_id], None,
                       {'offer_id': offer_id, 'request_id': request['id'],
                        'task_id': task['id'], 'previous_status': previous,
                        'room_id': task.get('room_id'),
                        'status': task['status'], 'review_at': task.get('review_at'),
                        'source_event_id': offer['event_id']})
    offer['response_event_id'] = event['id']
    _clear_request_observation(worker, offer.get('event_id'), state['time'], state)
    task.setdefault('updates', []).append({
        'time': state['time'], 'actor_id': worker_id, 'from': 'offered', 'to': task['status'],
        'offer_id': offer_id, 'response_event_id': event['id'],
    })
    manager = state['people'].get(manager_id)
    if manager:
        manager.setdefault('pending_observations', []).append({
            'event_id': event['id'], 'kind': event['kind'], 'time': state['time'],
            'request_id': request['id'], 'task_id': task['id'],
            'description': f'The assigned housekeeper {action}ed the task offer',
        })
        manager['decision_reasons'] = list(dict.fromkeys(
            [*manager.get('decision_reasons', []), 'staff_task_offer_response']))
        manager['next_decision_at'] = state['time']
    return state, [event]


def review_deferred_guest_service_requests(state):
    events = []
    for request in sorted(state.get('guest_service_requests', {}).values(),
                          key=lambda item: item['id']):
        if request.get('status') != 'deferred' or request.get('review_at', state['time'] + 1) > state['time']:
            continue
        request.update({'status': 'forwarded', 'reviewed_at': state['time'], 'review_at': None})
        manager_id = request.get('manager_id')
        event = make_event(state, 'manager_guest_request_review_due',
                           [manager_id] if manager_id else [], None,
                           {'request_id': request['id'], 'room_id': request['room_id']})
        request['review_event_id'] = event['id']
        if manager_id and manager_id in state['people']:
            manager = state['people'][manager_id]
            manager.setdefault('pending_observations', []).append({
                'event_id': event['id'], 'kind': event['kind'], 'time': state['time'],
                'request_id': request['id'],
                'description': 'A deferred room-cleaning request is due for review',
            })
            manager['decision_reasons'] = list(dict.fromkeys(
                [*manager.get('decision_reasons', []), 'guest_service_request_review_due']))
            manager['next_decision_at'] = state['time']
        events.append(event)
    return events


def expire_guest_service_requests(state):
    events = []
    for request in sorted(state.get('guest_service_requests', {}).values(),
                          key=lambda item: item['id']):
        if (request.get('status') not in ('at_reception', 'forwarded')
                or request.get('expires_at', state['time'] + 1) > state['time']):
            continue
        request['status'] = 'expired'
        request['expired_at'] = state['time']
        observers = [request['receptionist_id']]
        if request.get('manager_id'):
            observers.append(request['manager_id'])
        event = make_event(state, 'guest_service_request_expired', observers, 'reception',
                           {'request_id': request['id'], 'room_id': request['room_id'],
                            'service_type': request['service_type']})
        request['expiry_event_id'] = event['id']
        events.append(event)
        for person_id in observers:
            person = state['people'].get(person_id)
            if not person:
                continue
            person.setdefault('pending_observations', []).append({
                'event_id': event['id'], 'kind': 'guest_service_request_expired',
                'time': state['time'], 'location': 'reception', 'request_id': request['id'],
                'description': 'The guest service request expired without a task offer',
            })
            person['decision_reasons'] = list(dict.fromkeys(
                [*person.get('decision_reasons', []), 'guest_service_request_expired']))
            person['next_decision_at'] = state['time']
    return events


def available_tasks(state, department, now=None):
    moment = state['time'] if now is None else now
    return [task for task in state.get('work_tasks', {}).values()
            if task.get('department') == department
            and (task.get('status') == 'available'
                 or task.get('status') == 'scheduled' and task.get('due_at', 0) <= moment)]


def activate_due_tasks(state, now=None, *, work_delta=None):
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
        observers = []
        if task.get('source', {}).get('kind') == 'role_duty_schedule':
            eligible = [person for person in state['people'].values()
                        if person.get('job', {}).get('department') == task.get('department')
                        and person.get('job', {}).get('title') in task.get('job_titles', ())]
            observer_ids = {person['id'] for person in eligible}
            observer_ids.update(person.get('job', {}).get('supervisor_id')
                                for person in eligible
                                if person.get('job', {}).get('supervisor_id'))
            observers = sorted(person_id for person_id in observer_ids
                               if (person := state['people'].get(person_id))
                               and not person.get('escaped') and person.get('health') != 'dead'
                               and person.get('infection', {}).get('status') not in ('turned', 'inactive'))
        event = make_event(state, 'work_task_became_available', observers,
                           task.get('room_id') or task.get('location_id'),
                           {'task_id': task['id'], 'department': task['department'],
                            'task_type': task['type'], 'room_id': task.get('room_id'),
                            'location_id': task.get('location_id'),
                            'source': deepcopy(task['source']), 'due_at': task['due_at'],
                            'due_reason': task.get('due_reason', 'scheduled_due')})
        events.append(event)
        for person_id in observers:
            person = state['people'][person_id]
            person['next_decision_at'] = moment
            person['decision_reasons'] = list(dict.fromkeys(
                [*person.get('decision_reasons', []), 'role_duty_available']))
            person.setdefault('pending_observations', []).append({
                'event_id': event['id'], 'kind': event['kind'], 'time': moment,
                'location': task.get('location_id'), 'task_id': task['id'],
                'description': f"A {task['department']} duty became available"})
            if work_delta is not None:
                work_delta.record_decision_wakeup(person_id, 'role_duty_available', event['id'])
    state, reopened = review_deferred_tasks(state, moment)
    events.extend(reopened)
    return state, events


def _transition(state, task, status, kind, actor_id, details):
    task['status'] = status
    task['updated_at'] = state['time']
    update = {'time': state['time'], 'actor_id': actor_id, 'from': details.pop('from'),
              'to': status, **deepcopy(details)}
    task.setdefault('updates', []).append(update)
    event = make_event(state, kind, [actor_id] if actor_id else [],
                       task.get('room_id') or task.get('location_id'),
                       {'task_id': task['id'], 'department': task['department'],
                        'task_type': task['type'], 'room_id': task.get('room_id'),
                        'source_request_id': task.get('source_request_id'),
                        'source_request_ids': deepcopy(task.get('source_request_ids', [])),
                        'source_event_id': task.get('source_event_id'),
                        'source_decision_option_id': task.get('source_decision_option_id'),
                        'assignment_event_id': task.get('assignment_event_id'),
                        'owner_id': task.get('owner_id'), **deepcopy(details)})
    return event


def claim_task(state, task_id, person_id):
    person = state['people'][person_id]
    if person.get('paused_work_task_id'):
        raise ValueError('Resume, defer or release the paused task before claiming another')
    task = state.get('work_tasks', {}).get(task_id)
    if task and ((task.get('owner_id') and task.get('owner_id') != person_id)
                 or task not in available_tasks(state, 'housekeeping')):
        reason = ('claimed_at_same_boundary' if task.get('owner_id')
                  else 'no_longer_available_at_same_boundary')
        event = make_event(state, 'work_task_claim_lost', [person_id], task.get('room_id'),
                           {'task_id': task_id, 'department': task['department'],
                            'task_type': task['type'], 'room_id': task.get('room_id'),
                            'owner_id': task.get('owner_id'), 'status': task.get('status'),
                            'reason': reason})
        person = state['people'][person_id]
        person.setdefault('pending_observations', []).append({
            'event_id': event['id'], 'kind': event['kind'], 'time': state['time'],
            'location': task.get('room_id'), 'task_id': task_id,
            'description': ('Another worker claimed this task first' if task.get('owner_id')
                            else 'This task is no longer available'),
        })
        person['next_decision_at'] = state['time']
        return state, [event]
    if not task:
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
    linked_request_ids = set(task.get('source_request_ids', []))
    if task.get('source_request_id'):
        linked_request_ids.add(task['source_request_id'])
    for request_id in linked_request_ids:
        service_request = state.get('guest_service_requests', {}).get(request_id)
        if service_request and service_request.get('task_id') == task_id:
            service_request.update({'status': 'completed', 'outcome_event_id': event['id']})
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
        event = _transition(state, task, 'available', 'work_task_available', None,
                            {'from': previous, 'reason': 'defer_review'})
        events.append(event)
        manager = state['people'].get(task.get('manager_id'))
        if manager:
            manager.setdefault('pending_observations', []).append({
                'event_id': event['id'], 'kind': event['kind'], 'time': moment,
                'task_id': task['id'], 'description': 'A deferred manager task is available again',
            })
            manager['decision_reasons'] = list(dict.fromkeys(
                [*manager.get('decision_reasons', []), 'manager_task_review_due']))
            manager['next_decision_at'] = moment
    return state, events

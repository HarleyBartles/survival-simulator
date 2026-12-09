"""Reusable, version-sixteen staff duty tasks."""

from copy import deepcopy

from .v1.events import make_event
from .v4.approaches import _start_activity
from .v4.rules import _cancel_travel
from .v4.travel import _known_route, start_leg
from .v14.tasks import _transition, resume_task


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
        'priority': 0.5,
        'source': {'kind': 'role_duty_schedule', 'template_id': template['id']},
        'sequence': sequence, 'due_at': due_at, 'created_at': 0,
        'status': 'scheduled', 'owner_id': None, 'assignee_id': None,
        'supervisor_id': None, 'due_reason': 'scheduled_duty',
        'progress_seconds': 0, 'updates': [], 'result': None,
    }


def seed_role_duties(state):
    state['role_task_offers'] = {}
    state['role_task_offer_sequence'] = 0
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
    if (person.get('role') == 'guest' or person.get('escaped')
            or person.get('health') == 'dead'
            or person.get('infection', {}).get('status') in ('turned', 'inactive')
            or person.get('active_work_task_id') or person.get('paused_work_task_id')):
        return []
    visible_tasks = [
        task for task in sorted(state.get('work_tasks', {}).values(), key=lambda item: item['id'])
        if task.get('source', {}).get('kind') == 'role_duty_schedule'
        and task.get('department') == job.get('department')
        and job.get('title') in task.get('job_titles', ())
        and task.get('due_at', 0) <= state['time']
        and (task.get('status') == 'available'
             or task.get('status') == 'offered' and task.get('assignee_id') == person_id
             and (state.get('role_task_offers', {}).get(task.get('offer_id')) or {}).get('status')
             == 'accepted')
    ]
    options = [
        {'id': f"work_task:{'claim' if person.get('location') == task.get('location_id') else 'travel'}:{task['id']}",
         'label': (task['purpose'] if person.get('location') == task.get('location_id')
                   else f"Go to {task['location_id'].replace('_', ' ')}: {task['purpose']}"),
         'kind': ('work_task_claim' if person.get('location') == task.get('location_id')
                  else 'work_task_travel'),
         'task_id': task['id'], 'task_type': task['type'],
         'location_id': task['location_id'], 'purpose': task['purpose'],
         'duration_seconds': task['duration_seconds'],
         'source': deepcopy(task['source'])}
        for task in visible_tasks
        if not ((person.get('approach') or {}).get('kind') == 'role_task_travel'
                and (person.get('approach') or {}).get('task_id') == task['id'])
        and (person.get('location') == task.get('location_id')
             or _known_route(state, person, task.get('location_id')) is not None)
    ]
    for offer in sorted(state.get('role_task_offers', {}).values(),
                        key=lambda item: item['id']):
        if offer.get('worker_id') != person_id or offer.get('status') != 'pending':
            continue
        task = state.get('work_tasks', {}).get(offer.get('task_id'))
        if not task or task.get('status') != 'available':
            continue
        eligible = (person.get('job', {}).get('department') == task.get('department')
                    and person.get('job', {}).get('title') in task.get('job_titles', ())
                    and task.get('due_at', 0) <= state['time'])
        if eligible and not person.get('active_work_task_id') and not person.get('paused_work_task_id'):
            options.append({'id': f"role_task_offer:accept:{offer['id']}",
                            'label': f"Accept: {task['purpose']}",
                            'kind': 'role_task_offer_response', 'response': 'accept',
                            'offer_id': offer['id'], 'task_id': task['id']})
        options.extend([
            {'id': f"role_task_offer:decline:{offer['id']}",
             'label': f"Decline: {task['purpose']}",
             'kind': 'role_task_offer_response', 'response': 'decline',
             'offer_id': offer['id'], 'task_id': task['id']},
            {'id': f"role_task_offer:defer:{offer['id']}",
             'label': f"Defer: {task['purpose']}",
             'kind': 'role_task_offer_response', 'response': 'defer',
             'offer_id': offer['id'], 'task_id': task['id']},
        ])

    direct_reports = [report for report in state['people'].values()
                      if report.get('job', {}).get('supervisor_id') == person_id]
    for report in sorted(direct_reports, key=lambda item: item['id']):
        if report.get('escaped'):
            continue
        for task in sorted(state.get('work_tasks', {}).values(), key=lambda item: item['id']):
            if (task.get('source', {}).get('kind') != 'role_duty_schedule'
                    or task.get('status') != 'available'
                    or task.get('due_at', 0) > state['time']
                    or task.get('department') != report.get('job', {}).get('department')
                    or report.get('job', {}).get('title') not in task.get('job_titles', ())):
                continue
            active_duplicate = any(
                offer.get('task_id') == task['id'] and offer.get('worker_id') == report['id']
                and (offer.get('status') == 'pending'
                     or offer.get('status') == 'deferred'
                     and offer.get('review_at', 0) > state['time'])
                for offer in state.get('role_task_offers', {}).values())
            if active_duplicate:
                continue
            options.append({'id': f"role_task_offer:create:{task['id']}:{report['id']}",
                            'label': f"Offer {report['name']} the task: {task['purpose']}",
                            'kind': 'role_task_offer', 'task_id': task['id'],
                            'worker_id': report['id']})
    return options


def visible_duties_for_person(state, person_id):
    person = state['people'][person_id]
    visible_departments = {person.get('job', {}).get('department')}
    visible_departments.update(report.get('job', {}).get('department')
                               for report in state['people'].values()
                               if report.get('job', {}).get('supervisor_id') == person_id)
    visible_titles = {person.get('job', {}).get('title')}
    visible_titles.update(report.get('job', {}).get('title')
                          for report in state['people'].values()
                          if report.get('job', {}).get('supervisor_id') == person_id)
    return [task for task in sorted(state.get('work_tasks', {}).values(),
                                    key=lambda item: item['id'])
            if task.get('source', {}).get('kind') == 'role_duty_schedule'
            and task.get('department') in visible_departments
            and set(task.get('job_titles', ())) & visible_titles
            and task.get('status') not in ('completed', 'blocked', 'cancelled')]


def offers_for_person(state, person_id):
    return [offer for offer in sorted(state.get('role_task_offers', {}).values(),
                                      key=lambda item: item['id'])
            if offer.get('worker_id') == person_id and offer.get('status') == 'pending'
            and (task := state.get('work_tasks', {}).get(offer.get('task_id')))]


def _notify(state, person_id, event, description):
    person = state['people'].get(person_id)
    if not person:
        return
    person.setdefault('pending_observations', []).append({
        'event_id': event['id'], 'kind': event['kind'], 'time': state['time'],
        'location': person.get('location'), 'task_id': event.get('data', {}).get('task_id'),
        'description': description})
    person['decision_reasons'] = list(dict.fromkeys(
        [*person.get('decision_reasons', []), event['kind']]))
    person['next_decision_at'] = state['time']


def _is_eligible_report(state, supervisor_id, worker_id, task):
    supervisor = state['people'].get(supervisor_id) or {}
    worker = state['people'].get(worker_id) or {}
    return bool(worker.get('job', {}).get('supervisor_id') == supervisor_id
                and worker.get('job', {}).get('department') == task.get('department')
                and worker.get('job', {}).get('title') in task.get('job_titles', ())
                and worker.get('role') != 'guest' and not worker.get('escaped')
                and worker.get('health') != 'dead'
                and worker.get('infection', {}).get('status') not in ('turned', 'inactive')
                and supervisor.get('role') != 'guest')


def _release_task_reservation(task):
    task.update({'status': 'available', 'assignee_id': None})
    task.pop('offer_id', None)
    task.pop('offered_by', None)


def _create_offer(state, supervisor_id, option):
    task = state.get('work_tasks', {}).get(option.get('task_id'))
    worker_id = option.get('worker_id')
    if (not task or task.get('source', {}).get('kind') != 'role_duty_schedule'
            or task.get('status') != 'available' or task.get('due_at', 0) > state['time']
            or not _is_eligible_report(state, supervisor_id, worker_id, task)):
        return state, [make_event(state, 'role_task_offer_rejected', [supervisor_id], None,
                                  {'task_id': option.get('task_id'), 'worker_id': worker_id,
                                   'reason': 'task_or_reporting_eligibility_changed'})]
    sequence = state.get('role_task_offer_sequence', 0) + 1
    offer_id = f"role-offer-{sequence:06d}"
    event = make_event(state, 'role_task_offered', [supervisor_id, worker_id],
                       task.get('location_id'), {'offer_id': offer_id, 'task_id': task['id'],
                                                'supervisor_id': supervisor_id,
                                                'worker_id': worker_id,
                                                'purpose': task['purpose'],
                                                'source': deepcopy(task['source'])})
    offer = {'id': offer_id, 'task_id': task['id'], 'supervisor_id': supervisor_id,
             'worker_id': worker_id, 'status': 'pending', 'created_at': state['time'],
             'event_id': event['id'], 'response_event_id': None,
             'review_at': None, 'source_option_id': option['id']}
    state.setdefault('role_task_offers', {})[offer_id] = offer
    state['role_task_offer_sequence'] = sequence
    task.setdefault('offer_event_ids', []).append(event['id'])
    _notify(state, worker_id, event, f"{task['purpose']} was offered by your supervisor")
    return state, [event]


def _respond_to_offer(state, worker_id, option):
    offer = state.get('role_task_offers', {}).get(option.get('offer_id'))
    task = state.get('work_tasks', {}).get((offer or {}).get('task_id'))
    action = option.get('response')
    if (not offer or offer.get('status') != 'pending' or offer.get('worker_id') != worker_id
            or not task or not _is_eligible_report(state, offer.get('supervisor_id'), worker_id, task)
            or task.get('status') != 'available'):
        if offer:
            offer['status'] = 'expired'
            offer['expired_at'] = state['time']
        event = make_event(state, 'role_task_offer_expired', [worker_id], None,
                           {'offer_id': option.get('offer_id'),
                            'task_id': (offer or {}).get('task_id'),
                            'reason': 'worker_or_task_no_longer_eligible'})
        return state, [event]
    worker = state['people'][worker_id]
    worker['pending_observations'] = [
        observation for observation in worker.get('pending_observations', [])
        if observation.get('event_id') != offer.get('event_id')]
    if not any(observation.get('kind') == 'role_task_offered'
               for observation in worker['pending_observations']):
        worker['decision_reasons'] = [reason for reason in worker.get('decision_reasons', [])
                                      if reason != 'role_task_offered']
    if action == 'decline':
        offer.update({'status': 'declined', 'responded_at': state['time']})
        kind = 'role_task_offer_declined'
    elif action == 'defer':
        offer.update({'status': 'deferred', 'responded_at': state['time'],
                      'review_at': state['time'] + 15 * 60})
        kind = 'role_task_offer_deferred'
    elif action == 'accept':
        if state['people'][worker_id].get('active_work_task_id') or state['people'][worker_id].get('paused_work_task_id'):
            event = make_event(state, 'role_task_offer_rejected', [worker_id], None,
                               {'offer_id': offer['id'], 'task_id': task['id'],
                                'reason': 'worker_already_owns_work'})
            return state, [event]
        offer.update({'status': 'accepted', 'responded_at': state['time']})
        task.update({'status': 'offered', 'assignee_id': worker_id,
                     'offer_id': offer['id'], 'offered_by': offer['supervisor_id']})
        event = make_event(state, 'role_task_offer_accepted',
                           [worker_id, offer['supervisor_id']], task.get('location_id'),
                           {'offer_id': offer['id'], 'task_id': task['id'],
                            'supervisor_id': offer['supervisor_id'],
                            'source_event_id': offer['event_id']})
        offer['response_event_id'] = event['id']
        worker = state['people'][worker_id]
        _notify(state, offer['supervisor_id'], event,
                f"{worker.get('name', worker_id)} accepted the duty offer")
        if worker.get('location') == task.get('location_id'):
            interrupted = _cancel_travel(state, worker, 'accepted_role_duty') if worker.get('activity') else []
            task['status'] = 'available'
            state, claimed = _claim(state, worker_id, task)
            offer.update({'status': 'started', 'started_event_id': claimed[-1]['id']})
            return state, [event, *interrupted, *claimed]
        route = _known_route(state, worker, task.get('location_id'))
        if route is None:
            offer.update({'status': 'expired', 'expired_at': state['time']})
            _release_task_reservation(task)
            event = make_event(state, 'role_task_offer_expired',
                               [worker_id, offer['supervisor_id']], worker.get('location'),
                               {'offer_id': offer['id'], 'task_id': task['id'],
                                'reason': 'route_no_longer_known'})
            return state, [event]
        interrupted = _cancel_travel(state, worker, 'accepted_role_duty') if worker.get('activity') else []
        worker['approach'] = {'id': f"approach-{worker_id}-{task['id']}",
                              'kind': 'role_task_travel', 'task_id': task['id'],
                              'offer_id': offer['id'], 'target': task['location_id'],
                              'purpose': task['purpose'],
                              'intention_id': (worker.get('intention') or {}).get('id')}
        travel_event = make_event(state, 'role_task_travel_started', [worker_id],
                                  worker.get('location'),
                                  {'offer_id': offer['id'], 'task_id': task['id'],
                                   'destination': task['location_id'],
                                   'source_event_id': event['id']})
        state, movement = start_leg(state, worker_id, task['location_id'], 'normal',
                                    route=route)
        return state, [event, *interrupted, travel_event, *movement]
    else:
        raise ValueError(f'Unsupported role task offer response: {action}')
    event = make_event(state, kind, [worker_id, offer['supervisor_id']], task.get('location_id'),
                       {'offer_id': offer['id'], 'task_id': task['id'],
                        'supervisor_id': offer['supervisor_id'],
                        'source_event_id': offer['event_id'],
                        **({'review_at': offer['review_at']} if offer.get('review_at') else {})})
    offer['response_event_id'] = event['id']
    _notify(state, offer['supervisor_id'], event,
            f"{state['people'][worker_id].get('name', worker_id)} {action}ed the duty offer")
    return state, [event]


def close_relinquished_task_offers(state, events):
    """Detach started manager offers when the task is released or deferred."""
    emitted = []
    for event in events:
        if event.get('kind') not in ('work_task_released', 'work_task_deferred'):
            continue
        data = event.get('data') or {}
        task = state.get('work_tasks', {}).get(data.get('task_id'))
        offer_id = (task or {}).get('offer_id')
        offer = state.get('role_task_offers', {}).get(offer_id)
        if (not task or not offer or offer.get('status') != 'started'
                or offer.get('task_id') != task.get('id')):
            continue
        if event['kind'] == 'work_task_released':
            _release_task_reservation(task)
        else:
            task.pop('offer_id', None)
            task.pop('offered_by', None)
        offer.update({'status': 'released', 'released_at': state['time']})
        emitted.append(make_event(
            state, 'role_task_offer_released',
            [offer['worker_id'], offer['supervisor_id']],
            task.get('location_id'),
            {'offer_id': offer_id, 'task_id': task['id'],
             'reason': ('worker_released_started_task'
                        if event['kind'] == 'work_task_released'
                        else 'task_deferred_after_offer_started'),
             'source_event_id': event['id']}))
    return emitted


def process_stale_offers(state):
    events = []
    for offer in sorted(state.get('role_task_offers', {}).values(), key=lambda item: item['id']):
        status = offer.get('status')
        if status not in ('pending', 'accepted'):
            continue
        task = state.get('work_tasks', {}).get(offer['task_id']) or {}
        eligible = _is_eligible_report(state, offer.get('supervisor_id'),
                                       offer.get('worker_id'), task)
        accepted_assignment = (status == 'accepted' and task.get('status') == 'offered'
                               and task.get('assignee_id') == offer['worker_id']
                               and task.get('offer_id') == offer['id']
                               and not task.get('owner_id'))
        if status == 'accepted' and accepted_assignment and eligible:
            continue
        if task.get('status') == 'available' and eligible:
            if status == 'pending':
                continue
        if accepted_assignment and not eligible:
            _release_task_reservation(task)
            task.setdefault('updates', []).append({
                'time': state['time'], 'actor_id': None, 'from': 'offered',
                'to': 'available', 'reason': 'offered_worker_no_longer_eligible',
                'offer_id': offer['id']})
            worker = state['people'].get(offer['worker_id']) or {}
            if (worker.get('approach') or {}).get('task_id') == task.get('id'):
                worker['approach'] = None
        offer.update({'status': 'expired', 'expired_at': state['time']})
        worker_claimed_task = task.get('owner_id') == offer['worker_id']
        reason = ('offered_worker_no_longer_eligible' if accepted_assignment and not eligible else
                  'worker_claimed_task' if worker_claimed_task else
                  'worker_or_reporting_eligibility_changed' if not eligible else
                  'task_no_longer_available')
        event = make_event(state, 'role_task_offer_expired',
                           [offer['worker_id'], offer['supervisor_id']], task.get('location_id'),
                           {'offer_id': offer['id'], 'task_id': offer['task_id'],
                            'reason': reason})
        if worker_claimed_task:
            worker = state['people'].get(offer['worker_id']) or {}
            worker['pending_observations'] = [
                observation for observation in worker.get('pending_observations', [])
                if observation.get('event_id') != offer.get('event_id')]
            if not any(observation.get('kind') == 'role_task_offered'
                       for observation in worker['pending_observations']):
                worker['decision_reasons'] = [reason for reason in worker.get('decision_reasons', [])
                                              if reason != 'role_task_offered']
        else:
            worker = state['people'].get(offer['worker_id']) or {}
            if (worker.get('health') != 'dead'
                    and worker.get('infection', {}).get('status') not in ('turned', 'inactive')):
                _notify(state, offer['worker_id'], event, 'The offered duty is no longer available')
            _notify(state, offer['supervisor_id'], event, 'The offered duty is no longer available')
        events.append(event)
    return events


def _claim(state, person_id, task):
    person = state['people'][person_id]
    if (task.get('status') != 'available' or task.get('owner_id')
            or task.get('assignee_id') not in (None, person_id)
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
    interrupted = _cancel_travel(state, person, 'selected_role_duty') if person.get('activity') else []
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
                              **({'offer_id': task['offer_id'],
                                  'offer_event_id': (state.get('role_task_offers', {}).get(
                                      task['offer_id']) or {}).get('event_id')}
                                 if task.get('offer_id') else {}),
                              'source': deepcopy(task['source'])})
    progress = task.get('progress_seconds', 0)
    started, activity_events = _start_activity(
        state, person_id, 'work_task', max(1, task['duration_seconds'] - progress))
    person['activity'].update({'task_id': task['id'], 'purpose': task['purpose'],
                               'location_id': task['location_id'],
                               'started_progress_seconds': progress})
    start_event = make_event(state, 'work_task_started', [person_id], task['location_id'],
                             {'task_id': task['id'], 'task_type': task['type'],
                              'purpose': task['purpose'],
                              'duration_seconds': max(1, task['duration_seconds'] - progress),
                              'source_event_id': claim_event['id']})
    task['started_event_id'] = start_event['id']
    if task.get('offer_id'):
        offer = state.get('role_task_offers', {}).get(task['offer_id'])
        if offer and offer.get('status') == 'accepted':
            offer.update({'status': 'started', 'started_event_id': start_event['id']})
    task.setdefault('updates', []).append({'time': state['time'], 'actor_id': person_id,
                                            'from': 'available', 'to': 'in_progress',
                                            'source_event_id': claim_event['id']})
    return started, [*interrupted, claim_event, *activity_events, start_event]


def _resume_role_duty(state, person_id, task, rng):
    person = state['people'][person_id]
    if task.get('owner_id') != person_id:
        raise ValueError('Only the task owner may resume work')
    if task.get('status') == 'paused':
        transition = resume_task(state, task['id'], person_id)
    elif (task.get('status') == 'in_progress'
          and (person.get('activity') or {}).get('status') == 'interrupted'):
        transition = _transition(state, task, 'claimed', 'work_task_resumed', person_id,
                                 {'from': 'in_progress',
                                  'progress_seconds': task.get('progress_seconds', 0)})
    else:
        raise ValueError('Only paused or interrupted role work may be resumed')
    if person.get('location') != task.get('location_id'):
        route = _known_route(state, person, task['location_id'])
        if not route:
            raise ValueError('Paused duty location is no longer reachable')
        interrupted = _cancel_travel(state, person, 'selected_role_duty') if person.get('activity') else []
        person['approach'] = {'id': f"approach-{person_id}-{task['id']}",
                              'kind': 'role_task_travel', 'task_id': task['id'],
                              'target': task['location_id'], 'purpose': task['purpose'],
                              'source_event_id': transition['id']}
        state, events = start_leg(state, person_id, task['location_id'], 'normal', rng,
                                  route=route)
        return state, [transition, *interrupted, *events]
    return _start_resumed_role_duty(state, person_id, task, transition['id'], rng,
                                    prefix=[transition])


def _start_resumed_role_duty(state, person_id, task, source_event_id, rng=None, *, prefix=None):
    person = state['people'][person_id]
    remaining = max(1, task['duration_seconds'] - task.get('progress_seconds', 0))
    started = _transition(state, task, 'in_progress', 'work_task_started', person_id,
                          {'from': 'claimed', 'source_event_id': source_event_id})
    state, events = _start_activity(state, person_id, 'work_task', remaining, rng)
    person['activity'].update({'task_id': task['id'], 'purpose': task['purpose'],
                               'location_id': task['location_id'],
                               'started_progress_seconds': task.get('progress_seconds', 0),
                               'progress_seconds': task.get('progress_seconds', 0)})
    person['approach'] = {'id': person['activity']['id'], 'kind': 'work_task',
                          'task_id': task['id'], 'target': task['location_id'],
                          'intention_id': (person.get('intention') or {}).get('id')}
    return state, [*(prefix or []), started, *events]


def resolve_option(state, person_id, option, rng):
    if option.get('kind') == 'role_task_offer':
        return _create_offer(state, person_id, option)
    if option.get('kind') == 'role_task_offer_response':
        return _respond_to_offer(state, person_id, option)
    person = state['people'][person_id]
    if option.get('kind') == 'continue_current_activity':
        activity = person.get('activity') or {}
        if activity.get('status') != 'active' or activity.get('ends_at', 0) <= state['time']:
            raise ValueError('There is no active activity to continue')
        handled = {'work_task_became_available', 'role_task_offered'}
        person['pending_observations'] = [item for item in person.get('pending_observations', [])
                                          if item.get('kind') not in handled]
        person['decision_reasons'] = [reason for reason in person.get('decision_reasons', [])
                                      if reason not in handled | {'role_duty_available'}]
        person['next_decision_at'] = activity['ends_at']
        return state, [make_event(state, 'interruption_response', [person_id],
                                  person.get('location'), {'choice': 'continue',
                                                           'activity_id': activity['id']})]
    if option.get('kind') == 'work_task_resume':
        task = state.get('work_tasks', {}).get(option.get('task_id'))
        if task and task.get('source', {}).get('kind') == 'role_duty_schedule':
            return _resume_role_duty(state, person_id, task, rng)
    if option.get('kind') in ('work_task_claim', 'work_task_travel'):
        task_id = option.get('task_id')
        person['pending_observations'] = [
            observation for observation in person.get('pending_observations', [])
            if not (observation.get('kind') == 'work_task_became_available'
                    and observation.get('task_id') == task_id)]
    current_approach = person.get('approach') or {}
    accepted = next((offer for offer in state.get('role_task_offers', {}).values()
                     if offer.get('worker_id') == person_id
                     and offer.get('status') == 'accepted'
                     and offer.get('task_id') == current_approach.get('task_id')),
                    None)
    continuing_accepted_task = (accepted and (
        option.get('id') == 'continue' or
        (option.get('kind') in ('work_task_travel', 'work_task_claim')
         and option.get('task_id') == accepted.get('task_id'))))
    if (accepted and current_approach.get('kind') == 'role_task_travel'
            and not continuing_accepted_task):
        cancelled = _cancel_travel(state, person, 'selected_another_activity')
        task = state['work_tasks'].get(accepted['task_id'])
        if task and task.get('status') == 'offered' and task.get('assignee_id') == person_id:
            _release_task_reservation(task)
        accepted.update({'status': 'released', 'released_at': state['time']})
        event = make_event(state, 'role_task_offer_released',
                           [person_id, accepted['supervisor_id']],
                           task.get('location_id') if task else None,
                           {'offer_id': accepted['id'], 'task_id': accepted['task_id'],
                            'reason': 'worker_selected_another_activity',
                            'source_event_id': accepted.get('response_event_id')})
        state.setdefault('_pending_task_events', []).extend([*cancelled, event])
    if option.get('kind') not in ('work_task_claim', 'work_task_travel'):
        return None
    task = state.get('work_tasks', {}).get(option.get('task_id'))
    if not task or task.get('source', {}).get('kind') != 'role_duty_schedule':
        return None
    if option.get('kind') == 'work_task_travel':
        person = state['people'][person_id]
        route = _known_route(state, person, task.get('location_id'))
        accepted_assignment = (task.get('status') == 'offered'
                               and task.get('assignee_id') == person_id
                               and (state.get('role_task_offers', {}).get(task.get('offer_id'))
                                    or {}).get('status') == 'accepted')
        if ((task.get('status') != 'available' and not accepted_assignment) or not route
                or task.get('department') != (person.get('job') or {}).get('department')
                or (person.get('job') or {}).get('title') not in task.get('job_titles', ())):
            person['next_decision_at'] = state['time']
            event = make_event(state, 'work_task_travel_unavailable', [person_id],
                               person.get('location'), {'task_id': task['id'],
                                                        'reason': 'task_or_route_unavailable'})
            return state, [event]
        interrupted = _cancel_travel(state, person, 'selected_role_duty') if person.get('activity') else []
        person['approach'] = {'id': f"approach-{person_id}-{task['id']}",
                              'kind': 'role_task_travel', 'task_id': task['id'],
                              'target': task['location_id'], 'purpose': task['purpose']}
        travel_event = make_event(state, 'work_task_travel_started', [person_id],
                                  person.get('location'),
                                  {'task_id': task['id'], 'task_type': task['type'],
                                   'destination': task['location_id'], 'route': route})
        state, events = start_leg(state, person_id, task['location_id'], 'normal', rng,
                                  route=route)
        return state, [*interrupted, travel_event, *events]
    return _claim(state, person_id, task)


def complete_role_duty(state, task_id, person_id, *, mode='complete'):
    if mode == 'arrive':
        task = state.get('work_tasks', {}).get(task_id)
        person = state['people'][person_id]
        if (task and task.get('status') == 'claimed' and task.get('owner_id') == person_id
                and person.get('location') == task.get('location_id')):
            return _start_resumed_role_duty(state, person_id, task,
                                            (person.get('approach') or {}).get('source_event_id'))
        accepted_offer = (state.get('role_task_offers', {}).get(task.get('offer_id'))
                          if task else None)
        accepted_assignment = (task and task.get('status') == 'offered'
                               and task.get('assignee_id') == person_id
                               and (accepted_offer or {}).get('status') == 'accepted')
        if (accepted_assignment and not _is_eligible_report(
                state, accepted_offer['supervisor_id'], person_id, task)):
            _release_task_reservation(task)
            accepted_offer.update({'status': 'expired', 'expired_at': state['time']})
            person['approach'] = None
            event = make_event(state, 'role_task_offer_expired',
                               [person_id, accepted_offer['supervisor_id']],
                               person.get('location'),
                               {'offer_id': accepted_offer['id'], 'task_id': task_id,
                                'reason': 'worker_or_reporting_eligibility_changed'})
            _notify(state, person_id, event, 'The offered task is no longer assigned to you')
            return state, [event]
        if (not task or task.get('status') != 'available' and not accepted_assignment
                or person.get('location') != task.get('location_id')):
            event = make_event(state, 'work_task_claim_lost', [person_id],
                               person.get('location'), {'task_id': task_id,
                                                        'reason': 'task_no_longer_available_at_arrival'})
            person['approach'] = None
            _notify(state, person_id, event,
                    'The duty was no longer available when you arrived')
            return state, [event]
        if accepted_assignment:
            task['status'] = 'available'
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

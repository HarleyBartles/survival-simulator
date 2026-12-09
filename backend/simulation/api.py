"""Local API for inspecting and controlling simulation runs."""

import re
from copy import deepcopy
from pathlib import Path
from django.shortcuts import get_object_or_404
from django.utils.decorators import decorator_from_middleware
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from . import services
from config.csrf import LocalPortCsrfViewMiddleware
from .domain.versions import CURRENT_SIMULATION_VERSION, functions_for_version
from .models import Checkpoint, Decision, Moment, SimulationRun
from .replay import ReplayError, announce, fork_run
from .worker_status import current_worker_status


def local_api(methods):
    def decorate(function):
        csrf_protected = decorator_from_middleware(LocalPortCsrfViewMiddleware)(function)
        return api_view(methods)(authentication_classes([])(permission_classes([AllowAny])(csrf_protected)))
    return decorate


def build_roadmap_progress(root):
    root = Path(root)
    roadmap_path = root / '.agents' / 'plans' / 'people-routines-history' / 'roadmap.md'
    plans = []
    for line in roadmap_path.read_text(encoding='utf-8-sig').splitlines():
        if not line.startswith('| 6'):
            continue
        cells = [cell.strip().strip('`') for cell in line.strip().strip('|').split('|')]
        if len(cells) < 8:
            continue
        plan_paths = list(dict.fromkeys(re.findall(r'[A-Za-z0-9_./-]+\.md', cells[3])))
        existing_paths = []
        missing_paths = []
        tasks = []
        for plan_path_text in plan_paths:
            relative_plan = Path(plan_path_text)
            plan_path = (root / relative_plan if relative_plan.parts[:1] == ('.agents',)
                         else roadmap_path.parent / relative_plan)
            if plan_path.is_file():
                existing_paths.append(plan_path_text)
                plan_lines = plan_path.read_text(encoding='utf-8-sig').splitlines()
            else:
                missing_paths.append(plan_path_text)
                continue
            for task_line in plan_lines:
                stripped = task_line.strip()
                marker = stripped[:5].lower()
                if marker in ('- [x]', '- [ ]'):
                    tasks.append({'text': stripped[5:].strip(), 'complete': marker == '- [x]'})
        plan_file_status = ('not_planned' if not plan_paths else
                            'present' if existing_paths else 'missing')
        plans.append({'id': cells[0], 'title': cells[1], 'status': cells[2],
                      'path': existing_paths[0] if existing_paths else None,
                      'paths': plan_paths, 'missing_paths': missing_paths,
                      'plan_file_status': plan_file_status, 'tasks': tasks,
                      'task_complete': sum(task['complete'] for task in tasks),
                      'task_total': len(tasks)})
    done = sum(plan['status'] in ('complete', 'done', 'merged') for plan in plans)
    return {'plans': plans, 'plan_complete': done, 'plan_total': len(plans),
            'task_complete': sum(plan['task_complete'] for plan in plans),
            'task_total': sum(plan['task_total'] for plan in plans)}


@local_api(['GET'])
def roadmap_progress(request):
    root = Path(__file__).resolve().parents[2]
    return Response(build_roadmap_progress(root))


def run_data(run):
    people = list(run.checkpoint['people'].values())
    counts = {'people': len(people), 'uninfected': 0, 'bitten': 0, 'turned': 0,
              'inactive': 0, 'dead': 0, 'escaped': 0}
    for person in people:
        key = ('escaped' if person.get('escaped') else 'dead' if person['health'] == 'dead'
               else person['infection']['status'])
        counts[key] += 1
    return {'id': str(run.id), 'status': run.status, 'time': run.checkpoint['time'],
            'start_time_seconds': run.checkpoint['configuration']['start_time_seconds'],
            'duration': run.checkpoint['configuration']['duration_seconds'],
            'summary': counts, 'resources': run.checkpoint['resources'], 'error': run.error,
            'version': run.checkpoint['version'],
            'pause_requested': run.pause_requested, 'stop_requested': run.stop_requested,
            'parent': str(run.parent_id) if run.parent_id else None,
            'last_moment': run.next_moment - 1 if run.next_moment else None}


@local_api(['GET', 'POST'])
def runs(request):
    if request.method == 'GET':
        ids = list(SimulationRun.objects.order_by('-created_at').values_list('id', flat=True)[:100])
        return Response({'runs': [run_data(SimulationRun.objects.get(pk=run_id)) for run_id in ids]})
    seed = request.data.get('seed')
    if not isinstance(seed, int) or isinstance(seed, bool) or not -(2**63) <= seed < 2**63:
        return Response({'error': 'Seed must be a signed 64-bit integer'}, status=400)
    worker = current_worker_status(CURRENT_SIMULATION_VERSION)
    if worker['online'] and not worker['compatible']:
        return Response({'error': 'The running simulation worker has different versioned rules. Restart it from the same backend checkout as this API.'}, status=503)
    run_id = services.create_run(seed)
    return Response(run_data(SimulationRun.objects.get(pk=run_id)), status=201)


@local_api(['GET'])
def run_detail(request, run_id):
    run = get_object_or_404(SimulationRun, pk=run_id)
    open_moment_id = run.moments.filter(status='open').order_by('id').values_list('id', flat=True).first()
    moment = None
    if open_moment_id is not None:
        moment = Moment.objects.only('id', 'sequence', 'snapshot').get(pk=open_moment_id)
    worker = current_worker_status(run.checkpoint['version'])
    pending = moment.decisions.filter(answer__isnull=True).count() if moment else 0
    answered = moment.decisions.count() - pending if moment else 0
    phase = ('idle' if moment is None else 'waiting_for_worker' if not worker['available']
             else 'waiting_for_decisions' if pending else 'committing')
    visible_state = moment.snapshot if moment else run.checkpoint
    reasons = [{'person_id': person['id'], 'reasons': list(person.get('decision_reasons', []))}
               for person in visible_state['people'].values() if person.get('decision_reasons')]
    recent_ids = list(run.moments.filter(status='committed').order_by('-sequence')
                      .values_list('id', flat=True)[:20])
    recent = list(run.moments.filter(id__in=recent_ids)
                  .values('sequence', 'time', 'created_at', 'committed_at', 'expected_requests'))
    recent.sort(key=lambda item: item['sequence'])
    boundaries = []
    for index, item in enumerate(recent):
        next_time = recent[index + 1]['time'] if index + 1 < len(recent) else run.checkpoint['time']
        boundaries.append({'sequence': item['sequence'], 'game_time': item['time'],
                           'game_seconds': max(0, next_time - item['time']),
                           'wall_seconds': ((item['committed_at'] - item['created_at']).total_seconds()
                                            if item['committed_at'] else None),
                           'decision_count': len(item['expected_requests'])})
    wait_events = list(run.events.order_by('-sequence').values_list('sequence', 'payload')[:200])
    wait_rows = []
    names = {person['id']: person['name'] for person in run.checkpoint['people'].values()}
    for _, payload in wait_events:
        if payload.get('kind') != 'wait_review_due':
            continue
        data = payload.get('data', {})
        person_id = (payload.get('actors') or [None])[0]
        started = data.get('started_at')
        reviewed = data.get('review_at', payload.get('moment'))
        duration = reviewed - started if isinstance(started, int) and isinstance(reviewed, int) else None
        wait_rows.append({'person_id': person_id, 'person_name': names.get(person_id, person_id),
                          'time': reviewed, 'reason': 'scheduled review',
                          'duration_seconds': duration})
    repeat_counts = {}
    for item in wait_rows:
        if item['duration_seconds'] is not None and item['duration_seconds'] <= 600:
            repeat_counts[item['person_id']] = repeat_counts.get(item['person_id'], 0) + 1
    repeated_short_waits = [item for item in wait_rows if repeat_counts.get(item['person_id'], 0) >= 3]
    return Response({**run_data(run), 'worker': worker, 'decision_phase': phase,
                     'open_moment_sequence': moment.sequence if moment else None,
                     'pending_decisions': pending, 'answered_decisions': answered,
                     'decision_reasons': reasons, 'recent_boundaries': boundaries,
                     'recent_wait_reviews': wait_rows[:20], 'repeated_short_waits': repeated_short_waits[:20]})


@local_api(['GET'])
def locations(request, run_id):
    run = get_object_or_404(SimulationRun, pk=run_id)
    state = run.checkpoint
    places = []
    for location_id, location in state['locations'].items():
        occupants = [{'id': p['id'], 'name': p['name'], 'role': p['role'],
                      'health': p['health'], 'infection': p['infection']['status']}
                     for p in state['people'].values() if p['location'] == location_id and not p.get('escaped')]
        places.append({**location, 'occupants': occupants})
    return Response({'locations': places, 'connections': state['connections'], 'doors': state['doors']})


@local_api(['GET'])
def playback(request, run_id):
    run = get_object_or_404(SimulationRun, pk=run_id)
    try:
        sequence = int(request.query_params.get('sequence', '-1'))
        if sequence < -1:
            raise ValueError
    except ValueError:
        return Response({'error': 'Sequence must be -1 or a committed moment number'}, status=400)
    if sequence == -1:
        state = run.initial_state
    else:
        checkpoint = get_object_or_404(Checkpoint, run=run, moment__sequence=sequence, moment__status='committed')
        state = checkpoint.snapshot
    try:
        functions_for_version(state.get('version'))
    except ValueError as error:
        return Response({'error': str(error)}, status=409)
    def playback_task(person):
        task_id = person.get('active_work_task_id') or person.get('paused_work_task_id')
        task = state.get('work_tasks', {}).get(task_id) if task_id else None
        if not task:
            related = []
            for candidate in state.get('work_tasks', {}).values():
                updates = candidate.get('updates', [])
                if (candidate.get('owner_id') == person['id']
                        or candidate.get('assignee_id') == person['id']
                        or candidate.get('completed_by') == person['id']
                        or any(update.get('actor_id') == person['id']
                               or update.get('released_owner_id') == person['id']
                               for update in updates)):
                    related.append(candidate)
            task = max(related, key=lambda item: (item.get('updated_at', -1), item['id']),
                       default=None)
        if not task:
            return None
        updates = task.get('updates', [])
        request = next((item for item in reversed(list(state.get('room_access_requests', {}).values()))
                        if item.get('work_task_id') == task['id']
                        and item.get('requester_id') == person['id']), None)
        waiting_reason = ({'pending': 'Waiting for the room occupant to respond',
                           'expired': 'Nobody responded to the knock',
                           'refused': 'The occupant refused entry',
                           'deferred': 'The occupant asked housekeeping to return later'}
                          .get(request.get('status')) if request else None)
        projected = {key: task.get(key) for key in
                     ('id', 'type', 'purpose', 'room_id', 'location_id', 'status', 'owner_id',
                      'assignee_id', 'source_request_id', 'source_request_ids',
                      'source_event_id', 'source_decision_option_id',
                      'supervisor_id', 'progress_seconds', 'duration_seconds', 'due_at',
                      'review_at', 'result')}
        projected['waiting_reason'] = waiting_reason
        projected['last_outcome'] = ({'status': updates[-1].get('to'),
                                      'reason': updates[-1].get('reason'),
                                      'time': updates[-1].get('time')}
                                     if updates else None)
        return projected

    def playback_requests(person):
        visible = []
        for service_request in state.get('guest_service_requests', {}).values():
            if service_request.get('requester_id') == person['id']:
                visible.append({
                    'id': service_request['id'], 'service_type': service_request['service_type'],
                    'requester_id': person['id'], 'receptionist_id': service_request['receptionist_id'],
                    'room_id': service_request['room_id'], 'status': 'submitted',
                    'created_at': service_request['created_at'],
                })
            elif (service_request.get('receptionist_id') == person['id']
                  or service_request.get('manager_id') == person['id']):
                visible.append({key: service_request.get(key) for key in (
                    'id', 'service_type', 'requester_id', 'receptionist_id', 'manager_id',
                    'room_id', 'status', 'created_at', 'expires_at', 'delivery_event_id',
                    'manager_forward_event_id', 'task_id', 'task_link_event_id')})
        return sorted(visible, key=lambda item: item['id'])

    def playback_task_offers(person):
        legacy = [{key: offer.get(key) for key in (
            'id', 'request_id', 'task_id', 'manager_id', 'worker_id', 'status',
            'created_at', 'event_id', 'response_event_id')}
            for offer in sorted(state.get('manager_task_offers', {}).values(),
                                key=lambda item: item['id'])
            if ((person.get('role') == 'manager' and offer.get('manager_id') == person['id'])
                or (person.get('role') == 'housekeeping' and offer.get('worker_id') == person['id']))]
        return legacy

    def playback_role_task_offers(person):
        return [{key: offer.get(key) for key in (
            'id', 'task_id', 'supervisor_id', 'worker_id', 'status', 'created_at',
            'event_id', 'response_event_id', 'review_at')}
            for offer in sorted(state.get('role_task_offers', {}).values(),
                                key=lambda item: item['id'])
            if person['id'] in (offer.get('supervisor_id'), offer.get('worker_id'))]

    people = [{'id': p['id'], 'name': p['name'], 'role': p['role'],
               'job': deepcopy(p.get('job')) if p.get('role') != 'guest' else None,
               'location': p['location'],
               'health': p['health'], 'infection': p['infection']['status'], 'escaped': p.get('escaped', False),
               'relationships': p['relationships'], 'activity': p.get('activity'),
               'work_task': playback_task(p),
               'service_requests': playback_requests(p), 'task_offers': playback_task_offers(p),
               'role_task_offers': playback_role_task_offers(p),
               'panic': p.get('panic', 0), 'traits': p.get('traits', {}),
               'concerns': p.get('concerns', []), 'history': p.get('history', []),
               'intention': p.get('intention'), 'attempts': p.get('attempts', []),
               'approach': p.get('approach'), 'paused_intention': p.get('paused_intention'),
               'decision_reasons': p.get('decision_reasons', []),
               'pending_observations': p.get('pending_observations', []), 'needs': p.get('needs', {})}
              for p in state['people'].values()]
    return Response({'sequence': sequence, 'time': state['time'], 'start_time_seconds': state['configuration']['start_time_seconds'],
                     'version': state['version'], 'people': people,
                     'events': list(run.events.filter(moment__sequence=sequence).values_list('payload', flat=True))
                     if sequence >= 0 else []})


@local_api(['GET'])
def boundary_summary(request, run_id, sequence):
    run = get_object_or_404(SimulationRun, pk=run_id)
    moment = get_object_or_404(Moment.objects.only(
        'id', 'run_id', 'sequence', 'time', 'status', 'snapshot', 'created_at', 'committed_at'),
        run=run, sequence=sequence)
    if moment.status not in ('committed', 'open'):
        return Response({'error': 'Boundary is not available for tracing'}, status=409)
    checkpoint = (Checkpoint.objects.filter(run=run, moment=moment).only('snapshot').first()
                  if moment.status == 'committed' else None)
    if moment.status == 'committed' and checkpoint is None:
        return Response({'error': 'Committed boundary checkpoint is unavailable'}, status=409)

    previous_time = (Moment.objects.filter(run=run, status='committed', sequence__lt=sequence)
                     .order_by('-sequence').values_list('time', flat=True).first())
    if previous_time is None:
        previous_time = run.initial_state.get('time', moment.time)

    groups = {}
    decisions = list(moment.decisions.only('request_id', 'request', 'answer').order_by('request_id'))
    for decision in decisions:
        packet = decision.request
        context = packet.get('context') or {}
        person_id = packet.get('person_id')
        person = moment.snapshot.get('people', {}).get(person_id, {})
        person_context = context.get('person') or {}
        entry = {'person_id': person_id,
                 'person_name': person_context.get('name') or person.get('name') or person_id,
                 'request_id': decision.request_id}
        reasons = context.get('decision_reasons') or ['unspecified']
        for reason in dict.fromkeys(reasons):
            group = groups.setdefault(reason, {'reason': reason, 'count': 0, 'people': []})
            group['count'] += 1
            group['people'].append(entry)

    event_rows = list(run.events.filter(moment=moment).order_by('sequence').values_list(
        'payload', flat=True))
    event_by_id = {payload.get('id'): payload for payload in event_rows if payload.get('id')}
    events = []
    for payload in event_rows:
        data = payload.get('data') or {}
        events.append({'id': payload.get('id'), 'time': payload.get('moment'),
                       'kind': payload.get('kind'), 'actors': payload.get('actors', []),
                       'location': payload.get('location'),
                       'observed_by': data.get('observed_by', []),
                       'recipients': data.get('recipients', []),
                       'causal_ids': {key: value for key, value in data.items()
                                      if key in ('decision_request_id', 'decision_option_id',
                                                 'source_event_id', 'source_activity_id',
                                                 'source_task_id', 'source_request_id',
                                                 'request_id')},
                       'data': data})

    before_people = moment.snapshot.get('people', {})
    after_people = (checkpoint.snapshot.get('people', {}) if checkpoint
                    else moment.snapshot.get('people', {}))
    history_observers = {}
    history_details = {}
    for person_id, after_person in after_people.items():
        before_event_ids = {item.get('event_id') for item in
                            before_people.get(person_id, {}).get('history', [])
                            if item.get('event_id')}
        for item in after_person.get('history', []):
            event_id = item.get('event_id')
            if event_id and event_id not in before_event_ids and event_id in event_by_id:
                history_observers.setdefault(event_id, set()).add(person_id)
                history_details[(event_id, person_id)] = item

    next_moment = Moment.objects.filter(run=run, sequence=sequence + 1).only('id').first()
    decision_requests_by_observation = {}
    if next_moment is not None:
        for decision in next_moment.decisions.only('request_id', 'request'):
            request_context = decision.request.get('context') or {}
            person_id = decision.request.get('person_id')
            for observation in request_context.get('observations', []):
                event_id = observation.get('event_id')
                if event_id in event_by_id:
                    decision_requests_by_observation.setdefault((event_id, person_id), []).append({
                        'request_id': decision.request_id,
                        'wakeup': 'perceived_event' in request_context.get('decision_reasons', []),
                    })

    observations = []
    for event_id, payload in event_by_id.items():
        data = payload.get('data') or {}
        actors = set(payload.get('actors') or [])
        observed_by = set(data.get('observed_by') or []) | history_observers.get(event_id, set())
        recipients = set(data.get('recipients') or [])
        for person_id in sorted((observed_by | recipients) - actors):
            person = after_people.get(person_id)
            if person is None:
                continue
            request_records = decision_requests_by_observation.get((event_id, person_id), [])
            request_ids = sorted({item['request_id'] for item in request_records})
            detail = history_details.get((event_id, person_id), {})
            observations.append({'event_id': event_id, 'person_id': person_id,
                                 'person_name': person.get('name', person_id),
                                 'kind': detail.get('kind') or payload.get('kind'),
                                 'time': detail.get('time', payload.get('moment')),
                                 'role': 'recipient' if person_id in recipients else 'observer',
                                 'decision_wakeup': any(item['wakeup'] for item in request_records),
                                 'decision_request_ids': request_ids})

    return Response({'sequence': moment.sequence, 'time': moment.time,
                     'boundary_status': moment.status,
                     'elapsed_simulated_seconds': max(0, moment.time - previous_time),
                     'processing_seconds': ((moment.committed_at - moment.created_at).total_seconds()
                                            if moment.committed_at else None),
                     'decision_count': len(decisions),
                     'decision_groups': [groups[key] for key in sorted(groups)],
                     'observations': observations,
                     'events': events})


@local_api(['GET'])
def boundary_person_trace(request, run_id, sequence, person_id):
    run = get_object_or_404(SimulationRun, pk=run_id)
    moment = get_object_or_404(Moment.objects.only(
        'id', 'run_id', 'sequence', 'time', 'status', 'snapshot'),
        run=run, sequence=sequence)
    if moment.status not in ('committed', 'open'):
        return Response({'error': 'Boundary is not available for tracing'}, status=409)
    before = moment.snapshot.get('people', {}).get(person_id)
    checkpoint = (Checkpoint.objects.filter(run=run, moment=moment).only('snapshot').first()
                  if moment.status == 'committed' else None)
    after = checkpoint.snapshot.get('people', {}).get(person_id) if checkpoint else None
    if before is None or (moment.status == 'committed' and after is None):
        return Response({'error': 'Person not found in this boundary'}, status=404)

    decision = next((item for item in moment.decisions.only(
        'request_id', 'request', 'answer').order_by('request_id')
        if item.request.get('person_id') == person_id), None)
    request_id = decision.request_id if decision else None
    event_rows = list(run.events.filter(moment=moment).order_by('sequence').values_list(
        'moment__sequence', 'sequence', 'payload'))
    causal_events = []
    event_ids = set()
    for boundary_sequence, event_sequence, payload in event_rows:
        data = payload.get('data') or {}
        if (person_id in (payload.get('actors') or [])
                or person_id in (data.get('observed_by') or [])
                or person_id in (data.get('recipients') or [])
                or (request_id and data.get('decision_request_id') == request_id)):
            relation = ('role_task' if str(payload.get('kind', '')).startswith(
                ('role_task_', 'work_task_')) else 'person_event')
            causal_events.append((boundary_sequence, event_sequence, payload, relation))
            if payload.get('id'):
                event_ids.add(payload['id'])

    source_event_ids = {data.get('source_event_id') for _, _, payload, _ in causal_events
                        if (data := payload.get('data') or {}).get('source_event_id')}
    adjacent_states = (moment.snapshot, checkpoint.snapshot if checkpoint else {})
    role_offer_ids = set()
    for adjacent_state in adjacent_states:
        role_offer_ids.update(offer.get('id') for offer in adjacent_state.get(
            'role_task_offers', {}).values()
            if person_id in (offer.get('worker_id'), offer.get('supervisor_id')))
    task_ids = {task.get('id') for state in adjacent_states
                for task in state.get('work_tasks', {}).values()
                if person_id in (task.get('owner_id'), task.get('assignee_id'),
                                 task.get('completed_by'), task.get('supervisor_id'))}
    task_ids.update(offer.get('task_id') for adjacent_state in adjacent_states
                    for offer in adjacent_state.get('role_task_offers', {}).values()
                    if person_id in (offer.get('worker_id'), offer.get('supervisor_id')))
    role_offer_ids.discard(None)
    task_ids.discard(None)
    for boundary_sequence, event_sequence, payload in event_rows:
        data = payload.get('data') or {}
        if (data.get('offer_id') in role_offer_ids or data.get('task_id') in task_ids) and (
                person_id in (payload.get('actors') or [])
                or person_id in (data.get('worker_id'), data.get('supervisor_id'))):
            if payload.get('id') not in event_ids:
                causal_events.append((boundary_sequence, event_sequence, payload, 'role_task'))
                if payload.get('id'):
                    event_ids.add(payload['id'])
    activity_ids = {person.get('activity', {}).get('id') for person in (before, after or {})
                    if isinstance(person.get('activity'), dict)}
    activity_ids.discard(None)
    linked_boundaries = [value for value in (sequence - 1, sequence + 1) if value >= 0]
    if linked_boundaries:
        adjacent_rows = run.events.filter(moment__sequence__in=linked_boundaries).order_by(
            'sequence').values_list('moment__sequence', 'sequence', 'payload')
        direct_event_ids = set(event_ids)
        for boundary_sequence, event_sequence, payload in adjacent_rows:
            data = payload.get('data') or {}
            link = None
            task_participants = set(payload.get('actors') or [])
            task_participants.update(data.get('observed_by') or [])
            task_participants.update(data.get('recipients') or [])
            task_participants.update((data.get('worker_id'), data.get('supervisor_id')))
            if payload.get('id') in source_event_ids or data.get('source_event_id') in direct_event_ids:
                link = 'source_event'
            elif data.get('source_activity_id') in activity_ids or data.get('activity_id') in activity_ids:
                link = 'source_activity'
            elif ((data.get('source_task_id') in task_ids or data.get('task_id') in task_ids)
                  and person_id in task_participants):
                link = 'source_task'
            if link:
                causal_events.append((boundary_sequence, event_sequence, payload, link))
                if payload.get('id'):
                    event_ids.add(payload['id'])

    previous_history_ids = {item.get('event_id') for item in
                             before.get('history', []) if item.get('event_id')}
    observations = [item for item in (after or {}).get('history', [])
                    if item.get('event_id') in event_ids
                    and item.get('event_id') not in previous_history_ids]
    person_fields = ('location', 'status', 'health', 'infection', 'panic', 'needs',
                     'intention', 'approach', 'activity', 'active_work_task_id',
                     'paused_work_task_id', 'known_location')

    def person_tasks(state):
        fields = ('id', 'type', 'purpose', 'room_id', 'location_id', 'status', 'owner_id', 'assignee_id',
                  'completed_by', 'source_event_id', 'source_request_id', 'source_request_ids',
                  'source_decision_option_id', 'progress_seconds', 'duration_seconds',
                  'due_at', 'review_at', 'last_outcome', 'supervisor_id', 'result')
        return [{key: deepcopy(task.get(key)) for key in fields if key in task}
                for task in sorted(state.get('work_tasks', {}).values(), key=lambda item: item['id'])
                if person_id in (task.get('owner_id'), task.get('assignee_id'),
                                 task.get('completed_by'), task.get('supervisor_id'))
                or any(offer.get('task_id') == task.get('id') and person_id in (
                    offer.get('worker_id'), offer.get('supervisor_id'))
                    for offer in state.get('role_task_offers', {}).values())]

    def person_role_offers(state):
        fields = ('id', 'task_id', 'supervisor_id', 'worker_id', 'status',
                  'created_at', 'event_id', 'response_event_id', 'review_at')
        return [{key: deepcopy(offer.get(key)) for key in fields if key in offer}
                for offer in sorted(state.get('role_task_offers', {}).values(),
                                    key=lambda item: item['id'])
                if person_id in (offer.get('worker_id'), offer.get('supervisor_id'))]

    failure = (run.error if decision and run.error
               and run.error.get('request_id') == request_id else None)
    return Response({'sequence': moment.sequence, 'time': moment.time,
                     'person_id': person_id,
                     'decision': ({'request_id': request_id,
                                   'status': ('answered' if decision.answer is not None else
                                              'failed' if failure else 'pending'),
                                   'request': decision.request,
                                   'answer': decision.answer,
                                   'failure': failure} if decision else None),
                     'before': {key: before.get(key) for key in person_fields if key in before},
                     'after': ({key: after.get(key) for key in person_fields if key in after}
                               if after else None),
                     'before_tasks': person_tasks(moment.snapshot),
                     'after_tasks': person_tasks(checkpoint.snapshot) if checkpoint else [],
                     'before_offers': person_role_offers(moment.snapshot),
                     'after_offers': person_role_offers(checkpoint.snapshot) if checkpoint else [],
                     'observations': observations,
                     'boundary_status': moment.status,
                     'events': [{'id': event.get('id'), 'time': event.get('moment'),
                                 'boundary_sequence': boundary_sequence,
                                 'causal_relation': relation,
                                 'kind': event.get('kind'), 'actors': event.get('actors', []),
                                 'location': event.get('location'), 'data': event.get('data') or {}}
                                for boundary_sequence, _, event, relation in sorted(
                                    causal_events, key=lambda item: (item[0], item[1]))]})


@local_api(['GET'])
def person_detail(request, run_id, person_id):
    run = get_object_or_404(SimulationRun, pk=run_id)
    state = run.checkpoint
    stored_person = state['people'].get(person_id)
    if stored_person is None:
        return Response({'error': 'Person not found'}, status=404)
    person = deepcopy(stored_person)
    person['service_requests'] = []
    for service_request in state.get('guest_service_requests', {}).values():
        if service_request.get('requester_id') == person_id:
            person['service_requests'].append({
                'id': service_request['id'], 'service_type': service_request['service_type'],
                'requester_id': person_id, 'receptionist_id': service_request['receptionist_id'],
                'room_id': service_request['room_id'], 'status': 'submitted',
                'created_at': service_request['created_at'],
            })
        elif (service_request.get('receptionist_id') == person_id
              or service_request.get('manager_id') == person_id):
            person['service_requests'].append({key: deepcopy(service_request.get(key)) for key in (
                'id', 'service_type', 'requester_id', 'receptionist_id', 'manager_id',
                'room_id', 'status', 'created_at', 'expires_at', 'delivery_event_id',
                'manager_forward_event_id', 'task_id', 'task_link_event_id', 'outcome_event_id')})
    person['task_offers'] = [{key: deepcopy(offer.get(key)) for key in (
        'id', 'request_id', 'task_id', 'manager_id', 'worker_id', 'status',
        'created_at', 'event_id', 'response_event_id')}
        for offer in sorted(state.get('manager_task_offers', {}).values(),
                            key=lambda item: item['id'])
        if ((stored_person.get('role') == 'manager' and offer.get('manager_id') == person_id)
            or (stored_person.get('role') == 'housekeeping' and offer.get('worker_id') == person_id))]
    person['role_task_offers'] = [{key: deepcopy(offer.get(key)) for key in (
        'id', 'task_id', 'supervisor_id', 'worker_id', 'status', 'created_at',
        'event_id', 'response_event_id', 'review_at')}
        for offer in sorted(state.get('role_task_offers', {}).values(),
                            key=lambda item: item['id'])
        if person_id in (offer.get('worker_id'), offer.get('supervisor_id'))]
    relevant_request_ids = {item['id'] for item in person['service_requests']}
    relevant_tasks = []
    for task in state.get('work_tasks', {}).values():
        request_ids = set(task.get('source_request_ids', []))
        if task.get('source_request_id'):
            request_ids.add(task['source_request_id'])
        if (stored_person.get('role') == 'receptionist' and task.get('type') == 'reception_post'
                and task.get('owner_id') == person_id):
            visible = True
        elif stored_person.get('role') == 'manager' and request_ids & relevant_request_ids:
            visible = True
        elif stored_person.get('role') == 'housekeeping' and (
                task.get('owner_id') == person_id or task.get('assignee_id') == person_id
                or task.get('completed_by') == person_id):
            visible = True
        elif task.get('source', {}).get('kind') == 'role_duty_schedule' and person_id in (
                task.get('owner_id'), task.get('assignee_id'), task.get('completed_by'),
                task.get('supervisor_id')):
            visible = True
        elif any(offer.get('task_id') == task.get('id') and person_id in (
                offer.get('worker_id'), offer.get('supervisor_id'))
                 for offer in state.get('role_task_offers', {}).values()):
            visible = True
        else:
            visible = False
        if visible:
            relevant_tasks.append({key: deepcopy(task.get(key)) for key in (
                'id', 'type', 'purpose', 'room_id', 'location_id', 'status', 'owner_id', 'assignee_id',
                'source_request_id', 'source_request_ids', 'source_event_id',
                'source_decision_option_id', 'assignment_event_id', 'progress_seconds',
                'duration_seconds', 'due_at', 'review_at', 'supervisor_id', 'result')})
    person['work_tasks'] = sorted(relevant_tasks, key=lambda item: item['id'])
    checkpoint_people = run.checkpoint['people']
    related_people = []
    for relationship in person.get('relationships', []):
        target_id = relationship.get('person_id')
        target = checkpoint_people.get(target_id)
        if target is None:
            continue
        related_people.append({
            'person_id': target_id, 'name': target['name'], 'role': target['role'],
            'relationship_role': relationship.get('relationship_role'),
            'care_role': relationship.get('care_role'), 'trust': relationship.get('trust'),
            'importance': relationship.get('importance'),
            'description': relationship.get('description'),
        })
    caregiver_id = person.get('temporary_caregiver_id')
    if caregiver_id and not any(item['person_id'] == caregiver_id for item in related_people):
        caregiver = checkpoint_people.get(caregiver_id)
        if caregiver:
            related_people.append({'person_id': caregiver_id, 'name': caregiver['name'],
                                   'role': caregiver['role'], 'relationship_role': None,
                                   'care_role': 'temporary_caregiver', 'trust': None,
                                   'importance': None, 'description': 'Recorded temporary care'})
    try:
        before = request.query_params.get('before')
        before = int(before) if before is not None else None
        limit = int(request.query_params.get('limit', '50'))
        if (before is not None and before < 0) or not 1 <= limit <= 100:
            raise ValueError
    except ValueError:
        return Response({'error': 'Decision cursor must be nonnegative and limit must be 1 to 100'}, status=400)
    query = Decision.objects.filter(moment__run=run, request__person_id=person_id)
    if before is not None:
        query = query.filter(moment__sequence__lt=before)
    rows = list(query.order_by('-moment__sequence').values(
        'request_id', 'request', 'answer', 'moment__sequence')[:limit + 1])
    has_more = len(rows) > limit
    decisions = rows[:limit]
    for decision in decisions:
        decision['moment_sequence'] = decision.pop('moment__sequence')
    next_cursor = decisions[-1]['moment_sequence'] if has_more else None
    return Response({'person': person, 'related_people': related_people, 'clock': {
        'start_time_seconds': run.checkpoint['configuration']['start_time_seconds'],
        'elapsed_seconds': run.checkpoint['time']},
        'decisions': decisions, 'next_decision_cursor': next_cursor})


@local_api(['GET'])
def events(request, run_id):
    run = get_object_or_404(SimulationRun, pk=run_id)
    try:
        cursor = int(request.query_params.get('cursor', '0'))
        limit = int(request.query_params.get('limit', '100'))
        if cursor < 0 or not 1 <= limit <= 100:
            raise ValueError
    except ValueError:
        return Response({'error': 'Cursor must be nonnegative and limit must be 1 to 100'}, status=400)
    rows = list(run.events.filter(sequence__gt=cursor).order_by('sequence')[:limit + 1])
    page = rows[:limit]
    return Response({'events': [row.payload for row in page],
                     'next_cursor': page[-1].sequence if len(rows) > limit else None})


@local_api(['POST'])
def control(request, run_id, action):
    run = get_object_or_404(SimulationRun, pk=run_id)
    allowed = {'start': {'ready'}, 'resume': {'paused'}, 'retry': {'decision_failed'},
               'pause': {'running'}, 'stop': {'ready', 'running', 'paused', 'decision_failed'}}
    if action not in allowed:
        return Response({'error': 'Unknown action'}, status=404)
    if run.status not in allowed[action]:
        return Response({'error': f'Cannot {action} a run in state {run.status}'}, status=409)
    if action in ('start', 'resume', 'retry'):
        worker = current_worker_status(run.checkpoint['version'])
        if not worker['available']:
            if worker['online']:
                return Response({'error': 'The running simulation worker has different versioned rules. Restart it from the same backend checkout as this API.'}, status=503)
            return Response({'error': 'The simulation worker is offline. Start the worker service before starting a run.'},
                            status=503)
    try:
        if action in ('start', 'resume', 'retry'):
            services.resume_run(run_id)
        elif action == 'pause':
            services.pause_run(run_id)
        else:
            services.stop_run(run_id)
    except services.RunStateError as error:
        return Response({'error': str(error)}, status=409)
    run.refresh_from_db()
    return Response(run_data(run))


@local_api(['POST'])
def announcements(request, run_id):
    get_object_or_404(SimulationRun, pk=run_id)
    try:
        result = announce(run_id, dict(request.data))
    except services.RunStateError as error:
        return Response({'error': str(error)}, status=409)
    except (ValueError, TypeError) as error:
        return Response({'error': str(error)}, status=400)
    return Response(result, status=201)


@local_api(['POST'])
def fork(request, run_id):
    get_object_or_404(SimulationRun, pk=run_id)
    try:
        child_id = fork_run(run_id, request.data.get('sequence'))
    except ReplayError as error:
        return Response({'error': str(error)}, status=400)
    return Response(run_data(SimulationRun.objects.get(pk=child_id)), status=201)

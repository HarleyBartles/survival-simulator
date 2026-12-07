"""Local API for inspecting and controlling simulation runs."""

from django.shortcuts import get_object_or_404
from django.utils.decorators import decorator_from_middleware
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from . import services
from config.csrf import LocalPortCsrfViewMiddleware
from .domain.versions import CURRENT_SIMULATION_VERSION, functions_for_version
from .models import Checkpoint, Decision, SimulationRun
from .replay import ReplayError, announce, fork_run
from .worker_status import current_worker_status


def local_api(methods):
    def decorate(function):
        csrf_protected = decorator_from_middleware(LocalPortCsrfViewMiddleware)(function)
        return api_view(methods)(authentication_classes([])(permission_classes([AllowAny])(csrf_protected)))
    return decorate


def run_data(run):
    people = list(run.checkpoint['people'].values())
    counts = {'people': len(people), 'uninfected': 0, 'bitten': 0, 'turned': 0,
              'inactive': 0, 'dead': 0, 'escaped': 0}
    for person in people:
        key = ('escaped' if person.get('escaped') else 'dead' if person['health'] == 'dead'
               else person['infection']['status'])
        counts[key] += 1
    return {'id': str(run.id), 'status': run.status, 'time': run.checkpoint['time'],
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
    moment = run.moments.filter(status='open').order_by('id').first()
    worker = current_worker_status(run.checkpoint['version'])
    pending = moment.decisions.filter(answer__isnull=True).count() if moment else 0
    answered = moment.decisions.count() - pending if moment else 0
    phase = ('idle' if moment is None else 'waiting_for_worker' if not worker['available']
             else 'waiting_for_decisions' if pending else 'committing')
    visible_state = moment.snapshot if moment else run.checkpoint
    reasons = [{'person_id': person['id'], 'reasons': list(person.get('decision_reasons', []))}
               for person in visible_state['people'].values() if person.get('decision_reasons')]
    return Response({**run_data(run), 'worker': worker, 'decision_phase': phase,
                     'pending_decisions': pending, 'answered_decisions': answered,
                     'decision_reasons': reasons})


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
    people = [{'id': p['id'], 'name': p['name'], 'role': p['role'], 'location': p['location'],
               'health': p['health'], 'infection': p['infection']['status'], 'escaped': p.get('escaped', False),
               'relationships': p['relationships'], 'activity': p.get('activity'),
               'intention': p.get('intention'), 'attempts': p.get('attempts', []),
               'approach': p.get('approach'), 'paused_intention': p.get('paused_intention'),
               'decision_reasons': p.get('decision_reasons', []),
               'pending_observations': p.get('pending_observations', []), 'needs': p.get('needs', {})}
              for p in state['people'].values()]
    return Response({'sequence': sequence, 'time': state['time'], 'version': state['version'], 'people': people,
                     'events': list(run.events.filter(moment__sequence=sequence).values_list('payload', flat=True))
                     if sequence >= 0 else []})


@local_api(['GET'])
def person_detail(request, run_id, person_id):
    run = get_object_or_404(SimulationRun, pk=run_id)
    person = run.checkpoint['people'].get(person_id)
    if person is None:
        return Response({'error': 'Person not found'}, status=404)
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
    return Response({'person': person, 'decisions': decisions, 'next_decision_cursor': next_cursor})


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

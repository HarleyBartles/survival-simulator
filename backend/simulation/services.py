"""Transactional run state and decision barriers."""

from copy import deepcopy

from django.db import transaction
from django.utils import timezone

from .domain.v1.actions import available_actions, resolve_actions
from .domain.v1.perception import perceive
from .domain.randomness import restore
from .domain.v1.rules import advance_world
from .domain.v1.scheduler import action_duration, prepare_decisions
from .domain.versions import functions_for_version, scenario_for_version
from .models import Checkpoint, Decision, Moment, SimulationRun, WorldEvent


class RunStateError(ValueError):
    pass


class IncompleteMoment(RunStateError):
    pass


class InvalidAnswer(RunStateError):
    pass


def _open_moment(run, lock=False):
    query = run.moments.filter(status='open').order_by('id')
    if lock:
        query = query.select_for_update()
    moment_id = query.values_list('id', flat=True).first()
    return Moment.objects.get(pk=moment_id) if moment_id is not None else None


def _assert_lease(run, token):
    if token is not None and (run.lease_token != token or run.lease_until is None or run.lease_until <= timezone.now()):
        raise RunStateError('Worker lease is no longer valid')


def create_run(seed, version=2):
    try:
        state = scenario_for_version(version, seed)
    except ValueError as error:
        raise RunStateError(str(error)) from error
    return SimulationRun.objects.create(initial_state=state, checkpoint=deepcopy(state)).pk


@transaction.atomic
def resume_run(run_id):
    run = SimulationRun.objects.select_for_update().get(pk=run_id)
    if run.status not in ('ready', 'paused', 'decision_failed'):
        raise RunStateError('Run cannot be resumed from its current status')
    run.status = 'running'
    run.pause_requested = False
    run.error = None
    run.save(update_fields=['status', 'pause_requested', 'error'])


@transaction.atomic
def pause_run(run_id):
    run = SimulationRun.objects.select_for_update().get(pk=run_id)
    if run.status != 'running':
        raise RunStateError('Only a running run can be paused')
    if run.moments.filter(status='open').exists():
        run.pause_requested = True
    else:
        run.status = 'paused'
    run.save(update_fields=['status', 'pause_requested'])


@transaction.atomic
def stop_run(run_id):
    run = SimulationRun.objects.select_for_update().get(pk=run_id)
    if run.status in ('completed', 'stopped'):
        raise RunStateError('Run is already terminal')
    if run.status == 'running' and run.moments.filter(status='open').exists():
        run.stop_requested = True
    else:
        run.status = 'stopped'
    run.save(update_fields=['status', 'stop_requested'])


@transaction.atomic
def prepare_moment(run_id, person_ids=None):
    run = SimulationRun.objects.select_for_update().get(pk=run_id)
    existing = _open_moment(run, lock=True)
    if existing and run.status == 'running':
        try:
            functions_for_version(existing.snapshot.get('version'))
        except ValueError as error:
            raise RunStateError(str(error)) from error
        return existing
    if run.status != 'running' or run.pause_requested or run.stop_requested:
        raise RunStateError('Run is not accepting a new moment')
    state = deepcopy(run.checkpoint)
    try:
        domain = functions_for_version(state.get('version'))
    except ValueError as error:
        raise RunStateError(str(error)) from error
    ids = person_ids if person_ids is not None else [request['person_id'] for request in domain['prepare_decisions'](state)]
    if len(ids) != len(set(ids)):
        raise RunStateError('A person can have only one decision in a moment')
    moment = Moment.objects.create(run=run, sequence=run.next_moment, time=state['time'], snapshot=state)
    request_ids = []
    for person_id in ids:
        options = domain['available_actions'](state, person_id)
        if not options:
            continue
        request_id = f'{moment.sequence}:{person_id}'
        request = {'id': request_id, 'person_id': person_id, 'moment': state['time'],
                   'context': domain['perceive'](state, person_id), 'options': options}
        Decision.objects.create(moment=moment, request_id=request_id, request=request)
        request_ids.append(request_id)
    moment.expected_requests = request_ids
    moment.save(update_fields=['expected_requests'])
    return moment


@transaction.atomic
def record_answer(run_id, answer, lease_token=None):
    run = SimulationRun.objects.select_for_update().get(pk=run_id)
    _assert_lease(run, lease_token)
    if run.status != 'running':
        raise RunStateError('Run is not running')
    decision = Decision.objects.select_for_update().filter(
        moment__run=run, moment__status='open', request_id=answer.get('request_id')).first()
    if decision is None:
        raise InvalidAnswer('Decision request is not pending')
    if answer.get('option_id') not in {option['id'] for option in decision.request['options']}:
        raise InvalidAnswer('Answer was not one of the offered options')
    if decision.answer is not None and decision.answer != answer:
        raise InvalidAnswer('Decision already has a different answer')
    if decision.answer is None:
        decision.answer = answer
        decision.save(update_fields=['answer'])


def evolve_moment(snapshot, decisions):
    """Reproduce a committed moment from its frozen state and recorded answers."""
    version = snapshot.get('version')
    try:
        functions_for_version(version)
    except ValueError as error:
        raise RunStateError(str(error)) from error
    if version == 1:
        return evolve_moment_v1(snapshot, decisions)
    if version == 2:
        from .domain.v2.rules import evolve_moment_v2
        return evolve_moment_v2(snapshot, decisions)
    raise RunStateError(f"Unsupported snapshot version: {version}")


def evolve_moment_v1(snapshot, decisions):
    """Apply one recorded decision barrier using the frozen version-1 rules."""
    actions = [{'person_id': decision.request['person_id'], 'option_id': decision.answer['option_id']}
               for decision in decisions]
    state, events = resolve_actions(snapshot, actions, restore(snapshot['random_state']))
    for action in actions:
        person = state['people'][action['person_id']]
        person['next_decision_at'] = state['time'] + action_duration(action['option_id'])
    history_lengths = {person_id: len(person['history']) for person_id, person in state['people'].items()}
    duration = state['configuration']['duration_seconds']
    boundary = min(state['time'] + state['configuration']['routine_step_seconds'], duration)
    recipients = {event['data']['recipient'] for event in events
                  if event['kind'] == 'message_shared' and 'recipient' in event['data']}
    if recipients:
        boundary = min(boundary, state['time'] + 1)
        for recipient in recipients:
            state['people'][recipient]['next_decision_at'] = boundary
    if any(available_actions(state, person_id) for person_id in state['people']) and state['time'] < duration:
        state, world_events = advance_world(state, boundary, restore(state['random_state']))
        events.extend(world_events)
        important = {event['id'] for event in world_events if event['kind'] in
                     ('turned', 'bitten', 'zombie_moved', 'died', 'power_lost', 'restraint_released')}
        for person_id, person in state['people'].items():
            recent = person['history'][history_lengths[person_id]:]
            if any(item['event_id'] in important for item in recent):
                person['next_decision_at'] = state['time']
    return state, events


def has_eligible_actor(snapshot):
    version = snapshot.get('version')
    try:
        functions_for_version(version)
    except ValueError as error:
        raise RunStateError(str(error)) from error
    if version == 1:
        return any(available_actions(snapshot, person_id) for person_id in snapshot['people'])
    if version == 2:
        from .domain.v2.scheduler import has_eligible_actor_v2
        return has_eligible_actor_v2(snapshot)
    raise RunStateError(f'Unsupported snapshot version: {version}')


@transaction.atomic
def commit_moment(run_id, lease_token=None):
    run = SimulationRun.objects.select_for_update().get(pk=run_id)
    _assert_lease(run, lease_token)
    moment = _open_moment(run, lock=True)
    if moment is None:
        return run.checkpoint
    if run.status != 'running':
        raise RunStateError('Run is not running')
    decisions = list(moment.decisions.order_by('request_id'))
    if sorted(moment.expected_requests) != sorted(decision.request_id for decision in decisions) or any(decision.answer is None for decision in decisions):
        raise IncompleteMoment('A required decision has no valid answer')
    state, events = evolve_moment(moment.snapshot, decisions)
    duration = state['configuration']['duration_seconds']
    for event in events:
        WorldEvent.objects.create(run=run, moment=moment, sequence=int(event['id'].removeprefix('event-')), payload=event)
    Checkpoint.objects.create(run=run, moment=moment, snapshot=state)
    moment.status = 'committed'
    moment.save(update_fields=['status'])
    run.checkpoint = state
    run.next_moment += 1
    if state['time'] >= duration or not has_eligible_actor(state):
        run.status = 'completed'
    elif run.stop_requested:
        run.status = 'stopped'
        run.stop_requested = False
    elif run.pause_requested:
        run.status = 'paused'
        run.pause_requested = False
    run.save(update_fields=['checkpoint', 'next_moment', 'status', 'pause_requested', 'stop_requested'])
    return state

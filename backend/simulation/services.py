"""Transactional run state and decision barriers."""

from copy import deepcopy

from django.db import transaction
from django.db.models.deletion import ProtectedError
from django.utils import timezone

from .domain.versions import CURRENT_SIMULATION_VERSION, functions_for_version, scenario_for_version
from .domain.ownership import OwnedSimulationState
from .models import Checkpoint, Decision, Moment, SimulationRun, WorldEvent

TERMINAL_RUN_RETENTION_TARGET = 5
TERMINAL_RUN_STATUSES = ('completed', 'stopped')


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


def create_run(seed, version=None):
    version = CURRENT_SIMULATION_VERSION if version is None else version
    try:
        state = scenario_for_version(version, seed)
    except ValueError as error:
        raise RunStateError(str(error)) from error
    with transaction.atomic():
        prune_terminal_runs()
        return SimulationRun.objects.create(initial_state=state, checkpoint=deepcopy(state)).pk


def prune_terminal_runs(target_runs=TERMINAL_RUN_RETENTION_TARGET):
    """Keep the newest terminal runs without deleting nonterminal runs or retained parents."""
    if target_runs < 0:
        raise ValueError('target_runs must be non-negative')

    with transaction.atomic():
        terminal_runs = list(
            SimulationRun.objects.select_for_update()
            .filter(status__in=TERMINAL_RUN_STATUSES)
            .only('id', 'parent_id', 'created_at')
            .order_by('-created_at', '-pk'))
        deleted = 0
        for run in terminal_runs[target_runs:]:
            try:
                run.delete()
            except ProtectedError:
                # A newer retained fork still references this run as its parent.
                continue
            deleted += 1
        return deleted


def prune_terminal_runs_after_commit(status):
    """Prune only after the status change releases its row lock."""
    if status in TERMINAL_RUN_STATUSES:
        transaction.on_commit(prune_terminal_runs, robust=True)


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
    prune_terminal_runs_after_commit(run.status)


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
    eligible = [request['person_id'] for request in domain['prepare_decisions'](state)]
    ids = person_ids if person_ids is not None else eligible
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
                   'simulation_version': state['version'],
                   'context': domain['perceive'](state, person_id), 'options': options}
        for metadata_key in ('context_semantics_version', 'decision_context_mode'):
            if metadata_key in domain:
                request[metadata_key] = domain[metadata_key]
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


@transaction.atomic
def record_relationship_importance_update(run_id, request_id, evidence, lease_token=None):
    """Persist an optional post-resolution Jev result without changing the Choice answer."""
    run = SimulationRun.objects.select_for_update().get(pk=run_id)
    _assert_lease(run, lease_token)
    decision = Decision.objects.select_for_update().filter(
        moment__run=run, moment__status='open', request_id=request_id).first()
    if decision is None or decision.answer is None:
        raise InvalidAnswer('Relationship update has no recorded owner decision')
    answer = deepcopy(decision.answer)
    answer.setdefault('evidence', {})['relationship_importance_update'] = deepcopy(evidence)
    decision.answer = answer
    decision.save(update_fields=['answer'])


def evolve_moment(snapshot, decisions):
    """Reproduce a committed moment from its frozen state and recorded answers."""
    version = snapshot.get('version')
    try:
        domain = functions_for_version(version)
    except ValueError as error:
        raise RunStateError(str(error)) from error
    return domain['evolve_moment'](snapshot, decisions)


def evolve_owned_moment(snapshot, decisions):
    """Evolve from a frozen snapshot using a detached, exclusively owned root."""
    return evolve_moment(OwnedSimulationState.from_snapshot(snapshot), decisions)


def has_eligible_actor(snapshot):
    version = snapshot.get('version')
    try:
        domain = functions_for_version(version)
    except ValueError as error:
        raise RunStateError(str(error)) from error
    return domain['has_eligible_actor'](snapshot)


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
    state, events = evolve_owned_moment(moment.snapshot, decisions)
    duration = state['configuration']['duration_seconds']
    for event in events:
        WorldEvent.objects.create(run=run, moment=moment, sequence=int(event['id'].removeprefix('event-')), payload=event)
    Checkpoint.objects.create(run=run, moment=moment, snapshot=state)
    moment.status = 'committed'
    moment.committed_at = timezone.now()
    moment.save(update_fields=['status', 'committed_at'])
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
    prune_terminal_runs_after_commit(run.status)
    return state

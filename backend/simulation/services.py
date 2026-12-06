"""Transactional run state and decision barriers."""

from copy import deepcopy

from django.db import transaction

from .domain.actions import available_actions, resolve_actions
from .domain.perception import perceive
from .domain.randomness import restore
from .domain.scenario import generate_scenario
from .models import Checkpoint, Decision, Moment, SimulationRun, WorldEvent


class RunStateError(ValueError):
    pass


class IncompleteMoment(RunStateError):
    pass


class InvalidAnswer(RunStateError):
    pass


def create_run(seed):
    state = generate_scenario(seed)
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
    existing = run.moments.filter(status='open').first()
    if existing and run.status == 'running':
        return existing
    if run.status != 'running' or run.pause_requested or run.stop_requested:
        raise RunStateError('Run is not accepting a new moment')
    state = deepcopy(run.checkpoint)
    ids = person_ids if person_ids is not None else list(state['people'])
    if len(ids) != len(set(ids)):
        raise RunStateError('A person can have only one decision in a moment')
    moment = Moment.objects.create(run=run, sequence=run.next_moment, time=state['time'], snapshot=state)
    for person_id in ids:
        options = available_actions(state, person_id)
        if not options:
            continue
        request_id = f'{moment.sequence}:{person_id}'
        request = {'id': request_id, 'person_id': person_id, 'moment': state['time'],
                   'context': perceive(state, person_id), 'options': options}
        Decision.objects.create(moment=moment, request_id=request_id, request=request)
    return moment


@transaction.atomic
def record_answer(run_id, answer):
    run = SimulationRun.objects.select_for_update().get(pk=run_id)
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
def commit_moment(run_id):
    run = SimulationRun.objects.select_for_update().get(pk=run_id)
    moment = run.moments.select_for_update().filter(status='open').first()
    if moment is None:
        return run.checkpoint
    if run.status != 'running':
        raise RunStateError('Run is not running')
    decisions = list(moment.decisions.order_by('request_id'))
    if any(decision.answer is None for decision in decisions):
        raise IncompleteMoment('A required decision has no valid answer')
    actions = [{'person_id': decision.request['person_id'], 'option_id': decision.answer['option_id']}
               for decision in decisions]
    state, events = resolve_actions(moment.snapshot, actions, restore(moment.snapshot['random_state']))
    for event in events:
        WorldEvent.objects.create(run=run, moment=moment, sequence=int(event['id'].removeprefix('event-')), payload=event)
    Checkpoint.objects.create(run=run, moment=moment, snapshot=state)
    moment.status = 'committed'
    moment.save(update_fields=['status'])
    run.checkpoint = state
    run.next_moment += 1
    if run.stop_requested:
        run.status = 'stopped'
        run.stop_requested = False
    elif run.pause_requested:
        run.status = 'paused'
        run.pause_requested = False
    run.save(update_fields=['checkpoint', 'next_moment', 'status', 'pause_requested', 'stop_requested'])
    return state

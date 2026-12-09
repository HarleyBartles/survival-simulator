import pytest
from copy import deepcopy

from simulation import services
from simulation.domain.versions import CURRENT_SIMULATION_VERSION
from simulation.models import Decision, SimulationRun, WorldEvent
from simulation.replay import fork_run
from simulation.worker import claim_run, release_lease, run_once

pytestmark = pytest.mark.django_db(transaction=True)


def _defer_unselected_actors(run_id, selected):
    run = SimulationRun.objects.get(pk=run_id)
    state = deepcopy(run.checkpoint)
    for person_id, person in state['people'].items():
        if person_id not in selected:
            person['next_decision_at'] = 99999
            person['decision_reasons'] = []
    run.initial_state = deepcopy(state)
    run.checkpoint = state
    run.save(update_fields=['initial_state', 'checkpoint'])


def test_v3_worker_barrier_advances_to_activity_end_and_fork_replays_saved_result(monkeypatch):
    from simulation.jev import JevClient

    def forbidden(*args, **kwargs):
        raise AssertionError('Replay must use recorded decisions without calling Jev')

    monkeypatch.setattr(JevClient, 'decide', forbidden)
    run_id = services.create_run(41)
    _defer_unselected_actors(run_id, {'person_1'})
    run = SimulationRun.objects.get(pk=run_id)
    state = deepcopy(run.checkpoint)
    person = state['people']['person_1']
    person['role'] = 'guest'
    person['location'] = 'reception'
    for member in state['people'].values():
        if member['role'] in ('manager', 'receptionist'):
            member['location'] = 'kitchen'
    person['intention'] = {'id': 'intent-road', 'kind': 'road_information', 'target': 'road',
                           'status': 'active', 'started_at': 0, 'reason': 'Check the road'}
    person['next_decision_at'] = state['time']
    run.checkpoint = state
    run.initial_state = deepcopy(state)
    run.save(update_fields=['checkpoint', 'initial_state'])
    services.resume_run(run_id)
    moment = services.prepare_moment(run_id, person_ids=['person_1'])
    decision = Decision.objects.get(moment=moment)
    wait_id = next(option['id'] for option in decision.request['options']
                   if option['id'] == 'wait:person:receptionist')
    services.record_answer(run_id, {'request_id': decision.request_id,
                                    'option_id': wait_id, 'evidence': {}})

    checkpoint = services.commit_moment(run_id)
    child_id = fork_run(run_id, moment.sequence)
    child = SimulationRun.objects.get(pk=child_id)

    assert moment.snapshot['version'] == CURRENT_SIMULATION_VERSION
    assert any((event.get('data') or {}).get('decision_request_id') == decision.request_id
               and event['data'].get('decision_option_id') == wait_id
               for event in WorldEvent.objects.filter(moment=moment).values_list('payload', flat=True))
    assert checkpoint['time'] == checkpoint['people']['person_1']['activity']['review_at']
    assert checkpoint['time'] >= 360
    assert checkpoint['people']['person_1']['activity']['status'] == 'review_due'
    assert child.checkpoint == checkpoint
    assert child.checkpoint['schedule'] == checkpoint['schedule']


def test_worker_restart_reuses_a_saved_answer_in_the_open_v3_batch():
    run_id = services.create_run(42)
    _defer_unselected_actors(run_id, {'person_1', 'person_2'})
    services.resume_run(run_id)
    old_token = claim_run(run_id)
    moment = services.prepare_moment(run_id, person_ids=['person_1', 'person_2'])
    saved = Decision.objects.filter(moment=moment).order_by('request_id').first()
    saved_answer = {'request_id': saved.request_id, 'option_id': saved.request['options'][0]['id'], 'evidence': {}}
    services.record_answer(run_id, saved_answer, lease_token=old_token)
    release_lease(run_id, old_token)
    new_token = claim_run(run_id)
    requested = []

    class Jev:
        def decide(self, request):
            requested.append(request['id'])
            return {'request_id': request['id'], 'option_id': request['options'][0]['id'], 'evidence': {}}

    run_once(run_id, new_token, Jev())

    assert saved.request_id not in requested
    assert SimulationRun.objects.get(pk=run_id).next_moment == 1


def test_unexpected_worker_error_is_not_misreported_as_invalid_answer(monkeypatch):
    from simulation.models import SimulationRun
    from simulation.worker import run_once

    run_id = services.create_run(43)
    services.resume_run(run_id)

    class Jev:
        def decide(self, request):
            return {'request_id': request['id'], 'option_id': request['options'][0]['id'], 'evidence': {}}

    monkeypatch.setattr(services, 'commit_moment', lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError('commit fault')))
    run_once(run_id, claim_run(run_id), Jev())

    run = SimulationRun.objects.get(pk=run_id)
    assert run.status == 'decision_failed'
    assert run.error['code'] == 'worker_error'
    assert run.checkpoint['time'] == 0


def test_fork_replays_seeded_meal_conflict_without_calling_jev(monkeypatch):
    from simulation.domain.v3.schedule import schedule_event
    from simulation.jev import JevClient

    def forbidden(*args, **kwargs):
        raise AssertionError('Fork replay must not call Jev')

    monkeypatch.setattr(JevClient, 'decide', forbidden)
    run_id = services.create_run(44)
    run = SimulationRun.objects.get(pk=run_id)
    state = run.checkpoint
    state['schedule'] = []
    state['schedule_sequence'] = 0
    state['resources']['food'] = 1
    state['resources']['water_litres'] = 0
    for person in state['people'].values():
        person['next_decision_at'] = 99999
        person['decision_reasons'] = []
    for person_id in ('person_1', 'person_2'):
        person = state['people'][person_id]
        person['location'] = 'restaurant'
        person['intention'] = {'id': f'meal-{person_id}', 'kind': 'food_water', 'status': 'active'}
        person['approach'] = {'id': f'approach-{person_id}', 'kind': 'seek_food',
                              'target': 'restaurant', 'intention_id': person['intention']['id']}
        person['activity'] = {'id': f'activity-{person_id}', 'kind': 'eating', 'started_at': 0,
                              'ends_at': 30, 'status': 'active', 'progress_seconds': 0,
                              'benefit_applied': 0}
        person['next_decision_at'] = 30
        schedule_event(state, 30, 'activity_end', person_id,
                       {'activity_id': person['activity']['id'], 'kind': 'eating'})
    run.initial_state = state
    run.checkpoint = state
    run.save(update_fields=['initial_state', 'checkpoint'])
    services.resume_run(run_id)

    run_once(run_id, claim_run(run_id), object())
    parent = SimulationRun.objects.get(pk=run_id)
    child_id = fork_run(run_id, 0)
    child = SimulationRun.objects.get(pk=child_id)

    outcomes = [event.payload for event in parent.events.order_by('sequence')]
    assert any(event['kind'] == 'approach_completed' for event in outcomes)
    assert any(event['kind'] == 'approach_failed' and event['data']['outcome'] == 'unavailable'
               for event in outcomes)
    assert child.checkpoint == parent.checkpoint
    assert child.checkpoint['schedule'] == parent.checkpoint['schedule']

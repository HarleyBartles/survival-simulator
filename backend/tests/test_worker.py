import json
import pytest
from datetime import timedelta
from threading import Barrier, Event, Lock
from unittest.mock import patch

from django.utils import timezone

from simulation import services
from simulation.jev import JevError
from simulation.models import Decision, SimulationRun, WorldEvent
from simulation.worker import claim_run, run_once

pytestmark = pytest.mark.django_db(transaction=True)


class ScriptedJev:
    def __init__(self, fail_on=None):
        self.requests = []
        self.fail_on = fail_on

    def decide(self, request):
        self.requests.append(request['id'])
        if len(self.requests) == self.fail_on:
            raise JevError('provider_unavailable', 'Provider unavailable', attempts=3)
        option = next((option for option in request['options'] if option['kind'] == 'approach'), request['options'][0])
        return {'request_id': request['id'], 'option_id': option['id'], 'evidence': {'model': 'scripted'}}


def test_worker_pauses_on_failure_and_reuses_successful_sibling_on_retry():
    run_id = services.create_run(17)
    services.resume_run(run_id)
    failing = ScriptedJev(fail_on=2)
    token = claim_run(run_id)
    run_once(run_id, token, failing)
    failed = SimulationRun.objects.get(pk=run_id)
    assert failed.status == 'decision_failed'
    assert failed.checkpoint['time'] == 0
    assert failed.error['code'] == 'provider_unavailable'
    completed = set(Decision.objects.filter(moment__run_id=run_id, answer__isnull=False)
                    .values_list('request_id', flat=True))
    assert len(completed) == min(8, len(failing.requests) - 1)

    services.resume_run(run_id)
    succeeding = ScriptedJev()
    token = claim_run(run_id)
    run_once(run_id, token, succeeding)
    after = SimulationRun.objects.get(pk=run_id)
    assert after.status == 'running', after.error
    assert after.next_moment == 1
    assert completed.isdisjoint(succeeding.requests)


def test_worker_calls_decisions_concurrently_from_the_same_frozen_snapshot():
    run_id = services.create_run(17)
    run = SimulationRun.objects.get(pk=run_id)
    starting_locations = {person_id: person['location'] for person_id, person in run.checkpoint['people'].items()}
    services.resume_run(run_id)
    rendezvous = Barrier(2, timeout=3)
    other_response_ready = Event()
    lock = Lock()
    active = 0
    peak = 0
    observed = []

    class ConcurrentJev:
        def decide(self, request):
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(peak, active)
            try:
                rendezvous.wait()
                with lock:
                    observed.append(request)
                if request['person_id'] == 'person_1':
                    assert other_response_ready.wait(timeout=3)
                else:
                    other_response_ready.set()
                option = next((item for item in request['options'] if item['kind'] == 'approach'), request['options'][0])
                return {'request_id': request['id'], 'option_id': option['id'], 'evidence': {'model': 'scripted'}}
            finally:
                with lock:
                    active -= 1

    run_once(run_id, claim_run(run_id), ConcurrentJev())
    assert peak >= 2
    assert observed
    assert all(request['context']['person']['id'] == request['person_id'] for request in observed)
    assert all(request['context']['location']['id'] == starting_locations[request['person_id']]
               for request in observed)


@pytest.mark.parametrize('first_response_person', ['person_1', 'person_2'])
def test_worker_resolves_shared_resource_conflict_independent_of_response_order(first_response_person):
    run_id = services.create_run(61308)
    run = SimulationRun.objects.get(pk=run_id)
    for person in run.checkpoint['people'].values():
        person['hidden'] = True
        person['activity'] = None
        person['next_decision_at'] = 100000
        person['pending_observations'] = []
    for person_id in ('person_1', 'person_2'):
        person = run.checkpoint['people'][person_id]
        person.update({'hidden': False, 'location': 'restaurant', 'next_decision_at': 0})
        person['needs']['hunger'] = 500
    run.checkpoint['resources']['food'] = 1
    run.save(update_fields=['checkpoint'])
    services.resume_run(run_id)

    both_started = Barrier(2, timeout=3)
    first_response_ready = Event()
    persisted_order = []
    save_answer = services.record_answer

    class CompetingMealJev:
        def decide(self, request):
            both_started.wait()
            person_id = request['person_id']
            if person_id == first_response_person:
                first_response_ready.set()
            else:
                assert first_response_ready.wait(timeout=3)
            meal = next(option for option in request['options']
                        if option.get('offering_id') == 'restaurant_meal')
            return {'request_id': request['id'], 'option_id': meal['id'],
                    'evidence': {'model': 'scripted'}}

    def record_answer(run_id, answer, lease_token=None):
        persisted_order.append(answer['request_id'].split(':', 1)[1])
        return save_answer(run_id, answer, lease_token=lease_token)

    with patch('simulation.worker.services.record_answer', side_effect=record_answer):
        run_once(run_id, claim_run(run_id), CompetingMealJev())

    resolved = SimulationRun.objects.get(pk=run_id).checkpoint
    events = list(WorldEvent.objects.filter(run_id=run_id).order_by('sequence')
                  .values_list('payload', flat=True))
    assert persisted_order == [first_response_person,
                               'person_2' if first_response_person == 'person_1' else 'person_1']
    assert resolved['resources']['food'] == 0
    assert (resolved['people']['person_1']['activity'] or {}).get('kind') == 'offering'
    assert resolved['people']['person_2']['needs']['hunger'] == 500
    assert sum(event['kind'] == 'offering_unavailable' for event in events) == 1


def test_worker_logs_boundary_phase_and_provider_latency_metrics(caplog):
    run_id = services.create_run(17)
    run = SimulationRun.objects.get(pk=run_id)
    state = run.checkpoint
    for person in state['people'].values():
        person['next_decision_at'] = 999999
    state['people']['person_1']['next_decision_at'] = 0
    run.checkpoint = state
    run.save(update_fields=['checkpoint'])
    services.resume_run(run_id)

    run_once(run_id, claim_run(run_id), ScriptedJev())

    records = [record for record in caplog.records
               if record.name == 'simulation.worker'
               and 'simulation_boundary_timing ' in record.getMessage()]
    assert len(records) == 1
    metrics = json.loads(records[0].getMessage().split('simulation_boundary_timing ', 1)[1])
    assert metrics['status'] == 'committed'
    assert metrics['moment_sequence'] == 0
    assert metrics['choice_request_count'] == 1
    assert metrics['choice_call_latency']['count'] == 1
    assert metrics['choice_provider_wave_count'] == 1
    assert metrics['choice_largest_wave_size'] == 1
    assert metrics['choice_attempt_count'] == 1
    assert metrics['choice_retry_count'] == 0
    assert metrics['configured_provider_concurrency'] == 8
    assert metrics['commit_seconds'] >= 0
    assert metrics['total_seconds'] >= metrics['commit_seconds']


def test_worker_does_not_allow_a_second_owner_while_lease_is_active():
    run_id = services.create_run(17)
    services.resume_run(run_id)
    first = claim_run(run_id)
    assert first is not None
    assert claim_run(run_id) is None


def test_expired_worker_cannot_record_an_answer_after_another_worker_takes_over():
    run_id = services.create_run(17)
    services.resume_run(run_id)
    old_token = claim_run(run_id)
    moment = services.prepare_moment(run_id, person_ids=['person_1'])
    decision = Decision.objects.get(moment=moment)
    SimulationRun.objects.filter(pk=run_id).update(lease_until=timezone.now() - timedelta(seconds=1))
    new_token = claim_run(run_id)
    assert new_token != old_token
    option_id = decision.request['options'][0]['id']
    answer = {'request_id': decision.request_id, 'option_id': option_id, 'evidence': {}}
    with pytest.raises(services.RunStateError):
        services.record_answer(run_id, answer, lease_token=old_token)
    decision.refresh_from_db()
    assert decision.answer is None
    services.record_answer(run_id, answer, lease_token=new_token)
    decision.refresh_from_db()
    assert decision.answer['option_id'] == option_id


def test_worker_completes_at_seven_day_boundary():
    run_id = services.create_run(17)
    run = SimulationRun.objects.get(pk=run_id)
    state = run.checkpoint
    state['time'] = state['configuration']['duration_seconds'] - 10
    state['schedule'] = []
    state['work_tasks'] = {}
    for person in state['people'].values():
        person['next_decision_at'] = state['configuration']['duration_seconds'] + 1
        person['decision_reasons'] = []
    run.checkpoint = state
    run.save(update_fields=['checkpoint'])
    services.resume_run(run_id)
    run_once(run_id, claim_run(run_id), ScriptedJev())
    run.refresh_from_db()
    assert run.status == 'completed'
    assert run.checkpoint['time'] == state['configuration']['duration_seconds']


def test_cleanup_error_after_commit_does_not_mark_completed_worker_run_failed():
    run_id = services.create_run(17)
    run = SimulationRun.objects.get(pk=run_id)
    state = run.checkpoint
    state['time'] = state['configuration']['duration_seconds'] - 10
    state['schedule'] = []
    state['work_tasks'] = {}
    for person in state['people'].values():
        person['next_decision_at'] = state['configuration']['duration_seconds'] + 1
        person['decision_reasons'] = []
    run.checkpoint = state
    run.save(update_fields=['checkpoint'])
    services.resume_run(run_id)

    def fail_cleanup():
        raise RuntimeError('cleanup failed')

    with patch('simulation.services.prune_terminal_runs', new=fail_cleanup):
        run_once(run_id, claim_run(run_id), ScriptedJev())

    run.refresh_from_db()
    assert run.status == 'completed'
    assert run.next_moment == 1
    assert run.moments.get(sequence=0).status == 'committed'


def test_received_message_triggers_a_new_decision_before_routine_tick():
    run_id = services.create_run(17)
    run = SimulationRun.objects.get(pk=run_id)
    state = run.checkpoint
    sender, receiver = state['people']['person_1'], state['people']['person_2']
    for person in state['people'].values():
        person['next_decision_at'] = 999999
        person['decision_reasons'] = []
    sender['location'] = receiver['location'] = 'lobby'
    sender['next_decision_at'] = 0
    sender['knowledge'].append({'id': 'road-report', 'kind': 'reported', 'topic': 'road',
                                'claim': 'The east door is blocked.', 'source': 'witnessed',
                                'time': 0, 'visibility': 'shareable'})
    sender['communication_requests'] = [{
        'id': 'road-question', 'recipient_id': receiver['id'], 'topic': 'road',
        'source_event_id': 'road-question-event', 'created_at': 0, 'status': 'pending'}]
    run.initial_state = state
    run.checkpoint = state
    run.save(update_fields=['initial_state', 'checkpoint'])
    services.resume_run(run_id)
    moment = services.prepare_moment(run_id, person_ids=['person_1'])
    for decision in moment.decisions.all():
        option = next(option['id'] for option in decision.request['options']
                      if option.get('approach') == 'tell_person'
                      and option.get('target') == 'person_2')
        services.record_answer(run_id, {'request_id': decision.request_id, 'option_id': option, 'evidence': {}})
    services.commit_moment(run_id)
    run = SimulationRun.objects.get(pk=run_id)
    assert run.checkpoint['time'] < 300
    next_moment = services.prepare_moment(run_id)
    decision_people = set(next_moment.decisions.values_list('request__person_id', flat=True))
    assert 'person_2' in decision_people
    receiver_request = next_moment.decisions.get(request__person_id='person_2').request
    assert receiver_request['context']['observations'][0]['kind'] == 'message_received'
    assert any(item.get('claim') == 'The east door is blocked.'
               for item in receiver_request['context']['knowledge'])


def test_stop_request_is_honoured_when_in_flight_decision_fails():
    run_id = services.create_run(17)
    services.resume_run(run_id)
    token = claim_run(run_id)

    class StopThenFail:
        def decide(self, request):
            services.stop_run(run_id)
            raise JevError('provider_unavailable', 'Provider unavailable', attempts=3)

    run_once(run_id, token, StopThenFail())
    run = SimulationRun.objects.get(pk=run_id)
    assert run.status == 'stopped'
    assert run.checkpoint['time'] == 0


def test_turning_interrupts_a_witness_before_their_routine_decision_time():
    run_id = services.create_run(17)
    run = SimulationRun.objects.get(pk=run_id)
    state = run.checkpoint
    turn_time = state['people']['person_1']['infection']['turn_at']
    state['time'] = turn_time - 10
    state['work_tasks'] = {}
    for person in state['people'].values():
        person['next_decision_at'] = turn_time + 3600
    run.checkpoint = state
    run.save(update_fields=['checkpoint'])
    services.resume_run(run_id)
    client = ScriptedJev()
    run_once(run_id, claim_run(run_id), client)
    assert client.requests == []
    run.refresh_from_db()
    assert run.checkpoint['time'] == turn_time
    moment = services.prepare_moment(run_id)
    assert 'person_2' in set(moment.decisions.values_list('request__person_id', flat=True))
    assert run.checkpoint['people']['person_2']['infection']['status'] == 'uninfected'

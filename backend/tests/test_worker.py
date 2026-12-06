import pytest
from datetime import timedelta
from threading import Barrier, Event, Lock

from django.utils import timezone

from simulation import services
from simulation.jev import JevError
from simulation.models import Decision, SimulationRun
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
        return {'request_id': request['id'], 'option_id': 'stay', 'evidence': {'model': 'scripted'}}


def test_worker_pauses_on_failure_and_reuses_successful_sibling_on_retry():
    run_id = services.create_run(17, version=1)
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
    assert after.status == 'running'
    assert after.checkpoint['time'] == 300
    assert completed.isdisjoint(succeeding.requests)


def test_worker_calls_decisions_concurrently_from_the_same_frozen_snapshot():
    run_id = services.create_run(17, version=1)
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
                return {'request_id': request['id'], 'option_id': 'stay', 'evidence': {'model': 'scripted'}}
            finally:
                with lock:
                    active -= 1

    run_once(run_id, claim_run(run_id), ConcurrentJev())
    assert peak >= 2
    assert observed
    assert all(request['context']['person']['id'] == request['person_id'] for request in observed)
    assert all(request['context']['location']['id'] == starting_locations[request['person_id']]
               for request in observed)


def test_worker_does_not_allow_a_second_owner_while_lease_is_active():
    run_id = services.create_run(17, version=1)
    services.resume_run(run_id)
    first = claim_run(run_id)
    assert first is not None
    assert claim_run(run_id) is None


def test_expired_worker_cannot_record_an_answer_after_another_worker_takes_over():
    run_id = services.create_run(17, version=1)
    services.resume_run(run_id)
    old_token = claim_run(run_id)
    moment = services.prepare_moment(run_id, person_ids=['person_1'])
    decision = Decision.objects.get(moment=moment)
    SimulationRun.objects.filter(pk=run_id).update(lease_until=timezone.now() - timedelta(seconds=1))
    new_token = claim_run(run_id)
    assert new_token != old_token
    answer = {'request_id': decision.request_id, 'option_id': 'stay', 'evidence': {}}
    with pytest.raises(services.RunStateError):
        services.record_answer(run_id, answer, lease_token=old_token)
    decision.refresh_from_db()
    assert decision.answer is None
    services.record_answer(run_id, answer, lease_token=new_token)
    decision.refresh_from_db()
    assert decision.answer['option_id'] == 'stay'


def test_worker_completes_at_seven_day_boundary():
    run_id = services.create_run(17, version=1)
    run = SimulationRun.objects.get(pk=run_id)
    state = run.checkpoint
    state['time'] = state['configuration']['duration_seconds'] - 10
    state['scheduled_events'] = []
    run.checkpoint = state
    run.save(update_fields=['checkpoint'])
    services.resume_run(run_id)
    run_once(run_id, claim_run(run_id), ScriptedJev())
    run.refresh_from_db()
    assert run.status == 'completed'
    assert run.checkpoint['time'] == state['configuration']['duration_seconds']


def test_received_message_triggers_a_new_decision_before_routine_tick():
    run_id = services.create_run(17, version=1)
    services.resume_run(run_id)
    moment = services.prepare_moment(run_id, person_ids=['person_1', 'person_2'])
    for decision in moment.decisions.all():
        option = 'share:person_2:0' if decision.request['person_id'] == 'person_1' else 'stay'
        services.record_answer(run_id, {'request_id': decision.request_id, 'option_id': option, 'evidence': {}})
    services.commit_moment(run_id)
    run = SimulationRun.objects.get(pk=run_id)
    assert run.checkpoint['time'] < 300
    next_moment = services.prepare_moment(run_id)
    decision_people = set(next_moment.decisions.values_list('request__person_id', flat=True))
    assert 'person_2' in decision_people
    assert 'person_1' not in decision_people


def test_stop_request_is_honoured_when_in_flight_decision_fails():
    run_id = services.create_run(17, version=1)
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
    run_id = services.create_run(17, version=1)
    run = SimulationRun.objects.get(pk=run_id)
    state = run.checkpoint
    turn_time = state['people']['person_1']['infection']['turn_at']
    state['time'] = turn_time - 10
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

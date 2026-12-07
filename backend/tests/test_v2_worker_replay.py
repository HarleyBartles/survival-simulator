import pytest

from simulation import services
from simulation.models import Decision, Moment, SimulationRun, WorldEvent
from simulation.replay import ReplayError, announce, fork_run
from simulation.domain.v2.travel import start_leg
from simulation.worker import claim_run, run_once

pytestmark = pytest.mark.django_db(transaction=True)


def test_new_run_uses_version_two_with_seeded_intentions():
    run_id = services.create_run(17, version=2)
    run = SimulationRun.objects.get(pk=run_id)

    assert run.initial_state['version'] == 2
    assert run.checkpoint == run.initial_state
    assert len(run.initial_state['people']) == 100
    assert all(person['intention']['status'] == 'active'
               for person in run.initial_state['people'].values())


def test_v2_barrier_is_frozen_and_keeps_answered_sibling_after_retry():
    run_id = services.create_run(17, version=2)
    services.resume_run(run_id)
    moment = services.prepare_moment(run_id, person_ids=['person_1', 'person_2'])
    first, second = list(Decision.objects.filter(moment=moment).order_by('request_id'))
    choice = next(option['id'] for option in first.request['options']
                  if option['kind'] == 'intention_change')

    services.record_answer(run_id, {'request_id': first.request_id,
                                    'option_id': choice, 'evidence': {}})
    with pytest.raises(services.IncompleteMoment):
        services.commit_moment(run_id)
    services.record_answer(run_id, {'request_id': first.request_id,
                                    'option_id': choice, 'evidence': {}})
    services.record_answer(run_id, {'request_id': second.request_id,
                                    'option_id': next(option['id'] for option in second.request['options']
                                                      if option['kind'] == 'intention_change'),
                                    'evidence': {}})

    checkpoint = services.commit_moment(run_id)

    assert moment.snapshot['version'] == 2
    assert checkpoint['version'] == 2
    assert Moment.objects.get(pk=moment.pk).status == 'committed'
    assert Decision.objects.filter(moment=moment, answer__isnull=False).count() == 2
    assert WorldEvent.objects.filter(run_id=run_id, moment=moment,
                                     payload__kind='intention_changed').count() == 2


def test_v2_fork_replays_announcement_and_decisions_without_provider_calls(monkeypatch):
    from simulation.jev import JevClient

    def forbidden(*args, **kwargs):
        raise AssertionError('Version-2 replay must not call Jev')

    monkeypatch.setattr(JevClient, 'decide', forbidden)
    run_id = services.create_run(17, version=2)
    run = SimulationRun.objects.get(pk=run_id)
    for person in run.checkpoint['people'].values():
        person['next_decision_at'] = 999999
    person = run.checkpoint['people']['person_1']
    person['intention'] = {'id': 'intent-road', 'kind': 'road_information', 'target': 'road',
                           'status': 'active', 'started_at': 0, 'reason': 'storm uncertainty'}
    person['attempts'] = [{'intention_id': 'intent-road', 'approach': 'ask_reception',
                           'target': 'reception', 'time': 0, 'outcome': 'unattended',
                           'observed_change': None}]
    person['next_decision_at'] = 0
    run.initial_state = run.checkpoint
    run.save(update_fields=['initial_state', 'checkpoint'])
    services.resume_run(run_id)

    first = services.prepare_moment(run_id, person_ids=['person_1'])
    change = next(option['id'] for option in first.decisions.get().request['options']
                  if option['id'] == 'change:safety')
    services.record_answer(run_id, {'request_id': first.decisions.get().request_id,
                                    'option_id': change, 'evidence': {}})
    services.commit_moment(run_id)
    services.pause_run(run_id)
    announcement = announce(run_id, {'kind': 'request', 'text': 'Please stay in your room.'})
    assert announcement['recipients']
    services.resume_run(run_id)
    second = services.prepare_moment(run_id)
    for decision in second.decisions.all():
        services.record_answer(run_id, {'request_id': decision.request_id,
                                        'option_id': 'announcement:decline', 'evidence': {}})
    services.commit_moment(run_id)
    services.pause_run(run_id)
    parent = SimulationRun.objects.get(pk=run_id)

    child_id = fork_run(run_id, 1)
    child = SimulationRun.objects.get(pk=child_id)

    assert child.checkpoint == parent.checkpoint
    assert child.checkpoint['version'] == 2
    assert child.checkpoint['people']['person_1']['paused_intention']['id'] == 'intent-road'
    assert child.checkpoint['people']['person_1']['attempts'][0]['outcome'] == 'unattended'
    assert list(child.events.values_list('payload', flat=True)) == list(parent.events.values_list('payload', flat=True))
    assert child.interventions.count() == 1


def test_unknown_version_is_rejected_without_creating_a_moment_or_child():
    run_id = services.create_run(17, version=2)
    run = SimulationRun.objects.get(pk=run_id)
    run.checkpoint['version'] = 999
    run.initial_state['version'] = 999
    run.save(update_fields=['checkpoint', 'initial_state'])
    services.resume_run(run_id)
    count = SimulationRun.objects.count()

    with pytest.raises(services.RunStateError, match='Unsupported snapshot version'):
        services.prepare_moment(run_id)
    with pytest.raises(ReplayError, match='Unsupported snapshot version'):
        fork_run(run_id, 0)

    assert not Moment.objects.filter(run_id=run_id).exists()
    assert SimulationRun.objects.count() == count


def test_worker_commits_an_empty_barrier_while_multileg_travel_continues():
    run_id = services.create_run(17, version=2)
    run = SimulationRun.objects.get(pk=run_id)
    state = run.checkpoint
    for person in state['people'].values():
        person['next_decision_at'] = 999999
    state, started = start_leg(state, 'person_1', 'lobby')
    run.checkpoint = state
    run.initial_state = state
    run.save(update_fields=['checkpoint', 'initial_state'])
    services.resume_run(run_id)

    class ForbiddenProvider:
        def decide(self, request):
            raise AssertionError('Travel through known corridors must not request Jev decisions')

    run_once(run_id, claim_run(run_id), ForbiddenProvider())

    run.refresh_from_db()
    moment = Moment.objects.get(run_id=run_id)
    assert started[0]['kind'] == 'travel_started'
    assert moment.status == 'committed'
    assert moment.expected_requests == []
    assert run.checkpoint['time'] == 300
    assert run.checkpoint['people']['person_1']['location'] == 'lobby'
    assert [event.payload['kind'] for event in run.events.order_by('sequence')].count('travel_arrived') >= 2
    assert run.status == 'running'


def test_v2_provider_failure_and_restart_reuse_the_successful_frozen_answer():
    from simulation.jev import JevError

    run_id = services.create_run(17, version=2)
    run = SimulationRun.objects.get(pk=run_id)
    for person_id, person in run.checkpoint['people'].items():
        person['next_decision_at'] = 0 if person_id in ('person_1', 'person_2') else 999999
    run.initial_state = run.checkpoint
    run.save(update_fields=['initial_state', 'checkpoint'])
    services.resume_run(run_id)

    class FailOnePerson:
        def __init__(self):
            self.requests = []

        def decide(self, request):
            self.requests.append(request['person_id'])
            if request['person_id'] == 'person_2':
                raise JevError('provider_unavailable', 'Scripted interruption', attempts=1)
            return {'request_id': request['id'], 'option_id': request['options'][0]['id'], 'evidence': {}}

    failed_provider = FailOnePerson()
    run_once(run_id, claim_run(run_id), failed_provider)
    run.refresh_from_db()
    moment = Moment.objects.get(run_id=run_id)
    assert run.status == 'decision_failed'
    assert run.checkpoint['time'] == 0
    assert Decision.objects.filter(moment=moment, answer__isnull=False,
                                   request__person_id='person_1').count() == 1
    assert Decision.objects.filter(moment=moment, answer__isnull=True,
                                   request__person_id='person_2').count() == 1

    services.resume_run(run_id)

    class ResumeProvider:
        def __init__(self):
            self.people = []

        def decide(self, request):
            self.people.append(request['person_id'])
            return {'request_id': request['id'], 'option_id': request['options'][0]['id'], 'evidence': {}}

    resumed = ResumeProvider()
    run_once(run_id, claim_run(run_id), resumed)
    run.refresh_from_db()
    assert resumed.people == ['person_2']
    assert run.status == 'running'
    assert Moment.objects.get(pk=moment.pk).status == 'committed'


def test_v2_run_completes_when_no_person_can_act():
    run_id = services.create_run(17, version=2)
    run = SimulationRun.objects.get(pk=run_id)
    state = run.checkpoint
    state['configuration']['duration_seconds'] = 1
    state['scheduled_events'] = []
    for person in state['people'].values():
        person['health'] = 'dead'
        person['infection']['status'] = 'inactive'
        person['next_decision_at'] = 999999
    run.initial_state = state
    run.checkpoint = state
    run.save(update_fields=['initial_state', 'checkpoint'])
    services.resume_run(run_id)

    moment = services.prepare_moment(run_id)
    assert moment.expected_requests == []
    services.commit_moment(run_id)

    run.refresh_from_db()
    assert run.status == 'completed'
    assert run.checkpoint['time'] == 1

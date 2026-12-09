import pytest
from copy import deepcopy
from types import SimpleNamespace
from django.test import Client
from django.utils import timezone

from simulation import services
from simulation.models import Checkpoint, Decision, Moment, SimulationRun, WorkerHeartbeat, WorldEvent
from simulation.replay import ReplayError, announce, fork_run
from simulation.domain.v2.travel import start_leg
from simulation.worker import claim_run, run_once

pytestmark = pytest.mark.django_db(transaction=True)


def test_family_decision_chain_replays_without_jev_calls():
    from simulation.domain.v8.scenario import generate_scenario_v8
    from simulation.domain.v8.scheduler import prepare_decisions_v8
    from simulation.domain.v8.simulation import evolve_moment_v8

    initial = generate_scenario_v8(812)
    guardian = next(person for person in initial['people'].values()
                    if any(initial['people'][child_id]['age'] >= 7
                           for child_id in person['dependents']))
    child_id = next(child_id for child_id in guardian['dependents']
                    if initial['people'][child_id]['age'] >= 7)
    initial['people'][child_id]['age'] = 10
    guardian['location'] = initial['people'][child_id]['location'] = guardian['bedroom']
    for person in initial['people'].values():
        person['next_decision_at'] = 0 if person['id'] in (guardian['id'], child_id) else 999999

    def replay():
        state = deepcopy(initial)
        applied_events = []

        def choose(person_id, option_id):
            request = next(item for item in prepare_decisions_v8(state)
                           if item['person_id'] == person_id)
            decision = SimpleNamespace(request={'person_id': person_id},
                                       request_id=f"{person_id}-{state['time']}",
                                       answer={'option_id': option_id, 'evidence': {}})
            updated, events = evolve_moment_v8(state, [decision])
            state.clear()
            state.update(updated)
            applied_events.extend(events)

        proposal = next(item for item in prepare_decisions_v8(state)
                        if item['person_id'] == guardian['id'])
        option = next(item for item in proposal['options']
                      if item.get('kind') == 'family_travel_proposal' and item.get('destination'))
        choose(guardian['id'], option['id'])
        child_request = next(item for item in prepare_decisions_v8(state)
                             if item['person_id'] == child_id)
        assert any(item['id'] == 'family_travel:refuse' for item in child_request['options'])
        choose(child_id, 'family_travel:refuse')
        guardian_review = next(item for item in prepare_decisions_v8(state)
                               if item['person_id'] == guardian['id'])
        assert any(item['id'] == 'family_travel:proceed_with_willing_members'
                   for item in guardian_review['options'])
        choose(guardian['id'], 'family_travel:proceed_with_willing_members')
        return state, applied_events

    first_state, first_events = replay()
    second_state, second_events = replay()

    assert first_state == second_state
    assert first_events == second_events
    assert first_state['family_travel_requests']
    assert first_state['family_journeys']


def test_api_worker_runs_guardian_proposal_child_refusal_and_reconsideration():
    from simulation.domain.versions import CURRENT_SIMULATION_VERSION

    WorkerHeartbeat.objects.update_or_create(worker='simulation', defaults={
        'state': 'idle', 'run_id': None, 'last_seen': timezone.now(),
        'supported_snapshot_versions': [CURRENT_SIMULATION_VERSION],
        'capabilities_seen_at': timezone.now(),
    })
    client = Client()
    created = client.post('/api/runs/', {'seed': 812}, content_type='application/json')
    assert created.status_code == 201
    run_id = created.json()['id']
    run = SimulationRun.objects.get(pk=run_id)
    guardian = next(person for person in run.checkpoint['people'].values() if person['dependents'])
    child_id = guardian['dependents'][0]
    guardian['location'] = run.checkpoint['people'][child_id]['location'] = 'lobby'
    run.checkpoint['people'][child_id]['age'] = 10
    for person in run.checkpoint['people'].values():
        person['next_decision_at'] = 999999
        person['pending_observations'] = []
        person['decision_reasons'] = []
    guardian['next_decision_at'] = 0
    run.initial_state = deepcopy(run.checkpoint)
    run.save(update_fields=['checkpoint', 'initial_state'])

    class FamilyProvider:
        def __init__(self):
            self.requests = []

        def decide(self, request):
            self.requests.append((request['person_id'], request['options']))
            selected = next((option for option in request['options']
                             if option.get('kind') == 'family_travel_proposal'), None)
            if selected:
                option_id = selected['id']
            elif any(option['id'] == 'family_travel:refuse' for option in request['options']):
                option_id = 'family_travel:refuse'
            elif any(option['id'] == 'family_travel:proceed_with_willing_members'
                     for option in request['options']):
                option_id = 'family_travel:proceed_with_willing_members'
            else:
                option_id = request['options'][0]['id']
            return {'request_id': request['id'], 'option_id': option_id, 'evidence': {}}

    provider = FamilyProvider()
    assert client.post(f'/api/runs/{run_id}/start/').status_code == 200
    for index in range(3):
        token = claim_run(run_id)
        failed_run = SimulationRun.objects.get(pk=run_id)
        assert token is not None, (index, failed_run.status, failed_run.error)
        run_once(run_id, token, provider)

    run.refresh_from_db()
    request = next(iter(run.checkpoint['family_travel_requests'].values()))
    journey = next(iter(run.checkpoint['family_journeys'].values()))
    persisted = client.get(f'/api/runs/{run_id}/events/').json()['events']
    assert [person_id for person_id, _ in provider.requests] == [guardian['id'], child_id, guardian['id']]
    assert request['responses'][child_id]['option_id'] == 'family_travel:refuse'
    assert request['status'] in ('travelling', 'interrupted')
    assert child_id not in journey['member_ids']
    assert any(event['kind'] == 'family_guardian_reviewed' for event in persisted)
    stopped = client.post(f'/api/runs/{run_id}/stop/')
    assert stopped.status_code in (200, 409)


def test_new_run_uses_the_current_version_with_seeded_intentions():
    run_id = services.create_run(17)
    run = SimulationRun.objects.get(pk=run_id)

    assert run.initial_state['version'] == 14
    assert run.checkpoint == run.initial_state
    assert len(run.initial_state['people']) == 100
    assert all(person['intention']['status'] == 'active'
               for person in run.initial_state['people'].values())


def test_current_barrier_is_frozen_and_keeps_answered_sibling_after_retry():
    run_id = services.create_run(17)
    services.resume_run(run_id)
    moment = services.prepare_moment(run_id, person_ids=['person_1', 'person_2'])
    first, second = list(Decision.objects.filter(moment=moment).order_by('request_id'))
    frozen_snapshot = deepcopy(moment.snapshot)
    frozen_packets = {item.request_id: deepcopy(item.request)
                      for item in (first, second)}
    choice = next(option['id'] for option in first.request['options'] if option['id'] == 'hide')

    services.record_answer(run_id, {'request_id': first.request_id,
                                    'option_id': choice, 'evidence': {}})
    with pytest.raises(services.IncompleteMoment):
        services.commit_moment(run_id)
    services.record_answer(run_id, {'request_id': first.request_id,
                                    'option_id': choice, 'evidence': {}})
    services.record_answer(run_id, {'request_id': second.request_id,
                                    'option_id': next(option['id'] for option in second.request['options']
                                                      if option['id'] == 'hide'),
                                    'evidence': {}})

    checkpoint = services.commit_moment(run_id)

    assert moment.snapshot['version'] == 14
    assert checkpoint['version'] == 14
    committed_moment = Moment.objects.get(pk=moment.pk)
    assert committed_moment.status == 'committed'
    assert committed_moment.snapshot == frozen_snapshot
    assert {item.request_id: item.request for item in committed_moment.decisions.all()} == frozen_packets
    assert Decision.objects.filter(moment=moment, answer__isnull=False).count() == 2
    stored_checkpoint = deepcopy(SimulationRun.objects.get(pk=run_id).checkpoint)
    checkpoint_row = Checkpoint.objects.get(moment=committed_moment)
    stored_events = list(WorldEvent.objects.filter(run_id=run_id).order_by('sequence')
                         .values_list('payload', flat=True))
    assert WorldEvent.objects.filter(run_id=run_id, moment=moment,
                                     payload__kind='hid').count() == 2

    checkpoint['people']['person_1']['needs']['hunger'] += 1
    checkpoint_row.snapshot['people']['person_1']['needs']['hunger'] += 1

    assert SimulationRun.objects.get(pk=run_id).checkpoint == stored_checkpoint
    assert Checkpoint.objects.get(pk=checkpoint_row.pk).snapshot == stored_checkpoint
    assert list(WorldEvent.objects.filter(run_id=run_id).order_by('sequence')
                .values_list('payload', flat=True)) == stored_events


def test_v2_fork_replays_announcement_and_decisions_without_provider_calls(monkeypatch):
    from simulation.jev import JevClient

    def forbidden(*args, **kwargs):
        raise AssertionError('Version-2 replay must not call Jev')

    monkeypatch.setattr(JevClient, 'decide', forbidden)
    run_id = services.create_run(17)
    run = SimulationRun.objects.get(pk=run_id)
    run.checkpoint['time'] = 1
    for person in run.checkpoint['people'].values():
        person['next_decision_at'] = 999999
    person = run.checkpoint['people']['person_1']
    person['next_decision_at'] = 1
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
    assert child.checkpoint['version'] == 14
    assert child.checkpoint['people']['person_1']['paused_intention']['id'] == 'intent-road'
    assert child.checkpoint['people']['person_1']['attempts'][0]['outcome'] == 'unattended'
    assert list(child.events.values_list('payload', flat=True)) == list(parent.events.values_list('payload', flat=True))
    assert child.interventions.count() == 1


def test_v14_guest_request_and_manager_offer_fork_without_provider_calls(monkeypatch):
    from simulation.domain.versions import scenario_for_version
    from simulation.domain.v14.tasks import claim_reception_post
    from simulation.jev import JevClient

    monkeypatch.setattr(JevClient, 'decide', lambda *args, **kwargs: (_ for _ in ()).throw(
        AssertionError('Fork replay must use saved answers, not Jev')))
    state = scenario_for_version(14, 19014)
    guest = next(person for person in state['people'].values()
                 if person['role'] == 'guest' and person.get('age', 18) >= 13)
    receptionist = next(person for person in state['people'].values()
                        if person['role'] == 'receptionist')
    manager = next(person for person in state['people'].values() if person['role'] == 'manager')
    for person in (guest, receptionist, manager):
        person.update({'location': 'reception', 'activity': None, 'next_decision_at': 0})
    state, _ = claim_reception_post(state, receptionist['id'])
    for person in state['people'].values():
        person['next_decision_at'] = 999999
    for person in (guest, receptionist, manager):
        person['next_decision_at'] = state['time']

    run_id = services.create_run(19014)
    run = SimulationRun.objects.get(pk=run_id)
    run.initial_state = deepcopy(state)
    run.checkpoint = state
    run.save(update_fields=['initial_state', 'checkpoint'])
    services.resume_run(run_id)

    def commit_choice(person_id, kind, response=None):
        moment = services.prepare_moment(run_id, person_ids=[person_id])
        decision = moment.decisions.get()
        option = next(option for option in decision.request['options']
                      if option.get('kind') == kind
                      and (response is None or option.get('response') == response))
        services.record_answer(run_id, {'request_id': decision.request_id,
                                        'option_id': option['id'], 'evidence': {}})
        services.commit_moment(run_id)
        return option

    commit_choice(guest['id'], 'guest_service_request')
    commit_choice(receptionist['id'], 'receptionist_forward_request')
    manager_choice = commit_choice(manager['id'], 'manager_guest_request_offer')
    offer_id = SimulationRun.objects.get(pk=run_id).checkpoint['pending_manager_task_offer_id']
    commit_choice(manager_choice['worker_id'], 'work_task_offer_response', 'decline')
    services.pause_run(run_id)
    parent = SimulationRun.objects.get(pk=run_id)

    child_id = fork_run(run_id, 3)
    child = SimulationRun.objects.get(pk=child_id)

    assert child.checkpoint == parent.checkpoint
    request = next(iter(child.checkpoint['guest_service_requests'].values()))
    assert request['status'] == 'forwarded'
    assert child.checkpoint['manager_task_offers'][offer_id]['status'] == 'decline'
    assert list(child.events.values_list('payload', flat=True)) == list(
        parent.events.values_list('payload', flat=True))
    event_kinds = list(child.events.order_by('sequence').values_list('payload__kind', flat=True))
    assert event_kinds[:2] == [
        'guest_service_request_delivered', 'guest_service_request_forwarded']
    assert event_kinds[2] in ('manager_task_created_and_offered', 'manager_task_linked_and_offered')
    assert event_kinds[3] == 'staff_task_offer_declined'


def test_unknown_version_is_rejected_without_creating_a_moment_or_child():
    run_id = services.create_run(17)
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


def test_worker_commits_an_empty_barrier_at_the_next_travel_boundary():
    run_id = services.create_run(17)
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
    assert run.checkpoint['time'] == 20
    assert run.checkpoint['people']['person_1']['location'] == 'corridor_1'
    assert [event.payload['kind'] for event in run.events.order_by('sequence')].count('travel_arrived') == 1
    assert run.status == 'running'


def test_v2_provider_failure_and_restart_reuse_the_successful_frozen_answer():
    from simulation.jev import JevError

    run_id = services.create_run(17)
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
    run_id = services.create_run(17)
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

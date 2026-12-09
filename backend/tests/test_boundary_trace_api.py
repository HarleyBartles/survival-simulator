from copy import deepcopy
from datetime import timedelta

import pytest
from django.utils import timezone

from simulation import services
from simulation.models import Checkpoint, Decision, Moment, SimulationRun, WorldEvent

pytestmark = pytest.mark.django_db(transaction=True)


def _record_boundary(run, *, sequence, time, decision=None, events=(), processing_seconds=5,
                    post_snapshot=None):
    snapshot = deepcopy(run.checkpoint)
    moment = Moment.objects.create(run=run, sequence=sequence, time=time,
                                   status='committed', snapshot=snapshot,
                                   expected_requests=[decision['request_id']] if decision else [])
    now = timezone.now()
    Moment.objects.filter(pk=moment.pk).update(
        created_at=now - timedelta(seconds=processing_seconds), committed_at=now)
    if decision:
        Decision.objects.create(moment=moment, request_id=decision['request_id'],
                                request=decision['request'], answer=decision['answer'])
    Checkpoint.objects.create(run=run, moment=moment, snapshot=post_snapshot or snapshot)
    for offset, payload in enumerate(events, start=1):
        WorldEvent.objects.create(run=run, moment=moment, sequence=sequence * 10 + offset,
                                  payload=payload)
    return moment


def test_selected_boundary_reports_elapsed_time_reason_groups_and_only_its_events(client):
    run_id = services.create_run(6001)
    run = SimulationRun.objects.get(pk=run_id)
    _record_boundary(run, sequence=0, time=0)
    _record_boundary(
        run, sequence=1, time=37,
        decision={'request_id': '1:person_1',
                  'request': {'person_id': 'person_1',
                              'context': {'person': {'name': 'Carlos Vega'},
                                          'decision_reasons': ['perceived_event', 'task_completed'],
                                          'private_notes': 'not in summary'},
                              'options': [{'id': 'rest', 'label': 'Rest'}]},
                  'answer': {'request_id': '1:person_1', 'option_id': 'rest'}},
        events=[{'id': 'event-27', 'moment': 37, 'kind': 'activity_interrupted',
                 'actors': ['person_1'], 'location': 'lounge',
                 'data': {'activity_id': 'activity-4', 'observed_by': ['person_2']}}],
        processing_seconds=7)

    response = client.get(f'/api/runs/{run_id}/boundaries/1/')

    assert response.status_code == 200
    boundary = response.json()
    assert boundary['sequence'] == 1
    assert boundary['time'] == 37
    assert boundary['elapsed_simulated_seconds'] == 37
    assert boundary['processing_seconds'] == pytest.approx(7, abs=0.05)
    assert boundary['decision_count'] == 1
    groups = {item['reason']: item for item in boundary['decision_groups']}
    assert groups['perceived_event']['count'] == 1
    assert groups['task_completed']['people'][0]['person_id'] == 'person_1'
    assert [event['id'] for event in boundary['events']] == ['event-27']
    assert boundary['events'][0]['observed_by'] == ['person_2']
    assert 'private_notes' not in response.content.decode()
    assert 'options' not in boundary['decision_groups'][0]['people'][0]


def test_boundary_elapsed_time_is_since_the_prior_committed_boundary(client):
    run_id = services.create_run(6002)
    run = SimulationRun.objects.get(pk=run_id)
    _record_boundary(run, sequence=0, time=10)
    _record_boundary(run, sequence=1, time=10)
    _record_boundary(run, sequence=2, time=95)

    first = client.get(f'/api/runs/{run_id}/boundaries/0/').json()
    second = client.get(f'/api/runs/{run_id}/boundaries/1/').json()
    third = client.get(f'/api/runs/{run_id}/boundaries/2/').json()

    assert [first['elapsed_simulated_seconds'], second['elapsed_simulated_seconds'],
            third['elapsed_simulated_seconds']] == [10, 0, 85]


def test_boundary_summary_exposes_open_decisions_but_rejects_foreign_boundaries(client):
    run_id = services.create_run(6003)
    run = SimulationRun.objects.get(pk=run_id)
    open_moment = Moment.objects.create(run=run, sequence=0, time=0, status='open',
                                       snapshot=run.checkpoint,
                                       expected_requests=['0:person_1'])
    Decision.objects.create(moment=open_moment, request_id='0:person_1',
                            request={'person_id': 'person_1',
                                     'context': {'decision_reasons': ['scheduled_review']},
                                     'options': [{'id': 'rest'}]})
    foreign_run_id = services.create_run(6004)
    _record_boundary(SimulationRun.objects.get(pk=foreign_run_id), sequence=0, time=0)

    response = client.get(f'/api/runs/{run_id}/boundaries/0/')
    assert response.status_code == 200
    assert response.json()['boundary_status'] == 'open'
    assert response.json()['decision_groups'][0]['people'][0]['person_id'] == 'person_1'
    assert response.json()['processing_seconds'] is None
    assert client.get(f'/api/runs/{run_id}/boundaries/9/').status_code == 404


def test_person_trace_preserves_numeric_event_sequence_across_adjacent_boundaries(client):
    run_id = services.create_run(6009)
    run = SimulationRun.objects.get(pk=run_id)
    request_id = '0:person_1'
    first = _record_boundary(
        run, sequence=0, time=20,
        decision={'request_id': request_id,
                  'request': {'person_id': 'person_1', 'context': {},
                              'options': [{'id': 'stay'}]},
                  'answer': {'request_id': request_id, 'option_id': 'stay'}})
    for event_sequence in (98, 99, 100, 101):
        WorldEvent.objects.create(run=run, moment=first, sequence=event_sequence,
                                  payload={'id': f'event-{event_sequence}', 'moment': 20,
                                           'kind': 'direct', 'actors': ['person_1'],
                                           'location': 'room', 'data': {}})
    second = _record_boundary(run, sequence=1, time=20)
    for event_sequence in (102, 103):
        WorldEvent.objects.create(run=run, moment=second, sequence=event_sequence,
                                  payload={'id': f'event-{event_sequence}', 'moment': 20,
                                           'kind': 'linked', 'actors': ['person_2'],
                                           'location': 'room',
                                           'data': {'source_event_id': 'event-98'}})

    trace = client.get(
        f'/api/runs/{run_id}/boundaries/{first.sequence}/people/person_1/').json()

    assert [event['id'] for event in trace['events']] == [
        'event-98', 'event-99', 'event-100', 'event-101', 'event-102', 'event-103']


def test_boundary_reports_only_recorded_observations_and_links_the_next_wakeup(client):
    run_id = services.create_run(6005)
    run = SimulationRun.objects.get(pk=run_id)
    before = deepcopy(run.checkpoint)
    after = deepcopy(before)
    first_event = {'id': 'event-31', 'moment': 20, 'kind': 'travel_started',
                   'actors': ['person_1'], 'location': 'lobby',
                   'data': {'observed_by': ['person_2']}}
    second_event = {'id': 'event-32', 'moment': 20, 'kind': 'offering_started',
                    'actors': ['person_1'], 'location': 'lounge',
                    'data': {'observed_by': ['person_3']}}
    after['people']['person_2']['history'].append({'event_id': 'event-31', 'time': 20,
                                                   'description': 'saw someone leave'})
    after['people']['person_2']['pending_observations'].append(
        {'event_id': 'event-31', 'kind': 'travel_started', 'time': 20,
         'location': 'lobby', 'actors': ['person_1']})
    after['people']['person_3']['history'].append({'event_id': 'event-32', 'time': 20,
                                                   'description': 'saw an activity start'})
    _record_boundary(run, sequence=0, time=20, events=[first_event, second_event],
                     post_snapshot=after)
    _record_boundary(
        run, sequence=1, time=20,
        decision={'request_id': '1:person_2',
                  'request': {'person_id': 'person_2',
                              'context': {'decision_reasons': ['perceived_event'],
                                          'observations': [{'event_id': 'event-31'}]},
                              'options': [{'id': 'wait'}]},
                  'answer': {'request_id': '1:person_2', 'option_id': 'wait'}})

    boundary = client.get(f'/api/runs/{run_id}/boundaries/0/').json()
    observations = {(item['person_id'], item['event_id']): item
                    for item in boundary['observations']}

    assert set(observations) == {('person_2', 'event-31'), ('person_3', 'event-32')}
    assert observations[('person_2', 'event-31')]['decision_wakeup'] is True
    assert observations[('person_2', 'event-31')]['decision_request_ids'] == ['1:person_2']
    assert observations[('person_3', 'event-32')]['decision_wakeup'] is False


def test_person_boundary_trace_returns_only_that_persons_packet_and_direct_outcomes(client):
    run_id = services.create_run(6006)
    run = SimulationRun.objects.get(pk=run_id)
    before = deepcopy(run.checkpoint)
    after = deepcopy(before)
    after['people']['person_1']['location'] = 'lobby'
    before['people']['person_1']['activity'] = {'id': 'activity-7', 'status': 'active',
                                               'kind': 'travel', 'destination': 'bedroom_1'}
    after['people']['person_1']['activity'] = {'id': 'activity-7', 'status': 'interrupted',
                                              'kind': 'travel', 'destination': 'bedroom_1'}
    run.checkpoint = before
    run.save(update_fields=['checkpoint'])
    event = {'id': 'event-41', 'moment': 40, 'kind': 'activity_interrupted',
             'actors': ['person_1'], 'location': 'lobby',
             'data': {'decision_request_id': '0:person_1',
                      'decision_option_id': 'hide'}}
    unlinked_event = {'id': 'event-42', 'moment': 40, 'kind': 'travel_started',
                      'actors': ['person_1'], 'location': 'lobby', 'data': {}}
    moment = _record_boundary(
        run, sequence=0, time=40,
        decision={'request_id': '0:person_1',
                  'request': {'person_id': 'person_1',
                              'context': {'person': {'name': 'Carlos Vega'},
                                          'private_context': 'only Carlos'},
                              'options': [{'id': 'hide', 'label': 'Hide'}]},
                  'answer': {'request_id': '0:person_1', 'option_id': 'hide'}},
        events=[event, unlinked_event], post_snapshot=after)
    other_request = {'person_id': 'person_2', 'context': {'private_context': 'not Carlos'},
                     'options': [{'id': 'leave', 'label': 'Leave'}]}
    Decision.objects.create(moment=moment, request_id='0:person_2', request=other_request,
                            answer={'request_id': '0:person_2', 'option_id': 'leave'})
    _record_boundary(run, sequence=1, time=55, events=[
        {'id': 'event-43', 'moment': 55, 'kind': 'activity_completed',
         'actors': ['person_2'], 'location': 'lobby',
         'data': {'source_event_id': 'event-41', 'activity_id': 'activity-7'}}])

    response = client.get(f'/api/runs/{run_id}/boundaries/0/people/person_1/')

    assert response.status_code == 200
    trace = response.json()
    assert trace['decision']['request_id'] == '0:person_1'
    assert trace['decision']['request']['options'] == [{'id': 'hide', 'label': 'Hide'}]
    assert trace['decision']['answer']['option_id'] == 'hide'
    assert trace['before']['location'] != trace['after']['location']
    assert [event['id'] for event in trace['events']] == ['event-41', 'event-42', 'event-43']
    assert 'decision_request_id' not in trace['events'][1]['data']
    assert trace['events'][2]['boundary_sequence'] == 1


def test_person_trace_does_not_include_another_workers_private_offer_for_same_task(client):
    run_id = services.create_run(6010)
    run = SimulationRun.objects.get(pk=run_id)
    before = deepcopy(run.checkpoint)
    supervisor = next(person for person in before['people'].values()
                      if person.get('job', {}).get('title') == 'head_chef')
    workers = sorted((person for person in before['people'].values()
                      if person.get('job', {}).get('supervisor_id') == supervisor['id']),
                     key=lambda item: item['id'])
    first_worker, second_worker = workers[:2]
    task = next(task for task in before['work_tasks'].values()
                if task.get('type') == 'meal_preparation')
    offer_a = {'id': 'offer-private-a', 'task_id': task['id'],
               'supervisor_id': supervisor['id'], 'worker_id': first_worker['id'],
               'status': 'pending', 'created_at': 10, 'event_id': 'event-offer-a'}
    offer_b = {'id': 'offer-private-b', 'task_id': task['id'],
               'supervisor_id': supervisor['id'], 'worker_id': second_worker['id'],
               'status': 'pending', 'created_at': 20, 'event_id': 'event-offer-b'}
    after_first = deepcopy(before)
    after_first['role_task_offers'] = {offer_a['id']: offer_a}
    after_second = deepcopy(after_first)
    after_second['role_task_offers'][offer_b['id']] = offer_b
    run.initial_state = deepcopy(before)
    run.checkpoint = deepcopy(after_second)
    run.save(update_fields=['initial_state', 'checkpoint'])

    first_moment = Moment.objects.create(run=run, sequence=0, time=10,
                                         status='committed', snapshot=deepcopy(before))
    Checkpoint.objects.create(run=run, moment=first_moment, snapshot=deepcopy(after_first))
    second_moment = Moment.objects.create(run=run, sequence=1, time=20,
                                          status='committed', snapshot=deepcopy(after_first))
    Checkpoint.objects.create(run=run, moment=second_moment, snapshot=deepcopy(after_second))
    WorldEvent.objects.create(run=run, moment=first_moment, sequence=1,
        payload={'id': 'event-offer-a', 'moment': 10, 'kind': 'role_task_offered',
                 'actors': [supervisor['id'], first_worker['id']], 'location': 'kitchen',
                 'data': {'offer_id': offer_a['id'], 'task_id': task['id'],
                          'supervisor_id': supervisor['id'],
                          'worker_id': first_worker['id']}})
    WorldEvent.objects.create(run=run, moment=second_moment, sequence=2,
        payload={'id': 'event-offer-b', 'moment': 20, 'kind': 'role_task_offered',
                 'actors': [supervisor['id'], second_worker['id']], 'location': 'kitchen',
                 'data': {'offer_id': offer_b['id'], 'task_id': task['id'],
                          'supervisor_id': supervisor['id'],
                          'worker_id': second_worker['id']}})

    trace = client.get(
        f'/api/runs/{run_id}/boundaries/0/people/{first_worker["id"]}/').json()

    assert [event['id'] for event in trace['events']] == ['event-offer-a']


def test_person_trace_keeps_a_decision_with_no_emitted_event(client):
    run_id = services.create_run(6008)
    run = SimulationRun.objects.get(pk=run_id)
    moment = _record_boundary(
        run, sequence=0, time=12,
        decision={'request_id': '0:person_1',
                  'request': {'person_id': 'person_1', 'context': {},
                              'options': [{'id': 'stay', 'label': 'Stay'}]},
                  'answer': {'request_id': '0:person_1', 'option_id': 'stay'}},
        events=[])

    response = client.get(f'/api/runs/{run_id}/boundaries/{moment.sequence}/people/person_1/')

    assert response.status_code == 200
    assert response.json()['decision']['answer']['option_id'] == 'stay'
    assert response.json()['events'] == []
    assert 'not Carlos' not in response.content.decode()
    assert client.get(f'/api/runs/{run_id}/boundaries/0/people/no-such-person/').status_code == 404


def test_open_person_trace_shows_pending_request_and_matching_recorded_provider_failure(client):
    run_id = services.create_run(6007)
    run = SimulationRun.objects.get(pk=run_id)
    moment = Moment.objects.create(run=run, sequence=0, time=0, status='open',
                                   snapshot=deepcopy(run.checkpoint),
                                   expected_requests=['0:person_1'])
    Decision.objects.create(moment=moment, request_id='0:person_1',
                            request={'person_id': 'person_1', 'context': {'private': 'owner only'},
                                     'options': [{'id': 'stay', 'label': 'Stay'}]})

    pending = client.get(f'/api/runs/{run_id}/boundaries/0/people/person_1/')

    assert pending.status_code == 200
    assert pending.json()['decision']['status'] == 'pending'
    assert pending.json()['after'] is None

    run.status = 'decision_failed'
    run.error = {'request_id': '0:person_1', 'code': 'provider_error',
                 'message': 'Provider request failed', 'attempts': 3}
    run.save(update_fields=['status', 'error'])
    failed = client.get(f'/api/runs/{run_id}/boundaries/0/people/person_1/')

    assert failed.status_code == 200
    assert failed.json()['decision']['status'] == 'failed'
    assert failed.json()['decision']['failure']['attempts'] == 3
    assert 'owner only' in failed.content.decode()

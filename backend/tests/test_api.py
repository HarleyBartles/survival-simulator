import pytest

from django.utils import timezone

from simulation.models import Checkpoint, Decision, Moment, SimulationRun, WorkerHeartbeat, WorldEvent
from simulation import services
from simulation.domain.versions import CURRENT_SIMULATION_VERSION, SUPPORTED_SIMULATION_VERSIONS

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture(autouse=True)
def worker_is_online():
    WorkerHeartbeat.objects.update_or_create(worker='simulation', defaults={
        'state': 'idle', 'run_id': None, 'last_seen': timezone.now(),
        'supported_snapshot_versions': list(SUPPORTED_SIMULATION_VERSIONS),
        'capabilities_seen_at': timezone.now()})


def test_roadmap_dashboard_endpoint_is_available_to_the_local_ui(client):
    response = client.get('/api/roadmap-progress/')

    assert response.status_code == 200
    progress = response.json()
    assert {'plans', 'plan_complete', 'plan_total', 'task_complete', 'task_total'} <= progress.keys()
    assert any(plan['id'] == '6a' for plan in progress['plans'])
    assert progress['plan_total'] == len(progress['plans'])


def test_create_run_and_inspect_hotel_and_person(client):
    created = client.post('/api/runs/', {'seed': 17}, content_type='application/json')
    assert created.status_code == 201
    assert created.json()['version'] == CURRENT_SIMULATION_VERSION
    assert CURRENT_SIMULATION_VERSION in WorkerHeartbeat.objects.get(worker='simulation').supported_snapshot_versions
    run_id = created.json()['id']
    run = client.get(f'/api/runs/{run_id}/').json()
    assert run['status'] == 'ready'
    assert run['summary']['people'] == 100
    assert run['start_time_seconds'] == 18 * 60 * 60
    assert run['time'] == 0
    locations = client.get(f'/api/runs/{run_id}/locations/').json()['locations']
    occupants = [person['id'] for location in locations for person in location['occupants']]
    assert len(occupants) == 100
    assert len(set(occupants)) == 100
    person = client.get(f'/api/runs/{run_id}/people/person_1/').json()
    partner = client.get(f'/api/runs/{run_id}/people/person_2/').json()
    assert person['person']['role'] == 'guest'
    assert person['person']['infection']['status'] == 'bitten'
    assert person['person']['age'] >= 18
    assert person['person']['gender'] in {'female', 'male', 'nonbinary'}
    assert person['related_people'][0]['person_id'] == 'person_2'
    assert person['related_people'][0]['relationship_role'] == 'partner'
    assert person['related_people'][0]['care_role'] is None
    assert person['person']['bedroom'] == partner['person']['bedroom'] == 'bedroom_1'
    assert person['clock'] == {'start_time_seconds': 18 * 60 * 60, 'elapsed_seconds': 0}


def test_person_detail_resolves_each_owner_directed_relationship_from_its_checkpoint(client):
    run_id = services.create_run(18)
    run = SimulationRun.objects.get(pk=run_id)
    run.checkpoint['people']['person_1']['relationships'][0]['trust'] = 2
    run.checkpoint['people']['person_2']['relationships'][0]['trust'] = 9
    run.checkpoint['people']['person_1']['relationships'].append({
        'person_id': 'person_not_in_checkpoint', 'kind': 'companion', 'trust': 10,
        'importance': 1.0, 'relationship_role': 'friend', 'care_role': None,
        'description': 'must not resolve outside this snapshot',
    })
    run.save(update_fields=['checkpoint'])

    first = client.get(f'/api/runs/{run_id}/people/person_1/').json()
    second = client.get(f'/api/runs/{run_id}/people/person_2/').json()

    assert [(item['person_id'], item['trust']) for item in first['related_people']] == [('person_2', 2)]
    assert [(item['person_id'], item['trust']) for item in second['related_people']] == [('person_1', 9)]
    assert first['related_people'][0]['name'] == run.checkpoint['people']['person_2']['name']

def test_person_decision_history_paginates_to_its_first_record(client):
    run_id = services.create_run(17)
    run = SimulationRun.objects.get(pk=run_id)
    for sequence in range(5):
        moment = Moment.objects.create(run=run, sequence=sequence, time=sequence * 300,
                                       status='committed', snapshot=run.checkpoint)
        Decision.objects.create(moment=moment, request_id=f'{sequence}:person_1',
                                request={'person_id': 'person_1'},
                                answer={'request_id': f'{sequence}:person_1', 'option_id': 'stay'})
    first = client.get(f'/api/runs/{run_id}/people/person_1/?limit=2').json()
    second = client.get(f"/api/runs/{run_id}/people/person_1/?limit=2&before={first['next_decision_cursor']}").json()
    final = client.get(f"/api/runs/{run_id}/people/person_1/?limit=2&before={second['next_decision_cursor']}").json()
    assert [item['moment_sequence'] for item in first['decisions']] == [4, 3]
    assert [item['moment_sequence'] for item in second['decisions']] == [2, 1]
    assert [item['moment_sequence'] for item in final['decisions']] == [0]
    assert final['next_decision_cursor'] is None


def test_invalid_lifecycle_transitions_and_seed_are_rejected(client):
    assert client.post('/api/runs/', {'seed': 'bad'}, content_type='application/json').status_code == 400
    run_id = client.post('/api/runs/', {'seed': 17}, content_type='application/json').json()['id']
    assert SimulationRun.objects.get(pk=run_id).checkpoint['version'] == CURRENT_SIMULATION_VERSION
    assert client.post(f'/api/runs/{run_id}/pause/').status_code == 409
    assert client.post(f'/api/runs/{run_id}/start/').status_code == 200
    assert client.post(f'/api/runs/{run_id}/start/').status_code == 409
    assert client.post(f'/api/runs/{run_id}/pause/').status_code == 200
    assert client.post(f'/api/runs/{run_id}/resume/').status_code == 200


def test_start_is_rejected_with_actionable_error_when_worker_is_offline(client):
    WorkerHeartbeat.objects.filter(worker='simulation').delete()
    run_id = services.create_run(17)

    response = client.post(f'/api/runs/{run_id}/start/')

    assert response.status_code == 503
    assert 'worker is offline' in response.json()['error']
    assert SimulationRun.objects.get(pk=run_id).status == 'ready'


def test_run_creation_rejects_a_live_worker_from_an_older_rules_checkout(client):
    WorkerHeartbeat.objects.update_or_create(worker='simulation', defaults={
        'state': 'idle', 'run_id': None, 'last_seen': timezone.now(),
        'supported_snapshot_versions': [1, 2], 'capabilities_seen_at': timezone.now()})
    count_before = SimulationRun.objects.count()

    response = client.post('/api/runs/', {'seed': 17}, content_type='application/json')

    assert response.status_code == 503
    assert 'different versioned rules' in response.json()['error']
    assert SimulationRun.objects.count() == count_before


@pytest.mark.parametrize(('status', 'action'), [('paused', 'resume'), ('decision_failed', 'retry')])
def test_resume_and_retry_are_rejected_when_worker_is_offline(client, status, action):
    WorkerHeartbeat.objects.filter(worker='simulation').delete()
    run_id = services.create_run(18)
    SimulationRun.objects.filter(pk=run_id).update(status=status)

    response = client.post(f'/api/runs/{run_id}/{action}/')

    assert response.status_code == 503
    assert SimulationRun.objects.get(pk=run_id).status == status


def test_run_detail_exposes_pending_batch_and_decision_reasons(client):
    run_id = services.create_run(17)
    services.resume_run(run_id)
    moment = services.prepare_moment(run_id, person_ids=['person_1'])

    detail = client.get(f'/api/runs/{run_id}/').json()
    playback = client.get(f'/api/runs/{run_id}/playback/').json()

    assert detail['decision_phase'] == 'waiting_for_decisions'
    assert detail['open_moment_sequence'] == moment.sequence
    assert detail['pending_decisions'] == 1
    assert detail['answered_decisions'] == 0
    assert {'person_id': 'person_1', 'reasons': ['initial_approach']} in detail['decision_reasons']
    assert playback['people'][0]['decision_reasons'] == ['initial_approach']


def test_run_detail_reads_decision_reasons_from_open_moment_snapshot(client):
    run_id = services.create_run(17)
    run = SimulationRun.objects.get(pk=run_id)
    run.checkpoint['people']['person_1']['decision_reasons'] = ['stale_checkpoint_reason']
    run.save(update_fields=['checkpoint'])
    services.resume_run(run_id)
    moment = services.prepare_moment(run_id, person_ids=['person_1'])
    moment.snapshot['people']['person_1']['decision_reasons'] = ['current_open_batch_reason']
    moment.save(update_fields=['snapshot'])

    detail = client.get(f'/api/runs/{run_id}/').json()

    assert {'person_id': 'person_1', 'reasons': ['current_open_batch_reason']} in detail['decision_reasons']


def test_run_detail_reports_bounded_committed_progress_and_wait_review(client):
    run_id = services.create_run(32)
    run = SimulationRun.objects.get(pk=run_id)
    state = run.checkpoint
    for person in state['people'].values():
        person['next_decision_at'] = 99999
        if person['role'] in ('manager', 'receptionist'):
            person['location'] = 'kitchen'
    actor = state['people']['person_1']
    actor['role'] = 'guest'
    actor['location'] = 'reception'
    actor['intention'] = {'id': 'road', 'kind': 'road_information', 'status': 'active',
                          'started_at': 0, 'reason': 'Check the road'}
    actor['next_decision_at'] = state['time']
    run.initial_state = state
    run.checkpoint = state
    run.save(update_fields=['initial_state', 'checkpoint'])
    services.resume_run(run_id)
    moment = services.prepare_moment(run_id, person_ids=['person_1'])
    decision = moment.decisions.get()
    selected = next(option['id'] for option in decision.request['options']
                    if option['id'] == 'wait:person:receptionist')
    services.record_answer(run_id, {'request_id': decision.request_id, 'option_id': selected, 'evidence': {}})
    services.commit_moment(run_id)

    detail = client.get(f'/api/runs/{run_id}/').json()
    assert len(detail['recent_boundaries']) == 1
    boundary = detail['recent_boundaries'][0]
    assert boundary['sequence'] == 0
    assert boundary['game_seconds'] > 0
    assert boundary['wall_seconds'] >= 0
    assert boundary['decision_count'] == 1
    assert detail['recent_wait_reviews'][0]['reason'] == 'scheduled review'
    assert detail['recent_wait_reviews'][0]['person_id'] == 'person_1'


def test_announcement_requires_pause_and_a_working_system(client):
    run_id = client.post('/api/runs/', {'seed': 17}, content_type='application/json').json()['id']
    message = {'kind': 'warning', 'text': 'Avoid the lobby'}
    assert client.post(f'/api/runs/{run_id}/announcements/', message, content_type='application/json').status_code == 409
    client.post(f'/api/runs/{run_id}/start/')
    client.post(f'/api/runs/{run_id}/pause/')
    run = SimulationRun.objects.get(pk=run_id)
    run.checkpoint['resources']['power'] = False
    run.save(update_fields=['checkpoint'])
    result = client.post(f'/api/runs/{run_id}/announcements/', message, content_type='application/json')
    assert result.status_code == 409
    assert result.json()['error']


def test_unknown_run_or_person_returns_not_found(client):
    assert client.get('/api/runs/00000000-0000-0000-0000-000000000000/').status_code == 404
    run_id = client.post('/api/runs/', {'seed': 17}, content_type='application/json').json()['id']
    assert client.get(f'/api/runs/{run_id}/people/missing/').status_code == 404


def test_events_page_and_fork_copy_a_committed_moment(client):
    run_id = client.post('/api/runs/', {'seed': 17}, content_type='application/json').json()['id']
    client.post(f'/api/runs/{run_id}/start/')
    moment = services.prepare_moment(run_id, person_ids=['person_1', 'person_2'])
    for decision in moment.decisions.all():
        option = next(option['id'] for option in decision.request['options'] if option['id'] == 'hide')
        services.record_answer(run_id, {'request_id': decision.request_id,
                                        'option_id': option, 'evidence': {}})
    services.commit_moment(run_id)
    page = client.get(f'/api/runs/{run_id}/events/?limit=1').json()
    assert len(page['events']) == 1
    assert page['next_cursor'] is not None
    next_page = client.get(f"/api/runs/{run_id}/events/?limit=1&cursor={page['next_cursor']}").json()
    assert len(next_page['events']) == 1
    assert page['events'][0]['id'] != next_page['events'][0]['id']
    fork = client.post(f'/api/runs/{run_id}/fork/', {'sequence': moment.sequence}, content_type='application/json')
    assert fork.status_code == 201
    assert fork.json()['parent'] == run_id
    assert fork.json()['status'] == 'paused'


def test_family_events_are_returned_from_only_the_selected_run(client):
    selected_id = services.create_run(17)
    other_id = services.create_run(18)
    selected = SimulationRun.objects.get(pk=selected_id)
    other = SimulationRun.objects.get(pk=other_id)
    payload = {'id': 'event-family-review', 'moment': 0, 'kind': 'family_guardian_reviewed',
               'actors': ['person_1'], 'location': 'bedroom_1',
               'data': {'request_id': 'request-1', 'choice': 'family_travel:proceed_with_willing_members',
                        'left_at_origin': ['person_2']}}
    WorldEvent.objects.create(run=selected, sequence=1, payload=payload)
    WorldEvent.objects.create(run=other, sequence=1,
                              payload={**payload, 'id': 'other-run-event'})

    response = client.get(f'/api/runs/{selected_id}/events/').json()

    assert response['events'] == [payload]


def test_playback_returns_saved_initial_and_committed_positions(client):
    run_id = services.create_run(17)
    run = SimulationRun.objects.get(pk=run_id)
    run.checkpoint['people']['person_1']['intention']['kind'] = 'road_information'
    run.checkpoint['people']['person_1']['road_inquiry'] = {
        'id': 'recorded-road-question', 'status': 'open',
        'reason': 'A family member asked whether they can travel',
        'source_id': 'question-event-1', 'created_at': run.checkpoint['time'],
    }
    run.initial_state = run.checkpoint
    run.save(update_fields=['initial_state', 'checkpoint'])
    services.resume_run(run_id)
    moment = services.prepare_moment(run_id, person_ids=['person_1'])
    decision = moment.decisions.get()
    selected = next(option for option in decision.request['options']
                    if option.get('kind') == 'offering_travel')
    services.record_answer(run_id, {'request_id': decision.request_id,
                                    'option_id': selected['id'], 'evidence': {}})
    services.commit_moment(run_id)
    initial = client.get(f'/api/runs/{run_id}/playback/?sequence=-1').json()
    after = client.get(f'/api/runs/{run_id}/playback/?sequence=0').json()
    assert next(p for p in initial['people'] if p['id'] == 'person_1')['location'] == 'bedroom_1'
    traveler = next(p for p in after['people'] if p['id'] == 'person_1')
    assert traveler['location'] == 'bedroom_1'
    assert traveler['activity']['kind'] == 'travel'
    assert traveler['activity']['destination'] == 'corridor_1'
    assert traveler['activity']['target'] == selected['destination']
    assert traveler['activity']['status'] == 'travelling'
    assert client.get(f'/api/runs/{run_id}/playback/?sequence=99').status_code == 404


def test_playback_exposes_version_and_only_recorded_travel_activity(client):
    from simulation.domain.v3.travel import start_leg

    run_id = services.create_run(17)
    run = SimulationRun.objects.get(pk=run_id)
    state, _ = start_leg(run.checkpoint, 'person_1', 'lobby')
    run.initial_state = state
    run.checkpoint = state
    run.save(update_fields=['initial_state', 'checkpoint'])
    current = client.get(f'/api/runs/{run_id}/playback/?sequence=-1').json()
    traveler = next(person for person in current['people'] if person['id'] == 'person_1')
    assert current['version'] == CURRENT_SIMULATION_VERSION
    assert current['start_time_seconds'] == 18 * 60 * 60
    assert traveler['activity']['kind'] == 'travel'
    assert traveler['activity']['origin'] == 'bedroom_1'
    assert traveler['activity']['destination'] == 'corridor_1'
    assert traveler['activity']['started_at'] == 0
    assert traveler['activity']['ends_at'] == 20
    assert traveler['activity']['status'] == 'travelling'
    assert 'jev_api_key' not in str(current).lower()


def test_playback_exposes_the_selected_persons_owned_work_task(client):
    from copy import deepcopy

    run_id = services.create_run(19)
    run = SimulationRun.objects.get(pk=run_id)
    state = deepcopy(run.checkpoint)
    worker = next(person for person in state['people'].values()
                  if person.get('role') == 'housekeeping')
    task_id, task = next(iter(state['work_tasks'].items()))
    worker['active_work_task_id'] = task_id
    task['owner_id'] = worker['id']
    task = state['work_tasks'][task_id]
    task.update({'status': 'in_progress', 'progress_seconds': 420})
    state['room_access_requests']['cleaning-knock'] = {
        'id': 'cleaning-knock', 'work_task_id': task_id,
        'requester_id': worker['id'], 'status': 'pending'}
    run.initial_state = state
    run.checkpoint = state
    run.save(update_fields=['initial_state', 'checkpoint'])
    moment = Moment.objects.create(run=run, sequence=0, time=state['time'], status='committed',
                                   snapshot=deepcopy(state))
    Checkpoint.objects.create(run=run, moment=moment, snapshot=deepcopy(state))

    playback = client.get(f'/api/runs/{run_id}/playback/?sequence=-1').json()
    projected = next(person for person in playback['people'] if person['id'] == worker['id'])

    assert projected['work_task'] == {
        key: task.get(key) for key in
        ('id', 'type', 'purpose', 'room_id', 'location_id', 'status', 'owner_id',
         'assignee_id', 'source_request_id', 'source_request_ids',
         'source_event_id', 'source_decision_option_id', 'progress_seconds',
         'supervisor_id', 'duration_seconds', 'due_at', 'review_at', 'result')
    } | {'waiting_reason': 'Waiting for the room occupant to respond', 'last_outcome': None}
    guest = next(person for person in playback['people'] if person['role'] == 'guest')
    assert guest['work_task'] is None

    completed_state = deepcopy(state)
    completed_worker = completed_state['people'][worker['id']]
    completed_task = completed_state['work_tasks'][task_id]
    completed_worker.pop('active_work_task_id')
    completed_task.update({'status': 'completed', 'completed_by': worker['id'], 'updated_at': 100})
    completed_state['room_access_requests']['cleaning-knock']['status'] = 'expired'
    completed_task['updates'].append({'time': 100, 'actor_id': worker['id'], 'from': 'in_progress',
                                      'to': 'completed', 'reason': 'duration_elapsed'})
    later_moment = Moment.objects.create(run=run, sequence=1, time=100, status='committed',
                                         snapshot=deepcopy(completed_state))
    Checkpoint.objects.create(run=run, moment=later_moment, snapshot=deepcopy(completed_state))
    completed = client.get(f'/api/runs/{run_id}/playback/?sequence=1').json()
    former_worker = next(person for person in completed['people'] if person['id'] == worker['id'])
    historical = client.get(f'/api/runs/{run_id}/playback/?sequence=0').json()
    earlier_worker = next(person for person in historical['people'] if person['id'] == worker['id'])

    assert former_worker['work_task']['status'] == 'completed'
    assert former_worker['work_task']['last_outcome'] == {
        'status': 'completed', 'reason': 'duration_elapsed', 'time': 100}
    assert former_worker['work_task']['waiting_reason'] == 'Nobody responded to the knock'
    assert earlier_worker['work_task']['status'] == 'in_progress'
    assert earlier_worker['work_task']['progress_seconds'] == 420


def test_playback_projects_request_and_offer_context_only_to_named_participants(client):
    from copy import deepcopy

    run_id = services.create_run(1914)
    run = SimulationRun.objects.get(pk=run_id)
    initial = deepcopy(run.checkpoint)
    state = deepcopy(initial)
    guest = next(person for person in state['people'].values() if person['role'] == 'guest')
    receptionist = next(person for person in state['people'].values() if person['role'] == 'receptionist')
    manager = next(person for person in state['people'].values() if person['role'] == 'manager')
    worker = next(person for person in state['people'].values() if person['role'] == 'housekeeping')
    task = next(task for task in state['work_tasks'].values()
                if task.get('type') == 'room_cleaning' and task.get('room_id') == guest['bedroom'])
    request = {
        'id': 'greq_0001', 'service_type': 'room_cleaning', 'requester_id': guest['id'],
        'receptionist_id': receptionist['id'], 'manager_id': manager['id'],
        'room_id': guest['bedroom'], 'status': 'offered', 'created_at': 100,
        'expires_at': 1000, 'delivery_event_id': 'event_0001',
        'manager_forward_event_id': 'event_0002', 'task_id': task['id'],
        'task_link_event_id': 'event_0003',
    }
    state['guest_service_requests'] = {request['id']: request}
    task.update({'status': 'offered', 'owner_id': None, 'assignee_id': worker['id'],
                 'source_request_id': request['id'], 'source_request_ids': [request['id']],
                 'source_event_id': 'event_0002', 'source_decision_option_id': 'manager-offer'})
    offer = {'id': 'offer_0001', 'request_id': request['id'], 'task_id': task['id'],
             'manager_id': manager['id'], 'worker_id': worker['id'], 'status': 'pending',
             'created_at': 150, 'event_id': 'event_0004', 'response_event_id': None}
    state['manager_task_offers'] = {offer['id']: offer}
    state['pending_manager_task_offer_id'] = offer['id']
    run.initial_state = initial
    run.checkpoint = state
    run.save(update_fields=['initial_state', 'checkpoint'])
    moment = Moment.objects.create(run=run, sequence=0, time=state['time'], status='committed',
                                   snapshot=deepcopy(state))
    Checkpoint.objects.create(run=run, moment=moment, snapshot=deepcopy(state))

    initial_playback = client.get(f'/api/runs/{run_id}/playback/?sequence=-1').json()
    playback = client.get(f'/api/runs/{run_id}/playback/?sequence=0').json()
    by_id = {person['id']: person for person in playback['people']}

    assert all(not person['service_requests'] for person in initial_playback['people'])
    assert by_id[guest['id']]['service_requests'] == [{
        'id': request['id'], 'service_type': 'room_cleaning', 'requester_id': guest['id'],
        'receptionist_id': receptionist['id'], 'room_id': guest['bedroom'],
        'status': 'submitted', 'created_at': 100,
    }]
    assert by_id[receptionist['id']]['service_requests'][0]['status'] == 'offered'
    assert by_id[manager['id']]['service_requests'][0]['task_id'] == task['id']
    assert by_id[worker['id']]['work_task']['id'] == task['id']
    assert by_id[worker['id']]['work_task']['owner_id'] is None
    assert by_id[worker['id']]['task_offers'][0]['id'] == offer['id']
    unrelated = next(person for person in state['people'].values()
                     if person['id'] not in {guest['id'], receptionist['id'], manager['id'], worker['id']})
    assert by_id[unrelated['id']]['service_requests'] == []
    assert by_id[unrelated['id']]['task_offers'] == []
    guest_detail = client.get(f"/api/runs/{run_id}/people/{guest['id']}/").json()
    manager_detail = client.get(f"/api/runs/{run_id}/people/{manager['id']}/").json()
    unrelated_detail = client.get(f"/api/runs/{run_id}/people/{unrelated['id']}/").json()
    assert guest_detail['person']['service_requests'][0]['status'] == 'submitted'
    assert manager_detail['person']['service_requests'][0]['status'] == 'offered'
    assert any(item['id'] == task['id'] for item in manager_detail['person']['work_tasks'])
    assert unrelated_detail['person']['service_requests'] == []
    assert unrelated_detail['person']['task_offers'] == []


def test_playback_and_person_trace_expose_role_duties_only_to_participants(client):
    from copy import deepcopy

    run_id = services.create_run(1915)
    run = SimulationRun.objects.get(pk=run_id)
    state = deepcopy(run.checkpoint)
    supervisor = next(person for person in state['people'].values()
                      if person.get('job', {}).get('title') == 'head_chef')
    worker = next(person for person in state['people'].values()
                  if person.get('job', {}).get('supervisor_id') == supervisor['id'])
    unrelated = next(person for person in state['people'].values()
                     if person.get('role') == 'security')
    task = next(task for task in state['work_tasks'].values()
                if task.get('type') == 'meal_preparation')
    task.update({'status': 'available', 'location_id': 'kitchen'})
    offer = {'id': 'role-offer-test', 'task_id': task['id'], 'supervisor_id': supervisor['id'],
             'worker_id': worker['id'], 'status': 'pending', 'created_at': 900,
             'event_id': 'role-offered-event', 'response_event_id': None}
    state['role_task_offers'] = {offer['id']: offer}
    blocked_task = deepcopy(task)
    blocked_task.update({'id': f"{task['id']}-blocked-example", 'status': 'blocked',
                         'assignee_id': worker['id'], 'progress_seconds': task['duration_seconds'],
                         'result': {'status': 'blocked', 'reason': 'missing_food'}})
    state['work_tasks'][blocked_task['id']] = blocked_task
    event = {'id': 'role-offered-event', 'moment': state['time'], 'kind': 'role_task_offered',
             'actors': [supervisor['id'], worker['id']], 'location': 'kitchen',
             'data': {'task_id': task['id'], 'offer_id': offer['id'], 'supervisor_id': supervisor['id'],
                      'worker_id': worker['id']}}
    run.initial_state = deepcopy(state)
    run.checkpoint = state
    run.save(update_fields=['initial_state', 'checkpoint'])
    moment = Moment.objects.create(run=run, sequence=0, time=state['time'], status='committed',
                                   snapshot=deepcopy(state))
    Checkpoint.objects.create(run=run, moment=moment, snapshot=deepcopy(state))
    WorldEvent.objects.create(run=run, moment=moment, sequence=1000000, payload=event)

    playback = client.get(f'/api/runs/{run_id}/playback/?sequence=0').json()
    by_id = {person['id']: person for person in playback['people']}
    assert by_id[supervisor['id']]['job']['title'] == 'head_chef'
    assert by_id[worker['id']]['work_task']['id'] == blocked_task['id']
    assert by_id[worker['id']]['work_task']['location_id'] == 'kitchen'
    assert by_id[worker['id']]['work_task']['result'] == {'status': 'blocked', 'reason': 'missing_food'}
    assert by_id[supervisor['id']]['role_task_offers'][0]['id'] == offer['id']
    assert by_id[worker['id']]['role_task_offers'][0]['id'] == offer['id']
    assert by_id[unrelated['id']]['role_task_offers'] == []

    trace = client.get(f"/api/runs/{run_id}/boundaries/0/people/{worker['id']}/").json()
    assert trace['before_offers'][0]['id'] == offer['id']
    assert trace['after_offers'][0]['status'] == 'pending'
    assert any(item['id'] == task['id'] for item in trace['before_tasks'])
    assert any(item['id'] == event['id'] and item['causal_relation'] == 'role_task'
               for item in trace['events'])
    outsider_trace = client.get(f"/api/runs/{run_id}/boundaries/0/people/{unrelated['id']}/").json()
    assert outsider_trace['before_offers'] == []
    worker_detail = client.get(f"/api/runs/{run_id}/people/{worker['id']}/").json()['person']
    outsider_detail = client.get(f"/api/runs/{run_id}/people/{unrelated['id']}/").json()['person']
    assert worker_detail['role_task_offers'][0]['id'] == offer['id']
    assert outsider_detail['role_task_offers'] == []
    assert any(item['id'] == task['id'] for item in worker_detail['work_tasks'])


def test_playback_exposes_offering_progress_without_private_knowledge(client):
    from copy import deepcopy

    run_id = services.create_run(18)
    run = SimulationRun.objects.get(pk=run_id)
    state = deepcopy(run.checkpoint)
    guest = state['people']['person_1']
    guest['location'] = 'restaurant'
    guest['needs']['hunger'] = 500
    guest['next_decision_at'] = state['time']
    for person in state['people'].values():
        if person['id'] != guest['id']:
            person['next_decision_at'] = 100000
            person['hidden'] = True
            person['pending_observations'] = []
    run.initial_state = deepcopy(state)
    run.checkpoint = state
    run.save(update_fields=['initial_state', 'checkpoint'])
    services.resume_run(run_id)
    moment = services.prepare_moment(run_id, person_ids=[guest['id']])
    decision = moment.decisions.get()
    meal = next(option for option in decision.request['options']
                if option.get('offering_id') == 'restaurant_meal')
    services.record_answer(run_id, {'request_id': decision.request_id,
                                    'option_id': meal['id'], 'evidence': {}})
    services.commit_moment(run_id)

    initial = client.get(f'/api/runs/{run_id}/playback/?sequence=-1').json()
    completed = client.get(f'/api/runs/{run_id}/playback/?sequence=0').json()
    initial_guest = next(person for person in initial['people'] if person['id'] == guest['id'])
    finished_guest = next(person for person in completed['people'] if person['id'] == guest['id'])

    assert initial_guest['needs']['hunger'] == 500
    assert finished_guest['needs']['hunger'] < 500
    assert 'known_offerings' not in initial_guest
    assert any(event['kind'] == 'offering_started'
               and event['data']['offering_id'] == 'restaurant_meal'
               for event in completed['events'])
    assert finished_guest['activity']['status'] == 'active'
    assert finished_guest['activity']['ends_at'] == 1800


def test_playback_rejects_unknown_snapshot_version_with_actionable_error(client):
    run_id = services.create_run(17)
    run = SimulationRun.objects.get(pk=run_id)
    run.initial_state['version'] = 999
    run.save(update_fields=['initial_state'])

    response = client.get(f'/api/runs/{run_id}/playback/?sequence=-1')

    assert response.status_code == 409
    assert response.json() == {'error': 'Unsupported snapshot version: 999'}


def test_playback_rejects_previous_snapshot_version(client):
    run_id = services.create_run(17)
    run = SimulationRun.objects.get(pk=run_id)
    run.initial_state['version'] = 6
    run.save(update_fields=['initial_state'])

    response = client.get(f'/api/runs/{run_id}/playback/?sequence=-1')

    assert response.status_code == 409
    assert response.json() == {'error': 'Unsupported snapshot version: 6'}


def test_state_changing_api_rejects_requests_without_csrf_token():
    from django.test import Client
    client = Client(enforce_csrf_checks=True)
    denied = client.post('/api/runs/', {'seed': 17}, content_type='application/json')
    assert denied.status_code == 403
    client.get('/api/csrf/')
    token = client.cookies['csrftoken'].value
    accepted = client.post('/api/runs/', {'seed': 17}, content_type='application/json', HTTP_X_CSRFTOKEN=token)
    assert accepted.status_code == 201


def test_browser_origin_can_create_run_with_csrf_token_but_untrusted_origin_cannot():
    from django.test import Client
    client = Client(enforce_csrf_checks=True)
    client.get('/api/csrf/')
    token = client.cookies['csrftoken'].value
    accepted = client.post('/api/runs/', {'seed': 17}, content_type='application/json',
                           HTTP_X_CSRFTOKEN=token, HTTP_ORIGIN='http://127.0.0.1:5173')
    assert accepted.status_code == 201
    denied = client.post('/api/runs/', {'seed': 17}, content_type='application/json',
                         HTTP_X_CSRFTOKEN=token, HTTP_ORIGIN='http://example.com')
    assert denied.status_code == 403


def test_loopback_frontend_origin_on_any_port_can_create_run():
    from django.test import Client, override_settings
    client = Client(enforce_csrf_checks=True)
    client.get('/api/csrf/')
    token = client.cookies['csrftoken'].value
    accepted = client.post('/api/runs/', {'seed': 18}, content_type='application/json',
                           HTTP_X_CSRFTOKEN=token, HTTP_ORIGIN='http://localhost:43827',
                           HTTP_HOST='127.0.0.1:8001')

    assert accepted.status_code == 201
    with override_settings(ALLOWED_HOSTS=['testserver', 'example.com', '127.0.0.1']):
        denied = client.post('/api/runs/', {'seed': 19}, content_type='application/json',
                             HTTP_X_CSRFTOKEN=token, HTTP_ORIGIN='http://localhost:43827',
                             HTTP_HOST='example.com')

    assert denied.status_code == 403

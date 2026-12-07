import pytest
from django.utils import timezone

from simulation.models import SimulationRun, WorkerHeartbeat, WorldEvent
from simulation.domain.versions import SUPPORTED_SIMULATION_VERSIONS
from simulation import services
from simulation.worker import claim_run, run_once

pytestmark = pytest.mark.django_db(transaction=True)


class ScriptedProvider:
    def __init__(self):
        self.requests = []

    def decide(self, request):
        self.requests.append(request['id'])
        return {'request_id': request['id'], 'option_id': 'stay', 'evidence': {'model': 'scripted'}}


def test_api_worker_intervention_and_replay_complete_a_short_scenario(client):
    WorkerHeartbeat.objects.update_or_create(worker='simulation', defaults={
        'state': 'idle', 'run_id': None, 'last_seen': timezone.now(),
        'supported_snapshot_versions': list(SUPPORTED_SIMULATION_VERSIONS),
        'capabilities_seen_at': timezone.now()})
    # Keep this end-to-end fixture on the preserved V1 contract. New API runs
    # use the current registered version and have their own end-to-end coverage.
    run_id = services.create_run(17, version=1)
    run = SimulationRun.objects.get(pk=run_id)
    state = run.checkpoint
    turn_time = state['people']['person_1']['infection']['turn_at']
    # Keep the generated population and infection delay, but start near the
    # encounter and shorten this test's scenario to exercise the whole flow.
    state['time'] = turn_time - 10
    state['configuration']['duration_seconds'] = turn_time + 700
    run.initial_state = state
    run.checkpoint = state
    run.save(update_fields=['initial_state', 'checkpoint'])
    assert len(state['people']) == 100
    assert client.post(f'/api/runs/{run_id}/start/').status_code == 200
    provider = ScriptedProvider()
    run_once(run_id, claim_run(run_id), provider)
    run.refresh_from_db()
    assert run.checkpoint['time'] == turn_time
    assert run.checkpoint['people']['person_1']['infection']['status'] == 'turned'
    run_once(run_id, claim_run(run_id), provider)
    run.refresh_from_db()
    assert run.checkpoint['people']['person_2']['infection']['status'] == 'bitten'
    assert WorldEvent.objects.filter(run=run, payload__kind='turned').exists()
    assert WorldEvent.objects.filter(run=run, payload__kind='bitten').exists()
    assert client.post(f'/api/runs/{run_id}/pause/').status_code == 200
    announcement = client.post(f'/api/runs/{run_id}/announcements/',
                               {'kind': 'warning', 'text': 'Stay away from the corridor'}, content_type='application/json')
    assert announcement.status_code == 201
    run.refresh_from_db()
    assert any(item.get('claim') == 'Stay away from the corridor' for item in run.checkpoint['people']['person_2']['knowledge'])
    assert client.post(f'/api/runs/{run_id}/resume/').status_code == 200
    run_once(run_id, claim_run(run_id), provider)
    run.refresh_from_db()
    boundary = run.next_moment - 1
    count_before_fork = len(provider.requests)
    fork = client.post(f'/api/runs/{run_id}/fork/', {'sequence': boundary}, content_type='application/json')
    assert fork.status_code == 201
    assert len(provider.requests) == count_before_fork
    child = SimulationRun.objects.get(pk=fork.json()['id'])
    assert child.checkpoint == run.checkpoint
    assert child.status == 'paused'
    for _ in range(20):
        run.refresh_from_db()
        if run.status == 'completed':
            break
        run_once(run_id, claim_run(run_id), provider)
    run.refresh_from_db()
    assert run.status == 'completed'
    assert run.checkpoint['time'] == state['configuration']['duration_seconds']
    sequences = list(WorldEvent.objects.filter(run=run).values_list('sequence', flat=True))
    assert len(sequences) == len(set(sequences))

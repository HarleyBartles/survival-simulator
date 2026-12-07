import pytest

from simulation import services
from simulation.models import SimulationRun, WorldEvent
from simulation.replay import announce, fork_run
from simulation.worker import claim_run, run_once

pytestmark = pytest.mark.django_db(transaction=True)


class IntentProvider:
    def __init__(self, person_one_choice=None):
        self.requests = []
        self.person_one_choice = person_one_choice

    def decide(self, request):
        self.requests.append(request['id'])
        options = request['options']
        if request['person_id'] == 'person_1' and self.person_one_choice:
            selected = next((item for item in options if item['id'] == self.person_one_choice), None)
            if selected:
                return {'request_id': request['id'], 'option_id': selected['id'], 'evidence': {'model': 'scripted'}}
        announcement = next((item for item in options if item['id'] == 'announcement:decline'), None)
        if announcement:
            return {'request_id': request['id'], 'option_id': announcement['id'], 'evidence': {'model': 'scripted'}}
        intention = next((item for item in options if item.get('kind') == 'intention_change'), None)
        selected = intention or options[0]
        return {'request_id': request['id'], 'option_id': selected['id'], 'evidence': {'model': 'scripted'}}


def _step(run_id, provider):
    run_once(run_id, claim_run(run_id), provider)


def test_scripted_v2_run_travels_records_failure_hears_announcement_and_forks():
    run_id = services.create_run(17, version=2)
    run = SimulationRun.objects.get(pk=run_id)
    state = run.checkpoint
    for person in state['people'].values():
        person['next_decision_at'] = 999999
        if person['role'] in ('manager', 'receptionist'):
            person['location'] = 'kitchen'
    actor = state['people']['person_1']
    actor['intention'] = {'id': 'intent-road', 'kind': 'road_information', 'target': 'road',
                          'status': 'active', 'started_at': 0, 'reason': 'Check the road'}
    actor['next_decision_at'] = 0
    run.initial_state = state
    run.checkpoint = state
    run.save(update_fields=['initial_state', 'checkpoint'])
    services.resume_run(run_id)

    _step(run_id, IntentProvider('approach:ask_reception:reception'))
    run.refresh_from_db()
    actor = run.checkpoint['people']['person_1']
    assert actor['location'] == 'reception'
    assert actor['attempts'][-1]['outcome'] == 'unattended'
    assert actor['attempts'][-1]['time'] > 0
    travel_events = [event.payload for event in WorldEvent.objects.filter(run=run).order_by('sequence')
                     if event.payload['kind'] in ('travel_started', 'travel_arrived')]
    arrivals = [event['data']['origin'] + '->' + event['data']['destination']
                for event in travel_events if event['kind'] == 'travel_arrived']
    assert arrivals == ['bedroom_1->corridor_1', 'corridor_1->stairs',
                        'stairs->lobby', 'lobby->reception']
    assert travel_events[-1]['moment'] == actor['attempts'][-1]['time']

    _step(run_id, IntentProvider('change:safety'))
    run.refresh_from_db()
    assert run.checkpoint['people']['person_1']['paused_intention']['id'] == 'intent-road'
    services.pause_run(run_id)
    announcement = announce(run_id, {'kind': 'request', 'text': 'Stay clear of the service stairs.'})
    assert 'person_1' in announcement['recipients']
    services.resume_run(run_id)
    _step(run_id, IntentProvider())
    run.refresh_from_db()
    assert run.checkpoint['people']['person_1']['paused_intention']['id'] == 'intent-road'
    assert any(item.get('claim') == 'Stay clear of the service stairs.'
               for item in run.checkpoint['people']['person_1']['knowledge'])
    sequence = run.next_moment - 1
    child_id = fork_run(run_id, sequence)
    child = SimulationRun.objects.get(pk=child_id)
    assert child.checkpoint == run.checkpoint
    assert child.checkpoint['people']['person_1']['attempts'][-1]['outcome'] == 'unattended'
    assert child.interventions.count() == 1

    services.resume_run(child_id)
    _step(child_id, IntentProvider('change:food_water'))
    child.refresh_from_db()
    assert child.checkpoint['people']['person_1']['intention']['kind'] == 'food_water'
    _step(run_id, IntentProvider('resume_paused:abandon_active'))
    run.refresh_from_db()
    assert run.checkpoint['people']['person_1']['intention']['id'] == 'intent-road'
    assert run.checkpoint['people']['person_1']['paused_intention'] is None
    assert run.checkpoint['people']['person_1']['intention'] != child.checkpoint['people']['person_1']['intention']


def test_scripted_v2_population_advances_through_a_bounded_95_minute_run():
    run_id = services.create_run(17, version=2)
    run = SimulationRun.objects.get(pk=run_id)
    state = run.checkpoint
    horizon = 95 * 60 + 24
    state['configuration']['duration_seconds'] = horizon
    for person in state['people'].values():
        person['next_decision_at'] = 999999
    person = state['people']['person_1']
    person['intention'] = {'id': 'intent-road', 'kind': 'road_information', 'target': 'road',
                           'status': 'active', 'started_at': 0, 'reason': 'Check whether the road is clear'}
    person['next_decision_at'] = 0
    run.initial_state = state
    run.checkpoint = state
    run.save(update_fields=['initial_state', 'checkpoint'])
    services.resume_run(run_id)

    class BoundedProvider:
        def __init__(self):
            self.calls = 0

        def decide(self, request):
            self.calls += 1
            selected = request['options'][0]
            return {'request_id': request['id'], 'option_id': selected['id'],
                    'evidence': {'model': 'scripted-bounded'}}

    provider = BoundedProvider()
    for _ in range(80):
        run.refresh_from_db()
        if run.status != 'running':
            break
        if run.checkpoint['time'] >= horizon:
            break
        _step(run_id, provider)
    run.refresh_from_db()

    assert len(run.initial_state['people']) == 100
    assert run.status == 'completed'
    assert run.checkpoint['time'] == horizon
    assert provider.calls > 0
    assert run.events.filter(payload__kind='travel_arrived').exists()


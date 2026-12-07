import pytest

from simulation import services
from simulation.jev import JevError
from simulation.models import Decision, Moment, SimulationRun
from simulation.replay import fork_run
from simulation.worker import claim_run, run_once


pytestmark = pytest.mark.django_db(transaction=True)


def test_recorded_weight_update_replays_without_a_provider_call():
    run_id = services.create_run(71)
    services.resume_run(run_id)
    moment = services.prepare_moment(run_id, person_ids=['person_1'])
    decision = Decision.objects.get(moment=moment)
    services.record_answer(run_id, {'request_id': decision.request_id,
        'option_id': decision.request['options'][0]['id'], 'evidence': {'provider': 'jev-test'}})
    services.record_relationship_importance_update(run_id, decision.request_id, {
        'status': 'completed', 'source_event_ids': ['event-20'],
        'accepted_updates': [{'target_person_id': 'person_2', 'old_importance': 0.5,
                              'importance': 0.9, 'source_event_ids': ['event-20']}],
    })

    services.commit_moment(run_id)
    parent = SimulationRun.objects.get(pk=run_id)
    assert parent.checkpoint['people']['person_1']['relationships'][0]['importance'] == 0.9

    child_id = fork_run(run_id, 0)

    child = SimulationRun.objects.get(pk=child_id)
    assert child.checkpoint == parent.checkpoint
    assert child.events.filter(payload__kind='relationship_importance_updated').count() == 1


def test_failed_auxiliary_weight_request_is_recorded_and_does_not_stop_the_run(monkeypatch):
    run_id = services.create_run(72)
    services.resume_run(run_id)
    moment = services.prepare_moment(run_id, person_ids=['person_1'])

    def build_requests(snapshot, resolved_state, decisions, events):
        return [{'id': 'weight-update:person_1:0', 'owner_person_id': 'person_1',
                 'decision_request_id': decisions[0].request_id,
                 'edges': [{'target_person_id': 'person_2', 'importance': 0.5}],
                 'source_event_ids': ['event-21']}]

    class Client:
        @staticmethod
        def decide(request):
            return {'request_id': request['id'], 'option_id': request['options'][0]['id'],
                    'evidence': {'provider': 'jev-test'}}

        @staticmethod
        def update_relationship_importance(request):
            raise JevError('provider_unavailable', 'temporary weight service failure', attempts=3)

    monkeypatch.setattr('simulation.worker.build_relationship_update_requests', build_requests)
    token = claim_run(run_id)

    run_once(run_id, token, Client())

    parent = SimulationRun.objects.get(pk=run_id)
    committed = Moment.objects.get(pk=moment.pk)
    answer = committed.decisions.get(request_id='0:person_1').answer
    assert committed.status == 'committed'
    assert parent.status in ('running', 'completed')
    assert answer['evidence']['relationship_importance_update']['status'] == 'failed'
    assert answer['evidence']['relationship_importance_update']['attempts'] == 3
    relation = next(item for item in parent.checkpoint['people']['person_1']['relationships']
                    if item['person_id'] == 'person_2')
    assert relation['importance'] == 0.5

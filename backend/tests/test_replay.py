from copy import deepcopy

import pytest

from simulation import services
from simulation.models import Decision, Intervention, Moment, SimulationRun, WorldEvent
from simulation.replay import ReplayError, announce, fork_run

pytestmark = pytest.mark.django_db(transaction=True)


def committed_and_paused():
    run_id = services.create_run(17)
    run = SimulationRun.objects.get(pk=run_id)
    run.checkpoint['people']['person_2']['location'] = 'lobby'
    run.initial_state['people']['person_2']['location'] = 'lobby'
    run.initial_state = run.checkpoint
    run.save(update_fields=['initial_state', 'checkpoint'])
    services.resume_run(run_id)
    moment = services.prepare_moment(run_id, person_ids=['person_1', 'person_2'])
    for decision in moment.decisions.all():
        services.record_answer(run_id, {'request_id': decision.request_id,
                                        'option_id': decision.request['options'][0]['id'], 'evidence': {}})
    services.commit_moment(run_id)
    services.pause_run(run_id)
    return run_id, moment


def test_v17_fork_replays_the_persisted_bootstrap_instead_of_regenerating_it():
    run_id = services.create_run(9917)
    run = SimulationRun.objects.get(pk=run_id)
    original = run.initial_state
    changed_checkpoint = deepcopy(run.checkpoint)
    changed_checkpoint['bootstrap']['events'][0]['data']['checkpoint_only'] = True
    run.checkpoint = changed_checkpoint
    run.save(update_fields=['checkpoint'])
    run.refresh_from_db()
    assert 'checkpoint_only' not in run.initial_state['bootstrap']['events'][0]['data']

    original['bootstrap']['recorded_run_marker'] = 'preserve this generated history'
    run.initial_state = deepcopy(original)
    run.checkpoint = deepcopy(original)
    run.save(update_fields=['initial_state', 'checkpoint'])
    services.resume_run(run_id)
    moment = services.prepare_moment(run_id, person_ids=['person_2'])
    decision = moment.decisions.get()
    services.record_answer(run_id, {'request_id': decision.request_id,
                                    'option_id': decision.request['options'][0]['id']})
    services.commit_moment(run_id)
    services.pause_run(run_id)

    child_id = fork_run(run_id, 0)
    child = SimulationRun.objects.get(pk=child_id)

    assert child.initial_state['bootstrap']['recorded_run_marker'] == 'preserve this generated history'
    assert child.checkpoint['bootstrap']['recorded_run_marker'] == 'preserve this generated history'


def test_announcement_reaches_working_speakers_without_forcing_actions():
    run_id, _ = committed_and_paused()
    run = SimulationRun.objects.get(pk=run_id)
    run.checkpoint['people']['person_2']['location'] = 'reception'
    run.checkpoint['people']['person_3']['location'] = 'car_park'
    run.save(update_fields=['checkpoint'])
    before = run.checkpoint
    result = announce(run_id, {'kind': 'warning', 'text': 'Avoid the lobby'})
    run.refresh_from_db()
    assert 'person_2' in result['recipients']
    assert 'person_3' not in result['recipients']
    assert run.checkpoint['people']['person_2']['knowledge'][-1]['claim'] == 'Avoid the lobby'
    assert run.checkpoint['people']['person_2']['location'] == before['people']['person_2']['location']
    assert run.checkpoint['people']['person_2']['next_decision_at'] == run.checkpoint['time']
    assert not any(item.get('claim') == 'Avoid the lobby' for item in run.checkpoint['people']['person_3']['knowledge'])
    assert Intervention.objects.filter(run_id=run_id).count() == 1
    assert WorldEvent.objects.filter(run_id=run_id, payload__kind='announcement').count() == 1


def test_unpowered_announcement_is_rejected_without_mutation():
    run_id, _ = committed_and_paused()
    run = SimulationRun.objects.get(pk=run_id)
    run.checkpoint['people']['person_2']['location'] = 'reception'
    run.checkpoint['resources']['power'] = False
    run.save(update_fields=['checkpoint'])
    with pytest.raises(services.RunStateError):
        announce(run_id, {'kind': 'warning', 'text': 'Avoid the lobby'})
    run.refresh_from_db()
    assert not Intervention.objects.filter(run_id=run_id).exists()
    assert not any(item.get('claim') == 'Avoid the lobby' for item in run.checkpoint['people']['person_2']['knowledge'])


def test_fork_copies_recorded_inputs_and_checkpoint_without_calling_provider(monkeypatch):
    run_id, moment = committed_and_paused()
    recorded = Decision.objects.filter(moment=moment).first()
    recorded.answer['evidence'] = {
        'selected_candidate_ids': ['context:history:h1:history[0]'],
        'choice_context': {'decision_envelope': {'decision_reasons': ['announcement']},
                           'selected_context': [{'id': 'context:history:h1:history[0]', 'score': 3.0}]},
        'context_rating': {'model': 'jev-test', 'scores': [
            {'candidate_id': 'context:history:h1:history[0]', 'score': 3.0,
             'confidence': 0.8, 'probabilities': {'0': 0, '1': 0, '2': 0, '3': 1}}]},
    }
    recorded.save(update_fields=['answer'])
    from simulation.jev import JevClient
    def forbidden(*args, **kwargs):
        raise AssertionError('Replay must not call Jev')
    monkeypatch.setattr(JevClient, 'decide', forbidden)
    original = SimulationRun.objects.get(pk=run_id)
    child_id = fork_run(run_id, moment.sequence)
    child = SimulationRun.objects.get(pk=child_id)
    assert child.parent_id == run_id
    assert child.status == 'paused'
    assert child.checkpoint == original.checkpoint
    assert child.next_moment == original.next_moment
    assert list(Decision.objects.filter(moment__run_id=child_id).order_by('request_id').values_list('answer', flat=True)) == list(
        Decision.objects.filter(moment__run_id=run_id).order_by('request_id').values_list('answer', flat=True))
    child.checkpoint['people']['person_2']['location'] = 'reception'
    child.save(update_fields=['checkpoint'])
    announce(child_id, {'kind': 'warning', 'text': 'Use the stairs'})
    original.refresh_from_db()
    assert not any(item.get('claim') == 'Use the stairs' for item in original.checkpoint['people']['person_2']['knowledge'])


def test_fork_rejects_missing_recorded_answer():
    run_id, moment = committed_and_paused()
    Decision.objects.filter(moment=moment).first().delete()
    with pytest.raises(ReplayError, match='Recorded decision request is missing'):
        fork_run(run_id, moment.sequence)


def test_fork_rejects_uncommitted_or_missing_boundary():
    run_id, moment = committed_and_paused()
    with pytest.raises(ReplayError):
        fork_run(run_id, moment.sequence + 1)


def test_fork_replays_an_earlier_announcement_and_preserves_event_history():
    run_id, _ = committed_and_paused()
    announce(run_id, {'kind': 'warning', 'text': 'Avoid the lobby'})
    services.resume_run(run_id)
    next_moment = services.prepare_moment(run_id, person_ids=['person_2'])
    decision = next_moment.decisions.get()
    services.record_answer(run_id, {'request_id': decision.request_id,
                                    'option_id': decision.request['options'][0]['id'], 'evidence': {}})
    services.commit_moment(run_id)
    services.pause_run(run_id)
    child_id = fork_run(run_id, next_moment.sequence)
    child, parent = SimulationRun.objects.get(pk=child_id), SimulationRun.objects.get(pk=run_id)
    assert child.checkpoint == parent.checkpoint
    assert list(child.events.values_list('payload', flat=True)) == list(parent.events.values_list('payload', flat=True))
    assert child.interventions.count() == 1
    assert any(item.get('claim') == 'Avoid the lobby' for item in child.checkpoint['people']['person_2']['knowledge'])


def test_fork_rejects_a_changed_checkpoint():
    run_id, moment = committed_and_paused()
    checkpoint = moment.checkpoint
    checkpoint.snapshot['resources']['food'] -= 1
    checkpoint.save(update_fields=['snapshot'])
    with pytest.raises(ReplayError, match='checkpoint'):
        fork_run(run_id, moment.sequence)

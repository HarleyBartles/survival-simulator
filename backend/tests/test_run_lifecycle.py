import pytest
from concurrent.futures import ThreadPoolExecutor
from threading import Event

from django.db import close_old_connections

from simulation import services
from simulation.models import Decision, Moment, SimulationRun, WorldEvent

pytestmark = pytest.mark.django_db(transaction=True)


def setup_two_person_moment():
    run_id = services.create_run(17)
    services.resume_run(run_id)
    moment = services.prepare_moment(run_id, person_ids=['person_1', 'person_2'])
    return run_id, moment


def answer(decision, option=None):
    option = option or decision.request['options'][0]['id']
    return {'request_id': decision.request_id, 'option_id': option, 'evidence': {}}


def test_missing_answer_prevents_commit_and_successful_answers_survive_retry():
    run_id, moment = setup_two_person_moment()
    first, second = list(Decision.objects.filter(moment=moment).order_by('request_id'))
    services.record_answer(run_id, answer(first))
    before = SimulationRun.objects.get(pk=run_id).checkpoint
    with pytest.raises(services.IncompleteMoment):
        services.commit_moment(run_id)
    assert SimulationRun.objects.get(pk=run_id).checkpoint == before
    assert Decision.objects.get(pk=first.pk).answer['option_id'] == first.request['options'][0]['id']
    assert Decision.objects.get(pk=second.pk).answer is None
    services.record_answer(run_id, answer(second))
    services.commit_moment(run_id)
    assert Moment.objects.get(pk=moment.pk).status == 'committed'


def test_answer_is_idempotent_but_conflicting_or_unoffered_answer_is_rejected():
    run_id, moment = setup_two_person_moment()
    decision = Decision.objects.filter(moment=moment).first()
    services.record_answer(run_id, answer(decision))
    services.record_answer(run_id, answer(decision))
    with pytest.raises(services.InvalidAnswer):
        services.record_answer(run_id, answer(decision, 'nonexistent'))
    assert Decision.objects.filter(moment=moment, answer__isnull=False).count() == 1


def test_committing_twice_does_not_duplicate_events():
    run_id, moment = setup_two_person_moment()
    decisions = list(Decision.objects.filter(moment=moment))
    for decision in decisions:
        services.record_answer(run_id, answer(decision))
    services.commit_moment(run_id)
    original = list(WorldEvent.objects.filter(run_id=run_id).values_list('sequence', 'payload'))
    assert original
    services.commit_moment(run_id)
    assert list(WorldEvent.objects.filter(run_id=run_id).values_list('sequence', 'payload')) == original


def test_pause_requested_during_moment_takes_effect_after_commit():
    run_id, moment = setup_two_person_moment()
    services.pause_run(run_id)
    assert SimulationRun.objects.get(pk=run_id).status == 'running'
    for decision in Decision.objects.filter(moment=moment):
        services.record_answer(run_id, answer(decision))
    services.commit_moment(run_id)
    assert SimulationRun.objects.get(pk=run_id).status == 'paused'


def test_restart_can_resume_a_partially_answered_moment_with_pause_pending():
    run_id, moment = setup_two_person_moment()
    first = Decision.objects.filter(moment=moment).order_by('request_id').first()
    services.record_answer(run_id, answer(first))
    services.pause_run(run_id)
    recovered = services.prepare_moment(run_id)
    assert recovered.pk == moment.pk
    assert Decision.objects.get(pk=first.pk).answer['option_id'] == first.request['options'][0]['id']


def test_concurrent_committers_apply_one_moment_once(monkeypatch):
    run_id, moment = setup_two_person_moment()
    for decision in Decision.objects.filter(moment=moment):
        services.record_answer(run_id, answer(decision))
    first_inside = Event()
    second_started = Event()
    second_inside = Event()
    release_first = Event()
    original_resolve = services.evolve_moment
    calls = []

    def slow_resolve(*args):
        calls.append(1)
        if len(calls) > 1:
            second_inside.set()
        first_inside.set()
        assert release_first.wait(timeout=10)
        return original_resolve(*args)

    monkeypatch.setattr(services, 'evolve_moment', slow_resolve)

    def commit(started=None):
        close_old_connections()
        try:
            if started:
                started.set()
            return services.commit_moment(run_id)
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(commit)
        if not first_inside.wait(timeout=10):
            first.result(timeout=1)
            pytest.fail('The first committer returned without entering the resolver')
        second = pool.submit(commit, second_started)
        assert second_started.wait(timeout=10)
        # The first transaction still owns the row; the second cannot resolve it.
        try:
            assert not second_inside.wait(timeout=0.3)
            assert not second.done()
        finally:
            release_first.set()
        results = [first.result(timeout=10), second.result(timeout=10)]
    assert results[0] == results[1]
    assert len(calls) == 1
    assert SimulationRun.objects.get(pk=run_id).next_moment == 1
    events = list(WorldEvent.objects.filter(run_id=run_id).values_list('sequence', flat=True))
    assert events
    assert len(events) == len(set(events))
    assert Moment.objects.get(pk=moment.pk).status == 'committed'

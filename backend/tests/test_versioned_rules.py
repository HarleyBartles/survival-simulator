import pytest

from simulation import services
from simulation.domain.versions import CURRENT_SIMULATION_VERSION
from simulation.models import Decision, Moment, SimulationRun, WorldEvent
from simulation.replay import ReplayError, announce, fork_run

pytestmark = pytest.mark.django_db(transaction=True)


def _answer(moment, person_id, option_id):
    decision = moment.decisions.get(request__person_id=person_id)
    services.record_answer(moment.run_id, {
        'request_id': decision.request_id,
        'option_id': option_id,
        'evidence': {},
    })


def _commit(run_id, choices):
    moment = services.prepare_moment(run_id, person_ids=list(choices))
    for person_id, choice in choices.items():
        _answer(moment, person_id, choice)
    services.commit_moment(run_id)
    return moment


def test_current_version_reconstructs_announcement_rng_and_saved_answers(monkeypatch):
    from simulation.jev import JevClient

    def forbidden(*args, **kwargs):
        raise AssertionError('Fork replay must use recorded decisions without calling Jev')

    monkeypatch.setattr(JevClient, 'decide', forbidden)
    run_id = services.create_run(17)
    services.resume_run(run_id)
    first_moment = services.prepare_moment(run_id, person_ids=['person_1', 'person_2'])
    first = _commit(run_id, {item.request['person_id']: item.request['options'][0]['id']
                             for item in first_moment.decisions.all()})
    services.pause_run(run_id)
    announce(run_id, {'kind': 'observation', 'text': 'The road is still blocked.'})
    services.resume_run(run_id)
    second_moment = services.prepare_moment(run_id, person_ids=['person_1', 'person_2'])
    second = _commit(run_id, {item.request['person_id']: item.request['options'][0]['id']
                              for item in second_moment.decisions.all()})

    parent = SimulationRun.objects.get(pk=run_id)
    child_id = fork_run(run_id, second.sequence)
    child = SimulationRun.objects.get(pk=child_id)

    assert child.checkpoint == parent.checkpoint
    assert child.checkpoint['random_state'] == parent.checkpoint['random_state']
    assert list(child.events.values_list('payload', flat=True)) == list(parent.events.values_list('payload', flat=True))
    assert list(Decision.objects.filter(moment__run_id=child_id).order_by('request_id').values_list('answer', flat=True)) == list(
        Decision.objects.filter(moment__run_id=run_id).order_by('request_id').values_list('answer', flat=True))


def test_open_current_barrier_resumes_without_replacing_saved_sibling_answers():
    run_id = services.create_run(17)
    services.resume_run(run_id)
    moment = services.prepare_moment(run_id, person_ids=['person_1', 'person_2'])
    decision = moment.decisions.get(request__person_id='person_1')
    services.record_answer(run_id, {
        'request_id': decision.request_id,
        'option_id': decision.request['options'][0]['id'],
        'evidence': {},
    })

    resumed = services.prepare_moment(run_id)

    assert resumed.pk == moment.pk
    assert resumed.snapshot['version'] == CURRENT_SIMULATION_VERSION
    assert Decision.objects.get(pk=decision.pk).answer['option_id'] == decision.request['options'][0]['id']
    assert resumed.decisions.count() == 2


@pytest.mark.parametrize('version', [7, 999, True])
def test_unknown_snapshot_version_is_rejected_before_open_moment_is_created(version):
    run_id = services.create_run(17)
    run = SimulationRun.objects.get(pk=run_id)
    run.checkpoint['version'] = version
    run.save(update_fields=['checkpoint'])
    services.resume_run(run_id)
    before = SimulationRun.objects.get(pk=run_id)

    with pytest.raises(services.RunStateError, match='Unsupported snapshot version'):
        services.prepare_moment(run_id)

    after = SimulationRun.objects.get(pk=run_id)
    assert after.checkpoint == before.checkpoint
    assert after.next_moment == before.next_moment
    assert not Moment.objects.filter(run_id=run_id).exists()
    assert not WorldEvent.objects.filter(run_id=run_id).exists()


def test_fork_rejects_unknown_version_without_creating_a_child():
    run_id = services.create_run(17)
    run = SimulationRun.objects.get(pk=run_id)
    run.initial_state['version'] = 999
    run.save(update_fields=['initial_state'])
    before_count = SimulationRun.objects.count()

    with pytest.raises(ReplayError, match='Unsupported snapshot version'):
        fork_run(run_id, 0)

    assert SimulationRun.objects.count() == before_count

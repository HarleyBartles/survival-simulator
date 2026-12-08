from copy import deepcopy
from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from simulation import services
from simulation.models import (Checkpoint, Decision, Intervention, Moment,
                               SimulationRun, WorldEvent)
from simulation.worker import claim_run, fail_decision


class TerminalRunRetentionTests(TestCase):
    def create_run(self, status='stopped', parent=None, age_days=0):
        run = SimulationRun.objects.create(
            status=status, parent=parent, initial_state={'time': 0}, checkpoint={'time': 0})
        SimulationRun.objects.filter(pk=run.pk).update(
            created_at=timezone.now() - timedelta(days=age_days, seconds=run.pk.int % 1000))
        run.refresh_from_db()
        return run

    def older_terminal_runs(self):
        return [self.create_run(age_days=10 + index) for index in range(5)]

    def assert_terminal_cap(self, older_runs, newest_run_id):
        retained = set(SimulationRun.objects.filter(
            status__in=('completed', 'stopped')).values_list('pk', flat=True))
        assert retained == {run.pk for run in older_runs[:-1]} | {newest_run_id}

    def test_stopping_run_applies_retention_after_it_becomes_terminal(self):
        older_runs = self.older_terminal_runs()
        ready_run = self.create_run(status='ready')

        with self.captureOnCommitCallbacks(execute=True):
            services.stop_run(ready_run.pk)

        assert SimulationRun.objects.get(pk=ready_run.pk).status == 'stopped'
        self.assert_terminal_cap(older_runs, ready_run.pk)

    def test_completion_applies_retention_after_committing_terminal_moment(self):
        older_runs = self.older_terminal_runs()
        run_id = services.create_run(seed=3)
        services.resume_run(run_id)
        moment = services.prepare_moment(run_id, person_ids=['person_1'])
        decision = Decision.objects.get(moment=moment)
        services.record_answer(run_id, {
            'request_id': decision.request_id,
            'option_id': decision.request['options'][0]['id'],
            'evidence': {},
        })
        completed_state = deepcopy(moment.snapshot)
        completed_state['time'] = completed_state['configuration']['duration_seconds']

        with patch('simulation.services.evolve_owned_moment', return_value=(completed_state, [])):
            with self.captureOnCommitCallbacks(execute=True):
                services.commit_moment(run_id)

        assert SimulationRun.objects.get(pk=run_id).status == 'completed'
        self.assert_terminal_cap(older_runs, run_id)

    def test_stopping_failed_worker_applies_retention_after_terminal_transition(self):
        older_runs = self.older_terminal_runs()
        run_id = services.create_run(seed=4)
        services.resume_run(run_id)
        token = claim_run(run_id)
        SimulationRun.objects.filter(pk=run_id).update(stop_requested=True)

        with self.captureOnCommitCallbacks(execute=True):
            fail_decision(run_id, token, 'pending-request', RuntimeError('provider failed'))

        assert SimulationRun.objects.get(pk=run_id).status == 'stopped'
        self.assert_terminal_cap(older_runs, run_id)

    @patch('simulation.services.scenario_for_version', return_value={'time': 0})
    def test_new_run_keeps_five_newest_terminal_runs_and_cascades_old_run_details(self, _scenario):
        old_runs = [self.create_run(age_days=8 + index) for index in range(6)]
        nonterminal = [self.create_run(status=status) for status in
                       ('ready', 'running', 'paused', 'decision_failed')]
        old_moment = Moment.objects.create(run=old_runs[-1], sequence=0, time=0, snapshot={})
        Decision.objects.create(moment=old_moment, request_id='0:person_1', request={})
        Checkpoint.objects.create(run=old_runs[-1], moment=old_moment, snapshot={})
        WorldEvent.objects.create(run=old_runs[-1], sequence=0, payload={})
        Intervention.objects.create(run=old_runs[-1], time=0, payload={})

        created_id = services.create_run(seed=1)

        remaining_terminal = set(SimulationRun.objects.filter(
            status__in=('completed', 'stopped')).values_list('pk', flat=True))
        assert remaining_terminal == {run.pk for run in old_runs[:5]}
        assert not SimulationRun.objects.filter(pk=old_runs[-1].pk).exists()
        assert not Moment.objects.filter(pk=old_moment.pk).exists()
        assert not Decision.objects.filter(moment_id=old_moment.pk).exists()
        assert not Checkpoint.objects.filter(moment_id=old_moment.pk).exists()
        assert not WorldEvent.objects.filter(run_id=old_runs[-1].pk).exists()
        assert not Intervention.objects.filter(run_id=old_runs[-1].pk).exists()
        assert SimulationRun.objects.filter(pk=created_id, status='ready').exists()
        assert all(SimulationRun.objects.filter(pk=run.pk).exists() for run in nonterminal)

    @patch('simulation.services.scenario_for_version', return_value={'time': 0})
    def test_run_retention_keeps_deep_ancestors_of_a_retained_fork(self, _scenario):
        parent = self.create_run(age_days=12)
        child = self.create_run(parent=parent, age_days=11)
        grandchild = self.create_run(parent=child, age_days=10)
        retained_child = self.create_run(parent=grandchild)
        other_terminal = [self.create_run(age_days=1) for _ in range(3)]
        newest = self.create_run(age_days=0)
        expired = self.create_run(age_days=13)

        services.create_run(seed=2)

        assert SimulationRun.objects.filter(pk=parent.pk).exists()
        assert SimulationRun.objects.filter(pk=child.pk, parent=parent).exists()
        assert SimulationRun.objects.filter(pk=grandchild.pk, parent=child).exists()
        assert SimulationRun.objects.filter(pk=retained_child.pk, parent=grandchild).exists()
        assert not SimulationRun.objects.filter(pk=expired.pk).exists()
        assert all(SimulationRun.objects.filter(pk=run.pk).exists()
                   for run in other_terminal + [newest])
        assert SimulationRun.objects.filter(status__in=('completed', 'stopped')).count() == 8

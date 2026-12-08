from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from simulation import services
from simulation.models import (Checkpoint, Decision, Intervention, Moment,
                               SimulationRun, WorldEvent)


class TerminalRunRetentionTests(TestCase):
    def create_run(self, status='stopped', parent=None, age_days=0):
        run = SimulationRun.objects.create(
            status=status, parent=parent, initial_state={'time': 0}, checkpoint={'time': 0})
        SimulationRun.objects.filter(pk=run.pk).update(
            created_at=timezone.now() - timedelta(days=age_days, seconds=run.pk.int % 1000))
        run.refresh_from_db()
        return run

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
    def test_run_retention_keeps_parent_of_a_retained_child(self, _scenario):
        parent = self.create_run(age_days=10)
        child = self.create_run(parent=parent)
        other_terminal = [self.create_run(age_days=1) for _ in range(3)]
        newest = self.create_run(age_days=0)
        expired = self.create_run(age_days=11)

        services.create_run(seed=2)

        assert SimulationRun.objects.filter(pk=parent.pk).exists()
        assert SimulationRun.objects.filter(pk=child.pk, parent=parent).exists()
        assert not SimulationRun.objects.filter(pk=expired.pk).exists()
        assert all(SimulationRun.objects.filter(pk=run.pk).exists()
                   for run in other_terminal + [newest])

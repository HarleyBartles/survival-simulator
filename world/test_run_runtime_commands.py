import threading
import time
from datetime import timedelta
from uuid import uuid4
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.core.management import call_command
from django.test import Client, SimpleTestCase, TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from world.decision import DecisionError
from world.models import Run, RunCommand
from world.run_runtime_commands import (
    RunCommandConflict,
    RunRuntimeOwnershipError,
    acquire_run_lease,
    assert_run_lease_locked,
    claim_next_run_command,
    complete_run_command_locked,
    renew_run_lease,
    submit_run_command,
)
from world.run_runtime_worker import (
    RunRuntimeDispatcher,
    RunRuntimeWorker,
    pending_worker_run_ids,
    run_worker_loop,
)
from world.v3.hotel import HotelSettings, HotelStart
from world.v3.persistence import create_run as create_v3_run


def make_v3_run(code, seed):
    run = create_v3_run(
        HotelStart(code, start_time=64_800, guest_count=1, cook_count=4,
                   housekeeper_count=1),
        HotelSettings(seed=seed),
    )
    run.provider = "scripted"
    run.save(update_fields=["provider"])
    return run


class RunCommandTakeoverDecisionTests(SimpleTestCase):
    def test_admission_precondition_rejects_before_creating_command(self):
        run = SimpleNamespace(pk=11, revision=4)
        run_manager = Mock()
        run_manager.select_for_update.return_value.get.return_value = run
        command_manager = Mock()
        command_manager.filter.return_value.first.return_value = None
        command_manager.filter.return_value.aggregate.return_value = {"value": 0}

        def reject(_run):
            raise ValueError("no pending boundary")

        with (patch.object(Run, "objects", run_manager),
              patch.object(RunCommand, "objects", command_manager),
              patch("world.run_runtime_commands.transaction.atomic", return_value=nullcontext())):
            with self.assertRaisesRegex(ValueError, "no pending boundary"):
                submit_run_command(
                    run.pk, idempotency_key="resolve-race", kind=RunCommand.Kind.RESOLVE,
                    validate=reject,
                )

        run_manager.select_for_update.return_value.get.assert_called_once_with(pk=run.pk)
        command_manager.create.assert_not_called()

    def test_resolve_precondition_rejects_an_active_resolve(self):
        from world.runs.views import _require_pending_decision_boundary

        run = SimpleNamespace(
            pk=11, execution_version=Run.ExecutionVersion.V3, status=Run.Status.RUNNING,
        )
        command_manager = Mock()
        command_manager.filter.side_effect = lambda **kwargs: SimpleNamespace(
            exists=lambda: kwargs["kind"] == RunCommand.Kind.RESOLVE,
        )
        with (patch("world.v3.choices.next_choice_available", return_value=True),
              patch("world.runs.views.RunCommand.objects", command_manager)):
            with self.assertRaises(DecisionError) as raised:
                _require_pending_decision_boundary(run)

        self.assertEqual(raised.exception.code, "resolve_in_progress")

    def test_unrelated_revision_change_does_not_complete_running_command(self):
        run = SimpleNamespace(pk=11, revision=4, simulation_time=123)
        command = SimpleNamespace(
            pk=27,
            status=RunCommand.Status.RUNNING,
            source_revision=3,
            owner_generation=5,
            kind=RunCommand.Kind.ADVANCE,
            result=None,
            completed_at=None,
            save=Mock(),
        )
        run_manager = Mock()
        run_manager.select_for_update.return_value.get.return_value = run
        command_manager = Mock()
        command_query = (command_manager.select_for_update.return_value
                         .filter.return_value.filter.return_value.order_by.return_value)
        command_query.first.return_value = command

        with (patch.object(Run, "objects", run_manager),
              patch.object(RunCommand, "objects", command_manager),
              patch("world.run_runtime_commands.transaction.atomic", return_value=nullcontext()),
              patch("world.run_runtime_commands.assert_run_lease_locked")):
            claimed = claim_next_run_command(11, uuid4(), 6)

        self.assertIs(claimed, command)
        self.assertEqual(command.status, RunCommand.Status.RUNNING)
        self.assertEqual(command.source_revision, run.revision)
        self.assertEqual(command.owner_generation, 6)
        command.save.assert_called_once_with(
            update_fields=["status", "source_revision", "owner_generation", "started_at"],
        )


class RunRuntimeDispatcherTests(SimpleTestCase):
    def test_management_command_starts_the_default_multi_run_dispatcher(self):
        with patch("world.management.commands.run_runtime_worker.run_runtime_dispatcher_loop") as dispatcher:
            call_command(
                "run_runtime_worker", poll_seconds=0.5, idle_seconds=12,
                max_active_runs=3, stdout=Mock(),
            )

        dispatcher.assert_called_once()
        self.assertEqual(dispatcher.call_args.kwargs["poll_seconds"], 0.5)
        self.assertEqual(dispatcher.call_args.kwargs["idle_seconds"], 12)
        self.assertEqual(dispatcher.call_args.kwargs["max_active_runs"], 3)
        self.assertIsInstance(dispatcher.call_args.kwargs["stop_event"], threading.Event)

    def test_dispatcher_reaches_a_bounded_worker_and_signals_graceful_stop(self):
        entered = threading.Event()
        stopped = threading.Event()
        started_ids = []

        def worker_loop(run_id, *, stop_event, **_options):
            started_ids.append(run_id)
            entered.set()
            stop_event.wait(2)
            stopped.set()

        with patch("world.run_runtime_worker.pending_worker_run_ids", return_value=[11, 12]), \
                patch("world.run_runtime_worker.run_worker_loop", side_effect=worker_loop):
            dispatcher = RunRuntimeDispatcher(max_active_runs=1)
            self.assertEqual(dispatcher.dispatch_once(), 1)
            self.assertTrue(entered.wait(1))
            self.assertEqual(started_ids, [11])
            dispatcher.shutdown()

        self.assertTrue(stopped.is_set())

    def test_idle_run_worker_closes_its_runtime_and_releases_ownership(self):
        worker = Mock()
        worker.run_once.return_value = False
        with patch("world.run_runtime_worker.RunRuntimeWorker", return_value=worker):
            run_worker_loop(11, poll_seconds=0.001, idle_seconds=0.003)
        worker.close.assert_called_once_with()


class RunRuntimeDispatcherIntegrationTests(TransactionTestCase):
    def test_v3_advance_command_is_consumed_by_the_separate_worker_loop(self):
        run = make_v3_run("dispatcher-v3-advance", 99182)
        initial_time = run.simulation_time
        client = Client()
        response = client.post(
            reverse("runs:advance", args=[run.pk]), data="{}",
            content_type="application/json", HTTP_IDEMPOTENCY_KEY="dispatcher-v3-advance",
        )
        self.assertEqual(response.status_code, 202, response.json())
        command_id = response.json()["command_id"]
        self.assertEqual(RunCommand.objects.get(command_id=command_id).status,
                         RunCommand.Status.QUEUED)

        dispatcher = RunRuntimeDispatcher(poll_seconds=0.01, idle_seconds=1, max_active_runs=1)
        try:
            self.assertEqual(dispatcher.dispatch_once(), 1)
            deadline = timezone.now() + timedelta(seconds=3)
            command = RunCommand.objects.get(command_id=command_id)
            while command.status not in (RunCommand.Status.COMPLETE, RunCommand.Status.FAILED):
                if timezone.now() >= deadline:
                    self.fail("separate v3 worker did not complete the durable advance command")
                time.sleep(0.01)
                command.refresh_from_db()
        finally:
            dispatcher.shutdown()

        self.assertEqual(command.status, RunCommand.Status.COMPLETE)
        run.refresh_from_db()
        self.assertGreater(run.simulation_time, initial_time)
        self.assertEqual(command.result["id"], run.pk)


class RunRuntimeLeaseTests(TestCase):
    def setUp(self):
        self.run = make_v3_run("v3-run-lease-tests", 9917)
        self.owner_a = uuid4()
        self.owner_b = uuid4()
        self.now = timezone.now()

    def test_live_owner_excludes_competing_worker(self):
        generation = acquire_run_lease(self.run.pk, self.owner_a, now=self.now)

        with self.assertRaises(RunRuntimeOwnershipError):
            acquire_run_lease(self.run.pk, self.owner_b, now=self.now + timedelta(seconds=1))

        lease = self.run.runtime_lease
        self.assertEqual(lease.owner_id, self.owner_a)
        self.assertEqual(lease.fencing_generation, generation)

    def test_takeover_fences_expired_generation_and_old_owner_cannot_renew(self):
        generation_a = acquire_run_lease(self.run.pk, self.owner_a, lease_seconds=5, now=self.now)
        takeover_time = self.now + timedelta(seconds=6)
        generation_b = acquire_run_lease(self.run.pk, self.owner_b, now=takeover_time)

        self.assertGreater(generation_b, generation_a)
        with self.assertRaises(RunRuntimeOwnershipError):
            renew_run_lease(self.run.pk, self.owner_a, generation_a, now=takeover_time)
        with self.assertRaises(RunRuntimeOwnershipError):
            assert_run_lease_locked(self.run.pk, self.owner_a, generation_a, now=takeover_time)
        lease = self.run.runtime_lease
        self.assertEqual((lease.owner_id, lease.fencing_generation), (self.owner_b, generation_b))


class RunCommandTests(TestCase):
    def setUp(self):
        self.run = make_v3_run("v3-run-command-tests", 9918)

    def test_duplicate_key_returns_one_durable_command_and_payload_mismatch_conflicts(self):
        first, created = submit_run_command(
            self.run.pk, idempotency_key="client-1", kind=RunCommand.Kind.ADVANCE,
            payload={"expected_revision": 0},
        )
        replay, replay_created = submit_run_command(
            self.run.pk, idempotency_key="client-1", kind=RunCommand.Kind.ADVANCE,
            payload={"expected_revision": 0},
        )
        self.assertTrue(created)
        self.assertFalse(replay_created)
        self.assertEqual(first.pk, replay.pk)
        self.assertEqual(RunCommand.objects.filter(run=self.run).count(), 1)
        with self.assertRaises(RunCommandConflict):
            submit_run_command(
                self.run.pk, idempotency_key="client-1", kind=RunCommand.Kind.ADVANCE,
                payload={"expected_revision": 1},
            )

    def test_dispatcher_discovers_queued_runs_but_not_runs_with_live_leases(self):
        queued_run = self.run
        leased_run = make_v3_run("v3-leased-run", 99181)
        submit_run_command(queued_run.pk, idempotency_key="queued", kind=RunCommand.Kind.ADVANCE)
        submit_run_command(leased_run.pk, idempotency_key="leased", kind=RunCommand.Kind.ADVANCE)
        acquire_run_lease(leased_run.pk, uuid4(), lease_seconds=60)
        self.assertEqual(pending_worker_run_ids(), [queued_run.pk])

    def test_worker_claims_commands_in_order_and_records_source_generation(self):
        lease_owner = uuid4()
        generation = acquire_run_lease(self.run.pk, lease_owner)
        later, _ = submit_run_command(
            self.run.pk, idempotency_key="later", kind=RunCommand.Kind.PAUSE,
        )
        first, _ = submit_run_command(
            self.run.pk, idempotency_key="first", kind=RunCommand.Kind.ADVANCE,
        )
        claimed = claim_next_run_command(self.run.pk, lease_owner, generation)
        self.assertEqual(claimed.pk, later.pk)
        self.assertEqual(claimed.owner_generation, generation)
        self.assertEqual(claimed.source_revision, self.run.revision)
        self.assertEqual(claim_next_run_command(self.run.pk, lease_owner, generation).pk, first.pk)
        self.assertIsNone(claim_next_run_command(self.run.pk, lease_owner, generation))

    def test_stale_worker_cannot_claim_after_generation_changes(self):
        old_owner, new_owner = uuid4(), uuid4()
        old_generation = acquire_run_lease(self.run.pk, old_owner, lease_seconds=1)
        new_generation = acquire_run_lease(
            self.run.pk, new_owner, now=timezone.now() + timedelta(seconds=2),
        )
        submit_run_command(self.run.pk, idempotency_key="advance", kind=RunCommand.Kind.ADVANCE)
        with self.assertRaises(RunRuntimeOwnershipError):
            claim_next_run_command(self.run.pk, old_owner, old_generation)
        claimed = claim_next_run_command(self.run.pk, new_owner, new_generation)
        self.assertEqual(claimed.owner_generation, new_generation)

    def test_takeover_reclaims_uncommitted_command_under_new_generation(self):
        old_owner, new_owner = uuid4(), uuid4()
        now = timezone.now()
        old_generation = acquire_run_lease(self.run.pk, old_owner, lease_seconds=1, now=now)
        command, _ = submit_run_command(
            self.run.pk, idempotency_key="recover-before-commit", kind=RunCommand.Kind.ADVANCE,
        )
        claimed = claim_next_run_command(self.run.pk, old_owner, old_generation, now=now)
        self.assertEqual(claimed.pk, command.pk)
        new_generation = acquire_run_lease(
            self.run.pk, new_owner, now=now + timedelta(seconds=2),
        )
        reclaimed = claim_next_run_command(
            self.run.pk, new_owner, new_generation, now=now + timedelta(seconds=2),
        )
        self.assertEqual(reclaimed.pk, command.pk)
        self.assertEqual(reclaimed.owner_generation, new_generation)
        self.assertEqual(reclaimed.source_revision, self.run.revision)

    def test_takeover_skips_command_with_atomic_completion_receipt(self):
        old_owner, new_owner = uuid4(), uuid4()
        now = timezone.now()
        old_generation = acquire_run_lease(self.run.pk, old_owner, lease_seconds=1, now=now)
        command, _ = submit_run_command(
            self.run.pk, idempotency_key="recover-after-commit", kind=RunCommand.Kind.ADVANCE,
        )
        claim_next_run_command(self.run.pk, old_owner, old_generation, now=now)
        result = {"run_id": self.run.pk, "simulation_time": 123, "revision": 1}
        from django.db import transaction
        with transaction.atomic():
            run = Run.objects.select_for_update().get(pk=self.run.pk)
            run.revision = 1
            run.simulation_time = 123
            run.save(update_fields=["revision", "simulation_time"])
            complete_run_command_locked(run, command.pk, old_owner, old_generation,
                                        result, now=now)
        new_generation = acquire_run_lease(
            self.run.pk, new_owner, now=now + timedelta(seconds=2),
        )
        claimed = claim_next_run_command(
            self.run.pk, new_owner, new_generation, now=now + timedelta(seconds=2),
        )
        command.refresh_from_db()
        self.assertIsNone(claimed)
        self.assertEqual(command.status, RunCommand.Status.COMPLETE)
        self.assertEqual(command.result, result)

    def test_worker_fails_closed_for_queued_historical_v2_command(self):
        legacy = Run.objects.create(scenario="historical-storm-hotel", seed=9919)
        command, _ = submit_run_command(
            legacy.pk, idempotency_key="legacy-queued-command", kind=RunCommand.Kind.ADVANCE,
        )
        before = (legacy.revision, legacy.simulation_time, legacy.events.count())
        worker = RunRuntimeWorker(legacy.pk, heartbeat_seconds=60)
        try:
            self.assertTrue(worker.run_once())
        finally:
            worker.close()
        legacy.refresh_from_db()
        command.refresh_from_db()
        self.assertEqual(command.status, RunCommand.Status.FAILED)
        self.assertEqual(command.error_code, "historical_run_read_only")
        self.assertEqual((legacy.revision, legacy.simulation_time, legacy.events.count()), before)

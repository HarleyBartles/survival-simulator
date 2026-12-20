from datetime import timedelta
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import close_old_connections
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone
from unittest.mock import patch
from uuid import uuid4
from world.codex import ActivityEventName, ActivityKindName, ActivityName, ActivityStageName, StaffWorkEventName, StaffWorkName
from world.models import Activity, AdvanceProviderWork, Boundary, DecisionRequest, Location, Person, Run, RunCommand, WorldEvent
from world.run_runtime_commands import RunRuntimeOwnershipError, acquire_run_lease
from world.run_runtime_worker import RunRuntimeWorker
from world.scenario import INJECTED_BREAKFAST_REPORT_SCENARIO, create_storm_hotel_run
from world.services import _apply_boundary, _advance_has_notice_provider_work, _claim_advance_provider_work, _claim_decision, _persist_advance_provider_work, advance_run, continue_run, create_run_runtime, resolve_decisions
from world.services import _snapshot
import json
import threading
from .support import create_run


class RunCommandApiTests(TestCase):
    def execute_runtime_command(self, run_id, action, payload=None):
        response = self.client.post(
            reverse(f"runs:{action}", args=[run_id]),
            data=json.dumps(payload or {}), content_type="application/json",
            HTTP_IDEMPOTENCY_KEY=str(uuid4()),
        )
        self.assertEqual(response.status_code, 202, response.json())
        command_id = response.json()["command_id"]
        worker = RunRuntimeWorker(run_id, heartbeat_seconds=60)
        try:
            self.assertTrue(worker.run_once())
        finally:
            worker.close()
        status = self.client.get(reverse("runs:command-status", args=[run_id, command_id]))
        self.assertEqual(status.status_code, 200)
        self.assertEqual(status.json()["status"], "complete", status.json())
        return status.json()["result"]

    def test_advance_retry_returns_committed_receipt_before_current_state_validation(self):
        run = create_run(person_count=12, seed=8220, provider="scripted")
        self.assertTrue(resolve_decisions(run)["applied"])
        key = "advance-receipt-retry"
        first = self.client.post(
            reverse("runs:advance", args=[run.pk]), data="{}", content_type="application/json",
            HTTP_IDEMPOTENCY_KEY=key,
        )
        self.assertEqual(first.status_code, 202, first.json())
        command_id = first.json()["command_id"]
        worker = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        try:
            self.assertTrue(worker.run_once())
        finally:
            worker.close()
        command = RunCommand.objects.get(command_id=command_id)
        self.assertEqual(command.status, RunCommand.Status.COMPLETE)

        run.status = Run.Status.PAUSED
        run.save(update_fields=["status"])
        retry = self.client.post(
            reverse("runs:advance", args=[run.pk]), data="{}", content_type="application/json",
            HTTP_IDEMPOTENCY_KEY=key,
        )

        self.assertEqual(retry.status_code, 202, retry.json())
        self.assertFalse(retry.json()["created"])
        self.assertEqual(retry.json()["command_id"], str(command.command_id))
        self.assertEqual(RunCommand.objects.filter(run=run).count(), 1)

    def test_resume_retry_returns_committed_receipt_before_current_state_validation(self):
        run = create_run(person_count=12, seed=8221, provider="scripted")
        run.status = Run.Status.PAUSED
        run.save(update_fields=["status"])
        pause = self.client.post(
            reverse("runs:resume", args=[run.pk]), data="{}", content_type="application/json",
            HTTP_IDEMPOTENCY_KEY="resume-receipt-retry",
        )
        self.assertEqual(pause.status_code, 202, pause.json())
        command_id = pause.json()["command_id"]
        worker = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        try:
            self.assertTrue(worker.run_once())
        finally:
            worker.close()
        command = RunCommand.objects.get(command_id=command_id)
        self.assertEqual(command.status, RunCommand.Status.COMPLETE)

        retry = self.client.post(
            reverse("runs:resume", args=[run.pk]), data="{}", content_type="application/json",
            HTTP_IDEMPOTENCY_KEY="resume-receipt-retry",
        )

        self.assertEqual(retry.status_code, 202, retry.json())
        self.assertFalse(retry.json()["created"])
        self.assertEqual(retry.json()["command_id"], str(command.command_id))
        self.assertEqual(RunCommand.objects.filter(run=run).count(), 1)

    def test_reusing_command_key_with_different_command_returns_conflict(self):
        run = create_run(person_count=12, seed=8222, provider="scripted")
        first = self.client.post(
            reverse("runs:pause", args=[run.pk]), data="{}", content_type="application/json",
            HTTP_IDEMPOTENCY_KEY="same-command-key",
        )
        self.assertEqual(first.status_code, 202, first.json())

        conflict = self.client.post(
            reverse("runs:advance", args=[run.pk]), data="{}", content_type="application/json",
            HTTP_IDEMPOTENCY_KEY="same-command-key",
        )

        self.assertEqual(conflict.status_code, 409, conflict.json())
        self.assertEqual(conflict.json()["error"], "idempotency_key_conflict")
        self.assertEqual(RunCommand.objects.filter(run=run).count(), 1)

    def test_stale_owner_cannot_claim_advance_provider_work(self):
        run = create_run(person_count=12, seed=8223, provider="scripted")
        stale_owner = uuid4()
        stale_generation = acquire_run_lease(run.pk, stale_owner, lease_seconds=60)
        acquire_run_lease(
            run.pk, uuid4(), lease_seconds=60,
            now=timezone.now() + timedelta(seconds=61),
        )

        with self.assertRaises(RunRuntimeOwnershipError):
            _claim_advance_provider_work(
                run, run.revision, owner_id=stale_owner,
                fencing_generation=stale_generation,
            )

        self.assertFalse(AdvanceProviderWork.objects.filter(run=run).exists())

    def test_stale_advance_owner_does_not_start_notice_provider_work(self):
        run = create_run(person_count=12, seed=8225, provider="scripted")
        stale_owner = uuid4()
        stale_generation = acquire_run_lease(run.pk, stale_owner, lease_seconds=60)
        runtime = create_run_runtime(
            run, owner_id=stale_owner, fencing_generation=stale_generation,
        )
        acquire_run_lease(
            run.pk, uuid4(), lease_seconds=60,
            now=timezone.now() + timedelta(seconds=61),
        )

        with patch("world.services._selected_intentions_requiring_action", return_value={}), \
                patch("world.services.freeze_decisions", return_value=None), \
                patch.object(runtime, "advance_one_boundary", return_value={
                    "simulation_time": run.simulation_time + 60, "events": [],
                    "people": [], "activities": [], "no_future_work": False,
                }), \
                patch("world.services._advance_has_notice_provider_work", return_value=True), \
                patch("world.services._prepare_completed_notice_generation") as prepare:
            with self.assertRaises(RunRuntimeOwnershipError):
                advance_run(
                    run, runtime=runtime, owner_id=stale_owner,
                    fencing_generation=stale_generation,
                )

        prepare.assert_not_called()
        self.assertFalse(AdvanceProviderWork.objects.filter(run=run).exists())
        runtime.invalidate()

    def test_stale_owner_cannot_persist_advance_provider_result(self):
        run = create_run(person_count=12, seed=8224, provider="scripted")
        stale_owner = uuid4()
        stale_generation = acquire_run_lease(run.pk, stale_owner, lease_seconds=60)
        work, cached = _claim_advance_provider_work(
            run, run.revision, owner_id=stale_owner, fencing_generation=stale_generation,
        )
        self.assertIsNone(cached)
        acquire_run_lease(
            run.pk, uuid4(), lease_seconds=60,
            now=timezone.now() + timedelta(seconds=61),
        )

        with self.assertRaises(RunRuntimeOwnershipError):
            _persist_advance_provider_work(
                work, run.revision, owner_id=stale_owner,
                fencing_generation=stale_generation, result={"events": []},
            )

        work.refresh_from_db()
        self.assertEqual(work.status, AdvanceProviderWork.Status.CLAIMED)
        self.assertIsNone(work.result)

    def test_stale_owner_cannot_claim_a_decision(self):
        run = create_run(person_count=12, seed=8226, provider="scripted")
        stale_owner = uuid4()
        stale_generation = acquire_run_lease(run.pk, stale_owner, lease_seconds=60)
        decision = run.boundaries.order_by("sequence").first().decisions.order_by("id").first()
        acquire_run_lease(
            run.pk, uuid4(), lease_seconds=60,
            now=timezone.now() + timedelta(seconds=61),
        )

        with self.assertRaises(RunRuntimeOwnershipError):
            _claim_decision(
                decision.pk, runtime_owner_id=stale_owner,
                fencing_generation=stale_generation,
            )

        decision.refresh_from_db()
        self.assertEqual(decision.status, DecisionRequest.Status.PENDING)
        self.assertEqual(decision.attempt_count, 0)

    def test_resolve_admission_rechecks_pending_boundary_under_run_lock(self):
        run = create_run(person_count=12, seed=8214, provider="scripted")
        from world.run_runtime_commands import submit_run_command

        def apply_boundary_before_admission(run_id, **kwargs):
            concurrent_run = Run.objects.get(pk=run_id)
            self.assertTrue(resolve_decisions(concurrent_run)["applied"])
            return submit_run_command(run_id, **kwargs)

        with patch("world.runs.views.submit_run_command", side_effect=apply_boundary_before_admission):
            response = self.client.post(
                reverse("runs:resolve", args=[run.pk]), data=json.dumps({}),
                content_type="application/json", HTTP_IDEMPOTENCY_KEY="race-resolve",
            )

        self.assertEqual(response.status_code, 409, response.json())
        self.assertEqual(response.json()["error"], "no_pending_boundary")
        self.assertFalse(RunCommand.objects.filter(run=run, idempotency_key="race-resolve").exists())

    def test_resolve_admission_rejects_second_queued_command(self):
        run = create_run(person_count=12, seed=8215, provider="scripted")
        first = self.client.post(
            reverse("runs:resolve", args=[run.pk]), data=json.dumps({}),
            content_type="application/json", HTTP_IDEMPOTENCY_KEY="first-resolve",
        )
        self.assertEqual(first.status_code, 202, first.json())

        second = self.client.post(
            reverse("runs:resolve", args=[run.pk]), data=json.dumps({}),
            content_type="application/json", HTTP_IDEMPOTENCY_KEY="second-resolve",
        )

        self.assertEqual(second.status_code, 409, second.json())
        self.assertEqual(second.json()["error"], "resolve_in_progress")
        self.assertEqual(
            RunCommand.objects.filter(run=run, kind=RunCommand.Kind.RESOLVE).count(), 1,
        )

    def test_advance_endpoint_enqueues_idempotent_command_for_worker(self):
        run = Run.objects.create(scenario="storm_hotel", seed=4401)
        key = str(uuid4())
        first = self.client.post(
            reverse("runs:advance", args=[run.pk]), data="{}", content_type="application/json",
            HTTP_IDEMPOTENCY_KEY=key,
        )
        replay = self.client.post(
            reverse("runs:advance", args=[run.pk]), data="{}", content_type="application/json",
            HTTP_IDEMPOTENCY_KEY=key,
        )
        self.assertEqual(first.status_code, 202)
        self.assertEqual(replay.status_code, 202)
        self.assertTrue(first.json()["created"])
        self.assertFalse(replay.json()["created"])
        self.assertEqual(first.json()["command_id"], replay.json()["command_id"])
        status = self.client.get(reverse(
            "runs:command-status", args=[run.pk, first.json()["command_id"]],
        ))
        self.assertEqual(status.json()["status"], "queued")

    def test_advance_admission_rejects_a_second_queued_or_running_command_with_a_new_key(self):
        for index, status in enumerate((RunCommand.Status.QUEUED, RunCommand.Status.RUNNING)):
            with self.subTest(status=status):
                run = Run.objects.create(scenario="storm_hotel", seed=4402 + index)
                first = self.client.post(
                    reverse("runs:advance", args=[run.pk]), data="{}", content_type="application/json",
                    HTTP_IDEMPOTENCY_KEY=f"first-advance-{index}",
                )
                self.assertEqual(first.status_code, 202, first.json())
                if status == RunCommand.Status.RUNNING:
                    command = RunCommand.objects.get(command_id=first.json()["command_id"])
                    command.status = RunCommand.Status.RUNNING
                    command.save(update_fields=["status"])

                second = self.client.post(
                    reverse("runs:advance", args=[run.pk]), data="{}", content_type="application/json",
                    HTTP_IDEMPOTENCY_KEY=f"second-advance-{index}",
                )

                self.assertEqual(second.status_code, 409, second.json())
                self.assertEqual(second.json()["error"], "advance_in_progress")
                self.assertEqual(
                    RunCommand.objects.filter(
                        run=run, kind=RunCommand.Kind.ADVANCE,
                        status__in=(RunCommand.Status.QUEUED, RunCommand.Status.RUNNING),
                    ).count(),
                    1,
                )

    def test_staff_task_notice_completion_enters_provider_work_claim_path(self):
        run = create_storm_hotel_run(person_count=12, seed=2206, provider="scripted",
                                     scenario=INJECTED_BREAKFAST_REPORT_SCENARIO)
        engine_result = {"events": [{
            "kind": StaffWorkEventName.COMPLETED.value,
            "task_code": StaffWorkName.GUEST_NOTICE_POSTING.value,
            "task_id": "notice:001",
        }]}

        self.assertTrue(_advance_has_notice_provider_work(run, engine_result))

    def test_provider_work_retry_requires_confirmation_and_records_repeated_call_risk(self):
        for index, status in enumerate((AdvanceProviderWork.Status.CLAIMED,
                                        AdvanceProviderWork.Status.FAILED)):
            with self.subTest(status=status):
                run = create_storm_hotel_run(
                    person_count=12, seed=2208 + index, provider="scripted",
                    scenario=INJECTED_BREAKFAST_REPORT_SCENARIO,
                )
                old_owner = uuid4()
                old_generation = acquire_run_lease(run.pk, old_owner, lease_seconds=60)
                work = AdvanceProviderWork.objects.create(
                    run=run, source_revision=run.revision, status=status,
                )

                with self.assertRaises(CommandError):
                    call_command("retry_advance_provider_work", run.pk, run.revision,
                                 operator="test operator", reason="worker stopped")
                work.refresh_from_db()
                self.assertEqual(work.status, status)

                call_command("retry_advance_provider_work", run.pk, run.revision,
                             operator="test operator", reason="worker stopped",
                             confirm_no_worker=True, verbosity=0)

                work.refresh_from_db()
                self.assertEqual(work.status, AdvanceProviderWork.Status.FAILED)
                event = run.events.get(kind="provider_work_retry_authorized")
                self.assertEqual(event.payload["source_revision"], run.revision)
                self.assertEqual(event.payload["previous_status"], status)
                self.assertEqual(event.payload["operator"], "test operator")
                self.assertTrue(event.payload["possible_duplicate_provider_call"])
                with self.assertRaises(RunRuntimeOwnershipError):
                    _claim_advance_provider_work(
                        run, run.revision, owner_id=old_owner,
                        fencing_generation=old_generation,
                    )

                run.refresh_from_db()
                retry_owner = uuid4()
                retry_generation = acquire_run_lease(run.pk, retry_owner, lease_seconds=60)
                retry_claim, cached_result = _claim_advance_provider_work(
                    run, run.revision, owner_id=retry_owner,
                    fencing_generation=retry_generation,
                )
                self.assertIsNone(cached_result)
                self.assertEqual(retry_claim.status, AdvanceProviderWork.Status.CLAIMED)
                self.assertNotEqual(retry_claim.pk, work.pk)

    def test_ended_observation_requires_an_explicit_continuation_boundary(self):
        created = self.client.post(
            reverse("runs:list"),
            data=json.dumps({"provider": "scripted", "seed": 2204,
                             "observation_end_seconds": 23 * 3_600}),
            content_type="application/json",
        )
        self.assertEqual(created.status_code, 201, created.json())
        run = Run.objects.get(pk=created.json()["id"])
        end = 23 * 3_600
        run.simulation_time = end
        run.status = Run.Status.PAUSED
        run.save(update_fields=["simulation_time", "status"])
        WorldEvent.objects.create(
            run=run, sequence=run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=end, kind="observation_window_ended", actors=[], location=None,
            payload={"interval_start_seconds": 18 * 3_600, "interval_end_seconds": end,
                     "deferred_thresholds": [{"person_id": "guest-001", "pressure": "hunger"}]},
        )

        missing = self.client.post(reverse("runs:resume", args=[run.pk]), data="{}",
                                   content_type="application/json",
                                   HTTP_IDEMPOTENCY_KEY="resume-missing-window-end")
        self.assertEqual(missing.status_code, 409)
        self.assertEqual(missing.json()["error"], "observation_window_ended")
        run.refresh_from_db()
        self.assertEqual(run.status, Run.Status.PAUSED)

        self.execute_runtime_command(
            run.pk, "resume", {"observation_end_seconds": None},
        )
        run.refresh_from_db()
        self.assertEqual(run.status, Run.Status.RUNNING)
        self.assertIsNone(run.observation_end_seconds)
        self.assertEqual(run.observation_boundary_pending_at, end)
        start = run.events.filter(kind="observation_window_started").order_by("-sequence").first()
        self.assertEqual(start.simulation_time, end)
        self.assertEqual(start.payload["deferred_thresholds"],
                         [{"person_id": "guest-001", "pressure": "hunger"}])

    def test_advance_persists_observation_end_and_pauses_without_freezing_decisions(self):
        start = 18 * 3_600
        end = 19 * 3_600
        run = Run.objects.create(
            simulation_time=start, status=Run.Status.RUNNING,
            observation_end_seconds=end,
        )
        room = Location.objects.create(
            run=run, code="room-001", name="Room 001", x=0, y=0,
            activities=[ActivityName.REST.value], access_roles=[Person.Role.GUEST],
            known_to_roles=[Person.Role.GUEST],
        )
        guest = Person.objects.create(
            run=run, code="guest-001", name="Guest 001", role=Person.Role.GUEST,
            age=30, gender="nonbinary", location=room, traits={"patience": 0.5},
        )
        activity = Activity.objects.create(
            run=run, person=guest, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.REST.value, status=Activity.Status.RUNNING,
            origin=room, target=room, route=[], route_index=0,
            stage=ActivityStageName.SERVICE.value, created_sequence=1,
            started_at=start, due_at=end, duration_seconds=end - start,
            remaining_seconds=end - start, open_token=guest.code,
        )

        result = advance_run(run)

        run.refresh_from_db()
        activity.refresh_from_db()
        self.assertEqual(result["simulation_time"], end)
        self.assertTrue(result["observation_window_ended"])
        self.assertEqual(run.status, Run.Status.PAUSED)
        self.assertFalse(Boundary.objects.filter(run=run).exists())
        self.assertEqual(activity.status, Activity.Status.RUNNING)
        self.assertEqual(activity.remaining_seconds, 0)
        self.assertFalse(run.events.filter(kind=ActivityEventName.COMPLETED.value).exists())
        ended = run.events.get(kind="observation_window_ended")
        self.assertEqual(ended.simulation_time, end)
        self.assertEqual(ended.payload["interval_start_seconds"], start)
        self.assertEqual(ended.payload["interval_end_seconds"], end)

        continue_run(run, observation_end_seconds=None)
        run.refresh_from_db()
        self.assertEqual(run.observation_boundary_pending_at, end)
        resumed = advance_run(run)

        activity.refresh_from_db()
        run.refresh_from_db()
        self.assertGreaterEqual(resumed["simulation_time"], end)
        self.assertEqual(activity.status, Activity.Status.COMPLETE)
        self.assertEqual(activity.completed_at, end)
        self.assertIsNone(run.observation_boundary_pending_at)
        completion = run.events.get(kind=ActivityEventName.COMPLETED.value,
                                    actors=[guest.code])
        self.assertEqual(completion.simulation_time, end)

    def test_quiet_progress_keeps_run_running_when_engine_reports_future_work(self):
        run = create_run(person_count=12, seed=20261213, provider="scripted")
        resolve_decisions(run)
        advance_run(run)
        resolve_decisions(run)
        run.refresh_from_db()
        activity = run.activities.filter(status=Activity.Status.RUNNING).order_by("id").first()
        self.assertIsNotNone(activity)
        start_time = run.simulation_time
        result_state = _snapshot(run)
        result_state["simulation_time"] = start_time + 1
        result_state["events"] = []
        result_state["no_future_work"] = False

        with patch("world.services.advance_to_next_boundary", return_value=result_state):
            result = advance_run(run)

        run.refresh_from_db()
        activity.refresh_from_db()
        self.assertEqual(result["simulation_time"], start_time + 1)
        self.assertEqual(run.simulation_time, start_time + 1)
        self.assertEqual(run.status, Run.Status.RUNNING)
        self.assertEqual(activity.status, Activity.Status.RUNNING)
        self.assertGreater(activity.due_at, run.simulation_time)

    def test_new_run_starts_at_six_pm_with_frozen_person_specific_choices(self):
        created = self.client.post(
            reverse("runs:list"),
            data=json.dumps({"provider": "scripted", "seed": 61308}),
            content_type="application/json",
        )

        self.assertEqual(created.status_code, 201)
        run_id = created.json()["id"]
        detail = self.client.get(reverse("runs:detail", args=[run_id])).json()

        self.assertEqual(detail["simulation_time"], 18 * 60 * 60)
        self.assertEqual(detail["clock"], "18:00:00")
        self.assertTrue(detail["pending_decisions"])
        self.assertTrue(all(request["packet"]["options"] for request in detail["pending_decisions"]))
        self.assertEqual(len({request["packet"]["person"]["id"] for request in detail["pending_decisions"]}),
                         len(detail["pending_decisions"]))
        guest_packet = next(request["packet"] for request in detail["pending_decisions"]
                            if request["packet"]["person"]["role"] == "guest")
        self.assertIn("lounge", guest_packet["person"]["known_location_codes"])
        self.assertTrue(any(code.startswith("room-")
                            for code in guest_packet["person"]["known_location_codes"]))
        self.assertNotIn("staff-room", guest_packet["person"]["known_location_codes"])
        self.assertNotIn("reachable_location_codes", guest_packet["person"])
        self.assertNotIn("staff-room", {
            option.get("target_location_id") for option in guest_packet["options"]
        })
        staff_packet = next(request["packet"] for request in detail["pending_decisions"]
                            if request["packet"]["person"]["role"] == "staff")
        self.assertIn("lounge", staff_packet["person"]["known_location_codes"])
        self.assertIn("staff-room", staff_packet["person"]["known_location_codes"])

    def test_scripted_answers_apply_once_and_advance_with_simpy_time(self):
        created = self.client.post(
            reverse("runs:list"), data=json.dumps({"provider": "scripted"}), content_type="application/json")
        run_id = created.json()["id"]
        started_before_first_resolve = Run.objects.get(pk=run_id).events.filter(
            kind=ActivityEventName.STARTED.value,
        ).count()

        resolved = self.execute_runtime_command(run_id, "resolve")
        run = Run.objects.get(pk=run_id)
        self.assertTrue(run.events.filter(kind="decision_applied").exists())
        started_after_first_resolve = run.events.filter(kind=ActivityEventName.STARTED.value).count()
        self.assertEqual(
            started_after_first_resolve - started_before_first_resolve,
            resolved["activities_started"],
        )

        action_boundary = self.execute_runtime_command(run_id, "advance")
        self.assertEqual(action_boundary["simulation_time"], 18 * 60 * 60)
        started_before_second_resolve = Run.objects.get(pk=run_id).events.filter(
            kind=ActivityEventName.STARTED.value,
        ).count()
        resolved = self.execute_runtime_command(run_id, "resolve")
        run = Run.objects.get(pk=run_id)
        started = list(run.events.filter(kind=ActivityEventName.STARTED.value).order_by("activity_pk"))
        self.assertGreater(len(started), 0)
        self.assertEqual(
            len(started) - started_before_second_resolve,
            resolved["activities_started"],
        )
        self.assertTrue(all(event.person_id == Activity.objects.get(pk=event.activity_pk).person_id
                            and event.payload["activity_code"]
                            == Activity.objects.get(pk=event.activity_pk).activity_code
                            for event in started))
        self.assertGreaterEqual(run.history_coverage_through_sequence,
                                max(event.sequence for event in started))
        detail = self.client.get(reverse("runs:detail", args=[run_id])).json()
        self.assertTrue(any(person["intention_label"] for person in detail["people"]))
        codex = self.client.get(reverse("catalog:codex")).json()
        self.assertTrue(all(person["intention"] is None or person["intention"] in codex["intentions"]
                            for person in detail["people"]))
        intention_event = next(
            event for event in detail["events"]
            if event["kind"] == "decision_applied"
            and "selected_intention" in event["payload"]
        )
        self.assertIn("prior_intention", intention_event["payload"])
        self.assertIn(intention_event["payload"]["selected_intention"], codex["intentions"])
        action_event = next(
            event for event in detail["events"]
            if event["kind"] == "decision_applied"
            and "activity_code" in event["payload"]
        )
        self.assertIn(action_event["payload"]["activity_code"], codex["activities"])

        repeated = self.client.post(reverse("runs:resolve", args=[run_id]),
                                    data=json.dumps({}), content_type="application/json",
                                    HTTP_IDEMPOTENCY_KEY=str(uuid4()))
        self.assertEqual(repeated.status_code, 409)

        advanced = self.execute_runtime_command(run_id, "advance")
        self.assertGreater(advanced["simulation_time"], 18 * 60 * 60)
        self.assertGreaterEqual(advanced["event_count"], 1)

    def test_identical_person_codes_in_separate_runs_can_hold_open_activities(self):
        def create_and_resolve():
            created = self.client.post(
                reverse("runs:list"),
                data=json.dumps({"provider": "scripted", "person_count": 12, "seed": 20261209}),
                content_type="application/json",
            )
            self.assertEqual(created.status_code, 201)
            run_id = created.json()["id"]
            resolved = self.execute_runtime_command(run_id, "resolve")
            return resolved

        first = create_and_resolve()
        second = create_and_resolve()

        self.assertIn("activities_started", first)
        self.assertIn("activities_started", second)


class RunResolveAdmissionConcurrencyTests(TransactionTestCase):
    def test_inflight_resolve_and_admission_serialize_on_run_before_boundary(self):
        run = create_run(person_count=12, seed=8216, provider="scripted")
        boundary = run.boundaries.order_by("-sequence").first()
        for decision in boundary.decisions.all():
            decision.status = DecisionRequest.Status.ANSWERED
            decision.answer = {"option_id": decision.packet["options"][0]["id"]}
            decision.save(update_fields=["status", "answer"])

        owner_id = uuid4()
        generation = acquire_run_lease(run.pk, owner_id, lease_seconds=60)
        command = RunCommand.objects.create(
            run=run, sequence=1, idempotency_key="inflight-resolve",
            kind=RunCommand.Kind.RESOLVE, payload={}, payload_hash="0" * 64,
            status=RunCommand.Status.RUNNING, source_revision=run.revision,
            owner_generation=generation,
        )

        apply_has_run_lock = threading.Event()
        release_apply = threading.Event()
        admission_has_run_lock = threading.Event()
        release_admission = threading.Event()
        boundary_lock_requested = threading.Event()
        apply_results = []
        apply_errors = []
        api_results = []
        api_errors = []
        from world import services
        from world.runs import views

        original_ruleset_check = services._require_current_ruleset
        original_admission_check = views._require_pending_decision_boundary
        boundary_manager = Boundary.objects
        original_boundary_lock = boundary_manager.select_for_update

        def pause_apply_after_run_lock(current_run):
            apply_has_run_lock.set()
            if not release_apply.wait(10):
                raise TimeoutError("test did not release boundary apply")
            return original_ruleset_check(current_run)

        def pause_admission_after_run_lock(current_run):
            admission_has_run_lock.set()
            if not release_admission.wait(10):
                raise TimeoutError("test did not release resolve admission")
            return original_admission_check(current_run)

        def note_boundary_lock(*args, **kwargs):
            boundary_lock_requested.set()
            return original_boundary_lock(*args, **kwargs)

        def apply_boundary():
            close_old_connections()
            try:
                apply_results.append(_apply_boundary(
                    boundary.pk, runtime_owner_id=owner_id,
                    fencing_generation=generation, command_id=command.pk,
                ))
            except Exception as error:
                apply_errors.append(error)
            finally:
                close_old_connections()

        def submit_resolve():
            close_old_connections()
            try:
                response = Client().post(
                    reverse("runs:resolve", args=[run.pk]), data=json.dumps({}),
                    content_type="application/json", HTTP_IDEMPOTENCY_KEY="racing-resolve",
                )
                api_results.append((response.status_code, response.json()))
            except Exception as error:
                api_errors.append(error)
            finally:
                close_old_connections()

        apply_thread = threading.Thread(target=apply_boundary, daemon=True)
        request_thread = threading.Thread(target=submit_resolve, daemon=True)
        try:
            with (patch("world.services._require_current_ruleset",
                        side_effect=pause_apply_after_run_lock),
                  patch("world.runs.views._require_pending_decision_boundary",
                        side_effect=pause_admission_after_run_lock),
                  patch.object(boundary_manager, "select_for_update", side_effect=note_boundary_lock)):
                request_thread.start()
                self.assertTrue(admission_has_run_lock.wait(5), "admission never acquired the Run lock")
                apply_thread.start()
                self.assertFalse(
                    boundary_lock_requested.wait(0.2),
                    "boundary apply tried to lock Boundary before obtaining the Run lock",
                )
                release_admission.set()
                request_thread.join(5)
                self.assertFalse(request_thread.is_alive(), "resolve admission did not finish")
                self.assertEqual(len(api_results), 1, api_errors)
                self.assertEqual(api_results[0][0], 409, api_results[0])
                self.assertEqual(api_results[0][1]["error"], "resolve_in_progress")
                self.assertTrue(apply_has_run_lock.wait(5), "apply never acquired the Run lock")
                release_apply.set()
                apply_thread.join(5)
                self.assertFalse(apply_thread.is_alive(), "boundary apply did not finish")
        finally:
            release_admission.set()
            release_apply.set()
            if request_thread.is_alive():
                request_thread.join(5)
            if apply_thread.is_alive():
                apply_thread.join(5)

        self.assertEqual(api_errors, [])
        self.assertEqual(apply_errors, [])
        self.assertEqual(len(apply_results), 1)
        self.assertGreaterEqual(apply_results[0], 0)
        command.refresh_from_db()
        self.assertEqual(command.status, RunCommand.Status.COMPLETE)
        self.assertFalse(RunCommand.objects.filter(run=run, idempotency_key="racing-resolve").exists())

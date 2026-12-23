import json
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management.base import CommandError
from django.core.management import call_command
from django.test import TestCase

from world.codex import (HousekeepingDemandEventName, PersonHistoryEventName,
                         StaffWorkEventName, StaffWorkName)
from world.models import Location, Person, Run, StaffTask, WorldEvent
from world.scenario import create_storm_hotel_run


class ClearSimulationRunsTests(TestCase):
    def test_command_removes_run_state_without_touching_django_accounts(self):
        create_storm_hotel_run(person_count=12, seed=20261210, provider="scripted")
        account = get_user_model().objects.create_user(username="operator")

        call_command("clear_simulation_runs", yes=True)

        self.assertEqual(Run.objects.count(), 0)
        self.assertTrue(get_user_model().objects.filter(pk=account.pk).exists())


class AggregateHousekeepingCohortsCommandTests(TestCase):
    generation_at = 108_000

    def make_run(self, **overrides):
        fields = {
            "provider": "scripted",
            "simulation_time": self.generation_at,
            "history_contract_version": 1,
            "history_coverage_from": 64_800,
            "history_coverage_through": self.generation_at,
            "history_coverage_through_sequence": 100,
        }
        fields.update(overrides)
        return Run.objects.create(**fields)

    def make_room(self, run, code="suite-secret-42"):
        return Location.objects.create(
            run=run, code=code, name="Private room name", party_code="party-secret",
            x=0, y=0, activities=[], capacities={}, access_roles=[], known_to_roles=[],
        )

    def make_guest(self, run, room, code="guest-secret-7"):
        return Person.objects.create(
            run=run, code=code, name="Private Guest Name", role=Person.Role.GUEST,
            age=31, gender="unspecified", location=room,
        )

    def make_event(self, run, sequence, at, kind, *, person=None, location=None, payload=None):
        return WorldEvent.objects.create(
            run=run, sequence=sequence, simulation_time=at, kind=kind,
            person=person, location=location, payload=payload or {}, actors=["actor-secret"],
        )

    def add_generation(self, run, sequence=10, at=None):
        return self.make_event(
            run, sequence, self.generation_at if at is None else at,
            HousekeepingDemandEventName.GENERATION_DUE.value,
        )

    def add_available_task(self, run, room, *, code="private-task-code", at=None, sequence=20):
        at = self.generation_at if at is None else at
        event = self.make_event(
            run, sequence, at, StaffWorkEventName.AVAILABLE.value, location=room,
            payload={"task_id": code, "task_code": StaffWorkName.GUEST_ROOM_CLEANING.value,
                     "available_at": at},
        )
        task = StaffTask.objects.create(
            run=run, code=code, template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status=StaffTask.Status.AVAILABLE, target=room, available_at=at,
            expires_at=at + 86_400, causal_event=event,
        )
        return task, event

    def invoke(self, run, *, fail=False):
        output = StringIO()
        if fail:
            with self.assertRaises(CommandError):
                call_command("aggregate_housekeeping_cohorts", str(run.pk), stdout=output)
        else:
            call_command("aggregate_housekeeping_cohorts", str(run.pk), stdout=output)
        return json.loads(output.getvalue())

    def test_requires_one_known_run_and_does_not_emit_json_on_selection_errors(self):
        run = self.make_run()
        before = Run.objects.count()
        for args in ((), (str(run.pk + 1000),)):
            output = StringIO()
            with self.assertRaises(CommandError):
                call_command("aggregate_housekeeping_cohorts", *args, stdout=output)
            self.assertEqual(output.getvalue(), "")
        self.assertEqual(Run.objects.count(), before)

    def test_reports_observed_zero_obligation_cohort_without_inventing_fraction(self):
        run = self.make_run()
        self.add_generation(run)

        result = self.invoke(run)

        cohort = result["observed_cohorts"][0]
        self.assertEqual(result["status"], "complete")
        self.assertEqual(cohort["eligible_room_count"], 0)
        self.assertEqual(cohort["generated_task_count"], 0)
        self.assertIsNone(cohort["completion_fraction"])
        self.assertEqual(cohort["completion_fraction_reason"], "no_obligations")
        self.assertIsNone(cohort["integrity_reason"])
        self.assertEqual(cohort["integrity"], "valid")
        self.assertNotIn("NaN", json.dumps(result))

    def test_reconstructs_occupied_and_used_rooms_after_latest_clean(self):
        run = self.make_run()
        occupied = self.make_room(run, "occupied-private")
        used_after_clean = self.make_room(run, "used-private")
        used_before_clean = self.make_room(run, "cleaned-private")
        self.make_room(run, "unused-private")
        guest = self.make_guest(run, occupied)
        self.make_event(run, 1, 64_800, PersonHistoryEventName.INITIALIZED.value,
                        person=guest, location=occupied)
        guest2 = self.make_guest(run, used_after_clean, "guest-secret-8")
        self.make_event(run, 2, 65_000, PersonHistoryEventName.INITIALIZED.value,
                        person=guest2, location=used_after_clean)
        guest3 = self.make_guest(run, used_before_clean, "guest-secret-9")
        self.make_event(run, 3, 65_000, PersonHistoryEventName.INITIALIZED.value,
                        person=guest3, location=used_before_clean)
        self.make_event(run, 4, 70_000, StaffWorkEventName.COMPLETED.value,
                        location=used_before_clean,
                        payload={"task_id": "prior-clean", "task_code": StaffWorkName.GUEST_ROOM_CLEANING.value})
        StaffTask.objects.create(
            run=run, code="prior-clean", template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status=StaffTask.Status.COMPLETE, target=used_before_clean,
            available_at=65_000, expires_at=151_400, completed_at=70_000,
        )
        corridor = self.make_room(run, "corridor-private")
        corridor.party_code = ""
        corridor.save(update_fields=["party_code"])
        guest3.location = corridor
        guest3.save(update_fields=["location"])
        self.make_event(run, 5, 71_000, PersonHistoryEventName.ARRIVED.value,
                        person=guest3, location=corridor)
        self.add_generation(run)
        for room, code, seq in ((occupied, "clean-now-a", 20), (used_after_clean, "clean-now-b", 21)):
            self.add_available_task(run, room, code=code, sequence=seq)

        result_output = StringIO()
        try:
            call_command("aggregate_housekeeping_cohorts", str(run.pk), stdout=result_output)
        except CommandError as exc:
            self.fail(f"{exc}: {result_output.getvalue()}")
        result = json.loads(result_output.getvalue())

        cohort = result["observed_cohorts"][0]
        self.assertEqual(cohort["eligible_room_count"], 2)
        self.assertEqual(cohort["generated_task_count"], 2)

    def test_same_tick_history_sequence_gap_fails_closed(self):
        run = self.make_run(history_coverage_through_sequence=9)
        room = self.make_room(run)
        guest = self.make_guest(run, room)
        self.make_event(run, 11, self.generation_at, PersonHistoryEventName.ARRIVED.value,
                        person=guest, location=room)
        self.add_generation(run, sequence=12)
        self.add_available_task(run, room, code="same-tick-covered-task", sequence=20)

        result = self.invoke(run, fail=True)

        cohort = result["observed_cohorts"][0]
        self.assertEqual(result["status"], "unavailable")
        self.assertIsNone(cohort["eligible_room_count"])
        self.assertEqual(cohort["integrity_reason"], "history_coverage_incomplete")
        self.assertEqual(cohort["completion_fraction_reason"], "integrity_unavailable")

    def test_exact_cap_without_persisted_generation_event_has_no_cohort(self):
        run = self.make_run(observation_end_seconds=self.generation_at)

        result = self.invoke(run)

        self.assertEqual(result["status"], "complete")
        self.assertEqual(result["observed_cohorts"], [])

    def test_mismatched_completion_status_and_event_fails_closed(self):
        run = self.make_run()
        room = self.make_room(run)
        guest = self.make_guest(run, room)
        self.make_event(run, 1, 64_800, PersonHistoryEventName.INITIALIZED.value,
                        person=guest, location=room)
        self.add_generation(run)
        task, _ = self.add_available_task(run, room)
        task.status = StaffTask.Status.COMPLETE
        task.completed_at = self.generation_at + 300
        task.save(update_fields=["status", "completed_at"])

        result = self.invoke(run, fail=True)

        cohort = result["observed_cohorts"][0]
        self.assertEqual(cohort["integrity_reason"], "completion_evidence_mismatch")
        self.assertIsNone(cohort["completion_fraction"])
        self.assertEqual(cohort["completion_latency_seconds"], {
            "count": None,
            "median": None,
            "p95": None,
        })

    def test_duplicate_generation_tasks_cannot_inflate_a_room_denominator(self):
        run = self.make_run()
        room = self.make_room(run)
        guest = self.make_guest(run, room)
        self.make_event(run, 1, 64_800, PersonHistoryEventName.INITIALIZED.value,
                        person=guest, location=room)
        self.add_generation(run)
        self.add_available_task(run, room, code="duplicate-room-task-a", sequence=20)
        self.add_available_task(run, room, code="duplicate-room-task-b", sequence=21)

        result = self.invoke(run, fail=True)

        cohort = result["observed_cohorts"][0]
        self.assertEqual(cohort["integrity_reason"], "task_room_eligibility_mismatch")
        self.assertIsNone(cohort["eligible_room_count"])

    def test_duplicate_completion_events_fail_closed(self):
        run = self.make_run()
        room = self.make_room(run)
        guest = self.make_guest(run, room)
        self.make_event(run, 1, 64_800, PersonHistoryEventName.INITIALIZED.value,
                        person=guest, location=room)
        self.add_generation(run)
        task, _ = self.add_available_task(run, room)
        task.status = StaffTask.Status.COMPLETE
        task.completed_at = self.generation_at + 900
        task.save(update_fields=["status", "completed_at"])
        for sequence in (30, 31):
            self.make_event(
                run, sequence, task.completed_at, StaffWorkEventName.COMPLETED.value,
                location=room,
                payload={"task_id": task.code, "task_code": StaffWorkName.GUEST_ROOM_CLEANING.value},
            )

        result = self.invoke(run, fail=True)

        self.assertEqual(result["observed_cohorts"][0]["integrity_reason"],
                         "completion_evidence_mismatch")
        self.assertEqual(result["observed_cohorts"][0]["completion_latency_seconds"], {
            "count": None,
            "median": None,
            "p95": None,
        })

    def test_completion_before_task_availability_fails_closed(self):
        run = self.make_run()
        room = self.make_room(run)
        guest = self.make_guest(run, room)
        self.make_event(run, 1, 64_800, PersonHistoryEventName.INITIALIZED.value,
                        person=guest, location=room)
        self.add_generation(run)
        task, _ = self.add_available_task(run, room)
        task.status = StaffTask.Status.COMPLETE
        task.completed_at = self.generation_at - 1
        task.save(update_fields=["status", "completed_at"])
        self.make_event(
            run, 2, task.completed_at, StaffWorkEventName.COMPLETED.value,
            location=room,
            payload={"task_id": task.code, "task_code": StaffWorkName.GUEST_ROOM_CLEANING.value},
        )

        result = self.invoke(run, fail=True)

        cohort = result["observed_cohorts"][0]
        self.assertEqual(cohort["integrity_reason"], "completion_evidence_mismatch")
        self.assertIsNone(cohort["completion_fraction"])

    def test_matching_completion_evidence_reports_fraction_and_latency(self):
        run = self.make_run()
        room = self.make_room(run)
        guest = self.make_guest(run, room)
        self.make_event(run, 1, 64_800, PersonHistoryEventName.INITIALIZED.value,
                        person=guest, location=room)
        self.add_generation(run)
        task, _ = self.add_available_task(run, room)
        task.status = StaffTask.Status.COMPLETE
        task.completed_at = self.generation_at + 1800
        task.save(update_fields=["status", "completed_at"])
        self.make_event(
            run, 30, task.completed_at, StaffWorkEventName.COMPLETED.value,
            location=room,
            payload={"task_id": task.code, "task_code": StaffWorkName.GUEST_ROOM_CLEANING.value},
        )

        result = self.invoke(run)

        cohort = result["observed_cohorts"][0]
        self.assertEqual(cohort["integrity"], "valid")
        self.assertEqual(cohort["eligible_room_count"], 1)
        self.assertEqual(cohort["completed_count"], 1)
        self.assertEqual(cohort["task_status_counts"], {"COMPLETE": 1})
        self.assertEqual(cohort["completion_fraction"], 1)
        self.assertIsNone(cohort["completion_fraction_reason"])
        self.assertEqual(cohort["completion_latency_seconds"], {
            "count": 1, "median": 1800, "p95": 1800,
        })
        self.assertEqual(cohort["overdue_count"], 1)

    def test_overdue_cutoff_is_strict_at_twenty_four_hours(self):
        generation_at = self.generation_at + 86_400
        run = self.make_run(
            simulation_time=generation_at,
            history_coverage_through=generation_at,
        )
        on_time_room = self.make_room(run, "cutoff-equal-room")
        overdue_room = self.make_room(run, "cutoff-overdue-room")
        for index, room in enumerate((on_time_room, overdue_room), start=1):
            guest = self.make_guest(run, room, f"cutoff-guest-{index}")
            self.make_event(run, index, 64_800, PersonHistoryEventName.INITIALIZED.value,
                            person=guest, location=room)
        for index, (room, completed_at) in enumerate((
            (on_time_room, generation_at - 86_400),
            (overdue_room, generation_at - 86_401),
        ), start=3):
            task_code = f"prior-clean-{index}"
            StaffTask.objects.create(
                run=run, code=task_code, template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
                status=StaffTask.Status.COMPLETE, target=room, available_at=65_000,
                expires_at=151_400, completed_at=completed_at,
            )
            self.make_event(
                run, index, completed_at, StaffWorkEventName.COMPLETED.value, location=room,
                payload={"task_id": task_code, "task_code": StaffWorkName.GUEST_ROOM_CLEANING.value},
            )
        self.add_generation(run, sequence=10, at=generation_at)
        self.add_available_task(run, on_time_room, code="cutoff-current-1", at=generation_at, sequence=20)
        self.add_available_task(run, overdue_room, code="cutoff-current-2", at=generation_at, sequence=21)

        result = self.invoke(run)

        cohort = result["observed_cohorts"][0]
        self.assertEqual(cohort["integrity"], "valid")
        self.assertEqual(cohort["eligible_room_count"], 2)
        self.assertEqual(cohort["overdue_count"], 1)

    def test_second_generation_replacement_is_separate_from_first_cohort(self):
        second_generation = self.generation_at + 86_400
        run = self.make_run(
            simulation_time=second_generation,
            history_coverage_through=second_generation,
        )
        room = self.make_room(run)
        guest = self.make_guest(run, room)
        self.make_event(run, 1, 64_800, PersonHistoryEventName.INITIALIZED.value,
                        person=guest, location=room)
        self.add_generation(run, sequence=10)
        first_task, _ = self.add_available_task(run, room, code="first-cohort-task", sequence=20)
        first_task.status = StaffTask.Status.EXPIRED
        first_task.save(update_fields=["status"])
        self.add_generation(run, sequence=30, at=second_generation)
        self.make_event(
            run, 31, second_generation, HousekeepingDemandEventName.MISSED.value,
            location=room,
            payload={"task_id": first_task.code, "replacement_task_id": "second-cohort-task",
                     "reason": "daily_demand_replaced"},
        )
        self.add_available_task(
            run, room, code="second-cohort-task", at=second_generation, sequence=32,
        )

        result = self.invoke(run)

        first, second = result["observed_cohorts"]
        self.assertEqual([first["generation_at"], second["generation_at"]],
                         [self.generation_at, second_generation])
        self.assertEqual(first["eligible_room_count"], 1)
        self.assertEqual(first["generated_task_count"], 1)
        self.assertEqual(first["completed_count"], 0)
        self.assertEqual(second["eligible_room_count"], 1)
        self.assertEqual(second["generated_task_count"], 1)
        self.assertEqual(second["replacement_link_count"], 1)

    def test_cross_run_task_target_fails_closed(self):
        run = self.make_run()
        other_run = self.make_run()
        other_room = self.make_room(other_run, "other-run-room")
        self.add_generation(run)
        self.add_available_task(run, other_room)

        result = self.invoke(run, fail=True)

        cohort = result["observed_cohorts"][0]
        self.assertEqual(cohort["integrity_reason"], "task_generation_mismatch")
        self.assertIsNone(cohort["eligible_room_count"])

    def test_other_run_rows_cannot_change_selected_run_result_and_reader_writes_nothing(self):
        selected = self.make_run()
        other = self.make_run()
        selected_room = self.make_room(selected, "selected-secret-room")
        other_room = self.make_room(other, "other-secret-room")
        selected_guest = self.make_guest(selected, selected_room)
        other_guest = self.make_guest(other, other_room)
        self.make_event(selected, 1, 64_800, PersonHistoryEventName.INITIALIZED.value,
                        person=selected_guest, location=selected_room)
        self.make_event(other, 1, 64_800, PersonHistoryEventName.INITIALIZED.value,
                        person=other_guest, location=other_room)
        self.add_generation(selected)
        self.add_generation(other)
        self.add_available_task(selected, selected_room, code="selected-private-task")
        self.add_available_task(other, other_room, code="other-private-task")
        before = {
            "runs": list(Run.objects.values_list("pk", "revision", "simulation_time")),
            "tasks": list(StaffTask.objects.values_list("run_id", "code", "status", "completed_at")),
            "events": list(WorldEvent.objects.values_list("run_id", "sequence", "kind", "payload")),
        }

        result = self.invoke(selected)

        after = {
            "runs": list(Run.objects.values_list("pk", "revision", "simulation_time")),
            "tasks": list(StaffTask.objects.values_list("run_id", "code", "status", "completed_at")),
            "events": list(WorldEvent.objects.values_list("run_id", "sequence", "kind", "payload")),
        }
        self.assertEqual(before, after)
        self.assertEqual(result["observed_cohorts"][0]["eligible_room_count"], 1)
        self.assertEqual(result["observed_cohorts"][0]["generated_task_count"], 1)

    def test_output_contains_only_allowlisted_aggregate_values(self):
        run = self.make_run()
        room = self.make_room(run)
        guest = self.make_guest(run, room)
        self.make_event(run, 1, 64_800, PersonHistoryEventName.INITIALIZED.value,
                        person=guest, location=room)
        self.add_generation(run)
        self.add_available_task(run, room, code="private-task-id")

        result = self.invoke(run)
        serialized = json.dumps(result)

        for secret in ("Private Guest Name", "guest-secret-7", "suite-secret-42",
                       "party-secret", "private-task-id", "actor-secret", "payload"):
            self.assertNotIn(secret, serialized)
        self.assertEqual(result["excluded_measures"], {
            "meals": "not_included", "reception": "not_included",
            "on_duty_idle": "unavailable",
        })

import json
import threading
from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

from django.db.models.deletion import RestrictedError
from django.db import connection, transaction
from django.db import close_old_connections
from django.test import Client, TestCase, TransactionTestCase
from django.test.utils import CaptureQueriesContext
from django.core.management import call_command
from django.core.management.base import CommandError
from django.utils import timezone
from django.urls import reverse

from world.codex import (ActivityEventName, ActivityKindName, ActivityName, ActivityStageName,
                         DecisionPhaseName, IntentionName,
                         CONTRACT_ID, CONTRACT_VERSION,
                         ActivityWaitReasonName, MealRequestStatusName, MealServiceEventName, MealWindowName,
                         NoticeEventName, RoomVisitEventName, ScenarioEventName,
                         StaffJobName, StaffWorkEventName, StaffWorkName,
                         StaffWorkOfferStatusName, NoticeIntentName)
from world.communication import (NOTICE_CLAIM_PHRASES, NoticeCompositionResult, NoticeGenerationAttempt,
                                 NoticeGenerationError, NoticeGenerationResult,
                                 NoticeInterpretationResult)
from world.engine import advance_to_next_boundary
from world.map_layout import SELECTED_MARKER_RADIUS, doorway_between, grid_capacity, marker_grid_for
from world.models import (Activity, AdvanceProviderWork, Boundary, DecisionRequest, Evidence, Location,
                          MealRequest, Person,
                          ProviderInvocation, ProviderSubmission, ReceptionInquiryNeed, ReceptionServiceRequest,
                          RestaurantTable, RoomVisitRequest, RoomVisitResponse, Run, RunCommand, RunRuntimeLease,
                          StaffTask, StaffWorkOffer, WorldEvent)
from world.run_runtime_worker import RunRuntimeWorker
from world.run_runtime_commands import (RunRuntimeOwnershipError, acquire_run_lease,
                                        release_run_lease)
from world.knowledge import EvidenceKind, EvidencePredicate
from world.decision import DecisionError
from world.services import _snapshot
from world.services import (_apply_boundary, _current_evidence_for_people, _knowledge_for_people,
                            _notice_interpretations_for_people,
                            _prepare_completed_notice_generation,
                            _prepare_completed_notice_interpretations,
                            _advance_has_notice_provider_work,
                            _claim_advance_provider_work,
                            _claim_decision,
                            _persist_advance_provider_work,
                            _scenario_event_schedule,
                            advance_run, continue_run, create_room_visit_request, create_run as _create_run,
                            create_run_runtime, freeze_decisions,
                            record_corrective_evidence, resolve_decisions,
                            route_between, DECISION_CLAIM_LEASE)
from world.scenario import (INJECTED_BREAKFAST_REPORT_SCENARIO, create_storm_hotel_run)
from world.test_staff_fixtures import add_kitchen_work_fixture
from world.test_staff_roster_coverage import roster_fixture
from world.scenario_contract import (INJECTED_BREAKFAST_REPORT_AT, INJECTED_BREAKFAST_STOCKOUT_AT,
                                     ROOM_VISIT_RESPONSE_WINDOW_SECONDS)
from world.room_inventory import make_room_inventory


def create_run(*args, **kwargs):
    """Use legacy Runs for direct-service fixtures in this API test module.

    HTTP-created Runs and provider-attempt tests cover the version-1 contract.
    These fixtures predate runtime ownership and exercise unrelated API/service
    behavior through direct calls.
    """
    run = _create_run(*args, **kwargs)
    Run.objects.filter(pk=run.pk).update(provider_attempt_contract_version=None)
    run.provider_attempt_contract_version = None
    return run


MINIMUM_MARKER_CLEARANCE = 2


def guest_notice_read_fixture(*, seed, notice_text):
    run = create_storm_hotel_run(person_count=12, seed=seed, provider="scripted",
                                 scenario=INJECTED_BREAKFAST_REPORT_SCENARIO)
    guest = run.people.get(code="guest-001")
    guest.hunger = 0.9
    guest.location = run.locations.get(code="reception")
    guest.intention = ""
    guest.save(update_fields=["hunger", "location", "intention"])
    notice = None
    if notice_text is not None:
        notice = WorldEvent.objects.create(
            run=run, sequence=run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=run.simulation_time, kind=NoticeEventName.POSTED.value,
            actors=["staff-manager"], location=run.locations.get(code="reception"),
            payload={"board_id": "reception-information-board", "audience": "guests",
                     "notice_id": "test-notice", "text": notice_text},
        )
    boundary = freeze_decisions(run, person_codes=[guest.code])
    decision = boundary.decisions.get(person=guest)
    if notice is None:
        return run, guest, None, decision, None, _snapshot(run), run.simulation_time
    envelope = decision.packet.get("decision_envelope") or {}
    if envelope.get("phase") != DecisionPhaseName.INTENTION.value:
        raise AssertionError("notice fixture must start with an intention decision")
    intention_option = next(
        option for option in decision.packet["options"]
        if option["kind"] == "intention"
        and option["intention_code"] == IntentionName.HANDLE_NOTICE.value
    )
    decision.answer = {"option_id": intention_option["id"]}
    decision.status = DecisionRequest.Status.ANSWERED
    decision.save(update_fields=["answer", "status"])
    _apply_boundary(boundary.pk)
    result = advance_run(run)
    if result.get("decision_phase") != DecisionPhaseName.ACTION.value:
        raise AssertionError("selected notice intention must open its action phase")
    boundary = run.boundaries.order_by("-sequence").first()
    decision = boundary.decisions.get(person=guest)
    read_option = next(option for option in decision.packet["options"]
                       if option["kind"] == "notice_read")
    decision.answer = {"option_id": read_option["id"]}
    decision.status = DecisionRequest.Status.ANSWERED
    decision.save(update_fields=["answer", "status"])
    _apply_boundary(boundary.pk)
    activity = Activity.objects.get(run=run, person=guest, activity_code=ActivityName.READ.value)
    result = _snapshot(run)
    completed_at = run.simulation_time + 60
    guest_state = next(item for item in result["people"] if item["id"] == guest.code)
    guest_state["location_id"] = "reception"
    activity_state = next(item for item in result["activities"] if item["id"] == activity.pk)
    activity_state.update({"status": Activity.Status.COMPLETE, "stage": "service",
                           "route_index": len(activity_state["route"]),
                           "remaining_seconds": 0, "due_at": completed_at})
    result.update({"simulation_time": completed_at,
                   "events": [{"kind": ActivityEventName.COMPLETED.value,
                               "time": completed_at, "person_id": guest.code,
                               "activity_id": activity.pk, "activity_code": ActivityName.READ.value,
                               "location_id": "reception", "outcome": "read"}]})
    return run, guest, notice, decision, activity, result, completed_at


def action_decision_for_intention(run, person, intention_code):
    boundary = freeze_decisions(run, person_codes=[person.code])
    decision = boundary.decisions.get(person=person)
    envelope = decision.packet.get("decision_envelope") or {}
    if envelope.get("phase") == DecisionPhaseName.INTENTION.value:
        option = next((option for option in decision.packet["options"]
                       if option["kind"] == "intention"
                       and option["intention_code"] == intention_code), None)
        if option is None:
            raise AssertionError(
                f"expected intention {intention_code}; candidates="
                f"{[item.get('intention_code') for item in decision.packet['options']]}"
            )
        decision.answer = {"option_id": option["id"]}
        decision.status = DecisionRequest.Status.ANSWERED
        decision.save(update_fields=["answer", "status"])
        resolved = resolve_decisions(run)
        if not resolved["applied"]:
            raise AssertionError("selected intention boundary must apply")
        result = advance_run(run)
        if result.get("decision_phase") != DecisionPhaseName.ACTION.value:
            raise AssertionError("selected intention must open its action phase")
        boundary = run.boundaries.order_by("-sequence").first()
        decision = boundary.decisions.get(person=person)
    elif (envelope.get("phase") == DecisionPhaseName.ACTION.value
          and envelope.get("active_intention") != intention_code):
        raise AssertionError(
            f"expected active intention {intention_code}; got {envelope.get('active_intention')}"
        )
    return boundary, decision


class NoticeInterpretationProjectionTests(TestCase):
    def setUp(self):
        self.run = create_storm_hotel_run(person_count=20, seed=2300, provider="scripted")
        self.guests = list(self.run.people.filter(role=Person.Role.GUEST).order_by("id"))
        self.reception = self.run.locations.get(code="reception")
        self.board = WorldEvent.objects.create(
            run=self.run, sequence=self.run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=self.run.simulation_time, kind=NoticeEventName.POSTED.value,
            actors=["staff-manager"], location=self.reception,
            payload={"board_id": "reception-information-board", "audience": "guests",
                     "text": "Breakfast service is unavailable."},
        )
        self.next_sequence = self.board.sequence + 1

    def _read_with_evidence(self, person, *, sequence, learned_at, source="notice_read_interpretation",
                            text="Breakfast service is unavailable.", understood="Breakfast is unavailable.",
                            uncertainty=0.2, board_id="reception-information-board",
                            notice_sequence=None, kind=NoticeEventName.READ.value, actors=None,
                            reader_code=None, failure=None, event_run=None):
        payload = {"board_id": board_id,
                   "reader_code": reader_code if reader_code is not None else person.code,
                   "notice_event_sequence": (self.board.sequence if notice_sequence is None
                                             else notice_sequence)}
        if failure is not None:
            payload["failure"] = failure
        event = WorldEvent.objects.create(
            run=event_run or self.run, sequence=sequence, simulation_time=learned_at,
            kind=kind, actors=actors if actors is not None else [person.code], location=self.reception,
            payload=payload,
        )
        evidence = Evidence.objects.create(
            run=self.run, owner=person, subject_kind="event",
            subject_code=f"notice:{self.board.sequence if notice_sequence is None else notice_sequence}",
            predicate="notice_interpretation",
            value={"text": text, "best_understanding": understood, "uncertainty": uncertainty},
            kind="observed", source=source, learned_at=learned_at, effective_at=learned_at, event=event,
        )
        return event, evidence

    def test_invalid_newer_candidates_do_not_crowd_out_owner_beliefs_and_queries_batch_owners(self):
        selected = self.guests[:8]
        sequence = self.next_sequence
        for person in selected:
            self._read_with_evidence(person, sequence=sequence,
                                     learned_at=self.run.simulation_time + 1)
            sequence += 1
        for ordinal in range(30):
            for person in selected:
                self._read_with_evidence(
                    person, sequence=sequence, learned_at=self.run.simulation_time + 100 + ordinal,
                    source="untrusted_source",
                )
                sequence += 1

        with CaptureQueriesContext(connection) as two_owner_queries:
            two_owner = _notice_interpretations_for_people(
                self.run, selected[:2], self.run.simulation_time + 1_000,
            )
        with CaptureQueriesContext(connection) as eight_owner_queries:
            eight_owner = _notice_interpretations_for_people(
                self.run, selected, self.run.simulation_time + 1_000,
            )
        self.assertLessEqual(len(eight_owner_queries), len(two_owner_queries) + 2)

        for people, projection in ((selected[:2], two_owner), (selected, eight_owner)):
            for person in people:
                with self.subTest(person=person.code):
                    self.assertEqual(len(projection[person.code].beliefs), 1)
                    self.assertEqual(projection[person.code].beliefs[0].notice_event_sequence,
                                     self.board.sequence)
                    self.assertFalse(projection[person.code].has_older_interpretations)
        self.assertEqual(eight_owner[selected[0].code], two_owner[selected[0].code])

    def test_projection_caps_valid_beliefs_and_excludes_other_owners_and_staff(self):
        owner, other = self.guests[:2]
        sequence = self.next_sequence
        for ordinal in range(31):
            self._read_with_evidence(
                owner, sequence=sequence, learned_at=self.run.simulation_time + ordinal + 1,
            )
            sequence += 1
        projection = _notice_interpretations_for_people(
            self.run, [owner, other, self.run.people.get(code="staff-manager")],
            self.run.simulation_time + 100,
        )

        beliefs = projection[owner.code].beliefs
        self.assertEqual(len(beliefs), 30)
        self.assertEqual([belief.read_event_sequence for belief in beliefs],
                         sorted((belief.read_event_sequence for belief in beliefs), reverse=True))
        self.assertTrue(projection[owner.code].has_older_interpretations)
        self.assertEqual(projection[other.code].beliefs, [])
        self.assertFalse(projection[other.code].has_older_interpretations)
        self.assertEqual(projection["staff-manager"].beliefs, [])
        self.assertFalse(projection["staff-manager"].has_older_interpretations)

    def test_wrong_reader_source_failed_read_and_malformed_uncertainty_are_excluded(self):
        owner, other = self.guests[:2]
        sequence = self.next_sequence
        invalid = [
            {"actors": [other.code]},
            {"reader_code": other.code},
            {"source": "provider_diagnostics"},
            {"failure": "interpretation_failed"},
            {"uncertainty": True},
            {"board_id": "other-board"},
            {"notice_sequence": sequence + 100},
        ]
        for changes in invalid:
            self._read_with_evidence(owner, sequence=sequence, learned_at=self.run.simulation_time + 10,
                                     **changes)
            sequence += 1
        self._read_with_evidence(owner, sequence=sequence,
                                 learned_at=self.run.simulation_time + 1, source="notice_read_interpretation")

        projection = _notice_interpretations_for_people(
            self.run, [owner], self.run.simulation_time + 100,
        )[owner.code]
        self.assertEqual([belief.read_event_sequence for belief in projection.beliefs], [sequence])

    def test_read_text_must_match_the_source_post(self):
        owner = self.guests[0]
        self._read_with_evidence(owner, sequence=self.next_sequence,
                                 learned_at=self.run.simulation_time + 1)
        self.board.payload = {**self.board.payload, "text": "A different notice was posted."}
        self.board.save(update_fields=["payload"])

        projection = _notice_interpretations_for_people(
            self.run, [owner], self.run.simulation_time + 10,
        )[owner.code]

        self.assertEqual(projection.beliefs, [])

    def test_staff_freeze_receives_empty_notice_projection(self):
        run = create_storm_hotel_run(person_count=12, seed=2302, provider="scripted")
        staff = run.people.get(code="staff-manager")

        boundary = freeze_decisions(run, person_codes=[staff.code])

        packet = boundary.decisions.get(person=staff).packet
        self.assertEqual(packet["notice_interpretations"], {
            "beliefs": [], "has_older_interpretations": False,
        })


class HotelRunApiTests(TestCase):
    def test_run_list_is_newest_first_capped_and_orders_tables_by_code(self):
        created_runs = [
            Run.objects.create(seed=seed, scenario=f"summary-{seed}")
            for seed in range(51)
        ]
        selected = created_runs[-1]
        selected.scenario = "management_coverage_control"
        selected.status = Run.Status.PAUSED
        selected.simulation_time = 36_123
        selected.provider = "scripted"
        selected.seed = 12_345
        selected.meal_slot_capacity = 4
        selected.meal_preparation_seconds = 900
        selected.guest_room_cleaning_seconds = 900
        selected.schedule = {"summary-test": "preserved"}
        selected.observation_end_seconds = 40_000
        selected.staff_room_offer_response_seconds = 2_400
        selected.staff_room_count = 6
        selected.staff_room_time_sharing_enabled = True
        selected.save()
        RestaurantTable.objects.create(run=selected, code="a-table", seat_capacity=8)
        RestaurantTable.objects.create(run=selected, code="b-table", seat_capacity=2)

        response = self.client.get(reverse("run-list"))

        self.assertEqual(response.status_code, 200, response.json())
        rows = response.json()["runs"]
        self.assertEqual(len(rows), 50)
        self.assertEqual([row["id"] for row in rows], sorted(
            (run.pk for run in created_runs), reverse=True
        )[0:50])
        self.assertNotIn(created_runs[0].pk, [row["id"] for row in rows])
        self.assertEqual(rows[0], {
            "id": selected.pk,
            "scenario": "management_coverage_control",
            "status": Run.Status.PAUSED,
            "simulation_time": 36_123,
            "clock": "10:02:03",
            "provider": "scripted",
            "seed": 12_345,
            "meal_slot_capacity": 4,
            "meal_preparation_seconds": 900,
            "guest_room_cleaning_seconds": 900,
            "schedule": {"summary-test": "preserved"},
            "observation_end_seconds": 40_000,
            "staff_room_offer_response_seconds": 2_400,
            "staff_room_count": 6,
            "staff_room_time_sharing_enabled": True,
            "restaurant_table_capacities": [8, 2],
        })

    def test_reception_capacity_is_persisted_and_ready_settings_are_partial_and_frozen(self):
        default_response = self.client.post(
            reverse("run-list"), data=json.dumps({"provider": "scripted", "seed": 22061}),
            content_type="application/json",
        )
        self.assertEqual(default_response.status_code, 201, default_response.json())
        default_run = Run.objects.get(pk=default_response.json()["id"])
        self.assertEqual(default_run.reception_service_capacity, 1)
        self.assertEqual(default_response.json()["reception_service"]["capacity"], 1)

        run_count = Run.objects.count()
        for invalid in (0, 3, -1, True, "2", 2.0, None):
            invalid_create = self.client.post(
                reverse("run-list"),
                data=json.dumps({"provider": "scripted", "seed": 22063,
                                 "reception_service_capacity": invalid}),
                content_type="application/json",
            )
            self.assertEqual(invalid_create.status_code, 400, invalid_create.json())
            self.assertEqual(Run.objects.count(), run_count)

        response = self.client.post(
            reverse("run-list"),
            data=json.dumps({"provider": "scripted", "seed": 22062,
                             "guest_room_cleaning_seconds": 300,
                             "reception_service_capacity": 2}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 201, response.json())
        run = Run.objects.get(pk=response.json()["id"])
        self.assertEqual(run.reception_service_capacity, 2)
        self.assertEqual(response.json()["reception_service"]["capacity"], 2)
        self.assertEqual(response.json()["guest_room_cleaning_seconds"], 300)

        detail = self.client.get(reverse("run-detail", args=[run.pk]))
        self.assertEqual(detail.status_code, 200, detail.json())
        self.assertEqual(detail.json()["reception_service"]["capacity"], 2)

        update = self.client.post(
            reverse("run-sandbox-settings", args=[run.pk]),
            data=json.dumps({"reception_service_capacity": 1}),
            content_type="application/json",
        )
        self.assertEqual(update.status_code, 200, update.json())
        self.assertEqual(update.json()["reception_service"]["capacity"], 1)
        self.assertEqual(update.json()["guest_room_cleaning_seconds"], 300)
        run.refresh_from_db()
        self.assertEqual(run.reception_service_capacity, 1)
        self.assertEqual(run.guest_room_cleaning_seconds, 300)

        combined = self.client.post(
            reverse("run-sandbox-settings", args=[run.pk]),
            data=json.dumps({"guest_room_cleaning_seconds": 900,
                             "reception_service_capacity": 2}),
            content_type="application/json",
        )
        self.assertEqual(combined.status_code, 200, combined.json())
        self.assertEqual(combined.json()["guest_room_cleaning_seconds"], 900)
        self.assertEqual(combined.json()["reception_service"]["capacity"], 2)
        run.refresh_from_db()
        self.assertEqual((run.guest_room_cleaning_seconds, run.reception_service_capacity), (900, 2))

        for invalid in (0, 3, -1, True, "2", 2.0, None):
            invalid_response = self.client.post(
                reverse("run-sandbox-settings", args=[run.pk]),
                data=json.dumps({"reception_service_capacity": invalid}),
                content_type="application/json",
            )
            self.assertEqual(invalid_response.status_code, 400, invalid_response.json())
            run.refresh_from_db()
            self.assertEqual(run.reception_service_capacity, 2)
            self.assertEqual(run.guest_room_cleaning_seconds, 900)

        run.status = Run.Status.RUNNING
        run.save(update_fields=["status"])
        frozen = self.client.post(
            reverse("run-sandbox-settings", args=[run.pk]),
            data=json.dumps({"reception_service_capacity": 2}),
            content_type="application/json",
        )
        self.assertEqual(frozen.status_code, 409, frozen.json())
        run.refresh_from_db()
        self.assertEqual(run.reception_service_capacity, 2)

    def test_cleaning_duration_is_run_owned_editable_only_while_ready(self):
        created = self.client.post(
            reverse("run-list"),
            data=json.dumps({"provider": "scripted", "seed": 2206,
                             "guest_room_cleaning_seconds": 900}),
            content_type="application/json",
        )
        self.assertEqual(created.status_code, 201, created.json())
        self.assertEqual(created.json()["guest_room_cleaning_seconds"], 900)
        run = Run.objects.get(pk=created.json()["id"])
        bootstrap_boundary = run.boundaries.order_by("-sequence").first()
        bootstrap_boundary.status = Boundary.Status.STALE
        bootstrap_boundary.save(update_fields=["status"])
        run.refresh_from_db()
        owner_id = uuid4()
        initial_generation = acquire_run_lease(run.pk, owner_id, lease_seconds=60)
        runtime = create_run_runtime(
            run, owner_id=owner_id, fencing_generation=initial_generation,
        )
        release_run_lease(run.pk, owner_id, initial_generation)
        original_revision = run.revision
        detail = self.client.get(reverse("run-detail", args=[run.pk]))
        self.assertEqual(detail.status_code, 200, detail.json())
        self.assertEqual(detail.json()["guest_room_cleaning_seconds"], 900)

        response = self.client.post(
            reverse("run-sandbox-settings", args=[run.pk]),
            data=json.dumps({"guest_room_cleaning_seconds": 300}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200, response.json())
        self.assertEqual(response.json()["guest_room_cleaning_seconds"], 300)
        run.refresh_from_db()
        self.assertEqual(run.guest_room_cleaning_seconds, 300)
        self.assertEqual(run.revision, original_revision + 1)
        generation = acquire_run_lease(run.pk, owner_id, lease_seconds=60)
        with patch.object(runtime, "advance_one_boundary",
                          side_effect=AssertionError("stale runtime reached SimPy")) as advance:
            with self.assertRaisesRegex(RuntimeError, "does not match the committed Run revision"):
                advance_run(
                    run, runtime=runtime, owner_id=owner_id,
                    fencing_generation=generation,
                )
            advance.assert_not_called()
        release_run_lease(run.pk, owner_id, generation)
        runtime.invalidate()
        run.status = Run.Status.RUNNING
        run.save(update_fields=["status"])
        frozen = self.client.post(
            reverse("run-sandbox-settings", args=[run.pk]),
            data=json.dumps({"guest_room_cleaning_seconds": 600}),
            content_type="application/json",
        )
        self.assertEqual(frozen.status_code, 409)
        run.refresh_from_db()
        self.assertEqual(run.guest_room_cleaning_seconds, 300)

    def test_sandbox_settings_cannot_change_while_a_run_runtime_lease_is_live(self):
        created = self.client.post(
            reverse("run-list"),
            data=json.dumps({"provider": "scripted", "seed": 2207,
                             "guest_room_cleaning_seconds": 900}),
            content_type="application/json",
        )
        self.assertEqual(created.status_code, 201, created.json())
        run = Run.objects.get(pk=created.json()["id"])
        owner_id = uuid4()
        generation = acquire_run_lease(run.pk, owner_id, lease_seconds=60)
        runtime = create_run_runtime(
            run, owner_id=owner_id, fencing_generation=generation,
        )
        original_revision = run.revision

        response = self.client.post(
            reverse("run-sandbox-settings", args=[run.pk]),
            data=json.dumps({"guest_room_cleaning_seconds": 300}),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 409, response.json())
        run.refresh_from_db()
        self.assertEqual(run.guest_room_cleaning_seconds, 900)
        self.assertEqual(run.revision, original_revision)
        runtime.assert_current(
            run_id=run.pk, revision=run.revision,
            owner_id=owner_id, fencing_generation=generation,
        )
        runtime.invalidate()
        release_run_lease(run.pk, owner_id, generation)

    def test_sandbox_settings_cannot_change_while_a_run_command_is_queued(self):
        created = self.client.post(
            reverse("run-list"),
            data=json.dumps({"provider": "scripted", "seed": 2208,
                             "guest_room_cleaning_seconds": 900}),
            content_type="application/json",
        )
        self.assertEqual(created.status_code, 201, created.json())
        run = Run.objects.get(pk=created.json()["id"])
        owner_id = uuid4()
        generation = acquire_run_lease(run.pk, owner_id, lease_seconds=60)
        resolve_decisions(
            run, runtime_owner_id=owner_id, fencing_generation=generation,
        )
        release_run_lease(run.pk, owner_id, generation)
        run.refresh_from_db()
        command = self.client.post(
            reverse("run-advance", args=[run.pk]),
            data="{}", content_type="application/json",
            HTTP_IDEMPOTENCY_KEY="settings-queued-command",
        )
        self.assertEqual(command.status_code, 202, command.json())
        original_revision = run.revision

        response = self.client.post(
            reverse("run-sandbox-settings", args=[run.pk]),
            data=json.dumps({"guest_room_cleaning_seconds": 300}),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 409, response.json())
        run.refresh_from_db()
        self.assertEqual(run.guest_room_cleaning_seconds, 900)
        self.assertEqual(run.revision, original_revision)

    def execute_runtime_command(self, run_id, action, payload=None):
        response = self.client.post(
            reverse(f"run-{action}", args=[run_id]),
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
        status = self.client.get(reverse("run-command-status", args=[run_id, command_id]))
        self.assertEqual(status.status_code, 200)
        self.assertEqual(status.json()["status"], "complete", status.json())
        return status.json()["result"]

    def test_advance_retry_returns_committed_receipt_before_current_state_validation(self):
        run = create_run(person_count=12, seed=8220, provider="scripted")
        self.assertTrue(resolve_decisions(run)["applied"])
        key = "advance-receipt-retry"
        first = self.client.post(
            reverse("run-advance", args=[run.pk]), data="{}", content_type="application/json",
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
            reverse("run-advance", args=[run.pk]), data="{}", content_type="application/json",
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
            reverse("run-resume", args=[run.pk]), data="{}", content_type="application/json",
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
            reverse("run-resume", args=[run.pk]), data="{}", content_type="application/json",
            HTTP_IDEMPOTENCY_KEY="resume-receipt-retry",
        )

        self.assertEqual(retry.status_code, 202, retry.json())
        self.assertFalse(retry.json()["created"])
        self.assertEqual(retry.json()["command_id"], str(command.command_id))
        self.assertEqual(RunCommand.objects.filter(run=run).count(), 1)

    def test_reusing_command_key_with_different_command_returns_conflict(self):
        run = create_run(person_count=12, seed=8222, provider="scripted")
        first = self.client.post(
            reverse("run-pause", args=[run.pk]), data="{}", content_type="application/json",
            HTTP_IDEMPOTENCY_KEY="same-command-key",
        )
        self.assertEqual(first.status_code, 202, first.json())

        conflict = self.client.post(
            reverse("run-advance", args=[run.pk]), data="{}", content_type="application/json",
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

        with patch("world.views.submit_run_command", side_effect=apply_boundary_before_admission):
            response = self.client.post(
                reverse("run-resolve", args=[run.pk]), data=json.dumps({}),
                content_type="application/json", HTTP_IDEMPOTENCY_KEY="race-resolve",
            )

        self.assertEqual(response.status_code, 409, response.json())
        self.assertEqual(response.json()["error"], "no_pending_boundary")
        self.assertFalse(RunCommand.objects.filter(run=run, idempotency_key="race-resolve").exists())

    def test_resolve_admission_rejects_second_queued_command(self):
        run = create_run(person_count=12, seed=8215, provider="scripted")
        first = self.client.post(
            reverse("run-resolve", args=[run.pk]), data=json.dumps({}),
            content_type="application/json", HTTP_IDEMPOTENCY_KEY="first-resolve",
        )
        self.assertEqual(first.status_code, 202, first.json())

        second = self.client.post(
            reverse("run-resolve", args=[run.pk]), data=json.dumps({}),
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
            reverse("run-advance", args=[run.pk]), data="{}", content_type="application/json",
            HTTP_IDEMPOTENCY_KEY=key,
        )
        replay = self.client.post(
            reverse("run-advance", args=[run.pk]), data="{}", content_type="application/json",
            HTTP_IDEMPOTENCY_KEY=key,
        )
        self.assertEqual(first.status_code, 202)
        self.assertEqual(replay.status_code, 202)
        self.assertTrue(first.json()["created"])
        self.assertFalse(replay.json()["created"])
        self.assertEqual(first.json()["command_id"], replay.json()["command_id"])
        status = self.client.get(reverse(
            "run-command-status", args=[run.pk, first.json()["command_id"]],
        ))
        self.assertEqual(status.json()["status"], "queued")

    def test_advance_admission_rejects_a_second_queued_or_running_command_with_a_new_key(self):
        for index, status in enumerate((RunCommand.Status.QUEUED, RunCommand.Status.RUNNING)):
            with self.subTest(status=status):
                run = Run.objects.create(scenario="storm_hotel", seed=4402 + index)
                first = self.client.post(
                    reverse("run-advance", args=[run.pk]), data="{}", content_type="application/json",
                    HTTP_IDEMPOTENCY_KEY=f"first-advance-{index}",
                )
                self.assertEqual(first.status_code, 202, first.json())
                if status == RunCommand.Status.RUNNING:
                    command = RunCommand.objects.get(command_id=first.json()["command_id"])
                    command.status = RunCommand.Status.RUNNING
                    command.save(update_fields=["status"])

                second = self.client.post(
                    reverse("run-advance", args=[run.pk]), data="{}", content_type="application/json",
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

    def test_new_run_persists_one_personal_live_start_baseline_with_coverage_cursor(self):
        run = create_storm_hotel_run(person_count=12, seed=2205, provider="scripted")

        self.assertEqual(run.history_contract_version, 1)
        self.assertEqual(run.history_coverage_from, run.simulation_time)
        self.assertEqual(run.history_coverage_through, run.simulation_time)
        baselines = list(run.events.filter(kind="person_state_initialized").select_related(
            "person", "location",
        ).order_by("person__code"))
        self.assertEqual(len(baselines), run.people.count())
        self.assertEqual({event.person_id for event in baselines},
                         set(run.people.values_list("id", flat=True)))
        self.assertTrue(all(event.simulation_time == run.history_coverage_from
                            and event.payload == {"activity_state": "none"}
                            and event.location_id == event.person.location_id
                            for event in baselines))
        self.assertEqual(run.history_coverage_through_sequence,
                         run.events.filter(simulation_time=run.history_coverage_through)
                         .order_by("-sequence").values_list("sequence", flat=True).first())

    def test_ratio_scenario_creates_and_reloads_125_person_party_room_snapshot(self):
        response = self.client.post(
            reverse("run-list"),
            data=json.dumps({
                "provider": "scripted",
                "seed": 20261215,
                "scenario": "ratio_staffed_hotel",
                "staff_roster": [person.model_dump(mode="json") for person in roster_fixture()],
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 201, response.json())
        payload = response.json()
        self.assertEqual(payload["scenario"], "ratio_staffed_hotel")
        self.assertEqual((payload["staff_count"], payload["guest_count"], payload["person_count"]),
                         (25, 100, 125))
        self.assertEqual(payload["staff_room_count"], 9)
        self.assertEqual((payload["guest_room_count"], payload["total_bedroom_count"]),
                         (payload["party_count"], payload["party_count"] + 9))

        run = Run.objects.get(pk=payload["id"])
        self.assertEqual(run.people.count(), 125)
        self.assertEqual(run.people.filter(role=Person.Role.STAFF).count(), 25)
        self.assertEqual(run.people.filter(role=Person.Role.GUEST).count(), 100)
        self.assertEqual(run.locations.filter(designated_staff_bedroom=False,
                                              party_code__gt="").count(), payload["party_count"])
        self.assertEqual(run.locations.filter(designated_staff_bedroom=True).count(), 9)
        expected_staff = {
            item.code: (item.job_code.value, item.schedule_code.value, item.supervisor_code)
            for item in roster_fixture()
        }
        actual_staff = {
            code: (job_code, schedule_code, supervisor_code)
            for code, job_code, schedule_code, supervisor_code in run.people.filter(
                role=Person.Role.STAFF,
            ).order_by("code").values_list(
                "code", "job_code", "staff_schedule_code", "supervisor__code",
            )
        }
        self.assertEqual(actual_staff, expected_staff)

        detail = self.client.get(reverse("run-detail", args=[run.pk]))
        self.assertEqual(detail.status_code, 200)
        persisted = detail.json()
        self.assertEqual(persisted["scenario"], "ratio_staffed_hotel")
        self.assertEqual(persisted["staff_room_count"], 9)
        self.assertEqual(len(persisted["people"]), 125)
        self.assertEqual(sum(person["role"] == "staff" for person in persisted["people"]), 25)
        self.assertEqual(sum(person["role"] == "guest" for person in persisted["people"]), 100)
        self.assertEqual(sum(room["designated_staff_bedroom"] for room in persisted["locations"]), 9)
        guest_rooms = [room for room in persisted["locations"] if room["party_code"]]
        self.assertEqual(len(guest_rooms), payload["party_count"])
        self.assertEqual({room["party_code"] for room in guest_rooms},
                         {person["party_code"] for person in persisted["people"]
                          if person["role"] == "guest"})
        bedrooms = [room for room in persisted["locations"] if room["sleeping_capacity"] is not None]
        self.assertEqual(len(bedrooms), payload["party_count"] + 9)
        self.assertEqual(payload["bedroom_floor_count"], (len(bedrooms) + 19) // 20)
        self.assertEqual({room["floor"] for room in bedrooms},
                         set(range(1, payload["bedroom_floor_count"] + 1)))
        self.assertLessEqual(max(sum(room["floor"] == floor for room in bedrooms)
                                 for floor in range(1, payload["bedroom_floor_count"] + 1)), 20)
        staff_bedrooms = [room for room in bedrooms if room["designated_staff_bedroom"]]
        self.assertEqual(len(staff_bedrooms), 9)
        for room in staff_bedrooms:
            self.assertEqual(room["access_roles"], ["staff"])
            self.assertEqual(room["known_to_roles"], ["staff"])
            self.assertEqual(room["sleeping_capacity"], 2)
        guest_bedrooms = [room for room in bedrooms if not room["designated_staff_bedroom"]]
        for room in guest_bedrooms:
            self.assertEqual(room["occupant_capacity"], 6)
            self.assertEqual(room["sleeping_capacity"], 3)
        locations_by_code = {location["id"]: location for location in persisted["locations"]}
        adjacency = {}
        for edge in persisted["connections"]:
            adjacency.setdefault(edge["origin"], set()).add(edge["destination"])
            expected_door = doorway_between(
                locations_by_code[edge["origin"]]["map_geometry"],
                locations_by_code[edge["destination"]]["map_geometry"],
            )
            self.assertIsNotNone(expected_door)
            self.assertIsNotNone(edge["door"])
            self.assertEqual(edge["door"], expected_door)

        def can_reach(start, target):
            pending = [start]
            visited = set()
            while pending:
                current = pending.pop()
                if current == target:
                    return True
                if current in visited:
                    continue
                visited.add(current)
                pending.extend(adjacency.get(current, set()) - visited)
            return False

        for room in bedrooms:
            self.assertGreaterEqual(grid_capacity(room["map_geometry"]), room["occupant_capacity"])
            corridor = f"corridor-f{room['floor']}"
            self.assertIn(corridor, adjacency.get(room["id"], set()))
            self.assertIn(room["id"], adjacency.get(corridor, set()))
            self.assertTrue(can_reach(room["id"], "stairs-f0"))
            self.assertTrue(can_reach("stairs-f0", room["id"]))
        for floor in range(1, payload["bedroom_floor_count"] + 1):
            corridor = f"corridor-f{floor}"
            stairs = f"stairs-f{floor}"
            lower_stairs = f"stairs-f{floor - 1}"
            self.assertIn(corridor, adjacency.get(stairs, set()))
            self.assertIn(stairs, adjacency.get(corridor, set()))
            self.assertIn(stairs, adjacency.get(lower_stairs, set()))
            self.assertIn(lower_stairs, adjacency.get(stairs, set()))
        self.assertFalse(any(
            option["kind"] == "staff_room_coallocation"
            for decision in payload["pending_decisions"]
            for option in decision["packet"]["options"]
        ))

        repeated = self.client.post(
            reverse("run-list"),
            data=json.dumps({
                "provider": "scripted", "seed": 20261215,
                "scenario": "ratio_staffed_hotel",
                "staff_roster": [person.model_dump(mode="json") for person in roster_fixture()],
            }),
            content_type="application/json",
        )
        self.assertEqual(repeated.status_code, 201, repeated.json())
        repeated_people = self.client.get(reverse("run-detail", args=[repeated.json()["id"]])).json()["people"]
        self.assertEqual(
            [(person["id"], person["party_code"]) for person in persisted["people"]
             if person["role"] == "guest"],
            [(person["id"], person["party_code"]) for person in repeated_people
             if person["role"] == "guest"],
        )

    def test_ratio_run_creation_remains_supported_when_a_family_has_a_coverage_gap(self):
        roster = [member for member in roster_fixture()
                  if member.job_code != StaffJobName.HOUSEKEEPER]
        body = {
            "provider": "scripted", "seed": 20261220,
            "scenario": "ratio_staffed_hotel",
            "staff_roster": [member.model_dump(mode="json") for member in roster],
        }

        preflight = self.client.post(
            reverse("staff-roster-validate"),
            data=json.dumps({"staff_roster": body["staff_roster"]}),
            content_type="application/json",
        )

        self.assertEqual(preflight.status_code, 200, preflight.json())
        self.assertTrue(preflight.json()["structural_valid"])
        self.assertFalse(preflight.json()["family_post_coverage_complete"])
        self.assertTrue(preflight.json()["ratio_run_creation_supported"])

        response = self.client.post(
            reverse("run-list"), data=json.dumps(body), content_type="application/json",
        )

        self.assertEqual(response.status_code, 201, response.json())
        created_payload = response.json()
        preflight_payload = preflight.json()
        self.assertIs(created_payload.get("structural_valid"), preflight_payload["structural_valid"])
        for key in (
                "staff_count", "guest_count", "total_count", "family_counts", "family_gaps",
                "cook_window_gaps", "structural_errors", "family_post_coverage_complete",
                "cook_meal_coverage_complete", "coverage_scope", "current_run_person_limit",
                "within_current_run_person_limit", "ratio_run_creation_supported",
                "resolved_staff_room_count", "ratio_run_creation_reason"):
            with self.subTest(response_field=key):
                self.assertEqual(created_payload.get(key), preflight_payload[key])
        self.assertFalse(created_payload["family_post_coverage_complete"])
        self.assertTrue(created_payload["ratio_run_creation_supported"])
        run = Run.objects.get(pk=response.json()["id"])
        self.assertEqual(run.people.filter(role=Person.Role.STAFF).count(), len(roster))
        cleaning_tasks = run.staff_tasks.filter(template_code=StaffWorkName.GUEST_ROOM_CLEANING.value)
        self.assertFalse(cleaning_tasks.exists())
        self.assertFalse(cleaning_tasks.filter(owner__isnull=False).exists())

    def test_ratio_run_rejects_staff_code_colliding_with_generated_guest_before_persisting(self):
        roster = [person.model_dump(mode="json") for person in roster_fixture()]
        manager_code = next(person["code"] for person in roster
                            if person["job_code"] == StaffJobName.HOTEL_MANAGER.value)
        for person in roster:
            if person["code"] == manager_code:
                person["code"] = "guest-001"
            if person["supervisor_code"] == manager_code:
                person["supervisor_code"] = "guest-001"
        body = {
            "provider": "scripted", "seed": 20261221,
            "scenario": "ratio_staffed_hotel", "staff_roster": roster,
        }

        preflight = self.client.post(
            reverse("staff-roster-validate"),
            data=json.dumps({"staff_roster": roster}),
            content_type="application/json",
        )
        response = self.client.post(
            reverse("run-list"), data=json.dumps(body), content_type="application/json",
        )

        self.assertEqual(preflight.status_code, 200, preflight.json())
        errors = preflight.json()["structural_errors"]
        self.assertIn("reserved_guest_person_code", {error["code"] for error in errors})
        self.assertFalse(preflight.json()["ratio_run_creation_supported"])
        self.assertEqual(response.status_code, 400, response.json())
        self.assertEqual(Run.objects.count(), 0)

    def test_ratio_run_preserves_explicit_staff_room_override(self):
        response = self.client.post(
            reverse("run-list"),
            data=json.dumps({
                "provider": "scripted", "seed": 20261216,
                "scenario": "ratio_staffed_hotel", "staff_room_count": 2,
                "staff_roster": [person.model_dump(mode="json") for person in roster_fixture()],
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 201, response.json())
        run = Run.objects.get(pk=response.json()["id"])
        self.assertEqual(run.staff_room_count, 2)
        self.assertEqual(run.locations.filter(designated_staff_bedroom=True).count(), 2)
        self.assertEqual(self.client.get(reverse("run-detail", args=[run.pk])).json()
                         ["staff_room_count"], 2)

    def test_ratio_run_rejects_invalid_staff_room_counts_without_persisting(self):
        for staff_room_count in (True, -1, 32768):
            with self.subTest(staff_room_count=staff_room_count):
                response = self.client.post(
                    reverse("run-list"),
                    data=json.dumps({
                        "provider": "scripted", "seed": 20261217,
                        "scenario": "ratio_staffed_hotel",
                        "staff_room_count": staff_room_count,
                        "staff_roster": [person.model_dump(mode="json")
                                         for person in roster_fixture()],
                    }),
                    content_type="application/json",
                )

                self.assertEqual(response.status_code, 400, response.json())
                self.assertEqual(Run.objects.count(), 0)

    def test_ratio_run_with_zero_or_six_staff_rooms_never_advertises_coallocation(self):
        for staff_room_count in (0, 6):
            with self.subTest(staff_room_count=staff_room_count):
                response = self.client.post(
                    reverse("run-list"),
                    data=json.dumps({
                        "provider": "scripted", "seed": 20261218 + staff_room_count,
                        "scenario": "ratio_staffed_hotel",
                        "staff_room_count": staff_room_count,
                        "staff_roster": [person.model_dump(mode="json")
                                         for person in roster_fixture()],
                    }),
                    content_type="application/json",
                )

                self.assertEqual(response.status_code, 201, response.json())
                run = Run.objects.get(pk=response.json()["id"])
                self.assertEqual(run.staff_room_count, staff_room_count)
                self.assertFalse(any(
                    option["kind"] == "staff_room_coallocation"
                    for decision in response.json()["pending_decisions"]
                    for option in decision["packet"]["options"]
                ))

    def test_ratio_run_rejects_person_count_that_could_disagree_with_roster(self):
        response = self.client.post(
            reverse("run-list"),
            data=json.dumps({
                "provider": "scripted",
                "scenario": "ratio_staffed_hotel",
                "person_count": 125,
                "staff_roster": [person.model_dump(mode="json") for person in roster_fixture()],
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(Run.objects.count(), 0)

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

    def test_reception_projection_shows_capacity_and_delivered_answer_only_to_requester(self):
        run = create_run(person_count=12, seed=202612121, provider="scripted")
        simulation_start = run.simulation_time
        guest = run.people.get(code="guest-001")
        reception = run.locations.get(code="reception")
        trigger = WorldEvent.objects.create(
            run=run, sequence=run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=run.simulation_time, kind="reception_inquiry_prompt_injected",
            actors=[guest.code], location=reception,
        )
        need = ReceptionInquiryNeed.objects.create(
            run=run, requester=guest, code="road-question-api", question_code="road_status",
            trigger_event=trigger, created_at=run.simulation_time,
        )
        receptionist = run.people.filter(role=Person.Role.STAFF).first()
        self.assertIsNotNone(receptionist)
        other_person = run.people.exclude(pk__in=[guest.pk, receptionist.pk]).first()
        self.assertIsNotNone(other_person)
        report_event = WorldEvent.objects.create(
            run=run, sequence=trigger.sequence + 1, simulation_time=run.simulation_time - 60,
            kind="road_report_received", actors=[receptionist.code], location=reception,
        )
        source_evidence = Evidence.objects.create(
            run=run, owner=receptionist, event=report_event,
            subject_kind="world", subject_code="road", predicate="status",
            value="closed", kind="reported", source="road_report",
            learned_at=report_event.simulation_time, effective_at=report_event.simulation_time,
        )
        response_event = WorldEvent.objects.create(
            run=run, sequence=trigger.sequence + 2, simulation_time=run.simulation_time + 300,
            kind="reception_response_delivered", actors=[guest.code, receptionist.code],
            location=reception,
            payload={"response": {"result": "reported_status", "status": "closed",
                                  "effective_at": run.simulation_time - 60, "source": "road_report"}},
        )
        request = ReceptionServiceRequest.objects.create(
            run=run, inquiry=need, code="reception-api-delivered", sequence=3,
            queued_at=simulation_start, deadline_at=simulation_start + 600,
            status=ReceptionServiceRequest.Status.DELIVERED,
            service_started_at=simulation_start + 30,
            response_delivered_at=response_event.simulation_time,
            closed_at=response_event.simulation_time,
            source_evidence=source_evidence,
            response_event=response_event,
            response=response_event.payload["response"], causal_event=trigger,
        )
        need.status = ReceptionInquiryNeed.Status.ANSWERED
        need.answered_at = response_event.simulation_time
        need.resolved_by_request = request
        need.save(update_fields=["status", "answered_at", "resolved_by_request"])
        run.simulation_time = response_event.simulation_time
        run.save(update_fields=["simulation_time"])
        Evidence.objects.create(
            run=run, owner=guest, event=response_event,
            subject_kind="event", subject_code=request.code,
            predicate="reception_service_response", value=request.response,
            kind="reported", source="reception_service_delivery",
            learned_at=response_event.simulation_time,
            effective_at=source_evidence.effective_at,
        )

        service_task = StaffTask.objects.create(
            run=run, code="fixture:reception-in-service-history",
            template_code=StaffWorkName.RECEPTION_SERVICE.value,
            status=StaffTask.Status.AVAILABLE, target=reception,
            available_at=simulation_start, expires_at=simulation_start + 3_600,
        )
        history_requests = []
        for offset, (status, sequence, code, started_at, closed_at, response_value) in enumerate((
                (ReceptionServiceRequest.Status.QUEUED, 1, "reception-api-queued", None, None,
                 {"hidden": "queued response"}),
                (ReceptionServiceRequest.Status.IN_SERVICE, 2, "reception-api-in-service",
                 simulation_start + 240, None, {"hidden": "in-service response"}),
                (ReceptionServiceRequest.Status.ABANDONED, 4, "reception-api-abandoned",
                 simulation_start + 60, simulation_start + 270, {"hidden": "abandoned response"}),
                (ReceptionServiceRequest.Status.TIMED_OUT, 5, "reception-api-timed-out",
                 None, response_event.simulation_time, {"hidden": "timed-out response"}),
        ), start=1):
            trigger_event = WorldEvent.objects.create(
                run=run, sequence=response_event.sequence + offset,
                simulation_time=simulation_start, kind="reception_inquiry_prompt_injected",
                actors=[guest.code], location=reception,
            )
            inquiry = ReceptionInquiryNeed.objects.create(
                run=run, requester=guest, code=f"road-question-{code}",
                question_code="road_status", trigger_event=trigger_event,
                created_at=simulation_start,
            )
            history_requests.append(ReceptionServiceRequest.objects.create(
                run=run, inquiry=inquiry, code=code, sequence=sequence,
                queued_at=simulation_start, deadline_at=simulation_start + 600,
                status=status,
                observed_busy=(status != ReceptionServiceRequest.Status.DELIVERED),
                observed_queue_ahead=offset,
                service_task=(service_task
                              if status == ReceptionServiceRequest.Status.IN_SERVICE else None),
                service_started_at=started_at,
                closed_at=closed_at,
                causal_event=trigger_event,
                response=response_value,
            ))

        run_detail = self.client.get(reverse("run-detail", args=[run.pk])).json()
        guest_detail = self.client.get(reverse("person-detail", args=[run.pk, guest.code])).json()
        other_detail = self.client.get(reverse("person-detail", args=[run.pk, other_person.code])).json()

        self.assertEqual(run_detail["reception_service"]["capacity"], 1)
        self.assertEqual(run_detail["reception_service"]["requests"]["delivered"], 1)
        self.assertEqual(guest_detail["reception_service_history"], [
            {
                "id": history_requests[0].code,
                "question_code": "road_status",
                "status": ReceptionServiceRequest.Status.QUEUED,
                "queued_at": simulation_start,
                "deadline_at": simulation_start + 600,
                "remaining_seconds": 300,
                "observed_busy": True,
                "observed_queue_ahead": 1,
                "service_started_at": None,
                "response_delivered_at": None,
                "closed_at": None,
                "response": None,
                "source_event_sequence": None,
                "causal_event_sequence": history_requests[0].causal_event.sequence,
                "response_event_sequence": None,
            },
            {
                "id": history_requests[1].code,
                "question_code": "road_status",
                "status": ReceptionServiceRequest.Status.IN_SERVICE,
                "queued_at": simulation_start,
                "deadline_at": simulation_start + 600,
                "remaining_seconds": None,
                "observed_busy": True,
                "observed_queue_ahead": 2,
                "service_started_at": simulation_start + 240,
                "response_delivered_at": None,
                "closed_at": None,
                "response": None,
                "source_event_sequence": None,
                "causal_event_sequence": history_requests[1].causal_event.sequence,
                "response_event_sequence": None,
            },
            {
                "id": request.code,
                "question_code": "road_status",
                "status": ReceptionServiceRequest.Status.DELIVERED,
                "queued_at": simulation_start,
                "deadline_at": simulation_start + 600,
                "remaining_seconds": None,
                "observed_busy": False,
                "observed_queue_ahead": 0,
                "service_started_at": simulation_start + 30,
                "response_delivered_at": response_event.simulation_time,
                "closed_at": response_event.simulation_time,
                "response": request.response,
                "source_event_sequence": report_event.sequence,
                "causal_event_sequence": trigger.sequence,
                "response_event_sequence": response_event.sequence,
            },
            {
                "id": history_requests[2].code,
                "question_code": "road_status",
                "status": ReceptionServiceRequest.Status.ABANDONED,
                "queued_at": simulation_start,
                "deadline_at": simulation_start + 600,
                "remaining_seconds": None,
                "observed_busy": True,
                "observed_queue_ahead": 3,
                "service_started_at": simulation_start + 60,
                "response_delivered_at": None,
                "closed_at": simulation_start + 270,
                "response": None,
                "source_event_sequence": None,
                "causal_event_sequence": history_requests[2].causal_event.sequence,
                "response_event_sequence": None,
            },
            {
                "id": history_requests[3].code,
                "question_code": "road_status",
                "status": ReceptionServiceRequest.Status.TIMED_OUT,
                "queued_at": simulation_start,
                "deadline_at": simulation_start + 600,
                "remaining_seconds": None,
                "observed_busy": True,
                "observed_queue_ahead": 4,
                "service_started_at": None,
                "response_delivered_at": None,
                "closed_at": response_event.simulation_time,
                "response": None,
                "source_event_sequence": None,
                "causal_event_sequence": history_requests[3].causal_event.sequence,
                "response_event_sequence": None,
            },
        ])
        self.assertEqual(other_detail["reception_service_history"], [])
        self.assertTrue(any(item["predicate"] == "reception_service_response"
                            for item in guest_detail["known_evidence"]))
        self.assertFalse(any(item["predicate"] == "reception_service_response"
                             for item in other_detail["known_evidence"]))
        self.assertFalse(any(item["kind"] == "reception_response_delivered"
                             for item in other_detail["events"]))

    def test_reopening_preserves_historical_closure_for_later_report_schedule(self):
        run = create_storm_hotel_run(person_count=12, seed=2206, provider="scripted",
                                     scenario=INJECTED_BREAKFAST_REPORT_SCENARIO)
        restaurant = run.locations.get(code="restaurant")
        first_sequence = run.events.order_by("-sequence").first().sequence + 1
        closure = WorldEvent.objects.create(
            run=run, sequence=first_sequence, simulation_time=INJECTED_BREAKFAST_STOCKOUT_AT,
            kind=ScenarioEventName.RESTAURANT_MEAL_SERVICE_CLOSED.value, location=restaurant,
            payload={"effective_at": INJECTED_BREAKFAST_STOCKOUT_AT},
        )
        WorldEvent.objects.create(
            run=run, sequence=first_sequence + 1, simulation_time=INJECTED_BREAKFAST_STOCKOUT_AT + 600,
            kind=ScenarioEventName.RESTAURANT_MEAL_SERVICE_REOPENED.value, location=restaurant,
            causal_event_sequence=closure.sequence,
            payload={"effective_at": INJECTED_BREAKFAST_STOCKOUT_AT + 600},
        )
        WorldEvent.objects.create(
            run=run, sequence=first_sequence + 2, simulation_time=INJECTED_BREAKFAST_REPORT_AT,
            kind=ScenarioEventName.HEAD_CHEF_REPORTED_FOOD_STOCKOUT.value,
            actors=["staff-head-chef", "staff-manager"], location=run.locations.get(code="manager-office"),
            causal_event_sequence=closure.sequence,
            payload={"effective_at": INJECTED_BREAKFAST_STOCKOUT_AT},
        )
        run.simulation_time = INJECTED_BREAKFAST_REPORT_AT + 60
        run.save(update_fields=["simulation_time"])

        scheduled, active_outage_at = _scenario_event_schedule(run)

        self.assertIsNone(active_outage_at)
        self.assertEqual(scheduled, [])

    def test_meal_seat_observation_is_projected_only_for_its_owner(self):
        run = create_run(person_count=20, seed=202612440, provider="scripted")
        person = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        other_guest = run.people.filter(role=Person.Role.GUEST).exclude(pk=person.pk).order_by("code").first()
        restaurant = run.locations.get(code="restaurant")
        person.location = restaurant
        person.save(update_fields=["location"])
        requested_at = run.simulation_time - 100
        activity = Activity.objects.create(
            run=run, person=person, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.EAT.value, status=Activity.Status.WAITING_RESOURCE,
            origin=restaurant, target=restaurant, route=[], route_index=0,
            stage=ActivityStageName.SERVICE.value, created_sequence=999,
            started_at=requested_at, due_at=run.simulation_time + 600,
            duration_seconds=600, remaining_seconds=600,
            service_window_code=MealWindowName.DINNER.value,
            wait_reason=ActivityWaitReasonName.SEATING.value,
            resource_requested_at=requested_at,
        )
        event = WorldEvent.objects.create(
            run=run, sequence=run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=requested_at, kind=MealServiceEventName.SEAT_QUEUE_JOINED.value,
            actors=[person.code], location=restaurant,
            payload={"activity_id": activity.pk, "people_ahead": 2, "requested_at": requested_at},
        )

        owner_detail = self.client.get(reverse("person-detail", args=[run.pk, person.code])).json()
        other_detail = self.client.get(reverse("person-detail", args=[run.pk, other_guest.code])).json()
        run_detail = self.client.get(reverse("run-detail", args=[run.pk])).json()

        self.assertEqual(owner_detail["meal_seat_wait"]["activity_id"], str(activity.pk))
        self.assertEqual(owner_detail["meal_seat_wait"]["people_ahead"], 2)
        self.assertEqual(owner_detail["meal_seat_wait"]["requested_at"], requested_at)
        self.assertEqual(owner_detail["meal_seat_wait"]["source_event_sequence"], event.sequence)
        self.assertIsNone(other_detail["meal_seat_wait"])
        public_event = next(item for item in run_detail["events"] if item["sequence"] == event.sequence)
        self.assertNotIn("people_ahead", public_event["payload"])

    def test_continue_wait_choice_count_stays_out_of_run_events_but_in_owner_detail(self):
        run = create_storm_hotel_run(person_count=20, seed=202612445, provider="scripted")
        person = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        restaurant = run.locations.get(code="restaurant")
        person.location = restaurant
        person.intention = ""
        person.save(update_fields=["location", "intention"])
        requested_at = run.simulation_time
        activity = Activity.objects.create(
            run=run, person=person, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.EAT.value, status=Activity.Status.WAITING_RESOURCE,
            origin=restaurant, target=restaurant, route=[], route_index=0,
            stage=ActivityStageName.SERVICE.value, created_sequence=999,
            started_at=requested_at, due_at=requested_at + 600,
            duration_seconds=600, remaining_seconds=600,
            service_window_code=MealWindowName.DINNER.value,
            wait_reason=ActivityWaitReasonName.SEATING.value,
            resource_requested_at=requested_at, open_token=person.code,
        )
        WorldEvent.objects.create(
            run=run, sequence=run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=requested_at, kind=MealServiceEventName.SEAT_QUEUE_JOINED.value,
            actors=[person.code], location=restaurant,
            payload={"activity_id": activity.pk, "people_ahead": 2, "requested_at": requested_at},
        )
        initial_boundary = freeze_decisions(
            run, person_codes=[person.code], allow_open_activity_person_codes=[person.code],
            meal_seat_observations={str(activity.pk): {"people_ahead": 2}},
        )
        initial_decision = initial_boundary.decisions.get(person=person)
        self.assertEqual(initial_decision.packet["decision_envelope"]["phase"],
                         DecisionPhaseName.INTENTION.value)
        self.assertIsNone(initial_decision.packet["meal_seat_wait"])
        wait_intention = next(option for option in initial_decision.packet["options"]
                              if option.get("intention_code") == IntentionName.HANDLE_MEAL_WAIT.value)
        initial_decision.answer = {"option_id": wait_intention["id"]}
        initial_decision.status = DecisionRequest.Status.ANSWERED
        initial_decision.save(update_fields=["answer", "status"])
        self.assertTrue(resolve_decisions(run)["applied"])
        boundary = freeze_decisions(
            run, person_codes=[person.code], allow_open_activity_person_codes=[person.code],
            meal_seat_observations={str(activity.pk): {"people_ahead": 2}},
        )
        decision = boundary.decisions.get(person=person)
        self.assertEqual(decision.packet["decision_envelope"]["phase"],
                         DecisionPhaseName.ACTION.value)
        self.assertEqual(decision.packet["decision_envelope"]["active_intention"],
                         IntentionName.HANDLE_MEAL_WAIT.value)
        self.assertIsNotNone(decision.packet["meal_seat_wait"])
        option = next(item for item in decision.packet["options"]
                      if item["kind"] == "meal_seat_wait")
        decision.answer = {"option_id": option["id"]}
        decision.status = DecisionRequest.Status.ANSWERED
        decision.save(update_fields=["answer", "status"])

        _apply_boundary(boundary.pk)

        applied = WorldEvent.objects.get(run=run, kind="decision_applied", causal_decision=decision)
        run_detail = self.client.get(reverse("run-detail", args=[run.pk])).json()
        owner_detail = self.client.get(reverse("person-detail", args=[run.pk, person.code])).json()
        public_event = next(item for item in run_detail["events"] if item["sequence"] == applied.sequence)

        self.assertEqual(owner_detail["meal_seat_wait"]["people_ahead"], 2)
        self.assertEqual(public_event["payload"]["meal_seat_wait_action"], "continue_waiting")
        self.assertNotIn("people_ahead", public_event["payload"])
        self.assertNotIn("wait_deadline_at", public_event["payload"])
        self.assertNotIn("reason", public_event["payload"])
        self.assertNotIn("ahead", str(public_event["payload"]).lower())

    def test_run_and_person_meal_projections_show_seats_orders_and_private_history(self):
        run = create_run(person_count=20, seed=20261243, provider="scripted")
        person = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        other_guest = run.people.filter(role=Person.Role.GUEST).exclude(pk=person.pk).order_by("code").first()
        restaurant = run.locations.get(code="restaurant")
        person.location = restaurant
        person.save(update_fields=["location"])
        activity = Activity.objects.create(
            run=run, person=person, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.EAT.value, status=Activity.Status.WAITING_RESOURCE,
            origin=person.location, target=restaurant, route=[], route_index=0,
            stage=ActivityStageName.SERVICE.value, created_sequence=999,
            started_at=run.simulation_time, due_at=run.simulation_time + 600,
            duration_seconds=600, remaining_seconds=600, service_window_code=MealWindowName.DINNER.value,
            wait_reason=ActivityWaitReasonName.MEAL_PREPARATION.value,
        )
        event = WorldEvent.objects.create(
            run=run,
            sequence=run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=run.simulation_time,
            kind=MealServiceEventName.ORDER_PLACED.value,
            actors=[person.code],
            location=restaurant,
            payload={"activity_id": str(activity.pk), "seat_claimed_at": run.simulation_time},
        )
        MealRequest.objects.create(
            run=run, person=person, activity=activity, service_location=restaurant,
            service_window=MealWindowName.DINNER.value, requested_at=run.simulation_time,
            sequence=1, status=MealRequestStatusName.PENDING.value, causal_event=event,
        )

        run_detail = self.client.get(reverse("run-detail", args=[run.pk])).json()
        person_detail = self.client.get(reverse("person-detail", args=[run.pk, person.code])).json()
        other_detail = self.client.get(reverse("person-detail", args=[run.pk, other_guest.code])).json()

        self.assertEqual(run_detail["meal_service"]["orders"][MealRequestStatusName.PENDING.value], 1)
        restaurant_seats = next(item for item in run_detail["meal_service"]["seats"]
                                if item["location_code"] == restaurant.code)
        self.assertEqual(restaurant_seats["in_use"], 1)
        self.assertEqual(restaurant_seats["capacity"], restaurant.capacities[ActivityName.EAT.value])
        self.assertEqual(restaurant_seats["occupants"], 1)
        run_person = next(item for item in run_detail["people"] if item["id"] == person.code)
        self.assertEqual(run_person["activity"]["wait_reason"],
                         ActivityWaitReasonName.MEAL_PREPARATION.value)
        self.assertEqual(person_detail["meal_history"], [{
            "status": MealRequestStatusName.PENDING.value,
            "service_window": MealWindowName.DINNER.value,
            "service_location": restaurant.name,
            "requested_at": run.simulation_time,
            "ready_at": None,
            "served_at": None,
            "activity_status": Activity.Status.WAITING_RESOURCE.value,
            "causal_event_sequence": event.sequence,
            "causal_decision_id": None,
        }])
        self.assertEqual(other_detail["meal_history"], [])

    def test_run_detail_explains_fresh_and_expired_decision_claims(self):
        run = create_run(person_count=12, seed=20261233, provider="scripted")
        boundary = run.boundaries.get(status=Boundary.Status.FROZEN)
        fresh, stale, pending = list(boundary.decisions.order_by("id")[:3])
        now = timezone.now()
        fresh.claimed_at = now - timedelta(seconds=30)
        fresh.status = DecisionRequest.Status.CLAIMED
        fresh.claim_token = "fresh-token"
        fresh.save(update_fields=["claimed_at", "status", "claim_token"])
        stale.claimed_at = now - DECISION_CLAIM_LEASE - timedelta(seconds=3)
        stale.status = DecisionRequest.Status.CLAIMED
        stale.claim_token = "stale-token"
        stale.save(update_fields=["claimed_at", "status", "claim_token"])

        detail = self.client.get(reverse("run-detail", args=[run.pk])).json()
        decisions = {item["id"]: item for item in detail["pending_decisions"]}
        self.assertEqual(decisions[fresh.pk]["claimed_at"], fresh.claimed_at.isoformat())
        self.assertGreaterEqual(decisions[fresh.pk]["claim_age_seconds"], 30)
        self.assertFalse(decisions[fresh.pk]["claim_is_stale"])
        self.assertGreater(decisions[stale.pk]["claim_age_seconds"], DECISION_CLAIM_LEASE.total_seconds())
        self.assertTrue(decisions[stale.pk]["claim_is_stale"])
        self.assertIsNone(decisions[pending.pk]["claimed_at"])
        self.assertIsNone(decisions[pending.pk]["claim_age_seconds"])
        self.assertFalse(decisions[pending.pk]["claim_is_stale"])

    def test_room_visit_projection_exposes_only_each_participants_own_response(self):
        run = create_storm_hotel_run(person_count=20, seed=20261242, provider="scripted")
        housekeeper = run.people.get(job_code="housekeeper")
        guests = list(run.people.filter(role=Person.Role.GUEST).order_by("code"))
        run.simulation_time = 12 * 3_600
        run.save(update_fields=["simulation_time"])
        task = StaffTask.objects.create(
            run=run, code="fixture:room-visit-projection",
            template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status=StaffTask.Status.AVAILABLE,
            target=run.locations.filter(party_code__gt="").order_by("code").first(),
            available_at=run.simulation_time, expires_at=run.simulation_time + 3_600,
        )
        other_room = run.locations.exclude(pk=task.target_id).filter(code__startswith="room-").first()
        for guest in guests[2:]:
            guest.location = other_room
        guests[0].location = task.target
        guests[1].location = task.target
        Person.objects.bulk_update(guests, ["location"])
        task.status = StaffTask.Status.CLAIMED
        task.owner = housekeeper
        task.save(update_fields=["status", "owner"])
        activity = Activity.objects.create(
            run=run, person=housekeeper, kind=ActivityKindName.STAFF_WORK.value,
            activity_code=task.template_code, status=Activity.Status.WAITING_ACCESS,
            origin=housekeeper.location, target=task.target, route=[], route_index=0,
            stage=ActivityStageName.ACCESS_CHECK.value, created_sequence=1,
            started_at=run.simulation_time, due_at=run.simulation_time + ROOM_VISIT_RESPONSE_WINDOW_SECONDS,
            duration_seconds=600, remaining_seconds=600, open_token=housekeeper.code,
            staff_task=task,
        )
        arrival = WorldEvent.objects.create(
            run=run, sequence=run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=run.simulation_time,
            kind=RoomVisitEventName.ARRIVED.value, actors=[housekeeper.code], location=task.target,
            payload={"activity_id": str(activity.pk), "task_id": task.code},
        )
        visit = create_room_visit_request(
            run=run, requester=housekeeper, task=task, activity=activity,
            requested_at=run.simulation_time, arrival_event=arrival,
        )
        allowed = visit.responses.get(person=guests[0])
        allowed.status = RoomVisitResponse.Status.ALLOWED
        allowed.responded_at = run.simulation_time
        allowed.save(update_fields=["status", "responded_at"])

        run_detail = self.client.get(reverse("run-detail", args=[run.pk])).json()
        people = {person["id"]: person for person in run_detail["people"]}
        visitor_view = people[housekeeper.code]["room_visit"]
        first_guest_view = people[guests[0].code]["room_visit"]
        second_guest_view = people[guests[1].code]["room_visit"]

        self.assertEqual(visitor_view["role"], "requester")
        self.assertEqual(visitor_view["status"], RoomVisitRequest.Status.PENDING)
        self.assertNotIn("responses", visitor_view)
        self.assertNotIn(guests[0].name, str(visitor_view))
        self.assertEqual(first_guest_view["role"], "occupant")
        self.assertEqual(first_guest_view["response"], RoomVisitResponse.Status.ALLOWED)
        self.assertNotIn(guests[1].name, str(first_guest_view))
        self.assertEqual(second_guest_view["response"], RoomVisitResponse.Status.PENDING)
        self.assertNotIn(guests[0].name, str(second_guest_view))
        self.assertIsNone(people[guests[2].code]["room_visit"])

        first_person_detail = self.client.get(
            reverse("person-detail", args=[run.pk, guests[0].code]),
        ).json()
        self.assertEqual(len(first_person_detail["room_visits"]), 1)
        self.assertEqual(first_person_detail["room_visits"][0]["response"],
                         RoomVisitResponse.Status.ALLOWED)
        self.assertNotIn(guests[1].name, str(first_person_detail["room_visits"]))
        request_facts = [item for item in first_person_detail["known_evidence"]
                         if item["predicate"] == EvidencePredicate.ROOM_VISIT_REQUEST.value]
        self.assertEqual(len(request_facts), 1)
        self.assertEqual(request_facts[0]["subject_kind"], "event")
        self.assertEqual(request_facts[0]["subject_id"], visit.code)
        self.assertEqual(request_facts[0]["source_event_sequence"], visit.causal_event.sequence)
        bystander_detail = self.client.get(
            reverse("person-detail", args=[run.pk, guests[2].code]),
        ).json()
        self.assertFalse(any(item["predicate"] == EvidencePredicate.ROOM_VISIT_REQUEST.value
                             and item["subject_id"] == visit.code
                             for item in bystander_detail["known_evidence"]))

    @patch("world.middleware.pending_migrations", return_value=["world.0024_example"])
    def test_api_reports_pending_schema_migrations_before_serving_run_data(self, _pending_migrations):
        response = self.client.get(reverse("run-list"))

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["error"], "schema_migrations_pending")
        self.assertIn("python manage.py migrate", response.json()["message"])

    def test_run_projection_shows_work_schedule_and_only_owners_task_in_person_detail(self):
        run = create_run(person_count=12, seed=20261224, provider="scripted")
        task = add_kitchen_work_fixture(run)
        cook = run.people.get(code="staff-cook-1")
        task.owner = cook
        task.status = StaffTask.Status.CLAIMED
        task.save(update_fields=["owner", "status"])
        Activity.objects.create(
            run=run,
            person=cook,
            kind=ActivityKindName.STAFF_WORK.value,
            activity_code=task.template_code,
            status=Activity.Status.RUNNING,
            origin=cook.location,
            target=task.target,
            route=[],
            route_index=0,
            stage=ActivityStageName.SERVICE.value,
            created_sequence=1,
            started_at=run.simulation_time,
            due_at=run.simulation_time + 600,
            duration_seconds=600,
            remaining_seconds=600,
            staff_task=task,
        )

        detail = self.client.get(reverse("run-detail", args=[run.pk])).json()
        people = {person["id"]: person for person in detail["people"]}

        self.assertEqual(detail["staff_tasks"][0]["id"], task.code)
        self.assertEqual(detail["staff_tasks"][0]["owner_id"], cook.code)
        self.assertEqual(people[cook.code]["staff_task"]["id"], task.code)
        self.assertIsNone(people["staff-cook-2"]["staff_task"])
        self.assertEqual(people[cook.code]["activity"]["staff_task_id"], task.code)
        cook_detail = self.client.get(reverse("person-detail", args=[run.pk, cook.code])).json()
        self.assertEqual(cook_detail["staff_task"]["id"], task.code)
        self.assertEqual(cook_detail["staff_task"]["meal_service_location_id"],
                         task.meal_service_location.code)

    def test_operator_schedule_projection_tracks_shift_boundaries_without_leaking_rota_to_guest_packet(self):
        run = create_storm_hotel_run(person_count=12, seed=20261244, provider="scripted")
        day_receptionist = run.people.get(code="staff-reception")
        night_receptionist = run.people.get(code="staff-reception-2")
        run.schedule = {
            **run.schedule,
            "staff_breaks": {
                **run.schedule["staff_breaks"],
                "overnight_cook_late": {"start_seconds": 22 * 3_600,
                                         "end_seconds": 23 * 3_600},
            },
        }
        run.save(update_fields=["schedule"])
        late_overnight_cook = run.people.get(code="staff-cook-4")
        guest = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        room = run.locations.get(party_code=guest.party_code)
        guest.location = room
        guest.fatigue = 0.9
        guest.save(update_fields=["location", "fatigue"])
        guest_decision = freeze_decisions(run, person_codes=[guest.code]).decisions.get(person=guest)
        self.assertIsNotNone(guest_decision)
        guest_packet = guest_decision.packet
        self.assertIsNone(guest_packet["person"]["staff_profile"])
        self.assertNotIn("staff_schedule", guest_packet)

        run.simulation_time = 22 * 3_600 + 30 * 60
        run.save(update_fields=["simulation_time"])
        custom_break_run_detail = self.client.get(reverse("run-detail", args=[run.pk])).json()
        custom_break_person = next(
            item for item in custom_break_run_detail["people"]
            if item["id"] == late_overnight_cook.code
        )
        self.assertTrue(custom_break_person["staff_schedule"]["break_available"])
        self.assertEqual(custom_break_person["staff_schedule"]["next_break_start"], 22 * 3_600)
        self.assertEqual(custom_break_person["staff_schedule"]["next_break_end"], 23 * 3_600)

        expected = (
            (21_599, "off_shift", "day", False, 36_000),
            (21_600, "on_shift", "day", False, 36_000),
            (64_799, "on_shift", "day", False, 122_400),
            (64_800, "off_shift", "day", False, 122_400),
        )
        for simulation_time, duty_state, shift_code, break_available, next_break_start in expected:
            run.simulation_time = simulation_time
            run.save(update_fields=["simulation_time"])
            projected = self.client.get(reverse("run-detail", args=[run.pk])).json()
            person = next(item for item in projected["people"] if item["id"] == day_receptionist.code)
            schedule = person["staff_schedule"]
            self.assertEqual(schedule["duty_state"], duty_state, f"at {simulation_time}")
            self.assertEqual(schedule["shift_code"], shift_code)
            self.assertEqual(schedule["break_available"], break_available)
            self.assertEqual(schedule["next_break_start"], next_break_start)
            self.assertEqual(schedule["next_break_end"], next_break_start + 3_600)

        run.simulation_time = 10 * 3_600
        run.save(update_fields=["simulation_time"])
        break_detail = self.client.get(reverse("person-detail", args=[run.pk, day_receptionist.code])).json()
        self.assertTrue(break_detail["staff_schedule"]["break_available"])
        self.assertEqual(break_detail["staff_schedule"]["next_break_start"], 10 * 3_600)
        self.assertEqual(break_detail["staff_schedule"]["next_break_end"], 11 * 3_600)

        for simulation_time, duty_state, remaining in (
            (21_599, "on_shift", 1), (21_600, "off_shift", 0),
            (64_799, "off_shift", 0), (64_800, "on_shift", 43_200),
        ):
            run.simulation_time = simulation_time
            run.save(update_fields=["simulation_time"])
            night = self.client.get(
                reverse("person-detail", args=[run.pk, night_receptionist.code]),
            ).json()["staff_schedule"]
            self.assertEqual(night["duty_state"], duty_state, f"at {simulation_time}")
            self.assertEqual(night["shift_code"], "overnight")
            self.assertEqual(night["remaining_shift_seconds"], remaining)
            if simulation_time == 21_599:
                self.assertEqual(night["next_break_start"], 86_400)
                self.assertEqual(night["next_break_end"], 90_000)

    def test_staff_offer_projection_is_visible_to_operators_and_only_its_recipient(self):
        run = create_storm_hotel_run(person_count=20, seed=20261243, provider="scripted")
        task = add_kitchen_work_fixture(run)
        freeze_decisions(run, person_codes=["staff-head-chef"])
        head_chef = run.people.get(job_code="head_chef")
        recipient = run.people.filter(job_code="cook", supervisor=head_chef).order_by("code").first()
        other_cook = run.people.filter(job_code="cook").exclude(pk=recipient.pk).first()
        expiry = run.simulation_time + 600
        due_event = WorldEvent.objects.create(
            run=run, sequence=run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=run.simulation_time, kind=StaffWorkEventName.AVAILABLE.value,
            actors=[recipient.code], location=task.target, payload={"task_id": task.code},
        )
        task.causal_event = due_event
        task.save(update_fields=["causal_event"])
        offer_decision = run.boundaries.order_by("sequence").first().decisions.get(person=head_chef)
        event = WorldEvent.objects.create(
            run=run, sequence=due_event.sequence + 1,
            simulation_time=run.simulation_time,
            kind=StaffWorkEventName.OFFER_CREATED.value, actors=[head_chef.code, recipient.code],
            location=task.target, causal_event_sequence=due_event.sequence,
            causal_decision=offer_decision,
            payload={"task_id": task.code, "offered_to": recipient.code},
        )
        task.status = StaffTask.Status.OFFERED
        task.offered_by = head_chef
        task.offered_to = recipient
        task.offer_expires_at = expiry
        task.causal_event = event
        task.save(update_fields=["status", "offered_by", "offered_to", "offer_expires_at", "causal_event"])

        run_detail = self.client.get(reverse("run-detail", args=[run.pk])).json()
        projected_people = {person["id"]: person for person in run_detail["people"]}
        offer = next(item for item in run_detail["staff_tasks"] if item["id"] == task.code)

        self.assertEqual(offer["status"], StaffTask.Status.OFFERED)
        self.assertEqual(offer["offered_by_id"], head_chef.code)
        self.assertEqual(offer["offered_by_name"], head_chef.name)
        self.assertEqual(offer["offered_to_id"], recipient.code)
        self.assertEqual(offer["offered_to_name"], recipient.name)
        self.assertEqual(offer["offer_expires_at"], expiry)
        self.assertEqual(projected_people[recipient.code]["staff_task_offers"][0]["id"], task.code)
        self.assertEqual(projected_people[other_cook.code]["staff_task_offers"], [])

        recipient_detail = self.client.get(
            reverse("person-detail", args=[run.pk, recipient.code]),
        ).json()
        other_detail = self.client.get(
            reverse("person-detail", args=[run.pk, other_cook.code]),
        ).json()
        self.assertEqual(recipient_detail["staff_task_offers"][0]["id"], task.code)
        offer_events = [item for item in recipient_detail["events"]
                        if item["kind"] == StaffWorkEventName.OFFER_CREATED.value]
        self.assertEqual(len(offer_events), 1)
        self.assertTrue(offer_events[0]["is_staff_task_offer_event"])
        self.assertEqual(offer_events[0]["causal_event_sequence"], event.causal_event_sequence)
        self.assertEqual(event.causal_decision_id, offer_decision.pk)
        self.assertEqual(offer_events[0]["causal_decision_id"], offer_decision.pk)
        self.assertFalse(any(item["kind"] in {
            StaffWorkEventName.OFFER_CREATED.value,
            StaffWorkEventName.OFFER_ACCEPTED.value,
            StaffWorkEventName.OFFER_DECLINED.value,
            StaffWorkEventName.OFFER_EXPIRED.value,
        } for item in other_detail["events"]))
        self.assertFalse(any(item["is_staff_task_offer_event"] for item in other_detail["events"]))
        self.assertEqual(other_detail["staff_task_offers"], [])

    def test_category_staff_work_offer_projection_preserves_payload_and_recipient_scope(self):
        run = create_storm_hotel_run(person_count=20, seed=20261243, provider="scripted")
        manager = run.people.get(code="staff-manager")
        recipient = run.people.get(code="staff-housekeeping")
        other_staff = run.people.get(code="staff-cook-1")
        rooms = list(run.locations.filter(party_code__gt="").order_by("code")[:2])
        tasks = [StaffTask.objects.create(
            run=run, code=f"room-cleaning:payload-{index}",
            template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status=StaffTask.Status.AVAILABLE, target=room,
            available_at=run.simulation_time, expires_at=run.simulation_time + 3_600,
        ) for index, room in enumerate(rooms, start=1)]
        expiry = run.simulation_time + 600
        offer = StaffWorkOffer.objects.create(
            run=run, code="room-work:payload-fixture",
            template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            offered_by=manager, offered_to=recipient,
            candidate_task_codes=[task.code for task in tasks],
            created_at=run.simulation_time, expires_at=expiry,
            status=StaffWorkOfferStatusName.PENDING.value,
            active_key="room-work:payload-fixture-active",
        )

        run_detail = self.client.get(reverse("run-detail", args=[run.pk])).json()
        people = {person["id"]: person for person in run_detail["people"]}
        run_offer = next(item for item in people[recipient.code]["staff_task_offers"]
                         if item["id"] == offer.code)
        expected_offer = {
            "id": offer.code,
            "template_code": StaffWorkName.GUEST_ROOM_CLEANING.value,
            "meaning": "Clean this guest room.",
            "status": "offered",
            "target_id": None,
            "target": None,
            "category_offer": True,
            "candidate_count": 2,
            "offered_by_id": manager.code,
            "offered_by_name": manager.name,
            "offered_to_id": recipient.code,
            "offered_to_name": recipient.name,
            "offer_expires_at": expiry,
            "available_at": run.simulation_time,
            "expires_at": expiry,
        }
        self.assertEqual(run_offer, expected_offer)
        self.assertFalse(any(item["id"] == offer.code
                             for item in people[other_staff.code]["staff_task_offers"]))

        recipient_detail = self.client.get(
            reverse("person-detail", args=[run.pk, recipient.code]),
        ).json()
        other_detail = self.client.get(
            reverse("person-detail", args=[run.pk, other_staff.code]),
        ).json()
        self.assertIn(expected_offer, recipient_detail["staff_task_offers"])
        self.assertFalse(any(item["id"] == offer.code for item in other_detail["staff_task_offers"]))

    def test_create_run_rejects_population_that_cannot_include_one_guest(self):
        response = self.client.post(
            reverse("run-list"),
            data=json.dumps({"provider": "scripted", "person_count": 11, "seed": 22}),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("between 12 and 112", response.json()["message"])
        self.assertEqual(Run.objects.count(), 0)

    def test_run_creation_keeps_hotel_variants_explicit_and_defaults_to_ordinary_hotel(self):
        ordinary = self.client.post(
            reverse("run-list"), data=json.dumps({"provider": "scripted", "seed": 2201}),
            content_type="application/json",
        )
        prototype = self.client.post(
            reverse("run-list"), data=json.dumps({"provider": "scripted", "seed": 2202,
                                                   "scenario": "injected_breakfast_report"}),
            content_type="application/json",
        )

        self.assertEqual(ordinary.status_code, 201)
        self.assertEqual(prototype.status_code, 201)
        self.assertEqual(ordinary.json()["scenario"], "storm_hotel")
        self.assertEqual(prototype.json()["scenario"], "injected_breakfast_report")
        self.assertEqual(Run.objects.get(pk=ordinary.json()["id"]).scenario, "storm_hotel")
        self.assertEqual(Run.objects.get(pk=prototype.json()["id"]).scenario,
                         "injected_breakfast_report")

    def test_time_sharing_opt_in_is_snapshotted_and_visible_only_when_requested(self):
        response = self.client.post(
            reverse("run-list"),
            data=json.dumps({"provider": "scripted", "seed": 2205,
                             "scenario": "management_coverage_control",
                             "person_count": 112, "staff_room_count": 6,
                             "staff_room_time_sharing_enabled": True}),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 201, response.json())
        run = Run.objects.get(pk=response.json()["id"])
        self.assertIs(run.staff_room_time_sharing_enabled, True)
        self.assertEqual(run.staff_sleeping_places.count(), 12)
        self.assertIs(response.json()["staff_room_time_sharing_enabled"], True)
        self.assertIs(self.client.get(reverse("run-detail", args=[run.pk])).json()
                      ["staff_room_time_sharing_enabled"], True)
        listed = self.client.get(reverse("run-list")).json()["runs"]
        self.assertIs(listed[0]["staff_room_time_sharing_enabled"], True)

        ordinary = self.client.post(
            reverse("run-list"), data=json.dumps({"provider": "scripted", "seed": 2206}),
            content_type="application/json",
        )
        self.assertEqual(ordinary.status_code, 201, ordinary.json())
        self.assertIs(ordinary.json()["staff_room_time_sharing_enabled"], False)

    def test_time_sharing_rejects_non_boolean_and_unsupported_scenarios(self):
        for supplied in (1, "true", None):
            response = self.client.post(
                reverse("run-list"), data=json.dumps({"provider": "scripted",
                    "staff_room_time_sharing_enabled": supplied}), content_type="application/json",
            )
            self.assertEqual(response.status_code, 400)
            self.assertIn("must be a boolean", response.json()["message"])

        response = self.client.post(
            reverse("run-list"), data=json.dumps({"provider": "scripted",
                "staff_room_time_sharing_enabled": True, "staff_room_count": 6}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("management coverage scenario", response.json()["message"])

    def test_run_creation_persists_custom_meal_and_cook_break_schedule(self):
        schedule = {
            "meal_windows": {"dinner": {"start_seconds": 20 * 3_600,
                                         "end_seconds": 22 * 3_600}},
            "staff_breaks": {
                "overnight_cook_early": {"start_seconds": 22 * 3_600,
                                          "end_seconds": 23 * 3_600},
                "overnight_cook_late": {"start_seconds": 23 * 3_600,
                                         "end_seconds": 24 * 3_600},
            },
        }

        response = self.client.post(
            reverse("run-list"),
            data=json.dumps({"provider": "scripted", "seed": 2203, "schedule": schedule,
                             "observation_end_seconds": 23 * 3_600,
                             "staff_room_offer_response_seconds": 240}),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 201, response.json())
        run = Run.objects.get(pk=response.json()["id"])
        self.assertEqual(run.schedule["meal_windows"]["dinner"], schedule["meal_windows"]["dinner"])
        self.assertEqual(run.schedule["staff_breaks"]["overnight_cook_late"],
                         schedule["staff_breaks"]["overnight_cook_late"])
        self.assertEqual(run.staff_room_offer_response_seconds, 240)
        self.assertEqual(response.json()["staff_room_offer_response_seconds"], 240)
        self.assertEqual(self.client.get(reverse("run-detail", args=[run.pk])).json()
                         ["staff_room_offer_response_seconds"], 240)
        listed = self.client.get(reverse("run-list")).json()["runs"]
        self.assertEqual(listed[0]["staff_room_offer_response_seconds"], 240)
        self.assertEqual(run.observation_end_seconds, 23 * 3_600)
        self.assertEqual(response.json()["schedule"], run.schedule)
        self.assertEqual(run.events.filter(kind="observation_window_started").count(), 1)
        packet = response.json()["pending_decisions"][0]["packet"]
        self.assertEqual(packet["meal_service_windows"]["dinner"]["start_seconds"], 20 * 3_600)
        self.assertEqual(packet["meal_service_windows"]["dinner"]["end_seconds"], 22 * 3_600)

    def test_run_creation_rejects_invalid_offer_response_duration(self):
        for value in (0, -1, True, 1.5):
            with self.subTest(value=value):
                response = self.client.post(
                    reverse("run-list"),
                    data=json.dumps({"provider": "scripted",
                                     "staff_room_offer_response_seconds": value}),
                    content_type="application/json",
                )
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()["error"], "invalid_request")

    def test_ended_observation_requires_an_explicit_continuation_boundary(self):
        created = self.client.post(
            reverse("run-list"),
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

        missing = self.client.post(reverse("run-resume", args=[run.pk]), data="{}",
                                   content_type="application/json",
                                   HTTP_IDEMPOTENCY_KEY="resume-missing-window-end")
        self.assertEqual(missing.status_code, 409)
        self.assertEqual(missing.json()["error"], "observation_window_ended")
        run.refresh_from_db()
        self.assertEqual(run.status, Run.Status.PAUSED)

        continued = self.execute_runtime_command(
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

    def test_run_creation_rejects_unknown_scenario_before_persisting(self):
        response = self.client.post(
            reverse("run-list"), data=json.dumps({"provider": "scripted", "scenario": "outbreak"}),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("supported storm-hotel variants", response.json()["message"])
        self.assertEqual(Run.objects.count(), 0)

    def test_ordinary_hotel_does_not_inject_shortage_or_create_notice_task(self):
        run = create_storm_hotel_run(person_count=12, seed=2206, provider="scripted")
        run.simulation_time = INJECTED_BREAKFAST_REPORT_AT
        run.save(update_fields=["simulation_time"])

        advance_run(run)

        self.assertFalse(run.events.filter(
            kind=ScenarioEventName.HEAD_CHEF_REPORTED_FOOD_STOCKOUT.value,
        ).exists())
        self.assertFalse(run.staff_tasks.filter(
            template_code=StaffWorkName.GUEST_NOTICE_POSTING.value,
        ).exists())

    def test_ordinary_hotel_does_not_offer_breakfast_notice_reading(self):
        run = create_storm_hotel_run(person_count=12, seed=2207, provider="scripted")
        guest = run.people.get(code="guest-001")
        guest.location = run.locations.get(code="reception")
        guest.hunger = 0.9
        guest.save(update_fields=["location", "hunger"])

        boundary = freeze_decisions(run, person_codes=[guest.code])

        options = boundary.decisions.get(person=guest).packet["options"]
        self.assertFalse(any(option["kind"] == "notice_read" for option in options))
        self.assertNotIn("read", run.locations.get(code="reception").activities)

    def test_successful_notice_read_reaches_owner_typed_packet_projection(self):
        run, guest, notice, _, _, result, completed_at = guest_notice_read_fixture(
            seed=2301, notice_text="Breakfast is unavailable until further notice.",
        )
        interpreted = NoticeInterpretationResult(
            best_understanding="Breakfast is not currently available.", uncertainty=0.15,
            provider="ollama", model="qwen3.5:4b", prompt="wording only", fallback_reason="",
            attempts=(NoticeGenerationAttempt(provider="ollama", model="qwen3.5:4b",
                                              status="success", text='{"best_understanding":"..."}'),),
        )
        with patch("world.services.advance_to_next_boundary", return_value=result), \
                patch("world.services.interpret_notice", return_value=interpreted):
            advance_run(run)

        read_event = WorldEvent.objects.get(run=run, kind=NoticeEventName.READ.value,
                                            payload__reader_code=guest.code)
        packet = run.boundaries.order_by("-sequence").first().decisions.get(person=guest).packet
        self.assertEqual(packet.get("notice_interpretations"), {
            "beliefs": [{
                "notice_event_sequence": notice.sequence,
                "read_event_sequence": read_event.sequence,
                "best_understanding": "Breakfast is not currently available.",
                "uncertainty": 0.15,
                "learned_at": completed_at,
                "effective_at": completed_at,
            }],
            "has_older_interpretations": False,
        })

    def test_guest_reads_board_and_learns_only_interpreted_posted_wording(self):
        run, guest, notice, decision, activity, result, completed_at = guest_notice_read_fixture(
            seed=2281, notice_text="Breakfast is unavailable until further notice.",
        )
        self.assertNotIn("Breakfast is unavailable", json.dumps(decision.packet))
        interpreted = NoticeInterpretationResult(
            best_understanding="Breakfast is not currently available.", uncertainty=0.15,
            provider="ollama", model="qwen3.5:4b", prompt="wording only", fallback_reason="",
            attempts=(NoticeGenerationAttempt(provider="ollama", model="qwen3.5:4b",
                                              status="success", text='{"best_understanding":"..."}'),),
        )
        with patch("world.services.advance_to_next_boundary", return_value=result), \
                patch("world.services.interpret_notice", return_value=interpreted) as interpret:
            advance_run(run)

        interpret.assert_called_once_with(
            notice.payload["text"],
            [decision.packet["meal_service_windows"]["breakfast"]["meaning"]],
        )
        read_event = run.events.get(kind=NoticeEventName.READ.value)
        self.assertEqual(read_event.payload["notice_event_sequence"], notice.sequence)
        self.assertNotIn("text", read_event.payload)
        self.assertNotIn("interpretation", read_event.payload)
        self.assertNotIn("failure", read_event.payload)
        self.assertEqual(read_event.causal_event_sequence,
                         run.events.get(kind=ActivityEventName.COMPLETED.value,
                                        payload__activity_id=activity.pk).sequence)
        evidence = Evidence.objects.get(run=run, owner=guest, event=read_event,
                                        predicate="notice_interpretation")
        self.assertEqual(evidence.value["best_understanding"],
                         "Breakfast is not currently available.")
        self.assertEqual(evidence.value["uncertainty"], 0.15)
        self.assertEqual(Evidence.objects.filter(run=run, owner=guest,
                                                 predicate="notice_interpretation").count(), 1)
        current_boundary = run.boundaries.order_by("-sequence").first()
        self.assertFalse(any(option["kind"] == "notice_read"
                             for option in current_boundary.decisions.get(person=guest).packet["options"]))

    def test_overlapping_advance_reuses_claimed_notice_interpretation(self):
        run, guest, notice, decision, activity, result, _ = guest_notice_read_fixture(
            seed=2289, notice_text="Breakfast is unavailable until further notice.",
        )
        nested_errors = []
        advance_errors = []
        nested_advance_attempted = False
        interpretation = NoticeInterpretationResult(
            best_understanding="Breakfast is not currently available.", uncertainty=0.15,
            provider="ollama", model="qwen3.5:4b", prompt="wording only", fallback_reason="",
            attempts=(NoticeGenerationAttempt(provider="ollama", model="qwen3.5:4b",
                                              status="success", text='{"best_understanding":"..."}'),),
        )

        def provider_response(*_args):
            nonlocal nested_advance_attempted
            if not nested_advance_attempted:
                nested_advance_attempted = True
                try:
                    advance_run(run)
                except DecisionError as error:
                    nested_errors.append(error.code)
            return interpretation

        with patch("world.services.advance_to_next_boundary", return_value=result), \
                patch("world.services.interpret_notice", side_effect=provider_response) as interpret:
            try:
                advance_run(run)
            except DecisionError as error:
                advance_errors.append(error.code)

        interpret.assert_called_once()
        self.assertEqual(advance_errors, [])
        self.assertEqual(nested_errors, ["advance_provider_work_in_progress"])
        work = AdvanceProviderWork.objects.get(run=run)
        self.assertEqual(work.status, AdvanceProviderWork.Status.COMPLETED)
        self.assertEqual(run.events.filter(kind=NoticeEventName.READ.value,
                                           payload__reader_code=guest.code).count(), 1)
        self.assertEqual(Evidence.objects.filter(run=run, owner=guest,
                                                 predicate="notice_interpretation").count(), 1)

    def test_completed_provider_work_is_reused_after_restart_before_apply(self):
        run, guest, notice, decision, _, result, _ = guest_notice_read_fixture(
            seed=2290, notice_text="Breakfast is unavailable until further notice.",
        )
        run.refresh_from_db()
        cached_result = json.loads(json.dumps(result))
        cached_result["events"][0]["notice_read_result"] = {
            "reader_code": guest.code,
            "notice_event_sequence": notice.sequence,
            "text": notice.payload["text"],
            "interpretation": {
                "best_understanding": "Breakfast is not currently available.",
                "uncertainty": 0.15, "provider": "ollama", "model": "qwen3.5:4b",
                "prompt": "wording only", "fallback_reason": "", "attempts": [],
            },
            "failure": None,
        }
        AdvanceProviderWork.objects.create(
            run=run, source_revision=run.revision,
            status=AdvanceProviderWork.Status.COMPLETED, result=cached_result,
        )

        run.provider_attempt_contract_version = 1
        run.save(update_fields=["provider_attempt_contract_version"])
        owner_id = uuid4()
        generation = acquire_run_lease(run.pk, owner_id, lease_seconds=300)
        work = AdvanceProviderWork.objects.get(run=run, source_revision=run.revision)
        invocation = ProviderInvocation.objects.create(
            run=run, advance_provider_work=work, source_revision=run.revision,
            ordinal=1, owner_generation=generation, claim_token=str(uuid4()),
            requested_provider="language", status=ProviderInvocation.Status.COMPLETED,
            result_persisted=True, resolution_code="provider_submissions_recorded",
            completed_at=timezone.now(),
        )
        ProviderSubmission.objects.create(
            invocation=invocation, ordinal=1, task=ProviderSubmission.Task.NOTICE_INTERPRETATION,
            provider=ProviderSubmission.Provider.OLLAMA, model_code="notice_local_qwen3_v1",
            status=ProviderSubmission.Status.ANSWERED, completed_at=timezone.now(),
        )

        with patch("world.services.advance_to_next_boundary", return_value=result), \
                patch("world.services.interpret_notice") as interpret:
            advance_run(run, owner_id=owner_id, fencing_generation=generation)

        interpret.assert_not_called()
        self.assertEqual(run.events.filter(kind=NoticeEventName.READ.value,
                                           payload__reader_code=guest.code).count(), 1)
        evidence = Evidence.objects.get(run=run, owner=guest, predicate="notice_interpretation")
        self.assertEqual(evidence.value["best_understanding"],
                         "Breakfast is not currently available.")

    def test_empty_board_has_no_read_option_or_read_event(self):
        run, guest, notice, _, _, result, _ = guest_notice_read_fixture(seed=2282, notice_text=None)
        self.assertIsNone(notice)

        boundary = run.boundaries.order_by("-sequence").first()
        self.assertFalse(any(option["kind"] == "notice_read"
                             for option in boundary.decisions.get(person=guest).packet["options"]))
        self.assertFalse(run.events.filter(kind=NoticeEventName.READ.value,
                                           payload__reader_code=guest.code).exists())
        self.assertFalse(Evidence.objects.filter(run=run, owner=guest,
                                                 predicate="notice_interpretation").exists())

    def test_read_at_same_boundary_as_post_sees_pre_boundary_board_state(self):
        run, guest, notice, decision, _, result, _ = guest_notice_read_fixture(
            seed=2284, notice_text="The frozen notice remains the selected source.",
        )
        later_notice = WorldEvent.objects.create(
            run=run, sequence=run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=run.simulation_time,
            kind=NoticeEventName.POSTED.value, actors=["staff-manager"],
            location=run.locations.get(code="reception"),
            payload={"board_id": "reception-information-board", "audience": "guests",
                     "notice_id": "later-notice", "text": "A newer notice."},
        )
        result["events"].append({
            "kind": StaffWorkEventName.COMPLETED.value,
            "time": result["simulation_time"], "person_id": "staff-manager",
            "task_id": "notice:simultaneous-post", "notice_result": {"text": "Breakfast is closed."},
        })

        with patch("world.services.interpret_notice", return_value=NoticeInterpretationResult(
                best_understanding="The frozen notice remains the selected source.", uncertainty=0.1,
                provider="fake", model="test", prompt="", fallback_reason="", attempts=())) as interpret:
            _prepare_completed_notice_interpretations(run, result)

        breakfast_meaning = decision.packet["meal_service_windows"]["breakfast"]["meaning"]
        interpret.assert_called_once_with(
            "The frozen notice remains the selected source.", [breakfast_meaning],
        )
        read = result["events"][0]["notice_read_result"]
        self.assertEqual(read["notice_event_sequence"], notice.sequence)
        self.assertEqual(read["text"], "The frozen notice remains the selected source.")
        self.assertGreater(later_notice.sequence, notice.sequence)

    def test_reception_notice_read_activity_completes_in_the_real_engine(self):
        run, guest, _, _, activity, _, _ = guest_notice_read_fixture(
            seed=2285, notice_text="Breakfast is unavailable.",
        )
        state = _snapshot(run)
        for _ in range(10):
            state = advance_to_next_boundary(state)
            activity_state = next(item for item in state["activities"] if item["id"] == activity.pk)
            if activity_state["status"] in (Activity.Status.COMPLETE, Activity.Status.FAILED):
                break

        self.assertEqual(activity_state["status"], Activity.Status.COMPLETE)
        self.assertTrue(any(event.get("activity_id") == activity.pk
                            and event["kind"] == ActivityEventName.COMPLETED.value
                            for event in state["events"]))

    def test_guest_with_owner_scoped_failed_meal_experience_can_choose_board_read(self):
        run = create_storm_hotel_run(person_count=12, seed=2286, provider="scripted",
                                     scenario=INJECTED_BREAKFAST_REPORT_SCENARIO)
        guest = run.people.get(code="guest-001")
        guest.location = run.locations.get(code="reception")
        guest.hunger = 0.0
        guest.intention = ""
        guest.save(update_fields=["location", "hunger", "intention"])
        failed_attempt = WorldEvent.objects.create(
            run=run, sequence=run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=run.simulation_time, kind=ActivityEventName.FAILED.value,
            actors=[guest.code], location=run.locations.get(code="restaurant"),
            payload={"activity_code": ActivityName.EAT.value,
                     "reason_code": "meal_service_unavailable"},
        )
        Evidence.objects.create(
            run=run, owner=guest, event=failed_attempt, subject_kind="event",
            subject_code=f"activity:{failed_attempt.sequence}",
            predicate=EvidencePredicate.ACTIVITY_OUTCOME.value,
            value={"activity_code": ActivityName.EAT.value, "outcome": "failed",
                   "reason_code": "meal_service_unavailable"},
            kind=EvidenceKind.OBSERVED.value, source="test_guest_experience",
            learned_at=run.simulation_time, effective_at=run.simulation_time,
        )
        posted_notice = WorldEvent.objects.create(
            run=run, sequence=failed_attempt.sequence + 1,
            simulation_time=run.simulation_time, kind=NoticeEventName.POSTED.value,
            actors=["staff-manager"], location=run.locations.get(code="reception"),
            payload={"board_id": "reception-information-board", "audience": "guests",
                     "notice_id": "meal-service-status", "text": "Breakfast service is unavailable."},
        )

        _, guest_decision = action_decision_for_intention(
            run, guest, IntentionName.HANDLE_NOTICE.value,
        )
        guest_options = guest_decision.packet["options"]

        reads = [option for option in guest_options if option["kind"] == "notice_read"]
        self.assertEqual(len(reads), 1)
        self.assertEqual(reads[0]["posted_event_sequence"], posted_notice.sequence)
        self.assertEqual(reads[0]["reason_code"], "service_cause_or_reopening_uncertain")

    def test_guest_without_reception_board_knowledge_cannot_choose_to_read_it(self):
        run = create_storm_hotel_run(person_count=12, seed=2288, provider="scripted")
        guest = run.people.get(code="guest-001")
        guest.hunger = 0.9
        guest.known_location_codes = [code for code in guest.known_location_codes
                                      if code != "reception"]
        guest.save(update_fields=["hunger", "known_location_codes"])
        WorldEvent.objects.create(
            run=run, sequence=run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=run.simulation_time, kind=NoticeEventName.POSTED.value,
            actors=["staff-manager"], location=run.locations.get(code="reception"),
            payload={"board_id": "reception-information-board", "audience": "guests",
                     "notice_id": "known-board-only", "text": "Breakfast is unavailable."},
        )

        boundary = freeze_decisions(run, person_codes=[guest.code])

        self.assertFalse(any(option["kind"] == "notice_read"
                             for option in boundary.decisions.get(person=guest).packet["options"]))

    def test_manager_can_meet_grounded_need_then_reconsider_available_notice_task(self):
        run = create_storm_hotel_run(person_count=12, seed=2287, provider="scripted",
                                     scenario=INJECTED_BREAKFAST_REPORT_SCENARIO)
        run.simulation_time = INJECTED_BREAKFAST_REPORT_AT
        run.save(update_fields=["simulation_time"])
        manager = run.people.get(code="staff-manager")
        manager.location = run.locations.get(code="lounge")
        manager.thirst = 0.9
        manager.intention = ""
        manager.save(update_fields=["location", "thirst", "intention"])
        restaurant = run.locations.get(code="restaurant")
        closure = WorldEvent.objects.create(
            run=run, sequence=run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=INJECTED_BREAKFAST_STOCKOUT_AT,
            kind=ScenarioEventName.RESTAURANT_MEAL_SERVICE_CLOSED.value,
            location=restaurant, payload={"effective_at": INJECTED_BREAKFAST_STOCKOUT_AT},
        )
        report = WorldEvent.objects.create(
            run=run, sequence=closure.sequence + 1, simulation_time=INJECTED_BREAKFAST_REPORT_AT,
            kind=ScenarioEventName.HEAD_CHEF_REPORTED_FOOD_STOCKOUT.value,
            actors=["staff-head-chef", manager.code], location=run.locations.get(code="manager-office"),
            causal_event_sequence=closure.sequence,
            payload={"claims": {"restaurant_meal_service_unavailable": True,
                                "head_chef_reported_food_shortage": True,
                                "reopening_time_unknown": True}},
        )
        Evidence.objects.create(
            run=run, owner=manager, event=report, subject_kind="world", subject_code="restaurant",
            predicate="restaurant_meal_service_report",
            value=report.payload["claims"], kind=EvidenceKind.REPORTED.value,
            source="head_chef_report", learned_at=INJECTED_BREAKFAST_REPORT_AT,
            effective_at=INJECTED_BREAKFAST_STOCKOUT_AT,
        )
        task = StaffTask.objects.create(
            run=run, code="notice:defer-for-water", template_code=StaffWorkName.GUEST_NOTICE_POSTING.value,
            status=StaffTask.Status.AVAILABLE, target=run.locations.get(code="reception"),
            available_at=INJECTED_BREAKFAST_REPORT_AT,
            expires_at=INJECTED_BREAKFAST_REPORT_AT + 3_600, causal_event=report,
        )

        first_boundary, first_decision = action_decision_for_intention(
            run, manager, IntentionName.GET_WATER.value,
        )
        water = next(option for option in first_decision.packet["options"]
                     if option.get("activity_code") == ActivityName.DRINK_WATER.value)
        first_decision.answer = {"option_id": water["id"]}
        first_decision.status = DecisionRequest.Status.ANSWERED
        first_decision.save(update_fields=["answer", "status"])
        self.assertTrue(resolve_decisions(run)["applied"])

        task.refresh_from_db()
        self.assertEqual(task.status, StaffTask.Status.AVAILABLE)
        advance_run(run)
        resumed_boundary, resumed_decision = action_decision_for_intention(
            run, manager, IntentionName.DO_WORK.value,
        )
        resumed_options = resumed_decision.packet["options"]

        self.assertTrue(any(option.get("task_id") == task.code
                            and option.get("action") == "accept"
                            and option.get("kind") == "task"
                            for option in resumed_options),
                        msg=f"expected task action for {task.code}; options={resumed_options}")
        task.refresh_from_db()
        self.assertEqual(task.status, StaffTask.Status.AVAILABLE)

    def test_failed_notice_interpretation_preserves_read_without_guessing_knowledge(self):
        run, guest, notice, _, _, result, _ = guest_notice_read_fixture(
            seed=2283, notice_text="Breakfast service is unavailable.",
        )
        failure = NoticeGenerationError(
            prompt="raw wording plus reader facts", fallback_reason="local_invalid_json",
            attempts=(NoticeGenerationAttempt(provider="ollama", model="qwen3.5:4b",
                                              status="invalid", error_code="invalid_interpretation_json"),
                      NoticeGenerationAttempt(provider="openrouter", model="qwen/qwen3.5-9b",
                                              status="failed", error_code="provider_error")),
        )

        with patch("world.services.advance_to_next_boundary", return_value=result), \
                patch("world.services.interpret_notice", side_effect=failure):
            advance_run(run)

        read_event = run.events.get(kind=NoticeEventName.READ.value)
        self.assertEqual(read_event.payload["notice_event_sequence"], notice.sequence)
        self.assertNotIn("text", read_event.payload)
        self.assertNotIn("interpretation", read_event.payload)
        self.assertNotIn("failure", read_event.payload)
        self.assertFalse(Evidence.objects.filter(run=run, owner=guest,
                                                 predicate="notice_interpretation").exists())

    def test_ambiguous_notice_interpretation_fails_boundary_work_for_operator_recovery(self):
        run, _guest, _notice, _, _, result, _ = guest_notice_read_fixture(
            seed=2284, notice_text="Breakfast service is unavailable.",
        )
        failure = NoticeGenerationError(
            prompt="reader text and context", fallback_reason="hosted_ambiguous_delivery",
            attempts=(NoticeGenerationAttempt(provider="openrouter", model="qwen/qwen3.5-9b",
                                              status="failed", error_code="provider_error"),),
            ambiguous=True,
        )
        activity = Activity.objects.get(run=run, activity_code=ActivityName.READ.value)
        result["events"] = [{
            "kind": ActivityEventName.COMPLETED.value,
            "activity_id": activity.pk,
            "person_id": activity.person.code,
            "time": run.simulation_time + 60,
        }]
        self.assertTrue(_advance_has_notice_provider_work(run, result))
        run.refresh_from_db()
        source_revision = run.revision

        with patch("world.services.advance_to_next_boundary", return_value=result), \
                patch("world.services.interpret_notice", side_effect=failure), \
                patch("world.services._selected_intentions_requiring_action", return_value={}):
            with self.assertRaises(NoticeGenerationError):
                advance_run(run)

        work = AdvanceProviderWork.objects.get(run=run, source_revision=source_revision)
        self.assertEqual(work.status, AdvanceProviderWork.Status.FAILED)
        self.assertEqual(Run.objects.get(pk=run.pk).revision, source_revision)

    def test_hidden_breakfast_outage_does_not_change_guest_options_or_knowledge(self):
        ordinary = create_storm_hotel_run(
            person_count=12, seed=2203, provider="scripted",
            scenario=INJECTED_BREAKFAST_REPORT_SCENARIO,
        )
        outage = create_storm_hotel_run(
            person_count=12, seed=2203, provider="scripted",
            scenario=INJECTED_BREAKFAST_REPORT_SCENARIO,
        )
        simulation_time = INJECTED_BREAKFAST_STOCKOUT_AT + 5 * 60
        ordinary.simulation_time = simulation_time
        outage.simulation_time = simulation_time
        ordinary.save(update_fields=["simulation_time"])
        outage.save(update_fields=["simulation_time"])
        outage.events.create(
            sequence=outage.events.order_by("-sequence").first().sequence + 1,
            simulation_time=INJECTED_BREAKFAST_STOCKOUT_AT,
            kind=ScenarioEventName.RESTAURANT_MEAL_SERVICE_CLOSED.value,
            actors=[], location=outage.locations.get(code="restaurant"),
            payload={"service_code": "restaurant_guest_meals", "effective_at": INJECTED_BREAKFAST_STOCKOUT_AT},
        )
        ordinary_guest = ordinary.people.get(code="guest-001")
        outage_guest = outage.people.get(code="guest-001")
        ordinary_guest.hunger = outage_guest.hunger = 0.9
        ordinary_guest.save(update_fields=["hunger"])
        outage_guest.save(update_fields=["hunger"])

        ordinary_decision = freeze_decisions(ordinary, person_codes=[ordinary_guest.code]).decisions.get(
            person=ordinary_guest)
        outage_decision = freeze_decisions(outage, person_codes=[outage_guest.code]).decisions.get(
            person=outage_guest)

        self.assertEqual(ordinary_decision.packet["options"], outage_decision.packet["options"])
        self.assertEqual(ordinary_decision.packet["known_evidence"], outage_decision.packet["known_evidence"])
        self.assertTrue(any(option.get("kind") == "intention"
                            and option.get("intention_code") == IntentionName.OBTAIN_FOOD.value
                            for option in outage_decision.packet["options"]))
        self.assertNotIn(ScenarioEventName.RESTAURANT_MEAL_SERVICE_CLOSED.value,
                         json.dumps(outage_decision.packet))

    def test_actual_guest_outage_attempt_fails_without_order_and_teaches_only_that_guest(self):
        run = create_storm_hotel_run(
            person_count=13, seed=2204, provider="scripted",
            scenario=INJECTED_BREAKFAST_REPORT_SCENARIO,
        )
        run.simulation_time = INJECTED_BREAKFAST_STOCKOUT_AT + 5 * 60
        run.save(update_fields=["simulation_time"])
        guest = run.people.get(code="guest-001")
        other_guest = run.people.get(code="guest-002")
        restaurant = run.locations.get(code="restaurant")
        guest.location = restaurant
        guest.save(update_fields=["location"])
        activity = Activity.objects.create(
            run=run, person=guest, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.EAT.value, status=Activity.Status.RUNNING,
            origin=restaurant, target=restaurant, route=[], route_index=0,
            stage=ActivityStageName.SERVICE.value,
            created_sequence=run.activities.count() + 1,
            started_at=run.simulation_time, due_at=run.simulation_time + 600,
            duration_seconds=600, remaining_seconds=600,
            service_window_code=MealWindowName.BREAKFAST.value, open_token=guest.code,
        )
        WorldEvent.objects.create(
            run=run, sequence=run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=INJECTED_BREAKFAST_STOCKOUT_AT,
            kind=ScenarioEventName.RESTAURANT_MEAL_SERVICE_CLOSED.value,
            location=restaurant,
            payload={"service_code": "restaurant_guest_meals", "effective_at": INJECTED_BREAKFAST_STOCKOUT_AT},
        )

        advance_run(run)

        failed = WorldEvent.objects.get(run=run, kind=ActivityEventName.FAILED.value,
                                        payload__activity_id=activity.pk)
        owner_evidence = Evidence.objects.get(run=run, owner=guest, event=failed,
                                              predicate=EvidencePredicate.ACTIVITY_OUTCOME.value)
        self.assertEqual(owner_evidence.value["reason_code"], "meal_service_unavailable")
        self.assertNotIn("food", json.dumps(owner_evidence.value).casefold())
        self.assertNotIn("reopen", json.dumps(owner_evidence.value).casefold())
        self.assertFalse(Evidence.objects.filter(run=run, owner=other_guest, event=failed).exists())
        self.assertFalse(MealRequest.objects.filter(activity=activity).exists())
        self.assertFalse(run.events.filter(kind=MealServiceEventName.ORDER_PLACED.value,
                                           payload__activity_id=activity.pk).exists())

    def test_report_offers_current_notice_distribution_and_legacy_task_path_remains_usable(self):
        run = create_storm_hotel_run(
            person_count=12, seed=2205, provider="scripted",
            scenario=INJECTED_BREAKFAST_REPORT_SCENARIO,
        )
        # This test covers the injected outage-to-report path, not every
        # activity in the preceding day. Start just before the real scheduled
        # closure so the engine still persists the closure, linked chef report,
        # manager evidence, and claim offer in their natural order.
        run.simulation_time = INJECTED_BREAKFAST_STOCKOUT_AT - 60
        run.save(update_fields=["simulation_time"])
        freeze_decisions(run)

        # Advancing through the scenario can complete unrelated notice work
        # before the report boundary. Keep this test independent of local
        # models and hosted credentials; the targeted generation behavior is
        # asserted explicitly below.
        fixture_notice = NoticeGenerationResult(
            text="A deterministic fixture notice.", provider="fixture", model="fixture",
            prompt="fixture", fallback_reason="", attempts=(),
        )
        generation_patch = patch("world.services.generate_notice", return_value=fixture_notice)
        generation_patch.start()
        self.addCleanup(generation_patch.stop)
        distribution_patch = patch(
            "world.services.generate_notice_distribution",
            side_effect=lambda mode, assignments, **kwargs: {
                board_id: NoticeCompositionResult(
                    text=" ".join(
                        NOTICE_CLAIM_PHRASES[claim_id][next(iter(NOTICE_CLAIM_PHRASES[claim_id]))]
                        for claim_id in claim_ids
                    ),
                    phrase_ids=tuple(
                        next(iter(NOTICE_CLAIM_PHRASES[claim_id]))
                        for claim_id in claim_ids
                    ),
                    provider="fixture", model="fixture", prompt="fixture",
                    fallback_reason="", attempts=(),
                )
                for board_id, claim_ids in assignments
            },
        )
        distribution_patch.start()
        self.addCleanup(distribution_patch.stop)

        last_resolution_time = None
        same_time_resolution_count = 0
        for _ in range(500):
            run.refresh_from_db()
            if run.simulation_time >= INJECTED_BREAKFAST_REPORT_AT:
                break
            boundary = run.boundaries.order_by("-sequence").first()
            if boundary is not None and boundary.status not in (Boundary.Status.APPLIED, Boundary.Status.STALE):
                if run.simulation_time == last_resolution_time:
                    same_time_resolution_count += 1
                else:
                    last_resolution_time = run.simulation_time
                    same_time_resolution_count = 1
                if same_time_resolution_count > 25:
                    latest = run.boundaries.order_by("-sequence").first()
                    pending_context = {
                        "boundary": latest.sequence,
                        "status": latest.status,
                        "requests": list(latest.decisions.values("person__code", "status", "answer")),
                    }
                    self.fail(f"Report-path boundary did not advance after 25 resolutions: {pending_context}")
                resolved = resolve_decisions(run)
                self.assertTrue(resolved["applied"])
                run.refresh_from_db()
                boundary = run.boundaries.order_by("-sequence").first()
                if boundary is not None and boundary.status not in (Boundary.Status.APPLIED,
                                                                       Boundary.Status.STALE):
                    continue
            try:
                advance_run(run)
            except DecisionError as exc:
                latest = run.boundaries.order_by("-sequence").first()
                self.fail(
                    f"Report-path advance rejected at t={run.simulation_time}: {exc.code}; "
                    f"latest_boundary={None if latest is None else (latest.sequence, latest.status)}"
                )
            last_resolution_time = None
            same_time_resolution_count = 0
        else:
            self.fail("The real engine did not reach the injected next-day report boundary")

        self.assertEqual(run.simulation_time, INJECTED_BREAKFAST_REPORT_AT)
        shift_start = next(event for event in run.events.filter(kind="staff_shift_started")
                           if "staff-manager" in event.actors)
        report_event = run.events.get(kind=ScenarioEventName.HEAD_CHEF_REPORTED_FOOD_STOCKOUT.value)
        self.assertLess(shift_start.simulation_time, report_event.simulation_time)
        self.assertEqual(report_event.causal_event_sequence,
                         run.events.get(kind=ScenarioEventName.RESTAURANT_MEAL_SERVICE_CLOSED.value).sequence)
        manager = run.people.get(code="staff-manager")
        evidence = Evidence.objects.get(
            run=run, owner=manager, event=report_event,
            predicate="restaurant_meal_service_report",
        )
        self.assertEqual(evidence.kind, EvidenceKind.REPORTED.value)
        self.assertEqual(evidence.source, "head_chef_report")
        self.assertEqual(evidence.learned_at, INJECTED_BREAKFAST_REPORT_AT)
        self.assertEqual(evidence.effective_at, INJECTED_BREAKFAST_STOCKOUT_AT)
        self.assertEqual(evidence.value, report_event.payload["claims"])
        self.assertEqual(Evidence.objects.filter(event=report_event).count(), 1)

        report_boundary, manager_decision = action_decision_for_intention(
            run, manager, IntentionName.HANDLE_NOTICE.value,
        )
        self.assertIsNotNone(manager_decision,
                             "the report recipient should receive a notice-distribution decision")
        distribution_options = [option for option in manager_decision.packet["options"]
                                if option.get("kind") == "notice_distribution"]
        self.assertTrue(distribution_options)
        self.assertTrue(all(option["source_report_event_sequence"] == report_event.sequence
                            for option in distribution_options))
        self.assertTrue(any(
            any(assignment["board_id"] == "reception-information-board"
                for assignment in option["board_assignments"])
            for option in distribution_options
        ))
        self.assertFalse(any(
            option.get("kind") == "notice_distribution"
            for decision in report_boundary.decisions.exclude(person=manager)
            for option in decision.packet["options"]
        ))

        # The former report test assumed a demand-driven legacy StaffTask was
        # created automatically. Current code uses typed notice distributions;
        # seed a legacy task explicitly here to retain its separate lifecycle
        # and provider-failure coverage without asserting obsolete creation.
        report_boundary.status = Boundary.Status.STALE
        report_boundary.save(update_fields=["status"])
        task = StaffTask.objects.create(
            run=run, code="notice:legacy-compatibility", template_code=StaffWorkName.GUEST_NOTICE_POSTING.value,
            status=StaffTask.Status.AVAILABLE, target=run.locations.get(code="reception"),
            available_at=run.simulation_time, expires_at=run.simulation_time + 3_600,
            causal_event=report_event,
        )
        legacy_boundary = freeze_decisions(
            run, person_codes=[manager.code], decision_phase_enabled=False,
        )
        manager_decision = legacy_boundary.decisions.get(person=manager)
        notice_options = [option for option in manager_decision.packet["options"]
                          if option.get("task_code") == StaffWorkName.GUEST_NOTICE_POSTING.value
                          and option.get("action") == "accept"]
        self.assertEqual({option["communication_intent"] for option in notice_options},
                         {item.value for item in NoticeIntentName})
        self.assertEqual({option["task_id"] for option in notice_options}, {task.code})
        self.assertIn("restaurant_meal_service_report",
                      json.dumps(manager_decision.packet["known_evidence"]))

        chosen = next(option for option in notice_options
                      if option["communication_intent"] == NoticeIntentName.STATUS_AND_SOURCE.value)
        manager_decision.answer = {"option_id": chosen["id"]}
        manager_decision.status = DecisionRequest.Status.ANSWERED
        manager_decision.save(update_fields=["answer", "status"])
        _apply_boundary(manager_decision.boundary_id)

        task.refresh_from_db()
        self.assertEqual(task.status, StaffTask.Status.CLAIMED)
        self.assertEqual(task.owner_id, manager.pk)
        self.assertEqual(task.causal_event.payload["communication_intent"],
                         NoticeIntentName.STATUS_AND_SOURCE.value)
        self.assertEqual(task.causal_event.payload["claim_ids"], [
            "restaurant_meal_service_unavailable", "head_chef_reported_food_shortage",
        ])
        self.assertEqual(task.causal_event.causal_event_sequence, report_event.sequence)

        activity = task.activities.get(status=Activity.Status.RUNNING)
        base_result = {
            "simulation_time": run.simulation_time + 900,
            "staff_tasks": [{"id": task.code, "status": "complete", "owner_person_id": None,
                             "completed_at": run.simulation_time + 900}],
            "activities": [{"id": activity.pk, "status": "complete", "stage": "service",
                            "duration_seconds": activity.duration_seconds,
                            "remaining_seconds": 0, "open_token": None,
                            "completed_at": run.simulation_time + 900}],
            "events": [{"kind": StaffWorkEventName.COMPLETED.value,
                         "time": run.simulation_time + 900, "person_id": manager.code,
                         "activity_id": activity.pk, "task_id": task.code,
                         "task_code": StaffWorkName.GUEST_NOTICE_POSTING.value,
                         "communication_intent": chosen["communication_intent"],
                         "outcome": "notice complete", "location_id": "reception"}],
        }
        before_generation_time = run.simulation_time
        generation = NoticeGenerationResult(
            text="Breakfast is unavailable. The Head Chef reports a shortage.",
            provider="ollama", model="qwen3.5:4b", prompt="selected claims only",
            fallback_reason="",
            attempts=(NoticeGenerationAttempt(provider="ollama", model="qwen3.5:4b",
                                              status="success", text="Breakfast is unavailable."),),
        )
        with patch("world.services.generate_notice", return_value=generation) as generate:
            generated_result = json.loads(json.dumps(base_result))
            _prepare_completed_notice_generation(run, generated_result)
        self.assertEqual(run.simulation_time, before_generation_time)
        self.assertEqual(generate.call_args.args[0], [
            "The restaurant cannot serve breakfast.",
            "The kitchen has run out of food.",
        ])
        self.assertEqual(generated_result["events"][0]["notice_result"]["model"], "qwen3.5:4b")

        failure = NoticeGenerationError(
            prompt="selected claims only", fallback_reason="local_provider_error;hosted_provider_error",
            attempts=(NoticeGenerationAttempt(provider="ollama", model="qwen3.5:4b",
                                              status="failed", error_code="provider_error"),),
        )
        failed_result = json.loads(json.dumps(base_result))
        with patch("world.services.generate_notice", side_effect=failure):
            _prepare_completed_notice_generation(run, failed_result)
        self.assertEqual(failed_result["staff_tasks"][0]["status"], "paused")
        self.assertEqual(failed_result["staff_tasks"][0]["owner_person_id"], manager.code)
        self.assertEqual(failed_result["activities"][0]["status"], Activity.Status.INTERRUPTED)
        self.assertEqual(failed_result["events"][0]["kind"], StaffWorkEventName.PAUSED.value)
        self.assertEqual(failed_result["events"][1]["kind"], NoticeEventName.GENERATION_FAILED.value)

        ambiguous_failure = NoticeGenerationError(
            prompt="selected claims only", fallback_reason="local_ambiguous_delivery",
            attempts=(NoticeGenerationAttempt(provider="ollama", model="qwen3.5:4b",
                                              status="failed", error_code="provider_error"),),
            ambiguous=True,
        )
        ambiguous_result = json.loads(json.dumps(base_result))
        with patch("world.services.generate_notice", side_effect=ambiguous_failure):
            with self.assertRaises(NoticeGenerationError):
                _prepare_completed_notice_generation(run, ambiguous_result)
        self.assertEqual(ambiguous_result["events"][0]["kind"], StaffWorkEventName.COMPLETED.value)

        engine_result = json.loads(json.dumps(_snapshot(run)))
        completed_at = run.simulation_time + 900
        manager_state = next(item for item in engine_result["people"] if item["id"] == manager.code)
        manager_state["location_id"] = "reception"
        task_state = next(item for item in engine_result["staff_tasks"] if item["id"] == task.code)
        task_state.update({"status": "complete", "owner_person_id": None,
                           "completed_at": completed_at, "review_at": None,
                           "review_decision_id": None})
        activity_state = next(item for item in engine_result["activities"]
                              if item["id"] == activity.pk)
        activity_state.update({"status": Activity.Status.COMPLETE, "stage": "service",
                               "route_index": len(activity_state["route"]),
                               "remaining_seconds": 0, "due_at": completed_at})
        engine_result.update({"simulation_time": completed_at,
                              "events": [{"kind": StaffWorkEventName.COMPLETED.value,
                                          "time": completed_at, "person_id": manager.code,
                                          "activity_id": activity.pk, "task_id": task.code,
                                          "task_code": StaffWorkName.GUEST_NOTICE_POSTING.value,
                                          "communication_intent": chosen["communication_intent"],
                                          "outcome": "The manager's guest notice was posted at reception.",
                                          "location_id": "reception"}]})

        failed_engine_result = json.loads(json.dumps(engine_result))
        with patch("world.services.advance_to_next_boundary", return_value=failed_engine_result), \
                patch("world.services.generate_notice", side_effect=failure):
            advance_run(run)

        run.refresh_from_db()
        task.refresh_from_db()
        activity.refresh_from_db()
        self.assertEqual(task.status, StaffTask.Status.PAUSED)
        self.assertEqual(task.owner_id, manager.pk)
        self.assertEqual(activity.status, Activity.Status.INTERRUPTED)
        self.assertFalse(run.events.filter(kind=NoticeEventName.POSTED.value).exists())
        self.assertTrue(run.events.filter(kind=NoticeEventName.GENERATION_FAILED.value,
                                          payload__task_id=task.code).exists())

        retry_boundary = run.boundaries.order_by("-sequence").first()
        retry_boundary.status = Boundary.Status.STALE
        retry_boundary.save(update_fields=["status"])
        # This part retains coverage of the legacy task-resume adapter.
        retry_boundary = freeze_decisions(run, decision_phase_enabled=False)
        retry_decisions = list(retry_boundary.decisions.select_related("person"))
        retry_manager_decision = next(item for item in retry_decisions if item.person_id == manager.pk)
        resume = next(option for option in retry_manager_decision.packet["options"]
                      if option.get("task_id") == task.code and option.get("action") == "resume")
        for decision in retry_decisions:
            option = (resume if decision.person_id == manager.pk else decision.packet["options"][0])
            decision.answer = {"option_id": option["id"]}
            decision.status = DecisionRequest.Status.ANSWERED
            decision.save(update_fields=["answer", "status"])
        self.assertEqual(_apply_boundary(retry_boundary.pk), 1)
        task.refresh_from_db()
        activity.refresh_from_db()
        self.assertEqual(task.status, StaffTask.Status.CLAIMED)
        self.assertEqual(task.owner_id, manager.pk)
        self.assertEqual(activity.status, Activity.Status.RUNNING)

        engine_result = json.loads(json.dumps(_snapshot(run)))
        completed_at = run.simulation_time + 900
        manager_state = next(item for item in engine_result["people"] if item["id"] == manager.code)
        manager_state["location_id"] = "reception"
        task_state = next(item for item in engine_result["staff_tasks"] if item["id"] == task.code)
        task_state.update({"status": "complete", "owner_person_id": None,
                           "completed_at": completed_at, "review_at": None,
                           "review_decision_id": None})
        activity_state = next(item for item in engine_result["activities"]
                              if item["id"] == activity.pk)
        activity_state.update({"status": Activity.Status.COMPLETE, "stage": "service",
                               "route_index": len(activity_state["route"]),
                               "remaining_seconds": 0, "due_at": completed_at})
        engine_result.update({"simulation_time": completed_at,
                              "events": [{"kind": StaffWorkEventName.COMPLETED.value,
                                          "time": completed_at, "person_id": manager.code,
                                          "activity_id": activity.pk, "task_id": task.code,
                                          "task_code": StaffWorkName.GUEST_NOTICE_POSTING.value,
                                          "communication_intent": chosen["communication_intent"],
                                          "outcome": "The manager's guest notice was posted at reception.",
                                          "location_id": "reception"}]})
        before_generation_time = run.simulation_time
        with patch("world.services.advance_to_next_boundary", return_value=engine_result), \
                patch("world.services.generate_notice", return_value=generation) as generate:
            advance_run(run)

        self.assertEqual(generate.call_count, 1)
        run.refresh_from_db()
        self.assertEqual(run.simulation_time, completed_at)
        task.refresh_from_db()
        self.assertEqual(task.status, StaffTask.Status.COMPLETE)
        posted = run.events.get(kind=NoticeEventName.POSTED.value)
        completion = run.events.get(kind=StaffWorkEventName.COMPLETED.value,
                                     payload__task_id=task.code)
        self.assertEqual(posted.payload["text"], generation.text)
        self.assertEqual(posted.payload["claim_ids"], task.causal_event.payload["claim_ids"])
        self.assertEqual(posted.payload["source_event_sequence"], report_event.sequence)
        self.assertEqual(posted.location.code, "reception")
        self.assertEqual(posted.causal_event_sequence, completion.sequence)

        pending_boundary = run.boundaries.order_by("-sequence").first()
        if pending_boundary.status not in (Boundary.Status.APPLIED, Boundary.Status.STALE):
            resolve_decisions(run)
        advance_run(run)
        run.refresh_from_db()
        self.assertGreater(run.simulation_time, completed_at)
        manager.refresh_from_db()
        activity.refresh_from_db()
        newer_state = {
            "simulation_time": run.simulation_time,
            "revision": run.revision,
            "manager_location": manager.location_id,
            "manager_hunger": manager.hunger,
            "activity_status": activity.status,
            "activity_remaining": activity.remaining_seconds,
            "task_status": task.status,
        }
        with patch("world.services.advance_to_next_boundary", return_value=engine_result), \
                patch("world.services.generate_notice") as replay_generate:
            replay_result = advance_run(run)

        replay_generate.assert_not_called()
        run.refresh_from_db()
        manager.refresh_from_db()
        activity.refresh_from_db()
        task.refresh_from_db()
        self.assertEqual({
            "simulation_time": run.simulation_time,
            "revision": run.revision,
            "manager_location": manager.location_id,
            "manager_hunger": manager.hunger,
            "activity_status": activity.status,
            "activity_remaining": activity.remaining_seconds,
            "task_status": task.status,
        }, newer_state)
        self.assertTrue(replay_result["replayed"])
        self.assertEqual(replay_result["event_count"], 0)
        self.assertEqual(run.events.filter(kind=NoticeEventName.POSTED.value,
                                           payload__task_id=task.code).count(), 1)
        self.assertEqual(run.events.filter(kind=StaffWorkEventName.COMPLETED.value,
                                           payload__task_id=task.code).count(), 1)

    def test_frozen_packets_summarize_only_the_decision_owners_road_knowledge(self):
        run = create_run(person_count=12, seed=19, provider="scripted")
        decisions = {item.person.code: item.packet for item in
                     run.boundaries.order_by("sequence").first().decisions.select_related("person")}

        manager_claims = decisions["staff-manager"]["known_understanding"]
        guest_claims = decisions["guest-001"]["known_understanding"]
        self.assertEqual([(claim["subject_id"], claim["status"], claim["value"])
                          for claim in manager_claims], [("road", "consistent", "closed")])
        self.assertEqual(guest_claims, [])
        manager_profile = decisions["staff-manager"]["person"]["staff_profile"]
        self.assertEqual(manager_profile["job_code"], "hotel_manager")
        self.assertIsNone(manager_profile["reports_to"])
        self.assertNotIn("direct_reports", manager_profile)
        manager_profile = decisions["staff-manager"]["person"]["staff_profile"]
        self.assertEqual(manager_profile["job_code"], "hotel_manager")
        self.assertIsNone(manager_profile["reports_to"])
        self.assertNotIn("direct_reports", manager_profile)

    def test_person_detail_exposes_disputed_current_claim_with_both_sources(self):
        created = self.client.post(reverse("run-list"),
                                   data=json.dumps({"provider": "scripted", "person_count": 12, "seed": 22}),
                                   content_type="application/json")
        self.assertEqual(created.status_code, 201)
        run = Run.objects.get(pk=created.json()["id"])
        person = run.people.get(code="staff-manager")
        for value, source in (("closed", "weather_service"), ("open", "guest_rumor")):
            Evidence.objects.create(
                run=run, owner=person, subject_kind="world", subject_code="road", predicate="status",
                value=value, kind=EvidenceKind.REPORTED.value, source=source,
                learned_at=run.simulation_time, effective_at=run.simulation_time,
            )

        detail = self.client.get(reverse("person-detail", args=[run.pk, person.code])).json()
        claim = next(item for item in detail["known_understanding"] if item["subject_id"] == "road")

        self.assertEqual(claim["status"], "disputed")
        self.assertIsNone(claim["value"])
        self.assertEqual({item["value"] for item in claim["evidence"]}, {"closed", "open"})
        self.assertEqual({item["source"] for item in claim["evidence"]}, {"weather_service", "guest_rumor"})

    def test_correction_changes_current_view_without_mutating_frozen_packet_or_evidence(self):
        run = create_run(person_count=12, seed=21, provider="scripted")
        owner = Person.objects.get(run=run, code="staff-manager")
        decision = owner.decisions.order_by("id").first()
        frozen_packet = decision.packet
        source_event = run.events.order_by("sequence").first()
        corrected = Evidence.objects.create(
            run=run, owner=owner, subject_kind="world", subject_code="road", predicate="status",
            value="open", kind=EvidenceKind.REPORTED.value, source="incorrect_report",
            event=source_event, learned_at=run.simulation_time, effective_at=run.simulation_time - 600,
        )
        event = WorldEvent.objects.create(
            run=run, sequence=run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=run.simulation_time, kind="road_status_correction",
            actors=[owner.code], payload={"corrects_source": corrected.source},
        )
        replacement = record_corrective_evidence(
            run=run, owner=owner, event=event, corrects=corrected, value="closed",
            kind=EvidenceKind.REPORTED.value, source="official_correction",
            learned_at=run.simulation_time, effective_at=run.simulation_time - 1_200,
        )

        detail = self.client.get(reverse("person-detail", args=[run.pk, owner.code])).json()
        claim = next(item for item in detail["known_understanding"] if item["subject_id"] == "road")
        decision.refresh_from_db()

        self.assertEqual((claim["status"], claim["value"], claim["effective_at"]),
                         ("corrected", "closed", run.simulation_time - 1_200))
        self.assertEqual(replacement.corrects_id, corrected.pk)
        self.assertEqual(corrected.value, "open")
        self.assertEqual(decision.packet, frozen_packet)
        self.assertEqual(detail["known_evidence"][-1]["corrects_event_sequence"], source_event.sequence)

    def test_correction_cannot_cross_owner_or_run_boundaries(self):
        first = create_run(person_count=12, seed=18, provider="scripted")
        second = create_run(person_count=12, seed=17, provider="scripted")
        owner = first.people.get(code="staff-manager")
        other_person = first.people.get(code="guest-001")
        second_owner = second.people.get(code="staff-manager")
        original = Evidence.objects.create(
            run=first, owner=other_person, subject_kind="world", subject_code="road", predicate="status",
            value="open", kind=EvidenceKind.REPORTED.value, source="wrong-owner",
            learned_at=first.simulation_time, effective_at=first.simulation_time,
        )
        owner_event = first.events.get(kind="simulation_started")
        other_run_evidence = Evidence.objects.create(
            run=second, owner=second_owner, subject_kind="world", subject_code="road", predicate="status",
            value="open", kind=EvidenceKind.REPORTED.value, source="other-run",
            learned_at=second.simulation_time, effective_at=second.simulation_time,
        )

        with self.assertRaisesRegex(ValueError, "one person's knowledge"):
            record_corrective_evidence(
                run=first, owner=owner, event=owner_event, corrects=original, value="closed",
                kind=EvidenceKind.REPORTED.value, source="invalid-owner-correction",
                learned_at=owner_event.simulation_time, effective_at=owner_event.simulation_time,
            )
        with self.assertRaisesRegex(ValueError, "one run"):
            record_corrective_evidence(
                run=first, owner=owner, event=owner_event, corrects=other_run_evidence, value="closed",
                kind=EvidenceKind.REPORTED.value, source="invalid-run-correction",
                learned_at=owner_event.simulation_time, effective_at=owner_event.simulation_time,
            )

    def test_correction_link_restricts_individual_source_deletion(self):
        run = create_run(person_count=12, seed=24, provider="scripted")
        owner = run.people.get(code="staff-manager")
        source_event = run.events.order_by("sequence").first()
        original = Evidence.objects.create(
            run=run, owner=owner, subject_kind="world", subject_code="road", predicate="status",
            value="open", kind=EvidenceKind.REPORTED.value, source="incorrect-report",
            event=source_event, learned_at=run.simulation_time, effective_at=run.simulation_time,
        )
        correction_event = WorldEvent.objects.create(
            run=run, sequence=run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=run.simulation_time, kind="road_status_correction",
            actors=[owner.code], payload={},
        )
        correction = record_corrective_evidence(
            run=run, owner=owner, event=correction_event, corrects=original, value="closed",
            kind=EvidenceKind.REPORTED.value, source="official-correction",
            learned_at=run.simulation_time, effective_at=run.simulation_time,
        )
        self.assertEqual(correction.corrects_id, original.pk)

        with self.assertRaises(RestrictedError):
            original.delete()

    def test_current_claim_batch_is_one_owner_scoped_as_of_query(self):
        run = create_run(person_count=12, seed=20, provider="scripted")
        expected_people = {"staff-manager", "staff-reception", "staff-reception-2"}
        people = list(run.people.filter(code__in=expected_people).order_by("id"))
        self.assertEqual({person.code for person in people}, expected_people)
        self.assertEqual(len(people), 3)

        with self.assertNumQueries(1):
            claims = _current_evidence_for_people(run, people, run.simulation_time)

        self.assertEqual(set(claims), {person.code for person in people})
        for person in people:
            self.assertTrue(claims[person.code])
            self.assertTrue(all(item.owner_id == person.code and item.learned_at <= run.simulation_time
                                for item in claims[person.code]))

    def test_person_detail_excludes_evidence_learned_after_simulation_time(self):
        created = self.client.post(reverse("run-list"),
                                   data=json.dumps({"provider": "scripted", "person_count": 12, "seed": 23}),
                                   content_type="application/json")
        self.assertEqual(created.status_code, 201)
        run = Run.objects.get(pk=created.json()["id"])
        person = run.people.order_by("id").first()
        Evidence.objects.create(run=run, owner=person, subject_kind="world", subject_code="road",
                                predicate="status", value="closed", kind=EvidenceKind.REPORTED.value,
                                source="boundary_report", learned_at=run.simulation_time,
                                effective_at=run.simulation_time)
        Evidence.objects.create(run=run, owner=person, subject_kind="world", subject_code="road",
                                predicate="status", value="open", kind=EvidenceKind.REPORTED.value,
                                source="future_report", learned_at=run.simulation_time + 1,
                                effective_at=run.simulation_time)

        detail = self.client.get(reverse("person-detail", args=[run.pk, person.code])).json()
        evidence = [item for item in detail.get("known_evidence", [])
                    if item["source"] in {"boundary_report", "future_report"}]

        self.assertEqual([item["source"] for item in evidence], ["boundary_report"])
        self.assertEqual(evidence[0]["learned_at"], run.simulation_time)
        self.assertEqual(evidence[0]["effective_at"], run.simulation_time)

    def test_candidate_evidence_batch_is_owner_scoped_time_bounded_and_capped(self):
        created = self.client.post(reverse("run-list"),
                                   data=json.dumps({"provider": "scripted", "person_count": 12, "seed": 24}),
                                   content_type="application/json")
        self.assertEqual(created.status_code, 201)
        run = Run.objects.get(pk=created.json()["id"])
        people = list(run.people.order_by("id")[:2])
        as_of = run.simulation_time + 100
        for person in people:
            Evidence.objects.create(
                run=run, owner=person, subject_kind="world", subject_code="road", predicate="status",
                value="closed", kind=EvidenceKind.REPORTED.value, source=f"road-{person.code}",
                learned_at=as_of - 40, effective_at=as_of - 40,
            )
            for ordinal in range(31):
                Evidence.objects.create(
                    run=run, owner=person, subject_kind="event", subject_code=f"event-{ordinal}",
                    predicate="occurred", value={"ordinal": ordinal}, kind=EvidenceKind.EXPERIENCED.value,
                    source=f"source-{person.code}-{ordinal:02}",
                    learned_at=as_of - 31 + ordinal, effective_at=as_of - 31 + ordinal,
                )
            Evidence.objects.create(
                run=run, owner=person, subject_kind="world", subject_code="road", predicate="status",
                value="open", kind=EvidenceKind.REPORTED.value, source=f"future-{person.code}",
                learned_at=as_of + 1, effective_at=as_of,
            )

        with self.assertNumQueries(1):
            evidence_by_person = _knowledge_for_people(run, people, as_of)

        self.assertEqual(set(evidence_by_person), {person.code for person in people})
        current_by_person = _current_evidence_for_people(run, people, as_of)
        self.assertEqual(set(current_by_person), {person.code for person in people})
        for person in people:
            with self.subTest(person=person.code):
                records = evidence_by_person[person.code]
                self.assertEqual(len(records), 30)
                self.assertTrue(all(item.owner_id == person.code for item in records))
                self.assertEqual(records[0].source, f"source-{person.code}-01")
                self.assertEqual(records[-1].source, f"source-{person.code}-30")
                self.assertIn(f"road-{person.code}",
                              {item.source for item in current_by_person[person.code]})

    def test_codex_endpoint_explains_profile_scales_and_activity_effects(self):
        response = self.client.get(reverse("codex"))

        self.assertEqual(response.status_code, 200)
        codex = response.json()
        self.assertEqual(codex["contract_id"], CONTRACT_ID)
        self.assertEqual(codex["contract_version"], CONTRACT_VERSION)
        self.assertIn("No current fatigue pressure", codex["pressures"]["fatigue"]["zero"])
        self.assertIn("Highest defined fatigue urgency", codex["pressures"]["fatigue"]["one"])
        self.assertIn("informs choice only", codex["traits"]["composure"]["mechanical_effect"])
        self.assertIn("Least able", codex["traits"]["composure"]["zero"])
        self.assertIn("Most able", codex["traits"]["composure"]["one"])
        self.assertIn("signed change", codex["terms"]["activity_effect"])
        self.assertIn("clamped to 0 through 1", codex["terms"]["activity_effect"])
        self.assertIn("privacy", codex["terms"])
        self.assertIn("0 means no privacy", codex["terms"]["privacy"])
        self.assertIn("1 means full privacy", codex["terms"]["privacy"])
        self.assertIn("0 means no social opportunity", codex["terms"]["social_opportunity"])
        self.assertEqual(codex["pressure_deferral_policy"]["first_review_seconds"], 900)
        self.assertEqual(codex["pressure_deferral_policy"]["maximum_review_seconds"], 14_400)
        self.assertIn("scheduled review", codex["terms"]["pressure_deferral"])
        self.assertIn("1 means the highest modeled opportunity", codex["terms"]["social_opportunity"])
        self.assertIn("source-attributed", codex["terms"]["evidence"])
        self.assertIn("Observed, reported, experienced, or generated", codex["terms"]["evidence_kind"])
        self.assertEqual(codex["activities"]["rest"]["duration_seconds"], 1200)
        self.assertEqual(codex["intentions"]["recreation"]["label"], "Find recreation")
        self.assertEqual(codex["settings"]["private"]["privacy"], 0.95)

    def test_100_person_floor_plan_fits_people_and_connects_spaces_at_doors(self):
        created = self.client.post(
            reverse("run-list"),
            data=json.dumps({"provider": "scripted", "person_count": 100, "seed": 20261209}),
            content_type="application/json",
        )

        self.assertEqual(created.status_code, 201)
        run_id = created.json()["id"]
        run = self.client.get(reverse("run-detail", args=[run_id])).json()
        locations = {item["id"]: item for item in run["locations"]}
        for item in locations.values():
            box = item["map_geometry"]
            self.assertGreaterEqual(grid_capacity(box), item["occupant_capacity"], item["id"])
        occupancy = {}
        for person in run["people"]:
            occupancy[person["location_id"]] = occupancy.get(person["location_id"], 0) + 1
        self.assertTrue(all(count <= locations[code]["occupant_capacity"]
                            for code, count in occupancy.items()))
        guest_parties = {person["party_code"] for person in run["people"]
                         if person["role"] == Person.Role.GUEST}
        bedrooms = [item for item in run["locations"] if item["sleeping_capacity"] is not None]
        guest_floors = sorted({item["floor"] for item in bedrooms})
        self.assertEqual(guest_floors, list(range(1, len(guest_floors) + 1)))
        self.assertEqual(len(guest_floors), len(guest_parties) // 20 + 1)
        self.assertTrue(all(sum(item["floor"] == floor for item in bedrooms) == 20
                            for floor in guest_floors))
        assigned_rooms = [item for item in bedrooms if item["party_code"]]
        self.assertCountEqual([item["party_code"] for item in assigned_rooms], guest_parties)
        self.assertTrue(all(item["sleeping_capacity"] == 3 for item in bedrooms))
        housekeeping_targets = {item["target_id"] for item in run["staff_tasks"]
                                if item["template_code"] == "guest_room_cleaning"}
        self.assertEqual(housekeeping_targets, set())
        for location in locations.values():
            box = location["map_geometry"]
            grid = location["marker_grid"]
            self.assertLessEqual(location["occupant_capacity"], grid_capacity(box), location["id"])
            self.assertEqual(len(grid["slots"]), occupancy.get(location["id"], 0), location["id"])
            for slot in grid["slots"]:
                self.assertGreaterEqual(slot["x"] - SELECTED_MARKER_RADIUS, box["x"], location["id"])
                self.assertLessEqual(slot["x"] + SELECTED_MARKER_RADIUS,
                                     box["x"] + box["width"], location["id"])
                self.assertGreaterEqual(slot["y"] - SELECTED_MARKER_RADIUS, box["y"], location["id"])
                self.assertLessEqual(slot["y"] + SELECTED_MARKER_RADIUS,
                                     box["y"] + box["height"], location["id"])
            minimum_spacing_squared = (2 * SELECTED_MARKER_RADIUS + MINIMUM_MARKER_CLEARANCE) ** 2
            for first_index, first in enumerate(grid["slots"]):
                for second in grid["slots"][first_index + 1:]:
                    distance_squared = (first["x"] - second["x"]) ** 2 + (first["y"] - second["y"]) ** 2
                    self.assertGreaterEqual(distance_squared, minimum_spacing_squared, location["id"])
            capacity_grid = marker_grid_for(box, location["occupant_capacity"])
            self.assertEqual(capacity_grid["display_count"], location["occupant_capacity"], location["id"])
            capacity_slots = capacity_grid["slots"]
            for slot in capacity_slots:
                self.assertGreaterEqual(slot["x"] - SELECTED_MARKER_RADIUS, box["x"], location["id"])
                self.assertLessEqual(slot["x"] + SELECTED_MARKER_RADIUS,
                                     box["x"] + box["width"], location["id"])
                self.assertGreaterEqual(slot["y"] - SELECTED_MARKER_RADIUS, box["y"], location["id"])
                self.assertLessEqual(slot["y"] + SELECTED_MARKER_RADIUS,
                                     box["y"] + box["height"], location["id"])
            for first_index, first in enumerate(capacity_slots):
                for second in capacity_slots[first_index + 1:]:
                    distance_squared = (first["x"] - second["x"]) ** 2 + (first["y"] - second["y"]) ** 2
                    self.assertGreaterEqual(distance_squared, minimum_spacing_squared, location["id"])
        kitchen = locations["kitchen"]
        self.assertEqual(kitchen["access_roles"], ["staff"])
        self.assertLess(locations["lounge"]["x"], locations["restaurant"]["x"])
        for origin, destination in (("restaurant", "kitchen"), ("kitchen", "staff-room"),
                                    ("staff-room", "reception"), ("reception", "lobby")):
            edge = next(item for item in run["connections"]
                        if item["origin"] == origin and item["destination"] == destination)
            self.assertIsNotNone(edge["door"], f"{origin} to {destination} must meet at a door")
        self.assertTrue(any(edge["origin"] == "staff-room" and edge["destination"] == "kitchen"
                            for edge in run["connections"]))
        graph = {}
        for edge in run["connections"]:
            graph.setdefault(edge["origin"], []).append((edge["destination"], edge["travel_seconds"]))
        self.assertEqual(route_between(graph, "staff-room", "kitchen"),
                         [{"to": "kitchen", "seconds": 30}])
        room_by_party = {item["party_code"]: item["id"] for item in assigned_rooms}
        for person in run["people"]:
            if person["role"] == Person.Role.GUEST:
                self.assertIsNotNone(route_between(graph, person["location_id"],
                                                   room_by_party[person["party_code"]]))
        for floor in guest_floors:
            rooms = [item for item in run["locations"]
                     if item["floor"] == floor and item["sleeping_capacity"] is not None]
            self.assertEqual(len(rooms), 20)
            corridor = locations[f"corridor-f{floor}"]["map_geometry"]
            self.assertEqual(corridor["x"] + corridor["width"],
                             max(room["map_geometry"]["x"] + room["map_geometry"]["width"]
                                 for room in rooms))
            rows = {}
            for room in rooms:
                rows.setdefault(room["map_geometry"]["y"], []).append(room["map_geometry"])
            for row in rows.values():
                row.sort(key=lambda box: box["x"])
                for left, right in zip(row, row[1:]):
                    self.assertEqual(left["x"] + left["width"], right["x"])

        stairs = [item for item in run["locations"] if item["id"].startswith("stairs-f")]
        self.assertEqual(len({tuple(sorted(item["map_geometry"].items())) for item in stairs}), 1)

        for edge in run["connections"]:
            from_space = locations[edge["origin"]]
            to_space = locations[edge["destination"]]
            if from_space["floor"] == to_space["floor"]:
                first = from_space["map_geometry"]
                second = to_space["map_geometry"]
                door = edge["door"]
                if door["axis"] == "vertical":
                    shared_x = [first["x"] + first["width"]] if first["x"] + first["width"] == second["x"] else []
                    if second["x"] + second["width"] == first["x"]:
                        shared_x.append(first["x"])
                    self.assertTrue(shared_x)
                    self.assertIn(door["x"], shared_x)
                    self.assertLessEqual(max(first["y"], second["y"]), door["y"])
                    self.assertLessEqual(door["y"], min(first["y"] + first["height"],
                                                         second["y"] + second["height"]))
                else:
                    shared_y = [first["y"] + first["height"]] if first["y"] + first["height"] == second["y"] else []
                    if second["y"] + second["height"] == first["y"]:
                        shared_y.append(first["y"])
                    self.assertTrue(shared_y)
                    self.assertIn(door["y"], shared_y)
                    self.assertLessEqual(max(first["x"], second["x"]), door["x"])
                    self.assertLessEqual(door["x"], min(first["x"] + first["width"],
                                                         second["x"] + second["width"]))
            else:
                self.assertTrue(edge["origin"].startswith("stairs-f"))
                self.assertTrue(edge["destination"].startswith("stairs-f"))
                self.assertEqual(from_space["map_geometry"], to_space["map_geometry"])
        self.assertGreaterEqual(grid_capacity(locations["corridor-f0"]["map_geometry"]), 100)

        ground_floor = [item for item in locations.values() if item["floor"] == 0]
        for index, first in enumerate(ground_floor):
            first_box = first["map_geometry"]
            for second in ground_floor[index + 1:]:
                second_box = second["map_geometry"]
                overlap_x = min(first_box["x"] + first_box["width"],
                                second_box["x"] + second_box["width"]) - max(first_box["x"], second_box["x"])
                overlap_y = min(first_box["y"] + first_box["height"],
                                second_box["y"] + second_box["height"]) - max(first_box["y"], second_box["y"])
                self.assertFalse(overlap_x > 0 and overlap_y > 0,
                                 f"{first['id']} overlaps {second['id']}")

    def test_synthetic_inventory_reaches_floor_ten_without_a_larger_run(self):
        party_codes = [f"party-{index:03}" for index in range(1, 182)]

        inventory = make_room_inventory(party_codes=party_codes, rooms_per_floor=20, seed=20261210)

        floor_ten = [item for item in inventory if item[0] == 10]
        self.assertEqual(len(floor_ten), 20)
        self.assertEqual({item[0] for item in inventory}, set(range(1, 11)))
        vacancies_by_floor = [sum(item[2] is None for item in inventory if item[0] == floor)
                              for floor in range(1, 11)]
        self.assertEqual(sum(vacancies_by_floor), 19)
        self.assertLessEqual(max(vacancies_by_floor) - min(vacancies_by_floor), 1)

    def test_run_detail_exposes_the_saved_travel_route_without_moving_the_person(self):
        run = create_run(person_count=12, seed=20261209, provider="scripted")
        person = run.people.order_by("id").first()
        target = run.locations.get(code="restaurant")
        graph = {}
        for origin, destination, seconds in run.connections.values_list(
                "origin__code", "destination__code", "travel_seconds"):
            graph.setdefault(origin, []).append((destination, seconds))
        route = route_between(graph, person.location.code, target.code)
        self.assertTrue(route)
        Activity.objects.create(
            run=run, person=person, kind="pursue_activity", activity_code="eat",
            status=Activity.Status.RUNNING, origin=person.location, target=target, route=route,
            route_index=0, stage="travel", created_sequence=1, started_at=run.simulation_time,
            due_at=run.simulation_time + route[0]["seconds"], duration_seconds=1200,
            remaining_seconds=route[0]["seconds"], open_token=person.code,
            departure_recorded_route_index=0,
        )

        saved_snapshot = _snapshot(run)
        saved_activity, = [item for item in saved_snapshot["activities"] if item["person_id"] == person.code]
        self.assertEqual(saved_activity["departure_recorded_route_index"], 0)

        detail = self.client.get(reverse("run-detail", args=[run.id])).json()
        projected = next(item for item in detail["people"] if item["id"] == person.code)
        self.assertEqual(projected["location_id"], person.location.code)
        self.assertEqual(projected["activity"]["origin_id"], person.location.code)
        self.assertEqual(projected["activity"]["target_id"], target.code)
        self.assertEqual(projected["activity"]["route"], route)
        self.assertEqual(projected["activity"]["current_leg"], route[0])
        self.assertIsNone(next(item for item in detail["people"] if item["id"] != person.code)["activity"])

    def test_new_run_starts_at_six_pm_with_frozen_person_specific_choices(self):
        created = self.client.post(
            reverse("run-list"),
            data=json.dumps({"provider": "scripted", "seed": 61308}),
            content_type="application/json",
        )

        self.assertEqual(created.status_code, 201)
        run_id = created.json()["id"]
        detail = self.client.get(reverse("run-detail", args=[run_id])).json()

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
            reverse("run-list"), data=json.dumps({"provider": "scripted"}), content_type="application/json")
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
        detail = self.client.get(reverse("run-detail", args=[run_id])).json()
        self.assertTrue(any(person["intention_label"] for person in detail["people"]))
        codex = self.client.get(reverse("codex")).json()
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

        repeated = self.client.post(reverse("run-resolve", args=[run_id]),
                                    data=json.dumps({}), content_type="application/json",
                                    HTTP_IDEMPOTENCY_KEY=str(uuid4()))
        self.assertEqual(repeated.status_code, 409)

        advanced = self.execute_runtime_command(run_id, "advance")
        self.assertGreater(advanced["simulation_time"], 18 * 60 * 60)
        self.assertGreaterEqual(advanced["event_count"], 1)

    def test_identical_person_codes_in_separate_runs_can_hold_open_activities(self):
        def create_and_resolve():
            created = self.client.post(
                reverse("run-list"),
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
        from world import services, views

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
                    reverse("run-resolve", args=[run.pk]), data=json.dumps({}),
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
                  patch("world.views._require_pending_decision_boundary",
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


class RunSandboxSettingsLeaseConcurrencyTests(TransactionTestCase):
    def test_settings_wait_for_an_inflight_lease_renewal_before_editing(self):
        run = create_run(person_count=12, seed=8217, provider="scripted",
                         guest_room_cleaning_seconds=900)
        owner_id = uuid4()
        generation = acquire_run_lease(run.pk, owner_id, lease_seconds=60)
        lease = RunRuntimeLease.objects.get(run=run)
        lease.lease_expires_at = timezone.now() - timedelta(seconds=1)
        lease.save(update_fields=["lease_expires_at"])

        renewal_locked = threading.Event()
        finish_renewal = threading.Event()
        settings_lease_query_started = threading.Event()
        response_ready = threading.Event()
        renewal_errors = []
        request_errors = []
        responses = []

        def renew_lease_in_transaction():
            close_old_connections()
            try:
                with transaction.atomic():
                    current = RunRuntimeLease.objects.select_for_update().get(run_id=run.pk)
                    current.lease_expires_at = timezone.now() + timedelta(seconds=60)
                    current.save(update_fields=["lease_expires_at"])
                    renewal_locked.set()
                    if not finish_renewal.wait(10):
                        raise TimeoutError("test did not release the lease renewal")
            except Exception as error:
                renewal_errors.append(error)
            finally:
                close_old_connections()

        def update_settings():
            close_old_connections()
            try:
                def observe_lease_query(execute, sql, params, many, context):
                    if "world_runruntimelease" in sql.lower():
                        settings_lease_query_started.set()
                    return execute(sql, params, many, context)

                with connection.execute_wrapper(observe_lease_query):
                    response = Client().post(
                        reverse("run-sandbox-settings", args=[run.pk]),
                        data=json.dumps({"guest_room_cleaning_seconds": 300}),
                        content_type="application/json",
                    )
                responses.append(response)
            except Exception as error:
                request_errors.append(error)
            finally:
                response_ready.set()
                close_old_connections()

        renewal_thread = threading.Thread(target=renew_lease_in_transaction)
        request_thread = threading.Thread(target=update_settings)
        renewal_thread.start()
        try:
            self.assertTrue(renewal_locked.wait(5), "renewal did not lock and update the lease")
            request_thread.start()
            self.assertTrue(settings_lease_query_started.wait(5), "settings did not read the lease row")
            self.assertFalse(response_ready.wait(0.2), "settings bypassed the locked lease row")
        finally:
            finish_renewal.set()
            renewal_thread.join(5)
            if request_thread.ident is not None:
                request_thread.join(5)

        self.assertFalse(renewal_thread.is_alive(), "lease renewal transaction did not finish")
        self.assertFalse(request_thread.is_alive(), "settings request did not finish")
        self.assertEqual(renewal_errors, [])
        self.assertEqual(request_errors, [])
        self.assertEqual(len(responses), 1)
        self.assertEqual(responses[0].status_code, 409, responses[0].content)
        run.refresh_from_db()
        self.assertEqual(run.guest_room_cleaning_seconds, 900)
        release_run_lease(run.pk, owner_id, generation)

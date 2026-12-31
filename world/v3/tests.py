from datetime import timedelta

from django.db import IntegrityError, close_old_connections, connection, transaction
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone
from uuid import uuid4
from decimal import Decimal
import json
from unittest.mock import patch
import threading

from world.models import (
    Boundary, Connection, Evidence, Location, Person, RestaurantTable, Run, RunCommand,
    RunRuntimeLease,
    V3ScheduledGuestArrival,
    V3ChoiceRequest, V3GuestRoomAssignment, V3HousekeepingConsent,
    V3HousekeepingEntryResponse, V3SleepEpisode,
    V3GuestCheckIn, V3GuestCheckInDeferral, V3HousekeepingObligation, V3HousekeepingVisit,
    V3RestaurantOrder, V3WaterJourney,
    V3RecreationEpisode,
    WorldEvent,
)
from world.knowledge import EvidenceKind, EvidenceSubjectKind
from world.codex import ChoiceAnswer, DecisionPacket, IntentionName, StaffJobName
from world.decision import DecisionError, build_decision_body
from world.scenario_contract import ROOM_VISIT_RESPONSE_WINDOW_SECONDS
from world.run_runtime_commands import (
    RunRuntimeOwnershipError, acquire_run_lease, claim_next_run_command,
    release_run_lease, submit_run_command,
)
from world.v3.hotel import COOK_ROTA, HotelSettings, HotelStart, cook_coverage_at, validate_cook_coverage
from world.v3.hunger import (
    effective_hunger, grow_hunger, next_guest_hunger_boundary, profile_for,
)
from world.v3.thirst import grow_thirst, seconds_until_threshold
from world.v3.housekeeping import (
    HousekeepingRuleError,
    arrive_at_room,
    claim_room_obligation,
    complete_cleaning,
    eligible_room_obligations,
    expire_visit_access,
    expire_entry_permission,
    finish_housekeeper_exit,
    exit_key_entry_for_dnd,
    select_room_obligation,
    start_room_visit,
    respond_to_visit,
    respond_to_entry_permission,
)
from world.v3.persistence import (
    collect_runtime_snapshot,
    commit_preparation_boundary,
    create_run as _create_run,
    runtime_from_sql_snapshot,
    runtime_snapshot_is_current,
)
from world.v3.restaurant import RestaurantRuleError, arrive, leave, settle_preparation, start_preparation
from world.v3.restaurant_runtime import restore_restaurant_timers
from world.v3.runtime import RunIdentity, RunRuntime
from world.v3.choices import (
    apply_guest_choice,
    apply_cook_choice,
    freeze_choice,
    freeze_cook_choice,
    freeze_guest_choice,
    freeze_staff_personal_choice,
    next_choice_available,
    resolve_frozen_choice,
    validate_water_choice,
)
from world.v3.water import settle_water_journey
from world.test_decision import packet as valid_d1_packet
from world.run_runtime_worker import RunRuntimeWorker


def create_run(start, settings, **kwargs):
    """Keep preexisting v3 mechanics fixtures pinned to their saved v2 contract."""
    if start.code == "first_hotel" and "scenario_definition_version" not in kwargs:
        kwargs["scenario_definition_version"] = "2"
    return _create_run(start, settings, **kwargs)


class V3ThirstArithmeticTests(TestCase):
    def test_thirst_growth_is_partition_invariant_and_saturates(self):
        whole = grow_thirst(Decimal("0"), 0, 3600)
        split = grow_thirst(*grow_thirst(Decimal("0"), 0, 1379), 2221)
        self.assertEqual(whole, split)
        self.assertEqual(whole, (Decimal("0.060"), 0))
        self.assertEqual(grow_thirst(Decimal("0.990"), 0, 3600), (Decimal("1.000"), 0))

    def test_thirst_crossing_uses_first_second_at_or_above_threshold(self):
        before = grow_thirst(Decimal("0"), 0, 14999)
        at = grow_thirst(Decimal("0"), 0, 15000)
        self.assertLess(before[0] + Decimal(before[1]) / Decimal(360_000_000),
                        Decimal("0.250"))
        self.assertGreaterEqual(at[0] + Decimal(at[1]) / Decimal(360_000_000),
                                Decimal("0.250"))
        self.assertEqual(seconds_until_threshold(Decimal("0"), 0), 15_000)

    def test_thirst_rejects_negative_elapsed_time(self):
        with self.assertRaisesRegex(ValueError, "negative time"):
            grow_thirst(Decimal("0"), 0, -1)


class V3RunCreationTests(TestCase):
    def test_optional_break_receptionist_can_only_accept_as_volunteer(self):
        from world.codex import StaffDutyStateName, staff_duty_context
        from world.v3.checkin import receptionist_service_commitment, request_checkin
        from world.v3.choices import (
            apply_receptionist_checkin_choice, freeze_receptionist_checkin_choice,
        )

        run = _create_run(
            HotelStart("first_hotel", 50_400, 1, 4, 1), HotelSettings(seed=8244),
        )
        receptionist = run.people.get(code="receptionist-002")
        self.assertEqual(staff_duty_context(
            receptionist.staff_schedule_code, run.simulation_time,
        )[1], StaffDutyStateName.BREAK_AVAILABLE)
        self.assertEqual(receptionist_service_commitment(
            run, receptionist, run.simulation_time,
        ), V3GuestCheckIn.ServiceCommitment.VOLUNTARY)
        guest = run.people.get(code="guest-001")
        V3GuestRoomAssignment.objects.filter(person=guest).delete()
        guest.location = run.locations.get(code="lobby")
        guest.save(update_fields=["location"])
        V3ScheduledGuestArrival.objects.create(
            run=run, person=guest, guest_code="guest-break-volunteer", arrival_order=1,
            due_at=run.simulation_time, arrived_at=run.simulation_time,
            status=V3ScheduledGuestArrival.Status.ARRIVED, profile={},
        )
        request_checkin(run, guest, run.simulation_time)
        choice = freeze_receptionist_checkin_choice(run.pk, receptionist.pk)
        accept_option = next(option for option in choice.packet["options"]
                             if option["id"].startswith("accept-checkin:"))
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {
            "request_id": choice.packet["request_id"],
            "option_id": accept_option["id"], "provider": "scripted",
        }}
        choice.save(update_fields=["status", "answer"])
        _, service, _ = apply_receptionist_checkin_choice(choice.pk)
        self.assertEqual(service.service_commitment,
                         V3GuestCheckIn.ServiceCommitment.VOLUNTARY)

    def test_voluntary_reception_service_completes_after_worker_replacement(self):
        from world.v3.checkin import request_checkin
        from world.v3.choices import (
            apply_receptionist_checkin_choice, freeze_receptionist_checkin_choice,
        )

        run = _create_run(
            HotelStart("first_hotel", 64_800, 1, 4, 1), HotelSettings(seed=8246),
            scenario_definition_version="16",
        )
        guest = run.people.get(code="guest-001")
        V3GuestRoomAssignment.objects.filter(person=guest).delete()
        guest.location = run.locations.get(code="lobby")
        guest.save(update_fields=["location"])
        V3ScheduledGuestArrival.objects.create(
            run=run, person=guest, guest_code="guest-worker-recovery", arrival_order=1,
            due_at=run.simulation_time, arrived_at=run.simulation_time,
            status=V3ScheduledGuestArrival.Status.ARRIVED, profile={},
        )
        request_checkin(run, guest, run.simulation_time)
        receptionist = run.people.get(code="receptionist-001")
        choice = freeze_receptionist_checkin_choice(run.pk, receptionist.pk)
        accept_option = next(option for option in choice.packet["options"]
                             if option["id"].startswith("accept-checkin:"))
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {
            "request_id": choice.packet["request_id"],
            "option_id": accept_option["id"], "provider": "scripted",
        }}
        choice.save(update_fields=["status", "answer"])
        _, service, _ = apply_receptionist_checkin_choice(choice.pk)
        due_at = service.service_due_at
        commitment = service.service_commitment

        command, _ = submit_run_command(
            run.pk, idempotency_key="voluntary-checkin-worker-recovery",
            kind=RunCommand.Kind.ADVANCE,
        )
        replacement = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        try:
            self.assertTrue(replacement.run_once())
        finally:
            replacement.close()

        service.refresh_from_db()
        command.refresh_from_db()
        self.assertEqual(service.service_commitment, commitment)
        self.assertEqual(service.status, V3GuestCheckIn.Status.TRAVELLING)
        self.assertEqual(service.remaining_service_seconds, 0)
        self.assertEqual(command.status, RunCommand.Status.COMPLETE)
        self.assertEqual(command.result["simulation_time"], due_at)
        self.assertEqual(V3GuestRoomAssignment.objects.filter(person=guest).count(), 1)
        self.assertEqual(WorldEvent.objects.filter(
            run=run, kind="v3.guest.checkin_completed", person_id=guest.pk,
            simulation_time=due_at,
        ).count(), 1)

    def test_voluntary_reception_service_pauses_before_departure_and_keeps_remaining_time(self):
        from world.v3.checkin import (
            accept_checkin, pause_reception_service_before_departure,
            request_checkin,
        )
        from world.scenarios.manifest import run_supports_off_duty_reception_volunteer

        run = _create_run(
            HotelStart("first_hotel", 64_800, 1, 4, 1), HotelSettings(seed=8245),
        )
        guest = run.people.get(code="guest-001")
        V3GuestRoomAssignment.objects.filter(person=guest).delete()
        guest.location = run.locations.get(code="lobby")
        guest.save(update_fields=["location"])
        V3ScheduledGuestArrival.objects.create(
            run=run, person=guest, guest_code="guest-998", arrival_order=1,
            due_at=run.simulation_time, arrived_at=run.simulation_time,
            status=V3ScheduledGuestArrival.Status.ARRIVED, profile={},
        )
        checkin = request_checkin(run, guest, run.simulation_time)
        receptionist = run.people.get(code="receptionist-001")
        self.assertTrue(run_supports_off_duty_reception_volunteer(run))
        checkin = accept_checkin(
            run, receptionist, checkin, run.simulation_time,
            commitment=V3GuestCheckIn.ServiceCommitment.VOLUNTARY,
        )

        pause_reception_service_before_departure(run, receptionist, 64_860)
        checkin.refresh_from_db()
        self.assertEqual(checkin.status, V3GuestCheckIn.Status.PAUSED)
        self.assertEqual(checkin.remaining_service_seconds, 240)
        self.assertEqual(checkin.service_commitment,
                         V3GuestCheckIn.ServiceCommitment.VOLUNTARY)

    def test_reception_volunteer_packet_keeps_due_personal_choice(self):
        from world.v3.checkin import request_checkin
        from world.v3.choices import freeze_receptionist_checkin_choice

        run = _create_run(
            HotelStart("first_hotel", 64_800, 1, 4, 1), HotelSettings(seed=8243),
        )
        guest = run.people.get(code="guest-001")
        V3GuestRoomAssignment.objects.filter(person=guest).delete()
        guest.location = run.locations.get(code="lobby")
        guest.save(update_fields=["location"])
        V3ScheduledGuestArrival.objects.create(
            run=run, person=guest, guest_code="guest-999", arrival_order=1,
            due_at=run.simulation_time, arrived_at=run.simulation_time,
            status=V3ScheduledGuestArrival.Status.ARRIVED, profile={},
        )
        request_checkin(run, guest, run.simulation_time)
        receptionist = run.people.get(code="receptionist-001")
        receptionist.hunger = receptionist.hunger_tolerance
        receptionist.save(update_fields=["hunger"])

        choice = freeze_receptionist_checkin_choice(run.pk, receptionist.pk)
        kinds = {option["kind"] for option in choice.packet["options"]}
        ids = {option["id"] for option in choice.packet["options"]}
        self.assertIn("pressure_deferral", kinds)
        self.assertTrue(any(option_id.startswith("accept-checkin:") for option_id in ids))

    def test_default_definition_twenty_three_preserves_daily_meal_windows_and_inherits_volunteer_ruleset(self):
        run = _create_run(
            HotelStart("first_hotel", 70_000, 4, 4, 1), HotelSettings(seed=8240),
        )

        self.assertEqual(run.scenario_manifest["definition_version"], "23")
        self.assertEqual(run.bootstrap_ruleset, "v3.declared_hotel.v21")
        self.assertEqual(run.v3_configuration["effective_settings"]["meal_service_windows"], {
            "breakfast": {"start_seconds": 25_200, "end_seconds": 32_400},
            "lunch": {"start_seconds": 43_200, "end_seconds": 50_400},
            "dinner": {"start_seconds": 64_800, "end_seconds": 79_200},
        })
        self.assertEqual(run.schedule["meal_windows"]["breakfast"], {
            "start_seconds": 25_200, "end_seconds": 36_000,
        })
        self.assertEqual(run.schedule["meal_windows"]["dinner"], {
            "start_seconds": 64_800, "end_seconds": 72_000,
        })

    def test_definition_five_keeps_saved_scheduled_only_reception_semantics(self):
        run = _create_run(
            HotelStart("first_hotel", 70_000, 4, 4, 1), HotelSettings(seed=8241),
            scenario_definition_version="5",
        )

        self.assertEqual(run.scenario_manifest["definition_version"], "5")
        self.assertEqual(run.bootstrap_ruleset, "v3.declared_hotel.v3")


    def test_off_duty_receptionist_can_volunteer_and_finish_after_shift_end(self):
        from world.v3.checkin import (
            receptionist_service_commitment, request_checkin,
        )
        from world.v3.choices import (
            apply_receptionist_checkin_choice, eligible_receptionists_for_checkin,
            freeze_receptionist_checkin_choice,
        )
        from world.v3.worker import advance_one

        run = _create_run(
            HotelStart("first_hotel", 64_800, 1, 4, 1), HotelSettings(seed=8242),
            scenario_definition_version="14",
        )
        guest = run.people.get(code="guest-001")
        V3GuestRoomAssignment.objects.filter(person=guest).delete()
        guest.location = run.locations.get(code="lobby")
        guest.save(update_fields=["location"])
        V3ScheduledGuestArrival.objects.create(
            run=run, person=guest, guest_code="guest-999", arrival_order=1,
            due_at=run.simulation_time, arrived_at=run.simulation_time,
            status=V3ScheduledGuestArrival.Status.ARRIVED, profile={},
        )
        request = request_checkin(run, guest, run.simulation_time)
        receptionist = run.people.get(code="receptionist-001")
        self.assertEqual(receptionist_service_commitment(
            run, receptionist, run.simulation_time,
        ), V3GuestCheckIn.ServiceCommitment.VOLUNTARY)
        self.assertIn(receptionist, eligible_receptionists_for_checkin(run))

        choice = freeze_receptionist_checkin_choice(run.pk, receptionist.pk)
        accept_option = next(option for option in choice.packet["options"]
                             if option["id"].startswith("accept-checkin:"))
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {
            "request_id": choice.packet["request_id"],
            "option_id": accept_option["id"], "provider": "scripted",
        }}
        choice.save(update_fields=["status", "answer"])
        _, service, _ = apply_receptionist_checkin_choice(choice.pk)
        self.assertEqual(service.service_commitment,
                         V3GuestCheckIn.ServiceCommitment.VOLUNTARY)
        self.assertEqual(service.service_due_at, 65_100)
        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        try:
            command, _ = submit_run_command(
                run.pk, idempotency_key="off-duty-reception-cross-shift",
                kind=RunCommand.Kind.ADVANCE,
            )
            claim_next_run_command(run.pk, owner, generation)
            _, result = advance_one(
                Run.objects.get(pk=run.pk), runtime=None, owner_id=owner,
                fencing_generation=generation, command_id=command.pk,
            )
            service.refresh_from_db()
            self.assertEqual(result["simulation_time"], 65_100)
            self.assertEqual(service.status, V3GuestCheckIn.Status.TRAVELLING)
        finally:
            release_run_lease(run.pk, owner, generation)
        self.assertEqual(V3GuestRoomAssignment.objects.filter(person=guest).count(), 1)

    def test_definition_three_persists_frozen_arrivals_after_the_run_start(self):
        start = HotelStart("first_hotel", 70_000, 4, 4, 1)
        run = create_run(start, HotelSettings(seed=809), scenario_definition_version="3")

        self.assertEqual(run.scenario_manifest["definition_version"], "3")
        self.assertNotIn("meal_service_windows", run.v3_configuration["effective_settings"])
        self.assertEqual(set(run.people.filter(role=Person.Role.GUEST).values_list("code", flat=True)),
                         {"guest-003", "guest-004"})
        initial_knowledge_sources = set(Evidence.objects.filter(
            run=run, predicate="personal_room_assignment",
        ).values_list("source", flat=True))
        self.assertEqual(initial_knowledge_sources, {"first_hotel_definition_v3"})
        arrivals = list(V3ScheduledGuestArrival.objects.filter(run=run).order_by("arrival_order"))
        self.assertEqual([item.guest_code for item in arrivals], ["guest-001", "guest-002"])
        self.assertEqual([item.due_at for item in arrivals], [71_800, 71_800])
        self.assertTrue(all(item.status == V3ScheduledGuestArrival.Status.PENDING
                            and item.person_id is None for item in arrivals))
        self.assertTrue(all(item.profile["hunger_growth_per_hour"]
                            and item.profile["fatigue_recovery_seconds"] for item in arrivals))
        self.assertEqual(set(run.v3_guest_room_assignments.values_list("room__code", flat=True)),
                         {"room-003", "room-004"})
        self.assertEqual(set(run.v3_housekeeping_obligations.values_list("room__code", flat=True)),
                         {"room-003", "room-004"})
        receptionists = list(run.people.filter(job_code="receptionist").order_by("code"))
        self.assertEqual([person.staff_schedule_code for person in receptionists], [
            "r_day_reception", "r_swing_reception", "r_night_reception",
        ])
        self.assertTrue(all(person.supervisor.code == "staff-manager"
                            and person.location.code == "lobby" for person in receptionists))

    def test_default_definition_twenty_three_persists_staggered_solo_arrivals(self):
        run = _create_run(
            HotelStart("first_hotel", 70_000, 4, 4, 1), HotelSettings(seed=825),
        )

        self.assertEqual(run.scenario_manifest["definition_version"], "23")
        self.assertEqual(run.v3_configuration["arrival_policy"], {
            "seconds_after_start_by_guest_code": {
                "guest-001": 1800, "guest-002": 2700,
            },
            "arrivals_by_guest_count": {"1": 0, "4": 2, "12": 2},
        })
        arrivals = list(run.v3_scheduled_guest_arrivals.order_by("arrival_order"))
        self.assertEqual([item.guest_code for item in arrivals], ["guest-001", "guest-002"])
        self.assertEqual([item.due_at for item in arrivals], [71_800, 72_700])
        self.assertTrue(all(item.person_id is None for item in arrivals))
        self.assertEqual(
            set(run.people.filter(role=Person.Role.GUEST).values_list("code", flat=True)),
            {"guest-003", "guest-004"},
        )
        initial_knowledge_sources = set(Evidence.objects.filter(
            run=run, predicate="personal_room_assignment",
        ).values_list("source", flat=True))
        self.assertEqual(initial_knowledge_sources, {"first_hotel_definition_v23"})
        staff_meal_sources = set(Evidence.objects.filter(
            run=run, owner__role=Person.Role.STAFF, predicate="meal_service_schedule",
        ).values_list("source", flat=True))
        self.assertEqual(staff_meal_sources, {"first_hotel_definition_v23"})
        self.assertTrue(all(not item.party_code for item in run.people.filter(
            role=Person.Role.GUEST,
        )))

    def test_default_definition_twenty_three_keeps_single_guest_in_house(self):
        run = _create_run(
            HotelStart("first_hotel", 70_000, 1, 4, 1), HotelSettings(seed=826),
        )

        self.assertEqual(run.scenario_manifest["definition_version"], "23")
        self.assertFalse(run.v3_scheduled_guest_arrivals.exists())
        guest = run.people.get(role=Person.Role.GUEST)
        self.assertIsNotNone(guest.v3_room_assignment)
        self.assertFalse(guest.party_code)

    def test_explicit_definition_four_keeps_continuous_service_contract(self):
        from world.scenarios.manifest import run_supports_first_hotel_meal_windows

        run = _create_run(
            HotelStart("first_hotel", 70_000, 4, 4, 1), HotelSettings(seed=8241),
            scenario_definition_version="4",
        )

        self.assertEqual(run.scenario_manifest["definition_version"], "4")
        self.assertNotIn("meal_service_windows", run.v3_configuration["effective_settings"])
        self.assertFalse(run_supports_first_hotel_meal_windows(run))

    def test_definition_five_seeds_only_in_house_guests_and_receptionists_with_schedule_knowledge(self):
        run = _create_run(
            HotelStart("first_hotel", 70_000, 4, 4, 1), HotelSettings(seed=8242),
            scenario_definition_version="5",
        )

        facts = Evidence.objects.filter(run=run, predicate="meal_service_schedule")
        self.assertEqual(set(facts.values_list("owner__code", flat=True)), {
            "guest-003", "guest-004", "receptionist-001", "receptionist-002",
            "receptionist-003",
        })
        for fact in facts:
            self.assertEqual(fact.subject_kind, "world")
            self.assertEqual(fact.subject_code, "restaurant")
            self.assertEqual(fact.value, run.v3_configuration[
                "effective_settings"]["meal_service_windows"])
            self.assertEqual(fact.source, "first_hotel_definition_v5")
            self.assertEqual(fact.kind, EvidenceKind.GENERATED.value)
            self.assertEqual(fact.learned_at, run.simulation_time)
            self.assertEqual(fact.effective_at, run.simulation_time)
            self.assertIsNone(fact.event_id)

        self.assertFalse(facts.filter(owner__job_code=StaffJobName.COOK.value).exists())
        self.assertFalse(facts.filter(owner__code__in=("guest-001", "guest-002")).exists())
        self.assertEqual(run.v3_scheduled_guest_arrivals.filter(status="pending").count(), 2)

    def test_meal_schedule_reaches_only_owner_narration_when_meal_choice_is_relevant(self):
        from world.v3.narrator_contract import narrator_input

        run = _create_run(HotelStart("first_hotel", 70_000, 4, 4, 1),
                          HotelSettings(seed=8243), scenario_definition_version="5")
        guest = run.people.get(code="guest-003")
        guest.hunger = guest.hunger_tolerance
        guest.fatigue = 0
        guest.recreation = Decimal("0")
        guest.save(update_fields=["hunger", "fatigue", "recreation"])
        choice = freeze_guest_choice(run.pk, guest.pk)
        packet = DecisionPacket.model_validate(choice.packet)
        own_fact = next(item for item in packet.known_evidence
                        if item.predicate == "meal_service_schedule")
        self.assertEqual(own_fact.value, run.v3_configuration[
            "effective_settings"]["meal_service_windows"])
        narrated_schedule = next(item for item in narrator_input(packet).evidence
                                 if item.predicate == "meal_service_schedule")
        self.assertEqual(narrated_schedule.value["breakfast"], {
            "start_seconds": 25_200, "end_seconds": 32_400,
        })

        other_guest = run.people.get(code="guest-004")
        other_guest.hunger = other_guest.hunger_tolerance
        other_guest.fatigue = 0
        other_guest.save(update_fields=["hunger", "fatigue"])
        Evidence.objects.filter(
            owner=other_guest, predicate="meal_service_schedule",
        ).delete()
        unknown_packet = DecisionPacket.model_validate(
            freeze_guest_choice(run.pk, other_guest.pk).packet,
        )
        self.assertNotIn("meal_service_schedule", {
            item.predicate for item in narrator_input(unknown_packet).evidence
        })

        irrelevant_run = _create_run(
            HotelStart("first_hotel", 70_000, 4, 4, 1), HotelSettings(seed=8244),
            scenario_definition_version="5",
        )
        irrelevant_guest = irrelevant_run.people.get(code="guest-003")
        irrelevant_guest.hunger = 0
        irrelevant_guest.fatigue = irrelevant_guest.fatigue_tolerance
        irrelevant_guest.save(update_fields=["hunger", "fatigue"])
        irrelevant_packet = DecisionPacket.model_validate(
            freeze_guest_choice(irrelevant_run.pk, irrelevant_guest.pk).packet,
        )
        self.assertNotIn("meal_service_schedule", {
            item.predicate for item in narrator_input(irrelevant_packet).evidence
        })

    def test_staggered_arrival_and_each_checkin_recover_independently(self):
        from world.v3.checkin import accept_checkin, request_checkin
        from world.v3.choices import eligible_receptionists_for_checkin
        from world.v3.worker import advance_one

        run = _create_run(
            HotelStart("first_hotel", 64_800, 4, 4, 1), HotelSettings(seed=827),
            scenario_definition_version="10",
        )
        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)

        def advance(key):
            command, _ = submit_run_command(
                run.pk, idempotency_key=key, kind=RunCommand.Kind.ADVANCE,
            )
            claim_next_run_command(run.pk, owner, generation)
            _, result = advance_one(
                Run.objects.get(pk=run.pk), runtime=None, owner_id=owner,
                fencing_generation=generation, command_id=command.pk,
            )
            return result

        def replace_worker():
            nonlocal owner, generation
            release_run_lease(run.pk, owner, generation)
            owner = uuid4()
            generation = acquire_run_lease(run.pk, owner)

        try:
            first_arrival = advance("v4-first-solo-arrival")
            self.assertEqual(first_arrival["simulation_time"], 66_600)
            self.assertEqual(len(first_arrival["arrived_guests"]), 1)
            first_guest = run.people.get(code="guest-001")
            second_arrival = run.v3_scheduled_guest_arrivals.get(guest_code="guest-002")
            self.assertEqual(second_arrival.status, V3ScheduledGuestArrival.Status.PENDING)
            self.assertEqual(second_arrival.due_at, 67_500)

            first_request = request_checkin(run, first_guest, first_arrival["simulation_time"])
            first_service = accept_checkin(
                run, eligible_receptionists_for_checkin(run)[0], first_request,
                first_arrival["simulation_time"],
            )
            replace_worker()
            self.assertEqual(advance("v4-first-service-recovery")["simulation_time"], 66_900)
            first_service.refresh_from_db()
            self.assertEqual(first_service.status, V3GuestCheckIn.Status.TRAVELLING)
            self.assertEqual(advance("v4-first-room-travel-recovery")["simulation_time"], 66_960)
            first_service.refresh_from_db()
            self.assertEqual(first_service.status, V3GuestCheckIn.Status.COMPLETE)

            second_result = advance("v4-second-solo-arrival")
            self.assertEqual(second_result["simulation_time"], 67_500)
            self.assertEqual(len(second_result["arrived_guests"]), 1)
            second_guest = run.people.get(code="guest-002")
            self.assertFalse(first_guest.party_code)
            self.assertFalse(second_guest.party_code)
            self.assertEqual(first_service.guest_id, first_guest.pk)

            second_request = request_checkin(run, second_guest, second_result["simulation_time"])
            second_service = accept_checkin(
                run, eligible_receptionists_for_checkin(run)[0], second_request,
                second_result["simulation_time"],
            )
            replace_worker()
            self.assertEqual(advance("v4-second-service-recovery")["simulation_time"], 67_800)
            second_service.refresh_from_db()
            self.assertEqual(second_service.status, V3GuestCheckIn.Status.TRAVELLING)
            self.assertEqual(advance("v4-second-room-travel-recovery")["simulation_time"], 67_860)
            second_service.refresh_from_db()
            self.assertEqual(second_service.status, V3GuestCheckIn.Status.COMPLETE)

            assignments = list(V3GuestRoomAssignment.objects.filter(
                person__in=(first_guest, second_guest),
            ).values_list("person_id", "room_id"))
            self.assertEqual(len(assignments), 2)
            self.assertEqual(len({room_id for _, room_id in assignments}), 2)
            self.assertEqual(V3GuestCheckIn.objects.filter(
                guest__in=(first_guest, second_guest), status=V3GuestCheckIn.Status.COMPLETE,
            ).count(), 2)
            for checkin in (first_service, second_service):
                self.assertEqual(Evidence.objects.filter(
                    owner=checkin.guest,
                    predicate="personal_room_assignment",
                    event__kind="v3.guest.checkin_completed",
                ).count(), 1)
        finally:
            release_run_lease(run.pk, owner, generation)

    def test_simultaneous_definition_three_arrivals_materialize_after_worker_reconstruction(self):
        from world.v3.worker import advance_one

        run = create_run(HotelStart("first_hotel", 70_000, 4, 4, 1),
                         HotelSettings(seed=808), scenario_definition_version="3")
        first_owner = uuid4()
        first_generation = acquire_run_lease(run.pk, first_owner)
        runtime = runtime_from_sql_snapshot(
            run.pk, owner_id=first_owner, fencing_generation=first_generation,
        )
        release_run_lease(run.pk, first_owner, first_generation)

        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        try:
            command, _ = submit_run_command(
                run.pk, idempotency_key="first-arrival-boundary", kind=RunCommand.Kind.ADVANCE,
            )
            claim_next_run_command(run.pk, owner, generation)
            runtime, result = advance_one(
                Run.objects.get(pk=run.pk), runtime=None, owner_id=owner,
                fencing_generation=generation, command_id=command.pk,
            )
            self.assertEqual(result["simulation_time"], 71_800)
            self.assertEqual(len(result["arrived_guests"]), 2)
            arrivals = list(V3ScheduledGuestArrival.objects.filter(run=run).order_by("arrival_order"))
            self.assertTrue(all(item.status == V3ScheduledGuestArrival.Status.ARRIVED
                                and item.arrived_at == 71_800 and item.person_id for item in arrivals))
            self.assertTrue(all(not item.person.party_code for item in arrivals))
            self.assertEqual(set(run.people.filter(role=Person.Role.GUEST).values_list("code", flat=True)),
                             {"guest-001", "guest-002", "guest-003", "guest-004"})
            self.assertEqual(run.events.filter(kind="v3.guest.arrived").count(), 2)
            self.assertEqual(run.v3_guest_room_assignments.count(), 2)
        finally:
            release_run_lease(run.pk, owner, generation)

    def test_definition_three_bootstraps_owner_room_knowledge_without_checkin_events(self):
        run = create_run(HotelStart("first_hotel", 70_000, 4, 4, 1),
                         HotelSettings(seed=811), scenario_definition_version="3")

        guests = list(run.people.filter(role=Person.Role.GUEST).order_by("code"))
        for guest in guests:
            assignment = guest.v3_room_assignment
            facts = list(Evidence.objects.filter(
                run=run,
                owner=guest,
                predicate="personal_room_assignment",
            ))
            self.assertEqual(len(facts), 1)
            self.assertEqual(facts[0].value, {"room_code": assignment.room.code})
            self.assertEqual(facts[0].source, "first_hotel_definition_v3")
            self.assertEqual(facts[0].learned_at, run.simulation_time)
            self.assertEqual(facts[0].effective_at, run.simulation_time)
            self.assertIsNone(facts[0].event_id)

        first, second = guests
        self.assertNotEqual(first.v3_room_assignment.room.code, second.v3_room_assignment.room.code)
        self.assertFalse(Evidence.objects.filter(
            owner=first,
            predicate="personal_room_assignment",
            value__room_code=second.v3_room_assignment.room.code,
        ).exists())

        from world.v3.projections import serialize_run
        projection = serialize_run(run)
        self.assertEqual(projection["guest_counts"], {
            "expected": 4, "present": 2, "pending_arrivals": 2,
        })
        projected = {person["code"]: person for person in projection["people"]}
        self.assertTrue(all("personal_room_code" not in person for person in projected.values()))
        self.assertNotIn("guest-001", projected)
        from world.people.projections import serialize_person
        owner_detail = serialize_person(run, "guest-003")
        own_room_facts = [item for item in owner_detail["known_evidence"]
                          if item["predicate"] == "personal_room_assignment"]
        self.assertEqual([item["value"] for item in own_room_facts],
                         [{"room_code": "room-003"}])

    def test_qwen_receives_only_relevant_owner_room_knowledge(self):
        from world.v3.narrator_contract import narrator_input

        run = create_run(HotelStart("first_hotel", 70_000, 1, 4, 1),
                         HotelSettings(seed=810), scenario_definition_version="3")
        guest = run.people.get(code="guest-001")
        guest.fatigue = guest.fatigue_tolerance
        guest.hunger = guest.hunger_tolerance
        guest.save(update_fields=["fatigue", "hunger"])

        choice = freeze_guest_choice(run.pk, guest.pk)
        packet = DecisionPacket.model_validate(choice.packet)
        room_fact = next(item for item in packet.known_evidence
                         if item.predicate == "personal_room_assignment")
        facts = narrator_input(packet)
        self.assertEqual(room_fact.value["room_code"], guest.v3_room_assignment.room.code)
        self.assertTrue(any(
            item.predicate == "personal_room_assignment"
            and item.value == {"room_code": guest.v3_room_assignment.room.code}
            for item in facts.evidence
        ))

        unknown_run = create_run(HotelStart("first_hotel", 70_000, 1, 4, 1),
                                 HotelSettings(seed=807), scenario_definition_version="3")
        unknown_guest = unknown_run.people.get(code="guest-001")
        unknown_guest.hunger = unknown_guest.hunger_tolerance
        unknown_guest.fatigue = unknown_guest.fatigue_tolerance
        unknown_guest.save(update_fields=["hunger", "fatigue"])
        Evidence.objects.filter(
            owner=unknown_guest, predicate="personal_room_assignment",
        ).delete()
        without_communication = freeze_guest_choice(unknown_run.pk, unknown_guest.pk)
        unknown_packet = DecisionPacket.model_validate(without_communication.packet)
        self.assertIsNone(unknown_packet.person.personal_room_code)
        self.assertNotIn("personal_room_assignment", {
            item.predicate for item in narrator_input(unknown_packet).evidence
        })

        stale_run = create_run(HotelStart("first_hotel", 70_000, 4, 4, 1),
                               HotelSettings(seed=801), scenario_definition_version="3")
        stale_guest = stale_run.people.get(code="guest-003")
        known_room_code = stale_guest.v3_room_assignment.room.code
        changed_room = stale_run.locations.exclude(code=known_room_code).filter(
            code__startswith="room-",
        ).order_by("code").first()
        stale_guest.fatigue = 0
        stale_guest.hunger = stale_guest.hunger_tolerance
        stale_guest.save(update_fields=["fatigue", "hunger"])
        assignment = stale_guest.v3_room_assignment
        assignment.room = changed_room
        assignment.save(update_fields=["room"])
        stale_guest.location = changed_room
        stale_guest.save(update_fields=["location"])
        self.assertNotEqual(assignment.room.code, known_room_code)
        stale_choice = freeze_guest_choice(stale_run.pk, stale_guest.pk)
        stale_packet = DecisionPacket.model_validate(stale_choice.packet)
        self.assertEqual(stale_packet.person.personal_room_code, known_room_code)
        self.assertEqual(next(
            item.value["room_code"] for item in stale_packet.known_evidence
            if item.predicate == "personal_room_assignment"
        ), known_room_code)
        self.assertTrue(any(
            item.predicate == "personal_room_assignment"
            and item.value == {"room_code": known_room_code}
            for item in narrator_input(stale_packet).evidence
        ))

    def test_checkin_reservation_is_private_until_receptionist_communicates_room(self):
        from world.v3.checkin import (
            accept_checkin, arrive_in_room, request_checkin, settle_checkin_service,
        )
        from world.v3.worker import advance_one

        run = create_run(HotelStart("first_hotel", 64_800, 4, 4, 1),
                         HotelSettings(seed=806), scenario_definition_version="3")
        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        try:
            command, _ = submit_run_command(
                run.pk, idempotency_key="arrival-before-checkin", kind=RunCommand.Kind.ADVANCE,
            )
            claim_next_run_command(run.pk, owner, generation)
            _, result = advance_one(
                Run.objects.get(pk=run.pk), runtime=None, owner_id=owner,
                fencing_generation=generation, command_id=command.pk,
            )
            self.assertEqual(result["simulation_time"], 66_600)
        finally:
            release_run_lease(run.pk, owner, generation)

        run.refresh_from_db()
        guest = run.people.get(code="guest-001")
        receptionist = run.people.get(code="receptionist-002")
        from world.v3.choices import freeze_arriving_guest_choice
        from world.v3.narrator_contract import narrator_input
        frozen_arrival = DecisionPacket.model_validate(
            freeze_arriving_guest_choice(run.pk, guest.pk).packet,
        )
        narrated_arrival = narrator_input(frozen_arrival)
        self.assertEqual(narrated_arrival.guest_checkin_situation.request_status, "not_requested")
        self.assertEqual({option.kind for option in narrated_arrival.options}, {"guest_checkin"})
        self.assertNotIn("personal_room_assignment",
                         {item.predicate for item in narrated_arrival.evidence})
        request = request_checkin(run, guest, run.simulation_time)
        with self.assertRaisesRegex(ValueError, "on shift"):
            accept_checkin(run, run.people.get(code="receptionist-001"), request, run.simulation_time)
        request = accept_checkin(run, receptionist, request, run.simulation_time)
        self.assertEqual(request.status, V3GuestCheckIn.Status.SERVICING)
        self.assertEqual(request.reserved_room.code, "room-001")
        self.assertFalse(V3GuestRoomAssignment.objects.filter(person=guest).exists())
        self.assertFalse(Evidence.objects.filter(
            owner=guest, predicate="personal_room_assignment",
        ).exists())
        self.assertNotIn("personal_room_assignment",
                         {item.predicate for item in narrator_input(frozen_arrival).evidence})

        completed_at = request.service_due_at
        request = settle_checkin_service(run, request, completed_at)
        self.assertEqual(request.status, V3GuestCheckIn.Status.TRAVELLING)
        assignment = V3GuestRoomAssignment.objects.get(person=guest)
        self.assertEqual(assignment.room.code, "room-001")
        fact = Evidence.objects.get(owner=guest, predicate="personal_room_assignment")
        self.assertEqual(fact.value, {"room_code": "room-001"})
        self.assertEqual(fact.kind, EvidenceKind.REPORTED.value)
        self.assertEqual(fact.event.kind, "v3.guest.checkin_completed")
        self.assertEqual(fact.learned_at, completed_at)

        run.simulation_time = completed_at
        run.save(update_fields=["simulation_time"])
        guest.thirst = Decimal("0.250")
        guest.save(update_fields=["thirst"])
        run.revision += 1
        run.save(update_fields=["revision"])
        with self.assertRaisesRegex(DecisionError, "completing check-in"):
            freeze_guest_choice(run.pk, guest.pk)

        request = arrive_in_room(run, request, request.travel_due_at)
        run.simulation_time = request.completed_at
        run.save(update_fields=["simulation_time"])
        guest.refresh_from_db()
        self.assertEqual(request.status, V3GuestCheckIn.Status.COMPLETE)
        self.assertEqual(guest.location.code, "room-001")
        guest.thirst = Decimal("0")
        guest.fatigue = guest.fatigue_tolerance
        guest.hunger = guest.hunger_tolerance
        guest.save(update_fields=["thirst", "fatigue", "hunger"])
        run.revision += 1
        run.save(update_fields=["revision"])
        from world.v3.narrator_contract import narrator_input
        communicated_choice = freeze_guest_choice(run.pk, guest.pk)
        communicated_packet = DecisionPacket.model_validate(communicated_choice.packet)
        self.assertEqual(communicated_packet.person.personal_room_code, "room-001")
        self.assertTrue(any(
            item.predicate == "personal_room_assignment"
            and item.value == {"room_code": "room-001"}
            for item in narrator_input(communicated_packet).evidence
        ))

    def test_checkin_communicates_schedule_only_when_known_receptionist_completes_service(self):
        from world.v3.checkin import accept_checkin, request_checkin, settle_checkin_service
        from world.v3.worker import advance_one

        run = _create_run(HotelStart("first_hotel", 64_800, 4, 4, 1),
                          HotelSettings(seed=8061), scenario_definition_version="13")
        run.people.update(hunger=0, fatigue=0, thirst=0, recreation=0,
                          recreation_growth_remainder=0)
        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        try:
            command, _ = submit_run_command(
                run.pk, idempotency_key="arrival-before-schedule-checkin",
                kind=RunCommand.Kind.ADVANCE,
            )
            claim_next_run_command(run.pk, owner, generation)
            advance_one(Run.objects.get(pk=run.pk), runtime=None, owner_id=owner,
                        fencing_generation=generation, command_id=command.pk)
        finally:
            release_run_lease(run.pk, owner, generation)

        run.refresh_from_db()
        guest = run.people.get(code="guest-001")
        receptionist = run.people.get(code="receptionist-002")
        self.assertFalse(Evidence.objects.filter(
            owner=guest, predicate="meal_service_schedule",
        ).exists())
        self.assertTrue(Evidence.objects.filter(
            owner=receptionist, predicate="meal_service_schedule",
        ).exists())
        request = request_checkin(run, guest, run.simulation_time)
        request = accept_checkin(run, receptionist, request, run.simulation_time)
        self.assertFalse(Evidence.objects.filter(
            owner=guest, predicate="meal_service_schedule",
        ).exists())
        completed_at = request.service_due_at
        request = settle_checkin_service(run, request, completed_at)
        fact = Evidence.objects.get(owner=guest, predicate="meal_service_schedule")
        self.assertEqual(fact.value, run.v3_configuration[
            "effective_settings"]["meal_service_windows"])
        self.assertEqual(fact.kind, EvidenceKind.REPORTED.value)
        self.assertEqual(fact.event_id, WorldEvent.objects.get(
            run=run, kind="v3.guest.checkin_completed", person=guest,
        ).pk)
        self.assertEqual(fact.learned_at, completed_at)

    def test_arrival_request_and_receptionist_acceptance_are_separate_d1_choices(self):
        from world.v3.worker import resolve_guest_one, resolve_receptionist_one

        run = create_run(HotelStart("first_hotel", 64_800, 4, 4, 1),
                         HotelSettings(seed=805), scenario_definition_version="3")
        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        try:
            command, _ = submit_run_command(
                run.pk, idempotency_key="checkin-arrival-boundary", kind=RunCommand.Kind.ADVANCE,
            )
            claim_next_run_command(run.pk, owner, generation)
            _, arrived = __import__("world.v3.worker", fromlist=["advance_one"]).advance_one(
                Run.objects.get(pk=run.pk), runtime=None, owner_id=owner,
                fencing_generation=generation, command_id=command.pk,
            )
            self.assertEqual(arrived["simulation_time"], 66_600)
            run.refresh_from_db()
            guest = run.people.get(code="guest-001")
            from world.v3.choices import freeze_arriving_guest_choice
            arrival_packet = DecisionPacket.model_validate(
                freeze_arriving_guest_choice(run.pk, guest.pk).packet,
            )
            _body, criteria = build_decision_body(arrival_packet, "d1:3b-v2-32768")
            self.assertEqual(set(criteria), {"checkin:request", "checkin:defer"})

            class CheckInChoiceProvider:
                reception_options = []

                def choose(self, packet):
                    if packet.person.staff_profile is None:
                        option_id = "checkin:request"
                    else:
                        self.reception_options = [option.id for option in packet.options]
                        option_id = next(option.id for option in packet.options
                                         if option.id.startswith("accept-checkin:"))
                    return ChoiceAnswer(
                        request_id=packet.request_id, option_id=option_id, provider="scripted",
                    ), {}

            provider = CheckInChoiceProvider()
            with patch("world.v3.choices.provider_for", return_value=provider):
                _, guest_result = resolve_guest_one(
                    run, runtime=None, owner_id=owner, fencing_generation=generation,
                    command_id=None,
                )
                guest = run.people.get(code="guest-001")
                checkin = V3GuestCheckIn.objects.get(guest=guest)
                self.assertEqual(guest_result["checkin_status"], V3GuestCheckIn.Status.WAITING)
                self.assertFalse(V3GuestRoomAssignment.objects.filter(person=guest).exists())
                self.assertIsNone(checkin.receptionist_id)
                from world.people.projections import serialize_person
                self.assertEqual(
                    serialize_person(run, guest.code)["guest_check_in"],
                    {"status": "waiting", "wait_deadline": checkin.patience_deadline},
                )
                from world.reception.projections import reception_service_projection
                from world.v3.projections import serialize_run
                self.assertEqual(reception_service_projection(run)["guest_check_in"]["waiting"], 1)
                run_projection = serialize_run(Run.objects.get(pk=run.pk))
                self.assertEqual(run_projection["reception_service"]["guest_check_in"]["waiting"], 1)
                self.assertTrue(all("guest_check_in" not in item
                                    and "personal_room_code" not in item
                                    for item in run_projection["people"]))

                _, receptionist_result = resolve_receptionist_one(
                    Run.objects.get(pk=run.pk), runtime=None, owner_id=owner,
                    fencing_generation=generation, command_id=None,
                )
                checkin.refresh_from_db()
                self.assertEqual(receptionist_result["checkin_status"], V3GuestCheckIn.Status.SERVICING)
                self.assertEqual(len(provider.reception_options), 2)
                self.assertTrue(any(item.startswith("accept-checkin:")
                                    for item in provider.reception_options))
                self.assertTrue(any(item.startswith("defer-checkin:")
                                    for item in provider.reception_options))
                self.assertTrue(provider.reception_options[0].startswith("accept-checkin:"))
                self.assertEqual(checkin.receptionist.job_code, "receptionist")
                guest_view = serialize_person(Run.objects.get(pk=run.pk), guest.code)
                self.assertEqual(guest_view["guest_check_in"]["status"], "servicing")
            checkin.refresh_from_db()
            self.assertEqual(checkin.receptionist.job_code, "receptionist")
            self.assertIsNotNone(checkin.reserved_room_id)
            self.assertFalse(V3GuestRoomAssignment.objects.filter(person=guest).exists())
            self.assertFalse(Evidence.objects.filter(
                owner=guest, predicate="personal_room_assignment",
            ).exists())
        finally:
            release_run_lease(run.pk, owner, generation)

    def test_receptionist_can_decline_one_request_and_another_receptionist_gets_it(self):
        from world.v3.checkin import request_checkin
        from world.v3.worker import advance_one, resolve_receptionist_one

        run = create_run(HotelStart("first_hotel", 64_800, 4, 4, 1),
                         HotelSettings(seed=815), scenario_definition_version="3")
        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        try:
            command, _ = submit_run_command(
                run.pk, idempotency_key="reception-decline-arrival", kind=RunCommand.Kind.ADVANCE,
            )
            claim_next_run_command(run.pk, owner, generation)
            advance_one(Run.objects.get(pk=run.pk), runtime=None, owner_id=owner,
                        fencing_generation=generation, command_id=command.pk)
            run.refresh_from_db()
            Person.objects.filter(run=run).update(hunger=0, fatigue=0, thirst=0)
            from world.v3.checkin import receptionist_is_present
            receptionists = list(run.people.filter(job_code="receptionist").order_by("code"))
            on_duty = next(person for person in receptionists
                           if receptionist_is_present(person, run.simulation_time))
            second_receptionist = next(person for person in receptionists if person.pk != on_duty.pk)
            second_receptionist.staff_schedule_code = on_duty.staff_schedule_code
            second_receptionist.location = run.locations.get(code="lobby")
            second_receptionist.save(update_fields=["staff_schedule_code", "location"])
            guest = run.people.get(code="guest-001")
            run.v3_scheduled_guest_arrivals.exclude(person=guest).update(
                next_checkin_prompt_at=run.simulation_time + 10_000,
            )
            checkin = request_checkin(run, guest, run.simulation_time)

            class DeclineThenAcceptProvider:
                receptionist_codes = []
                offered_actions = []

                def choose(self, packet):
                    self.receptionist_codes.append(packet.person.id)
                    self.offered_actions.append([option.action.value for option in packet.options])
                    selected = next(option for option in packet.options
                                    if option.action.value == ("defer" if len(self.receptionist_codes) == 1
                                                               else "accept"))
                    return ChoiceAnswer(
                        request_id=packet.request_id, option_id=selected.id, provider="scripted",
                    ), {}

            provider = DeclineThenAcceptProvider()
            with patch("world.v3.choices.provider_for", return_value=provider):
                _, declined = resolve_receptionist_one(
                    Run.objects.get(pk=run.pk), runtime=None, owner_id=owner,
                    fencing_generation=generation, command_id=None,
                )
                checkin.refresh_from_db()
                self.assertEqual(declined["checkin_status"], V3GuestCheckIn.Status.WAITING)
                self.assertTrue(declined["deferred"])
                self.assertEqual(V3GuestCheckInDeferral.objects.filter(checkin=checkin).count(), 1)
                self.assertTrue(next_choice_available(Run.objects.get(pk=run.pk)))
                _, accepted = resolve_receptionist_one(
                    Run.objects.get(pk=run.pk), runtime=None, owner_id=owner,
                    fencing_generation=generation, command_id=None,
                )

            checkin.refresh_from_db()
            self.assertEqual(accepted["checkin_status"], V3GuestCheckIn.Status.SERVICING)
            self.assertEqual(len(set(provider.receptionist_codes)), 2)
            self.assertTrue(all("defer" in actions for actions in provider.offered_actions))
            self.assertNotEqual(checkin.receptionist.code, provider.receptionist_codes[0])
            self.assertEqual(V3GuestCheckInDeferral.objects.get(checkin=checkin).receptionist.code,
                             provider.receptionist_codes[0])
            self.assertIsNone(resolve_receptionist_one(
                Run.objects.get(pk=run.pk), runtime=None, owner_id=owner,
                fencing_generation=generation, command_id=None,
            ))
        finally:
            release_run_lease(run.pk, owner, generation)

    def test_all_receptionists_can_decline_and_patience_deadline_survives_worker_restart(self):
        from world.v3.checkin import receptionist_is_present, request_checkin
        from world.v3.worker import advance_one, resolve_receptionist_one

        run = create_run(HotelStart("first_hotel", 64_800, 4, 4, 1),
                         HotelSettings(seed=816), scenario_definition_version="3")
        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        worker = None
        try:
            command, _ = submit_run_command(
                run.pk, idempotency_key="all-receptionists-decline-arrival", kind=RunCommand.Kind.ADVANCE,
            )
            claim_next_run_command(run.pk, owner, generation)
            advance_one(Run.objects.get(pk=run.pk), runtime=None, owner_id=owner,
                        fencing_generation=generation, command_id=command.pk)
            run.refresh_from_db()
            Person.objects.filter(run=run).update(hunger=0, fatigue=0, thirst=0)
            guest = run.people.get(code="guest-001")
            run.v3_scheduled_guest_arrivals.exclude(person=guest).update(
                next_checkin_prompt_at=run.simulation_time + 10_000,
            )
            checkin = request_checkin(run, guest, run.simulation_time)
            active = next(person for person in run.people.filter(job_code="receptionist").order_by("code")
                          if receptionist_is_present(person, run.simulation_time))
            run.people.filter(job_code="receptionist").exclude(pk=active.pk).update(
                location=run.locations.get(code="restaurant"),
            )

            class DeclineProvider:
                def choose(self, packet):
                    option = next(item for item in packet.options if item.action.value == "defer")
                    return ChoiceAnswer(
                        request_id=packet.request_id, option_id=option.id, provider="scripted",
                    ), {}

            with patch("world.v3.choices.provider_for", return_value=DeclineProvider()):
                _, declined = resolve_receptionist_one(
                    Run.objects.get(pk=run.pk), runtime=None, owner_id=owner,
                    fencing_generation=generation, command_id=None,
                )
            self.assertTrue(declined["deferred"])
            self.assertFalse(next_choice_available(Run.objects.get(pk=run.pk)))
            self.assertEqual(V3GuestCheckInDeferral.objects.filter(checkin=checkin).count(), 1)

            command, _ = submit_run_command(
                run.pk, idempotency_key="declined-checkin-patience-after-restart",
                kind=RunCommand.Kind.ADVANCE,
            )
            release_run_lease(run.pk, owner, generation)
            owner = None
            worker = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
            self.assertTrue(worker.run_once())
            checkin.refresh_from_db()
            run.refresh_from_db()
            self.assertEqual(checkin.status, V3GuestCheckIn.Status.EXPIRED)
            self.assertEqual(checkin.closed_at, checkin.patience_deadline)
            self.assertGreaterEqual(run.simulation_time, checkin.patience_deadline)
            self.assertTrue(V3GuestCheckInDeferral.objects.filter(checkin=checkin).exists())
        finally:
            if worker is not None:
                worker.close()
            if owner is not None:
                release_run_lease(run.pk, owner, generation)

    def test_arriving_guest_sees_unattended_desk_without_automatic_service(self):
        from world.v3.choices import freeze_arriving_guest_choice
        from world.v3.worker import advance_one

        run = create_run(HotelStart("first_hotel", 70_000, 4, 4, 1),
                         HotelSettings(seed=800), scenario_definition_version="3")
        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        try:
            command, _ = submit_run_command(
                run.pk, idempotency_key="unattended-checkin-arrival", kind=RunCommand.Kind.ADVANCE,
            )
            claim_next_run_command(run.pk, owner, generation)
            advance_one(
                Run.objects.get(pk=run.pk), runtime=None, owner_id=owner,
                fencing_generation=generation, command_id=command.pk,
            )
            run.refresh_from_db()
            run.people.filter(job_code="receptionist").update(
                location=run.locations.get(code="restaurant"),
            )
            guest = run.people.get(code="guest-001")
            choice = freeze_arriving_guest_choice(
                run.pk, guest.pk, owner_id=owner, fencing_generation=generation,
            )
            packet = DecisionPacket.model_validate(choice.packet)
            self.assertEqual(packet.guest_checkin_situation.desk_status, "unattended")
            self.assertEqual(
                {option.action for option in packet.options}, {"request", "defer"},
            )
            self.assertFalse(V3GuestCheckIn.objects.filter(guest=guest).exists())
        finally:
            release_run_lease(run.pk, owner, generation)

    def test_arriving_guest_keeps_an_eligible_lobby_water_choice_alongside_checkin(self):
        from world.v3.choices import freeze_arriving_guest_choice, next_choice_available
        from world.v3.worker import advance_one, resolve_guest_one

        run = create_run(HotelStart("first_hotel", 64_800, 4, 4, 1),
                         HotelSettings(seed=812), scenario_definition_version="3")
        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        try:
            command, _ = submit_run_command(
                run.pk, idempotency_key="arrival-lobby-water-boundary",
                kind=RunCommand.Kind.ADVANCE,
            )
            claim_next_run_command(run.pk, owner, generation)
            advance_one(
                Run.objects.get(pk=run.pk), runtime=None, owner_id=owner,
                fencing_generation=generation, command_id=command.pk,
            )
            run.refresh_from_db()
            guest = run.people.get(code="guest-001")
            other_arrival = run.v3_scheduled_guest_arrivals.get(guest_code="guest-002")
            other_arrival.next_checkin_prompt_at = run.simulation_time + 1_000
            other_arrival.save(update_fields=["next_checkin_prompt_at"])
            guest.thirst = Decimal("0.250")
            guest.save(update_fields=["thirst"])
            packet = DecisionPacket.model_validate(
                freeze_arriving_guest_choice(
                    run.pk, guest.pk, owner_id=owner, fencing_generation=generation,
                ).packet,
            )
            self.assertEqual(
                {option.id for option in packet.options if option.kind == "guest_checkin"},
                {"checkin:request", "checkin:defer"},
            )
            self.assertIn("water:drink-here", {option.id for option in packet.options})

            class DrinkWaterProvider:
                def choose(self, frozen_packet):
                    return ChoiceAnswer(
                        request_id=frozen_packet.request_id,
                        option_id="water:drink-here", provider="scripted",
                    ), {}

            with patch("world.v3.choices.provider_for", return_value=DrinkWaterProvider()):
                _, result = resolve_guest_one(
                    Run.objects.get(pk=run.pk), runtime=None, owner_id=owner,
                    fencing_generation=generation, command_id=None,
                )
            journey = V3WaterJourney.objects.get(pk=result["water_journey_id"])
            self.assertEqual(journey.status, V3WaterJourney.Status.DRINKING)
            self.assertEqual(journey.active_person_id, guest.pk)
            self.assertFalse(V3GuestCheckIn.objects.filter(guest=guest).exists())
            self.assertFalse(next_choice_available(Run.objects.get(pk=run.pk)))
            with self.assertRaisesRegex(DecisionError, "busy with a water action"):
                freeze_arriving_guest_choice(run.pk, guest.pk)
        finally:
            release_run_lease(run.pk, owner, generation)

    def test_simultaneous_solo_arrivals_queue_independently_for_checkin_and_rooms(self):
        from world.v3.checkin import accept_checkin, request_checkin
        from world.v3.worker import advance_one, resolve_receptionist_one

        run = _create_run(HotelStart("first_hotel", 64_800, 4, 4, 1),
                          HotelSettings(seed=799), scenario_definition_version="10")
        second_arrival = run.v3_scheduled_guest_arrivals.get(guest_code="guest-002")
        second_arrival.due_at = run.v3_scheduled_guest_arrivals.get(
            guest_code="guest-001",
        ).due_at
        second_arrival.save(update_fields=["due_at"])
        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        try:
            command, _ = submit_run_command(
                run.pk, idempotency_key="queued-checkin-arrival", kind=RunCommand.Kind.ADVANCE,
            )
            claim_next_run_command(run.pk, owner, generation)
            _, arrived = advance_one(
                Run.objects.get(pk=run.pk), runtime=None, owner_id=owner,
                fencing_generation=generation, command_id=command.pk,
            )
            self.assertEqual(arrived["simulation_time"], 66_600)
            run.refresh_from_db()
            guest_one = run.people.get(code="guest-001")
            guest_two = run.people.get(code="guest-002")
            self.assertFalse(guest_one.party_code)
            self.assertFalse(guest_two.party_code)
            receptionist = run.people.get(code="receptionist-002")
            first = request_checkin(run, guest_one, run.simulation_time)
            second = request_checkin(run, guest_two, run.simulation_time)
            first = accept_checkin(run, receptionist, first, run.simulation_time)
            self.assertEqual(first.status, V3GuestCheckIn.Status.SERVICING)
            self.assertEqual(second.status, V3GuestCheckIn.Status.WAITING)
            release_run_lease(run.pk, owner, generation)
            owner = uuid4()
            generation = acquire_run_lease(run.pk, owner)
            self.assertIsNone(resolve_receptionist_one(
                Run.objects.get(pk=run.pk), runtime=None, owner_id=owner,
                fencing_generation=generation, command_id=None,
            ))

            command, _ = submit_run_command(
                run.pk, idempotency_key="queued-checkin-service-boundary",
                kind=RunCommand.Kind.ADVANCE,
            )
            claim_next_run_command(run.pk, owner, generation)
            _, completed = advance_one(
                Run.objects.get(pk=run.pk), runtime=None, owner_id=owner,
                fencing_generation=generation, command_id=command.pk,
            )
            self.assertEqual(completed["simulation_time"], first.service_due_at)
            first.refresh_from_db()
            second.refresh_from_db()
            self.assertEqual(first.status, V3GuestCheckIn.Status.TRAVELLING)
            self.assertEqual(second.status, V3GuestCheckIn.Status.WAITING)

            class AcceptCheckInProvider:
                def choose(self, packet):
                    option = next(option for option in packet.options
                                  if option.id.startswith("accept-checkin:"))
                    return ChoiceAnswer(
                        request_id=packet.request_id, option_id=option.id, provider="scripted",
                    ), {}

            with patch("world.v3.choices.provider_for", return_value=AcceptCheckInProvider()):
                _, result = resolve_receptionist_one(
                    Run.objects.get(pk=run.pk), runtime=None, owner_id=owner,
                    fencing_generation=generation, command_id=None,
                )
            second.refresh_from_db()
            self.assertEqual(result["checkin_id"], second.pk)
            self.assertEqual(second.status, V3GuestCheckIn.Status.SERVICING)
            self.assertEqual(second.receptionist_id, receptionist.pk)
            self.assertNotEqual(first.reserved_room_id, second.reserved_room_id)
            self.assertEqual(run.events.filter(kind="v3.guest.arrived").count(), 2)
            self.assertEqual(V3GuestCheckIn.objects.filter(
                run=run, status=V3GuestCheckIn.Status.SERVICING,
            ).count(), 1)
        finally:
            release_run_lease(run.pk, owner, generation)

    def test_unattended_guest_wait_reaches_its_finite_expiry(self):
        from world.v3.checkin import request_checkin
        from world.v3.worker import advance_one, resolve_receptionist_one

        run = create_run(HotelStart("first_hotel", 70_000, 4, 4, 1),
                         HotelSettings(seed=798), scenario_definition_version="3")
        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        try:
            command, _ = submit_run_command(
                run.pk, idempotency_key="unattended-expiry-arrival", kind=RunCommand.Kind.ADVANCE,
            )
            claim_next_run_command(run.pk, owner, generation)
            advance_one(
                Run.objects.get(pk=run.pk), runtime=None, owner_id=owner,
                fencing_generation=generation, command_id=command.pk,
            )
            run.refresh_from_db()
            run.people.filter(job_code="receptionist").update(
                location=run.locations.get(code="restaurant"),
            )
            Person.objects.filter(run=run).update(hunger=0, fatigue=0, thirst=0)
            guest = run.people.get(code="guest-001")
            run.v3_scheduled_guest_arrivals.exclude(person=guest).update(
                next_checkin_prompt_at=run.simulation_time + 10_000,
            )
            checkin = request_checkin(run, guest, run.simulation_time)
            self.assertFalse(next_choice_available(run))
            self.assertIsNone(resolve_receptionist_one(
                run, runtime=None, owner_id=owner,
                fencing_generation=generation, command_id=None,
            ))

            advance_index = 0
            while checkin.status == V3GuestCheckIn.Status.WAITING:
                advance_index += 1
                self.assertLessEqual(advance_index, 5)
                command, _ = submit_run_command(
                    run.pk, idempotency_key=f"unattended-expiry-boundary-{advance_index}",
                    kind=RunCommand.Kind.ADVANCE,
                )
                claim_next_run_command(run.pk, owner, generation)
                _, result = advance_one(
                    Run.objects.get(pk=run.pk), runtime=None, owner_id=owner,
                    fencing_generation=generation, command_id=command.pk,
                )
                checkin.refresh_from_db()
            self.assertEqual(checkin.status, V3GuestCheckIn.Status.EXPIRED)
            self.assertEqual(checkin.closed_at, checkin.patience_deadline)
            self.assertGreaterEqual(result["simulation_time"], checkin.patience_deadline)
            self.assertFalse(V3GuestRoomAssignment.objects.filter(person=guest).exists())
        finally:
            release_run_lease(run.pk, owner, generation)

    def test_scheduled_reception_break_pauses_and_hands_off_face_to_face_service(self):
        from world.v3.checkin import accept_checkin, receptionist_is_present, request_checkin
        from world.v3.worker import advance_one, resolve_receptionist_one

        run = create_run(HotelStart("first_hotel", 52_020, 4, 4, 1),
                         HotelSettings(seed=797), scenario_definition_version="3")
        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        try:
            command, _ = submit_run_command(
                run.pk, idempotency_key="reception-break-arrival", kind=RunCommand.Kind.ADVANCE,
            )
            claim_next_run_command(run.pk, owner, generation)
            advance_one(
                Run.objects.get(pk=run.pk), runtime=None, owner_id=owner,
                fencing_generation=generation, command_id=command.pk,
            )
            run.refresh_from_db()
            guest = run.people.get(code="guest-001")
            run.v3_scheduled_guest_arrivals.exclude(person=guest).update(
                next_checkin_prompt_at=run.simulation_time + 10_000,
            )
            Person.objects.filter(run=run).update(hunger=0, fatigue=0, thirst=0)
            day_receptionist = run.people.get(code="receptionist-001")
            break_receptionist = run.people.get(code="receptionist-002")
            self.assertTrue(receptionist_is_present(day_receptionist, run.simulation_time))
            self.assertFalse(receptionist_is_present(break_receptionist, run.simulation_time))
            checkin = request_checkin(run, guest, run.simulation_time)
            with self.assertRaisesRegex(ValueError, "on shift and at the lobby"):
                accept_checkin(run, break_receptionist, checkin, run.simulation_time)
            checkin = accept_checkin(run, day_receptionist, checkin, run.simulation_time)
            self.assertEqual(checkin.service_due_at, 54_120)

            command, _ = submit_run_command(
                run.pk, idempotency_key="reception-break-boundary", kind=RunCommand.Kind.ADVANCE,
            )
            claim_next_run_command(run.pk, owner, generation)
            _, result = advance_one(
                Run.objects.get(pk=run.pk), runtime=None, owner_id=owner,
                fencing_generation=generation, command_id=command.pk,
            )
            self.assertEqual(result["simulation_time"], 54_000)
            checkin.refresh_from_db()
            self.assertEqual(checkin.status, V3GuestCheckIn.Status.PAUSED)
            self.assertEqual(checkin.remaining_service_seconds, 120)
            self.assertIsNone(checkin.receptionist_id)

            class ResumeCheckInProvider:
                def choose(self, packet):
                    option = next(option for option in packet.options
                                  if option.id.startswith("resume-checkin:"))
                    return ChoiceAnswer(
                        request_id=packet.request_id, option_id=option.id, provider="scripted",
                    ), {}

            with patch("world.v3.choices.provider_for", return_value=ResumeCheckInProvider()):
                _, resumed = resolve_receptionist_one(
                    Run.objects.get(pk=run.pk), runtime=None, owner_id=owner,
                    fencing_generation=generation, command_id=None,
                )
            checkin.refresh_from_db()
            self.assertEqual(resumed["checkin_status"], V3GuestCheckIn.Status.SERVICING)
            self.assertEqual(checkin.receptionist_id, break_receptionist.pk)
            self.assertEqual(checkin.service_due_at, 54_120)
        finally:
            release_run_lease(run.pk, owner, generation)

    def test_shift_end_pauses_checkin_and_replacement_receptionist_resumes_after_recovery(self):
        from world.v3.checkin import accept_checkin, request_checkin
        from world.v3.worker import advance_one, resolve_receptionist_one

        run = create_run(HotelStart("first_hotel", 70_100, 4, 4, 1),
                         HotelSettings(seed=804), scenario_definition_version="3")
        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        command, _ = submit_run_command(
            run.pk, idempotency_key="checkin-shift-arrival", kind=RunCommand.Kind.ADVANCE,
        )
        claim_next_run_command(run.pk, owner, generation)
        runtime, result = advance_one(
            Run.objects.get(pk=run.pk), runtime=None, owner_id=owner,
            fencing_generation=generation, command_id=command.pk,
        )
        self.assertEqual(result["simulation_time"], 71_900)
        run.refresh_from_db()
        guest = run.people.get(code="guest-001")
        receptionist = run.people.get(code="receptionist-002")
        checkin = request_checkin(run, guest, run.simulation_time)
        checkin = accept_checkin(run, receptionist, checkin, run.simulation_time)
        self.assertEqual(checkin.service_due_at, 72_200)
        from world.v3.choices import apply_guest_checkin_choice, freeze_arriving_guest_choice
        other_guest = run.people.get(code="guest-002")
        other_choice = freeze_arriving_guest_choice(
            run.pk, other_guest.pk, owner_id=owner, fencing_generation=generation,
        )
        other_packet = DecisionPacket.model_validate(other_choice.packet)
        self.assertEqual(other_packet.guest_checkin_situation.desk_status, "busy")
        other_choice.status = V3ChoiceRequest.Status.ANSWERED
        other_choice.answer = {"answer": {
            "request_id": other_packet.request_id,
            "option_id": "checkin:defer", "provider": "scripted",
        }}
        other_choice.save(update_fields=["status", "answer"])
        apply_guest_checkin_choice(
            other_choice.pk, owner_id=owner, fencing_generation=generation,
        )
        run.v3_housekeeping_obligations.update(due_at=run.simulation_time + 10_000)
        release_run_lease(run.pk, owner, generation)

        replacement_owner = uuid4()
        replacement_generation = acquire_run_lease(run.pk, replacement_owner)
        try:
            boundary, _ = submit_run_command(
                run.pk, idempotency_key="checkin-shift-pause-boundary",
                kind=RunCommand.Kind.ADVANCE,
            )
            claim_next_run_command(run.pk, replacement_owner, replacement_generation)
            runtime, paused_result = advance_one(
                Run.objects.get(pk=run.pk), runtime=None, owner_id=replacement_owner,
                fencing_generation=replacement_generation, command_id=boundary.pk,
            )
            checkin.refresh_from_db()
            self.assertEqual(paused_result["simulation_time"], 72_000)
            self.assertEqual(checkin.status, V3GuestCheckIn.Status.PAUSED)
            self.assertEqual(checkin.remaining_service_seconds, 200)
            self.assertIsNone(checkin.receptionist_id)
            self.assertFalse(V3GuestRoomAssignment.objects.filter(person=guest).exists())
            from world.people.projections import serialize_person
            self.assertEqual(
                serialize_person(Run.objects.get(pk=run.pk), guest.code)["guest_check_in"],
                {"status": "paused"},
            )

            class ResumeProvider:
                def choose(self, packet):
                    option_id = next(option.id for option in packet.options
                                     if option.id.startswith("resume-checkin:"))
                    return ChoiceAnswer(
                        request_id=packet.request_id, option_id=option_id, provider="scripted",
                    ), {}

            with patch("world.v3.choices.provider_for", return_value=ResumeProvider()):
                runtime, resumed_result = resolve_receptionist_one(
                    Run.objects.get(pk=run.pk), runtime=runtime, owner_id=replacement_owner,
                    fencing_generation=replacement_generation, command_id=None,
                )
            checkin.refresh_from_db()
            self.assertEqual(resumed_result["checkin_status"], V3GuestCheckIn.Status.SERVICING)
            self.assertEqual(checkin.receptionist.code, "receptionist-003")
            self.assertEqual(checkin.service_due_at, 72_200)

            finish, _ = submit_run_command(
                run.pk, idempotency_key="checkin-shift-resume-completion",
                kind=RunCommand.Kind.ADVANCE,
            )
            claim_next_run_command(run.pk, replacement_owner, replacement_generation)
            _, finish_result = advance_one(
                Run.objects.get(pk=run.pk), runtime=runtime,
                owner_id=replacement_owner, fencing_generation=replacement_generation,
                command_id=finish.pk,
            )
            checkin.refresh_from_db()
            self.assertEqual(finish_result["simulation_time"], 72_200)
            self.assertEqual(checkin.status, V3GuestCheckIn.Status.TRAVELLING)
            self.assertEqual(Evidence.objects.filter(
                owner=guest, predicate="personal_room_assignment",
                event__kind="v3.guest.checkin_completed",
            ).count(), 1)
        finally:
            release_run_lease(run.pk, replacement_owner, replacement_generation)

    def test_paused_checkin_can_resume_after_guest_patience_deadline(self):
        from world.v3.checkin import accept_checkin, pause_checkin, receptionist_is_present, request_checkin
        from world.v3.worker import advance_one

        run = create_run(HotelStart("first_hotel", 70_100, 4, 4, 1),
                         HotelSettings(seed=813), scenario_definition_version="3")
        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        try:
            command, _ = submit_run_command(
                run.pk, idempotency_key="checkin-paused-after-patience", kind=RunCommand.Kind.ADVANCE,
            )
            claim_next_run_command(run.pk, owner, generation)
            advance_one(
                Run.objects.get(pk=run.pk), runtime=None, owner_id=owner,
                fencing_generation=generation, command_id=command.pk,
            )
            run.refresh_from_db()
            guest = run.people.get(code="guest-001")
            first = run.people.get(code="receptionist-002")
            successor = run.people.get(code="receptionist-003")
            checkin = accept_checkin(
                run, first, request_checkin(run, guest, run.simulation_time), run.simulation_time,
            )
            checkin = pause_checkin(
                run, checkin, checkin.service_due_at - 100, reason="shift_end",
            )
            resume_at = checkin.patience_deadline + 1
            self.assertTrue(receptionist_is_present(successor, resume_at))

            checkin = accept_checkin(run, successor, checkin, resume_at)

            self.assertEqual(checkin.status, V3GuestCheckIn.Status.SERVICING)
            self.assertEqual(checkin.receptionist_id, successor.pk)
            self.assertEqual(checkin.service_due_at, resume_at + checkin.remaining_service_seconds)
        finally:
            release_run_lease(run.pk, owner, generation)

    def test_absent_receptionist_cannot_complete_service_until_handoff_acceptance(self):
        from world.v3.checkin import accept_checkin, request_checkin
        from world.v3.worker import advance_one, resolve_receptionist_one

        run = create_run(HotelStart("first_hotel", 73_000, 4, 4, 1),
                         HotelSettings(seed=803), scenario_definition_version="3")
        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        command, _ = submit_run_command(
            run.pk, idempotency_key="checkin-absence-arrival", kind=RunCommand.Kind.ADVANCE,
        )
        claim_next_run_command(run.pk, owner, generation)
        runtime, result = advance_one(
            Run.objects.get(pk=run.pk), runtime=None, owner_id=owner,
            fencing_generation=generation, command_id=command.pk,
        )
        self.assertEqual(result["simulation_time"], 74_800)
        run.refresh_from_db()
        guest = run.people.get(code="guest-001")
        receptionist = run.people.get(code="receptionist-003")
        checkin = accept_checkin(
            run, receptionist,
            request_checkin(run, guest, run.simulation_time),
            run.simulation_time,
        )
        from world.v3.choices import apply_guest_checkin_choice, freeze_arriving_guest_choice
        other_guest = run.people.get(code="guest-002")
        other_choice = freeze_arriving_guest_choice(
            run.pk, other_guest.pk, owner_id=owner, fencing_generation=generation,
        )
        other_choice.status = V3ChoiceRequest.Status.ANSWERED
        other_choice.answer = {"answer": {
            "request_id": other_choice.packet["request_id"],
            "option_id": "checkin:defer", "provider": "scripted",
        }}
        other_choice.save(update_fields=["status", "answer"])
        apply_guest_checkin_choice(
            other_choice.pk, owner_id=owner, fencing_generation=generation,
        )
        run.locations.get(code="restaurant")
        receptionist.location = run.locations.get(code="restaurant")
        receptionist.save(update_fields=["location"])
        run.v3_housekeeping_obligations.update(due_at=run.simulation_time + 10_000)
        release_run_lease(run.pk, owner, generation)

        successor = uuid4()
        successor_generation = acquire_run_lease(run.pk, successor)
        try:
            boundary, _ = submit_run_command(
                run.pk, idempotency_key="checkin-absence-boundary", kind=RunCommand.Kind.ADVANCE,
            )
            claim_next_run_command(run.pk, successor, successor_generation)
            runtime, paused = advance_one(
                Run.objects.get(pk=run.pk), runtime=None, owner_id=successor,
                fencing_generation=successor_generation, command_id=boundary.pk,
            )
            checkin.refresh_from_db()
            self.assertEqual(paused["simulation_time"], 75_100)
            self.assertEqual(checkin.status, V3GuestCheckIn.Status.PAUSED)
            self.assertEqual(checkin.remaining_service_seconds, 0)
            self.assertFalse(V3GuestRoomAssignment.objects.filter(person=guest).exists())
            self.assertFalse(Evidence.objects.filter(
                owner=guest, predicate="personal_room_assignment",
            ).exists())

            receptionist.location = run.locations.get(code="lobby")
            receptionist.save(update_fields=["location"])

            class ResumeProvider:
                def choose(self, packet):
                    option_id = next(option.id for option in packet.options
                                     if option.id.startswith("resume-checkin:"))
                    return ChoiceAnswer(
                        request_id=packet.request_id, option_id=option_id, provider="scripted",
                    ), {}

            with patch("world.v3.choices.provider_for", return_value=ResumeProvider()):
                runtime, _ = resolve_receptionist_one(
                    Run.objects.get(pk=run.pk), runtime=runtime, owner_id=successor,
                    fencing_generation=successor_generation, command_id=None,
                )
            checkin.refresh_from_db()
            self.assertEqual(checkin.status, V3GuestCheckIn.Status.SERVICING)
            self.assertEqual(checkin.service_due_at, paused["simulation_time"])
            self.assertEqual(checkin.receptionist_id, receptionist.pk)
        finally:
            release_run_lease(run.pk, successor, successor_generation)

    def test_service_completion_at_shift_end_commits_before_pause(self):
        from world.v3.checkin import accept_checkin, request_checkin
        from world.v3.worker import advance_one

        run = create_run(HotelStart("first_hotel", 69_900, 4, 4, 1),
                         HotelSettings(seed=802), scenario_definition_version="3")
        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        arrival, _ = submit_run_command(
            run.pk, idempotency_key="checkin-tie-arrival", kind=RunCommand.Kind.ADVANCE,
        )
        claim_next_run_command(run.pk, owner, generation)
        runtime, arrival_result = advance_one(
            Run.objects.get(pk=run.pk), runtime=None, owner_id=owner,
            fencing_generation=generation, command_id=arrival.pk,
        )
        self.assertEqual(arrival_result["simulation_time"], 71_700)
        run.refresh_from_db()
        guest = run.people.get(code="guest-001")
        checkin = accept_checkin(
            run, run.people.get(code="receptionist-002"),
            request_checkin(run, guest, run.simulation_time), run.simulation_time,
        )
        from world.v3.choices import apply_guest_checkin_choice, freeze_arriving_guest_choice
        other = freeze_arriving_guest_choice(
            run.pk, run.people.get(code="guest-002").pk,
            owner_id=owner, fencing_generation=generation,
        )
        other.status = V3ChoiceRequest.Status.ANSWERED
        other.answer = {"answer": {
            "request_id": other.packet["request_id"],
            "option_id": "checkin:defer", "provider": "scripted",
        }}
        other.save(update_fields=["status", "answer"])
        apply_guest_checkin_choice(
            other.pk, owner_id=owner, fencing_generation=generation,
        )
        run.v3_housekeeping_obligations.update(due_at=run.simulation_time + 10_000)

        boundary, _ = submit_run_command(
            run.pk, idempotency_key="checkin-tie-completion", kind=RunCommand.Kind.ADVANCE,
        )
        claim_next_run_command(run.pk, owner, generation)
        _, result = advance_one(
            Run.objects.get(pk=run.pk), runtime=runtime, owner_id=owner,
            fencing_generation=generation, command_id=boundary.pk,
        )
        checkin.refresh_from_db()
        self.assertEqual(result["simulation_time"], 72_000)
        self.assertEqual(checkin.status, V3GuestCheckIn.Status.TRAVELLING)
        self.assertEqual(Evidence.objects.filter(
            owner=guest, predicate="personal_room_assignment",
            event__kind="v3.guest.checkin_completed",
        ).count(), 1)
        self.assertFalse(run.events.filter(
            kind="v3.guest.checkin_service_paused", payload__checkin_id=checkin.pk,
        ).exists())
        release_run_lease(run.pk, owner, generation)

    def test_receptionist_personal_travel_pauses_checkin_before_departure(self):
        from world.v3.checkin import accept_checkin, request_checkin
        from world.v3.choices import (
            apply_guest_checkin_choice, eligible_receptionists_for_checkin,
            freeze_arriving_guest_choice,
        )
        from world.v3.worker import advance_one

        run = create_run(HotelStart("first_hotel", 73_000, 4, 4, 1),
                         HotelSettings(seed=798), scenario_definition_version="3")
        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        try:
            arrival, _ = submit_run_command(
                run.pk, idempotency_key="reception-departure-arrival", kind=RunCommand.Kind.ADVANCE,
            )
            claim_next_run_command(run.pk, owner, generation)
            advance_one(
                Run.objects.get(pk=run.pk), runtime=None, owner_id=owner,
                fencing_generation=generation, command_id=arrival.pk,
            )
            run.refresh_from_db()
            guest = run.people.get(code="guest-001")
            receptionist = run.people.get(code="receptionist-003")
            active = accept_checkin(
                run, receptionist, request_checkin(run, guest, run.simulation_time),
                run.simulation_time,
            )
            other = freeze_arriving_guest_choice(
                run.pk, run.people.get(code="guest-002").pk,
                owner_id=owner, fencing_generation=generation,
            )
            other.status = V3ChoiceRequest.Status.ANSWERED
            other.answer = {"answer": {
                "request_id": other.packet["request_id"],
                "option_id": "checkin:defer", "provider": "scripted",
            }}
            other.save(update_fields=["status", "answer"])
            apply_guest_checkin_choice(
                other.pk, owner_id=owner, fencing_generation=generation,
            )
            lobby = run.locations.get(code="lobby")
            lobby.activities = [activity for activity in lobby.activities
                                if activity != "drink_water"]
            lobby.save(update_fields=["activities"])
            receptionist.thirst = Decimal("0.250")
            receptionist.save(update_fields=["thirst"])
            personal_choice = freeze_staff_personal_choice(
                run.pk, receptionist.pk, owner_id=owner,
                fencing_generation=generation,
            )
            option = next(item for item in personal_choice.packet["options"]
                          if item.get("kind") == "travel_to_water")
            personal_choice.status = V3ChoiceRequest.Status.ANSWERED
            personal_choice.answer = {"answer": {
                "request_id": personal_choice.packet["request_id"],
                "option_id": option["id"], "provider": "scripted",
            }}
            personal_choice.save(update_fields=["status", "answer"])

            _, _, result = apply_guest_choice(
                personal_choice.pk, owner_id=owner, fencing_generation=generation,
            )

            active.refresh_from_db()
            self.assertEqual(active.status, V3GuestCheckIn.Status.PAUSED)
            self.assertEqual(active.remaining_service_seconds, 300)
            self.assertIsNone(active.receptionist_id)
            self.assertTrue(run.events.filter(
                kind="v3.guest.checkin_service_paused",
                payload__checkin_id=active.pk,
                payload__reason="receptionist_departed",
            ).exists())
            self.assertEqual(result["water_status"], V3WaterJourney.Status.TRAVELLING)
            self.assertFalse(V3GuestRoomAssignment.objects.filter(person=guest).exists())
            self.assertNotIn(receptionist, eligible_receptionists_for_checkin(run))
            with self.assertRaisesRegex(ValueError, "on shift and at the lobby"):
                accept_checkin(run, receptionist, active, run.simulation_time)
        finally:
            release_run_lease(run.pk, owner, generation)

    def test_receptionist_sleep_travel_is_not_present_when_shift_starts(self):
        from world.codex import StaffDutyStateName, staff_duty_context
        from world.v3.checkin import accept_checkin, request_checkin, receptionist_is_present
        from world.v3.choices import eligible_receptionists_for_checkin
        from world.v3.sleep import apply_sleep_choice
        from world.v3.worker import advance_one

        run = create_run(HotelStart("first_hotel", 70_170, 4, 4, 1),
                         HotelSettings(seed=824), scenario_definition_version="3")
        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        try:
            command, _ = submit_run_command(
                run.pk, idempotency_key="reception-night-shift-arrival",
                kind=RunCommand.Kind.ADVANCE,
            )
            claim_next_run_command(run.pk, owner, generation)
            advance_one(
                Run.objects.get(pk=run.pk), runtime=None, owner_id=owner,
                fencing_generation=generation, command_id=command.pk,
            )
            run.refresh_from_db()
            self.assertEqual(run.simulation_time, 71_970)
            guest = run.people.get(code="guest-001")
            checkin = request_checkin(run, guest, run.simulation_time)
            receptionist = run.people.get(code="receptionist-003")
            self.assertEqual(staff_duty_context(
                receptionist.staff_schedule_code, run.simulation_time,
            )[1], StaffDutyStateName.OFF_SHIFT)
            receptionist.fatigue = receptionist.fatigue_tolerance
            receptionist.save(update_fields=["fatigue"])
            choice = freeze_staff_personal_choice(
                run.pk, receptionist.pk, owner_id=owner, fencing_generation=generation,
            )
            sleep_option = next(option for option in choice.packet["options"]
                                if option["kind"] == "sleep_choice")
            choice.status = V3ChoiceRequest.Status.ANSWERED
            choice.answer = {"answer": {"option_id": sleep_option["id"], "provider": "scripted"}}
            choice.save(update_fields=["status", "answer"])
            applied, episode, _ = apply_sleep_choice(
                choice.pk, owner_id=owner, generation=generation,
            )
            self.assertEqual(applied.status, V3ChoiceRequest.Status.APPLIED)
            self.assertEqual(episode.status, V3SleepEpisode.Status.TRAVELLING)
            self.assertEqual(episode.arrival_due_at, 72_030)

            run.simulation_time = 72_000
            run.save(update_fields=["simulation_time"])

            self.assertEqual(staff_duty_context(
                receptionist.staff_schedule_code, run.simulation_time,
            )[1], StaffDutyStateName.ON_SHIFT)
            self.assertFalse(receptionist_is_present(receptionist, run.simulation_time))
            self.assertNotIn(receptionist, eligible_receptionists_for_checkin(run))
            with self.assertRaisesRegex(ValueError, "on shift and at the lobby"):
                accept_checkin(run, receptionist, checkin, run.simulation_time)
        finally:
            release_run_lease(run.pk, owner, generation)

    def test_guest_wait_expiry_closes_request_and_reopens_guest_choice(self):
        from world.v3.checkin import expire_checkin_wait, request_checkin
        from world.v3.choices import next_choice_available
        from world.v3.worker import advance_one

        run = create_run(HotelStart("first_hotel", 70_000, 4, 4, 1),
                         HotelSettings(seed=799), scenario_definition_version="3")
        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        try:
            command, _ = submit_run_command(
                run.pk, idempotency_key="checkin-wait-expiry-arrival", kind=RunCommand.Kind.ADVANCE,
            )
            claim_next_run_command(run.pk, owner, generation)
            advance_one(
                Run.objects.get(pk=run.pk), runtime=None, owner_id=owner,
                fencing_generation=generation, command_id=command.pk,
            )
            run.refresh_from_db()
            guest = run.people.get(code="guest-001")
            request = request_checkin(run, guest, run.simulation_time)
            other_arrival = run.v3_scheduled_guest_arrivals.get(guest_code="guest-002")
            other_arrival.next_checkin_prompt_at = request.patience_deadline + 100
            other_arrival.save(update_fields=["next_checkin_prompt_at"])
            run.simulation_time = request.patience_deadline
            run.save(update_fields=["simulation_time"])

            expired = expire_checkin_wait(run, request, request.patience_deadline)

            self.assertEqual(expired.status, V3GuestCheckIn.Status.EXPIRED)
            self.assertTrue(next_choice_available(Run.objects.get(pk=run.pk)))
            self.assertTrue(run.events.filter(
                person=guest, kind="v3.guest.checkin_wait_expired",
                payload__checkin_id=request.pk,
            ).exists())
            self.assertFalse(V3GuestRoomAssignment.objects.filter(person=guest).exists())
        finally:
            release_run_lease(run.pk, owner, generation)

    def test_v2_first_hotel_offers_water_and_seeds_only_owner_known_sources(self):
        start = HotelStart("first_hotel", 70_000, 2, 4, 1)
        run = create_run(start, HotelSettings(seed=812))

        locations = {location.code: location for location in run.locations.all()}
        all_source_codes = set(locations)
        self.assertTrue(all("drink_water" in location.activities for location in locations.values()))
        self.assertTrue(all(person.thirst == 0 for person in run.people.all()))
        self.assertTrue(all(person.thirst_growth_per_hour == Decimal("0.06000")
                            and person.thirst_growth_remainder == 0
                            for person in run.people.all()))

        for person in run.people.order_by("code"):
            expected_codes = all_source_codes
            if person.role == Person.Role.GUEST:
                expected_codes = {
                    code for code, location in locations.items()
                    if Person.Role.GUEST in location.known_to_roles
                }
            evidence = list(Evidence.objects.filter(
                run=run, owner=person, subject_kind=EvidenceSubjectKind.WORLD.value,
                predicate="water_source_offered",
            ).select_related("event"))
            self.assertEqual({fact.subject_code for fact in evidence}, expected_codes)
            self.assertTrue(all(fact.value is True for fact in evidence))
            self.assertTrue(all(fact.kind == EvidenceKind.GENERATED.value for fact in evidence))
            self.assertTrue(all(fact.source == "first_hotel_definition_v2" for fact in evidence))
            self.assertTrue(all(fact.learned_at == start.start_time for fact in evidence))
            self.assertTrue(all(fact.effective_at == start.start_time for fact in evidence))
            self.assertEqual(len({fact.event_id for fact in evidence}), 1)
            source_event = evidence[0].event
            self.assertEqual(source_event.person_id, person.pk)
            self.assertEqual(source_event.simulation_time, start.start_time)
            self.assertEqual(source_event.kind, "v3.scenario.water_sources_known")
            self.assertEqual(
                set(source_event.payload["source_location_codes"]), expected_codes,
            )

        guest = run.people.get(code="guest-001")
        guest_codes = set(Evidence.objects.filter(
            run=run, owner=guest,
            predicate="water_source_offered",
        ).values_list("subject_code", flat=True))
        self.assertNotIn("kitchen", guest_codes)
        self.assertNotIn("staffroom", guest_codes)
        self.assertFalse(run.evidence.filter(kind=EvidenceKind.EXPERIENCED.value).exists())
        self.assertFalse(run.events.filter(kind__startswith="v3.water.").exists())

    def test_unversioned_declared_start_does_not_gain_hydration_offerings_or_sources(self):
        run = create_run(
            HotelStart("unversioned-hydration-control", 70_000, 1, 4, 1),
            HotelSettings(seed=813),
        )

        self.assertIsNone(run.scenario_manifest)
        self.assertTrue(all(
            "drink_water" not in location.activities for location in run.locations.all()
        ))
        self.assertFalse(run.evidence.filter(predicate="water_source_offered").exists())
        self.assertFalse(run.people.exclude(thirst_growth_per_hour__isnull=True).exists())
        self.assertFalse(run.people.exclude(thirst_growth_remainder__isnull=True).exists())

    def test_v2_thirst_timer_and_growth_commit_at_exact_threshold_boundary(self):
        run = create_run(HotelStart("first_hotel", 70_000, 1, 4, 1), HotelSettings(seed=814))
        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        try:
            runtime = runtime_from_sql_snapshot(
                run.pk, owner_id=owner, fencing_generation=generation,
            )
            self.assertEqual(runtime.next_person_thirst_due_at, 85_000)
            command, _ = submit_run_command(
                run.pk, idempotency_key="v3-thirst-threshold", kind=RunCommand.Kind.ADVANCE,
            )
            self.assertEqual(claim_next_run_command(run.pk, owner, generation).pk, command.pk)
            runtime.advance_to(85_000)
            result = commit_preparation_boundary(
                run.pk, runtime, 85_000, owner_id=owner,
                fencing_generation=generation, command_id=command.pk,
            )
            guest = run.people.get(code="guest-001")
            guest.refresh_from_db()
            self.assertEqual(guest.thirst, Decimal("0.250"))
            self.assertEqual(set(result["thirst_boundaries"]),
                             set(run.people.values_list("pk", flat=True)))
            self.assertEqual(result["simulation_time"], 85_000)
        finally:
            release_run_lease(run.pk, owner, generation)

    def test_sleep_suppresses_thirst_wake_timer_but_pressure_grows_at_wake(self):
        run = create_run(HotelStart("first_hotel", 70_000, 1, 4, 1), HotelSettings(seed=826))
        guest = run.people.get(code="guest-001")
        choice = V3ChoiceRequest.objects.create(
            run=run, person=guest, source_revision=run.revision, packet={},
            status=V3ChoiceRequest.Status.APPLIED,
        )
        episode = V3SleepEpisode.objects.create(
            run=run, person=guest, active_person=guest, return_location=guest.location,
            choice=choice, kind="natural", status=V3SleepEpisode.Status.SLEEPING,
            selected_at=70_000, sleep_started_at=70_000, wake_due_at=70_100,
            initial_fatigue=guest.fatigue, initial_fatigue_remainder=0,
            recovery_seconds=28_800, dnd_was_enabled=False, route=[],
        )
        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        try:
            runtime = runtime_from_sql_snapshot(
                run.pk, owner_id=owner, fencing_generation=generation,
            )
            self.assertNotIn(guest.pk, runtime._scheduled_person_thirst)
            self.assertEqual(runtime.next_sleep_due_at, 70_100)
            command, _ = submit_run_command(
                run.pk, idempotency_key="sleep-thirst-recovery", kind=RunCommand.Kind.ADVANCE,
            )
            claim_next_run_command(run.pk, owner, generation)
            runtime.advance_to(70_100)
            commit_preparation_boundary(
                run.pk, runtime, 70_100, owner_id=owner,
                fencing_generation=generation, command_id=command.pk,
            )
            guest.refresh_from_db()
            episode.refresh_from_db()
            self.assertEqual(guest.thirst, Decimal("0.001000000000"))
            self.assertEqual(episode.status, V3SleepEpisode.Status.COMPLETE)
        finally:
            release_run_lease(run.pk, owner, generation)


class V3WaterJourneyTests(TransactionTestCase):
    def test_off_duty_volunteer_preparation_survives_replacement_worker(self):
        from world.models import V3ChoiceRequest

        run = create_run(
            HotelStart("first_hotel", 20 * 3600, 1, 4, 1),
            HotelSettings(meal_preparation_seconds=30, seed=6193),
            scenario_definition_version="4",
        )
        run.people.update(hunger=0, fatigue=0, thirst=0)
        cook = run.people.filter(job_code="cook").order_by("code").first()
        cook.staff_schedule_code = "day_cook_early"
        cook.location = run.locations.get(code="kitchen")
        cook.save(update_fields=["staff_schedule_code", "location"])
        guest = run.people.get(role=Person.Role.GUEST)
        guest.location = run.locations.get(code="restaurant")
        guest.save(update_fields=["location"])
        order = V3RestaurantOrder.objects.create(
            run=run, person=guest, arrival_order=1, arrived_at=run.simulation_time,
            patience_deadline=run.simulation_time + 900,
            status=V3RestaurantOrder.Status.SEATED,
        )
        self.assertEqual(run.bootstrap_ruleset, "v3.declared_hotel.v3")
        self.assertEqual(run.scenario_manifest["definition_version"], "4")
        from world.v3.choices import cook_work_commitment
        self.assertEqual(cook_work_commitment(run, cook), "voluntary")
        choice = freeze_cook_choice(run.pk, cook.pk)
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": f"accept-v3-order-{order.pk}"}}
        choice.save(update_fields=["status", "answer"])
        applied, prepared, _ = apply_cook_choice(choice.pk)
        due_at = prepared.preparation_due_at
        self.assertEqual(applied.status, V3ChoiceRequest.Status.APPLIED)

        command, _ = submit_run_command(
            run.pk, idempotency_key="volunteer-preparation-recovery",
            kind=RunCommand.Kind.ADVANCE,
        )
        first_owner = uuid4()
        first_worker = RunRuntimeWorker(run.pk, owner_id=first_owner, heartbeat_seconds=60)
        try:
            self.assertEqual(
                claim_next_run_command(run.pk, first_owner, first_worker.generation).pk,
                command.pk,
            )
            first_worker.runtime = RunRuntime(
                RunIdentity(run.pk, run.revision, str(first_owner), first_worker.generation,
                            run.decision_state_version),
                run.simulation_time,
            )
            restore_restaurant_timers(first_worker.runtime, run)
            first_worker.runtime.advance_to(due_at - 5)
        finally:
            first_worker.close()

        replacement = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        try:
            self.assertTrue(replacement.run_once())
        finally:
            replacement.close()

        order.refresh_from_db()
        command.refresh_from_db()
        self.assertEqual(order.preparation_due_at, due_at)
        self.assertEqual(order.status, V3RestaurantOrder.Status.READY)
        self.assertEqual(WorldEvent.objects.filter(
            run=run, kind="v3.kitchen.preparation_settled", payload__order_id=order.pk,
        ).count(), 1)
        self.assertEqual(command.status, RunCommand.Status.COMPLETE)
        self.assertEqual(command.result["settled_orders"], [order.pk])

    def test_timed_eating_restores_deadline_once_after_worker_replacement(self):
        from world.v3.choices import apply_ready_meal_choice, freeze_ready_meal_choice

        run = create_run(
            HotelStart("first_hotel", 20 * 3600, 1, 4, 1),
            HotelSettings(meal_preparation_seconds=300, meal_eating_seconds=600, seed=6194),
            scenario_definition_version="6",
        )
        self.assertEqual(run.bootstrap_ruleset, "v3.declared_hotel.v4")
        guest = run.people.get(role=Person.Role.GUEST)
        guest.location = run.locations.get(code="restaurant")
        guest.hunger = Decimal("0.700")
        guest.save(update_fields=["location", "hunger"])
        order = V3RestaurantOrder.objects.create(
            run=run, person=guest, table=run.restaurant_tables.first(),
            arrival_order=1, arrived_at=run.simulation_time,
            patience_deadline=run.simulation_time + 900,
            meal_choice="standard", meal_outcome="ready",
            status=V3RestaurantOrder.Status.READY,
        )
        choice = freeze_ready_meal_choice(run.pk, guest.pk)
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": f"consume:{order.pk}"}}
        choice.save(update_fields=["status", "answer"])
        apply_ready_meal_choice(choice.pk)
        order.refresh_from_db()
        due_at = order.eating_due_at
        self.assertEqual(order.status, V3RestaurantOrder.Status.EATING)
        self.assertEqual(guest.hunger, Decimal("0.700"))

        first_owner = uuid4()
        first_worker = RunRuntimeWorker(run.pk, owner_id=first_owner, heartbeat_seconds=60)
        try:
            first_worker.runtime = RunRuntime(
                RunIdentity(run.pk, run.revision, str(first_owner), first_worker.generation,
                            run.decision_state_version),
                run.simulation_time,
            )
            restore_restaurant_timers(first_worker.runtime, run)
            self.assertEqual(first_worker.runtime.env.peek(), due_at)
            first_worker.runtime.advance_to(due_at - 5)
        finally:
            first_worker.close()

        command, _ = submit_run_command(
            run.pk, idempotency_key="timed-eating-worker-recovery",
            kind=RunCommand.Kind.ADVANCE,
        )
        replacement = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        try:
            self.assertTrue(replacement.run_once())
        finally:
            replacement.close()

        order.refresh_from_db()
        guest.refresh_from_db()
        command.refresh_from_db()
        self.assertEqual(order.status, V3RestaurantOrder.Status.SERVED)
        self.assertLess(guest.hunger, Decimal("0.700"))
        self.assertEqual(WorldEvent.objects.filter(
            run=run, kind="v3.restaurant.meal_consumed", payload__order_id=order.pk,
        ).count(), 1)
        self.assertEqual(command.status, RunCommand.Status.COMPLETE)
        self.assertEqual(command.result["simulation_time"], due_at)

    def test_definition_fourteen_hydrates_atomically_at_saved_eating_deadline(self):
        from world.v3.choices import apply_ready_meal_choice, freeze_ready_meal_choice
        from world.v3.restaurant import settle_eating

        run = create_run(
            HotelStart("first_hotel", 20 * 3600, 1, 4, 1),
            HotelSettings(meal_preparation_seconds=300, meal_eating_seconds=600, seed=6197),
            scenario_definition_version="14",
        )
        guest = run.people.get(role=Person.Role.GUEST)
        guest.location = run.locations.get(code="restaurant")
        guest.hunger = Decimal("0.700")
        guest.thirst = Decimal("0.610")
        guest.thirst_growth_remainder = 123_456
        guest.save(update_fields=["location", "hunger", "thirst", "thirst_growth_remainder"])
        order = V3RestaurantOrder.objects.create(
            run=run, person=guest, table=run.restaurant_tables.first(),
            arrival_order=1, arrived_at=run.simulation_time,
            patience_deadline=run.simulation_time + 900,
            meal_choice="standard", meal_outcome="ready", status=V3RestaurantOrder.Status.READY,
        )
        choice = freeze_ready_meal_choice(run.pk, guest.pk)
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": f"consume:{order.pk}"}}
        choice.save(update_fields=["status", "answer"])

        apply_ready_meal_choice(choice.pk)
        order.refresh_from_db()
        guest.refresh_from_db()
        due_at = order.eating_due_at
        self.assertEqual(guest.thirst, Decimal("0.610"))
        self.assertEqual(guest.thirst_growth_remainder, 123_456)
        self.assertEqual(guest.hunger, Decimal("0.700"))

        with patch("world.v3.choices.clear_active_intention", side_effect=RuntimeError("injected")):
            with self.assertRaisesRegex(RuntimeError, "injected"):
                settle_eating(Run.objects.get(pk=run.pk), order, due_at)

        order.refresh_from_db()
        guest.refresh_from_db()
        self.assertEqual(order.status, V3RestaurantOrder.Status.EATING)
        self.assertEqual(guest.thirst, Decimal("0.610"))
        self.assertEqual(guest.thirst_growth_remainder, 123_456)
        self.assertEqual(guest.hunger, Decimal("0.700"))
        self.assertFalse(run.events.filter(
            kind="v3.restaurant.meal_consumed", payload__order_id=order.pk,
        ).exists())

        settle_eating(Run.objects.get(pk=run.pk), order, due_at)
        order.refresh_from_db()
        guest.refresh_from_db()
        consumed = run.events.get(kind="v3.restaurant.meal_consumed", payload__order_id=order.pk)
        self.assertEqual(order.status, V3RestaurantOrder.Status.SERVED)
        self.assertEqual(guest.thirst, Decimal("0.000"))
        self.assertEqual(guest.thirst_growth_remainder, 0)
        self.assertLess(guest.hunger, Decimal("0.700"))
        self.assertTrue(consumed.payload["meal_drink_included"])
        self.assertEqual(run.events.filter(
            kind="v3.restaurant.meal_consumed", payload__order_id=order.pk,
        ).count(), 1)

    def test_definition_fourteen_meal_drink_completes_after_worker_replacement(self):
        from world.v3.choices import apply_ready_meal_choice, freeze_ready_meal_choice

        run = create_run(
            HotelStart("first_hotel", 20 * 3600, 1, 4, 1),
            HotelSettings(meal_eating_seconds=600, seed=6198),
            scenario_definition_version="14",
        )
        guest = run.people.get(role=Person.Role.GUEST)
        guest.location = run.locations.get(code="restaurant")
        guest.hunger = Decimal("0.700")
        guest.thirst = Decimal("0.480")
        guest.thirst_growth_remainder = 200_000
        guest.save(update_fields=["location", "hunger", "thirst", "thirst_growth_remainder"])
        order = V3RestaurantOrder.objects.create(
            run=run, person=guest, table=run.restaurant_tables.first(),
            arrival_order=1, arrived_at=run.simulation_time,
            patience_deadline=run.simulation_time + 900,
            meal_choice="standard", meal_outcome="ready", status=V3RestaurantOrder.Status.READY,
        )
        choice = freeze_ready_meal_choice(run.pk, guest.pk)
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": f"consume:{order.pk}"}}
        choice.save(update_fields=["status", "answer"])
        apply_ready_meal_choice(choice.pk)
        order.refresh_from_db()
        due_at = order.eating_due_at

        command, _ = submit_run_command(
            run.pk, idempotency_key="definition-fourteen-meal-drink-recovery",
            kind=RunCommand.Kind.ADVANCE,
        )
        replacement = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        try:
            self.assertTrue(replacement.run_once())
        finally:
            replacement.close()

        order.refresh_from_db()
        guest.refresh_from_db()
        command.refresh_from_db()
        self.assertEqual(order.status, V3RestaurantOrder.Status.SERVED)
        self.assertEqual(guest.thirst, Decimal("0.000"))
        self.assertEqual(guest.thirst_growth_remainder, 0)
        self.assertEqual(command.result["simulation_time"], due_at)
        self.assertEqual(run.events.filter(
            kind="v3.restaurant.meal_consumed", payload__order_id=order.pk,
        ).count(), 1)

    def test_definition_fourteen_unconsumed_service_closed_meal_does_not_hydrate(self):
        from world.v3.restaurant import close_unseated_orders_at_service_close

        run = create_run(
            HotelStart("first_hotel", 22 * 3600, 1, 4, 1),
            HotelSettings(seed=6199), scenario_definition_version="14",
        )
        guest = run.people.get(role=Person.Role.GUEST)
        guest.location = run.locations.get(code="restaurant")
        guest.thirst = Decimal("0.610")
        guest.thirst_growth_remainder = 23_456
        guest.save(update_fields=["location", "thirst", "thirst_growth_remainder"])
        order = V3RestaurantOrder.objects.create(
            run=run, person=guest, arrival_order=1, arrived_at=run.simulation_time,
            patience_deadline=run.simulation_time + 100, meal_choice="standard",
            meal_outcome="waiting", status=V3RestaurantOrder.Status.WAITING,
        )

        self.assertEqual(close_unseated_orders_at_service_close(run, run.simulation_time),
                         (order.pk,))

        order.refresh_from_db()
        guest.refresh_from_db()
        self.assertEqual(order.meal_outcome, "service_closed")
        self.assertEqual(guest.thirst, Decimal("0.610"))
        self.assertEqual(guest.thirst_growth_remainder, 23_456)

    def test_definition_fourteen_staff_meal_hydrates_and_preserves_return_to_work(self):
        from world.v3.restaurant import settle_eating

        run = create_run(
            HotelStart("first_hotel", 12 * 3600, 1, 4, 1),
            HotelSettings(seed=6200), scenario_definition_version="14",
        )
        diner = run.people.get(code="cook-001")
        diner.location = run.locations.get(code="restaurant")
        diner.thirst = Decimal("0.520")
        diner.thirst_growth_remainder = 345_678
        diner.save(update_fields=["location", "thirst", "thirst_growth_remainder"])
        choice = V3ChoiceRequest.objects.create(
            run=run, person=diner, source_revision=run.revision, packet={},
            status=V3ChoiceRequest.Status.APPLIED,
        )
        order = V3RestaurantOrder.objects.create(
            run=run, person=diner, return_location=run.locations.get(code="kitchen"),
            table=run.restaurant_tables.first(), arrival_order=1, arrived_at=run.simulation_time,
            patience_deadline=run.simulation_time + 900, meal_choice="standard",
            meal_outcome="eating", status=V3RestaurantOrder.Status.EATING,
            eating_due_at=run.simulation_time + 600, consumption_choice_request=choice,
        )

        settle_eating(run, order, order.eating_due_at)

        order.refresh_from_db()
        diner.refresh_from_db()
        self.assertEqual(order.status, V3RestaurantOrder.Status.RETURNING)
        self.assertEqual(order.arrival_due_at, run.simulation_time + 660)
        self.assertEqual(diner.thirst, Decimal("0.000"))
        self.assertEqual(diner.thirst_growth_remainder, 0)
        consumed = run.events.get(kind="v3.restaurant.meal_consumed", payload__order_id=order.pk)
        self.assertTrue(consumed.payload["meal_drink_included"])

    def test_current_first_hotel_rulesets_apply_positive_saved_eating_duration(self):
        from world.v3.choices import apply_ready_meal_choice, freeze_ready_meal_choice

        for definition_version, ruleset in (("10", "v3.declared_hotel.v8"),
            ("11", "v3.declared_hotel.v9"), ("12", "v3.declared_hotel.v10"),
            ("13", "v3.declared_hotel.v11"), ("14", "v3.declared_hotel.v12")):
            with self.subTest(definition_version=definition_version):
                run = create_run(
                    HotelStart("first_hotel", 20 * 3600, 1, 4, 1),
                    HotelSettings(meal_eating_seconds=600, seed=6196),
                    scenario_definition_version=definition_version,
                )
                self.assertEqual(run.bootstrap_ruleset, ruleset)
                guest = run.people.get(role=Person.Role.GUEST)
                guest.location = run.locations.get(code="restaurant")
                guest.hunger = Decimal("0.700")
                guest.save(update_fields=["location", "hunger"])
                order = V3RestaurantOrder.objects.create(
                    run=run, person=guest, table=run.restaurant_tables.first(),
                    arrival_order=1, arrived_at=run.simulation_time,
                    patience_deadline=run.simulation_time + 900,
                    meal_choice="standard", meal_outcome="ready",
                    status=V3RestaurantOrder.Status.READY,
                )
                choice = freeze_ready_meal_choice(run.pk, guest.pk)
                choice.status = V3ChoiceRequest.Status.ANSWERED
                choice.answer = {"answer": {"option_id": f"consume:{order.pk}"}}
                choice.save(update_fields=["status", "answer"])

                apply_ready_meal_choice(choice.pk)

                order.refresh_from_db()
                guest.refresh_from_db()
                eating_started = run.events.get(
                    kind="v3.restaurant.eating_started", payload__order_id=order.pk,
                )
                self.assertEqual(order.status, V3RestaurantOrder.Status.EATING)
                self.assertEqual(order.eating_due_at, run.simulation_time + 600)
                self.assertEqual(eating_started.simulation_time, run.simulation_time)
                self.assertEqual(eating_started.payload["eating_due_at"], order.eating_due_at)
                self.assertEqual(guest.hunger, Decimal("0.700"))
                self.assertFalse(run.events.filter(
                    kind="v3.restaurant.meal_consumed", payload__order_id=order.pk,
                ).exists())

    def test_v1_ready_meal_consumption_stays_immediate_with_new_duration_present(self):
        from world.v3.choices import apply_ready_meal_choice, freeze_ready_meal_choice

        run = create_run(
            HotelStart("first_hotel", 20 * 3600, 1, 4, 1),
            HotelSettings(meal_eating_seconds=600, seed=6195),
            scenario_definition_version="5",
        )
        run.bootstrap_ruleset = "v3.declared_hotel.v1"
        run.save(update_fields=["bootstrap_ruleset"])
        guest = run.people.get(role=Person.Role.GUEST)
        guest.location = run.locations.get(code="restaurant")
        guest.hunger = Decimal("0.700")
        guest.save(update_fields=["location", "hunger"])
        order = V3RestaurantOrder.objects.create(
            run=run, person=guest, table=run.restaurant_tables.first(),
            arrival_order=1, arrived_at=run.simulation_time,
            patience_deadline=run.simulation_time + 900,
            meal_choice="standard", meal_outcome="ready",
            status=V3RestaurantOrder.Status.READY,
        )
        choice = freeze_ready_meal_choice(run.pk, guest.pk)
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": f"consume:{order.pk}"}}
        choice.save(update_fields=["status", "answer"])

        _, _, receipt = apply_ready_meal_choice(choice.pk)

        order.refresh_from_db()
        guest.refresh_from_db()
        self.assertEqual(receipt["consumed_order_id"], order.pk)
        self.assertNotIn("eating_order_id", receipt)
        self.assertEqual(order.status, V3RestaurantOrder.Status.SERVED)
        self.assertIsNone(order.eating_due_at)
        self.assertEqual(order.meal_outcome, "consumed")
        self.assertLess(guest.hunger, Decimal("0.700"))
        self.assertEqual(
            run.events.filter(kind="v3.restaurant.meal_consumed", payload__order_id=order.pk).count(),
            1,
        )

    def _answered_water_choice(self, run, guest, option_kind):
        choice = freeze_guest_choice(run.pk, guest.pk)
        option = next(item for item in choice.packet["options"] if item["kind"] == option_kind)
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": option["id"]}}
        choice.save(update_fields=["status", "answer"])
        return choice

    def test_local_drink_clears_thirst_only_after_five_second_completion(self):
        run = create_run(HotelStart("first_hotel", 70_000, 1, 4, 1), HotelSettings(seed=818))
        guest = run.people.get(code="guest-001")
        guest.thirst = Decimal("0.250")
        guest.save(update_fields=["thirst"])
        choice = self._answered_water_choice(run, guest, "local_pressure_action")

        applied, _, result = apply_guest_choice(choice.pk)

        journey = V3WaterJourney.objects.get(pk=result["water_journey_id"])
        guest.refresh_from_db()
        self.assertEqual(applied.status, V3ChoiceRequest.Status.APPLIED)
        self.assertEqual(journey.status, V3WaterJourney.Status.DRINKING)
        self.assertEqual(journey.drink_due_at, run.simulation_time + 5)
        self.assertEqual(guest.thirst, Decimal("0.250"))
        self.assertFalse(guest.known_evidence.filter(kind=EvidenceKind.EXPERIENCED.value).exists())
        guest.hunger = Decimal("1")
        guest.save(update_fields=["hunger"])
        with self.assertRaisesMessage(DecisionError, "no current restaurant journey choice"):
            freeze_guest_choice(run.pk, guest.pk)

        from world.v3.projections import serialize_run
        projected = next(item for item in serialize_run(run)["people"]
                         if item["code"] == guest.code)
        self.assertEqual(projected["water_journey"]["status"], V3WaterJourney.Status.DRINKING)
        self.assertEqual(projected["water_journey"]["remaining_seconds"], 5)

        journey = settle_water_journey(journey.pk, at=journey.drink_due_at)

        guest.refresh_from_db()
        evidence = guest.known_evidence.get(predicate="water_source_offered",
                                            kind=EvidenceKind.EXPERIENCED.value)
        self.assertEqual(journey.status, V3WaterJourney.Status.COMPLETE)
        self.assertEqual(guest.thirst, Decimal("0"))
        self.assertEqual(evidence.event.kind, "v3.water.drink_completed")
        completed_event = evidence.event
        intention_event = run.events.get(
            person=guest, kind="v3.intention.completed",
            payload__reason="water_drunk",
        )
        self.assertEqual(completed_event.simulation_time, journey.completed_at)
        self.assertEqual(intention_event.simulation_time, journey.completed_at)
        self.assertEqual(intention_event.causal_event_sequence, completed_event.sequence)
        projected = next(item for item in serialize_run(run)["people"]
                         if item["code"] == guest.code)
        self.assertEqual(projected["latest_water_outcome"]["status"],
                         V3WaterJourney.Status.COMPLETE)
        with self.assertRaisesMessage(ValueError, "not due at this boundary"):
            settle_water_journey(journey.pk, at=journey.completed_at)

    def test_seated_meal_is_not_a_person_choice_while_every_eligible_cook_is_drinking(self):
        from world.v3.choices import eligible_cook_for_run

        run = create_run(
            HotelStart("first_hotel", 85_000, 1, 4, 1), HotelSettings(seed=834),
        )
        guest = run.people.get(role=Person.Role.GUEST)
        restaurant = run.locations.get(code="restaurant")
        guest.location = restaurant
        guest.save(update_fields=["location"])
        V3RestaurantOrder.objects.create(
            run=run, person=guest, arrival_order=1, arrived_at=run.simulation_time,
            patience_deadline=run.simulation_time + 600,
            status=V3RestaurantOrder.Status.SEATED,
        )
        run.v3_housekeeping_obligations.update(
            status=V3HousekeepingObligation.Status.COMPLETED,
            completed_at=run.simulation_time,
        )
        choice = V3ChoiceRequest.objects.create(
            run=run, person=guest, source_revision=run.revision, packet={},
            status=V3ChoiceRequest.Status.APPLIED,
        )
        for cook in run.people.filter(role=Person.Role.STAFF, job_code="cook"):
            cook.location = run.locations.get(code="kitchen")
            cook.save(update_fields=["location"])
            V3WaterJourney.objects.create(
                run=run, person=cook, active_person=cook, source_location=restaurant,
                choice_request=choice, status=V3WaterJourney.Status.DRINKING,
                started_at=run.simulation_time, drink_started_at=run.simulation_time,
                drink_due_at=run.simulation_time + 5,
            )

        self.assertIsNone(eligible_cook_for_run(run))
        self.assertFalse(next_choice_available(Run.objects.get(pk=run.pk)))

    def test_remote_choice_persists_travel_without_reducing_thirst(self):
        run = create_run(HotelStart("first_hotel", 70_000, 1, 4, 1), HotelSettings(seed=819))
        guest = run.people.get(code="guest-001")
        guest.thirst = Decimal("0.250")
        guest.location.activities = ["sleep"]
        guest.location.save(update_fields=["activities"])
        guest.save(update_fields=["thirst"])
        choice = self._answered_water_choice(run, guest, "travel_to_water")

        applied, _, result = apply_guest_choice(choice.pk)

        journey = V3WaterJourney.objects.get(pk=result["water_journey_id"])
        guest.refresh_from_db()
        self.assertEqual(applied.status, V3ChoiceRequest.Status.APPLIED)
        self.assertEqual(journey.status, V3WaterJourney.Status.TRAVELLING)
        self.assertEqual(journey.arrival_due_at, run.simulation_time + 60)
        self.assertEqual(guest.thirst, Decimal("0.250"))

    def test_remote_choice_is_rejected_if_source_is_no_longer_offered(self):
        run = create_run(HotelStart("first_hotel", 70_000, 1, 4, 1), HotelSettings(seed=820))
        guest = run.people.get(code="guest-001")
        guest.thirst = Decimal("0.250")
        guest.location.activities = ["sleep"]
        guest.location.save(update_fields=["activities"])
        guest.save(update_fields=["thirst"])
        choice = self._answered_water_choice(run, guest, "travel_to_water")
        selected = next(item for item in choice.packet["options"]
                        if item["kind"] == "travel_to_water")
        target = run.locations.get(code=selected["target_location_id"])
        target.activities = [activity for activity in target.activities if activity != "drink_water"]
        target.save(update_fields=["activities"])

        with self.assertRaisesMessage(DecisionError, "Known water source changed or is not accessible"):
            apply_guest_choice(choice.pk)

    def test_arrived_journey_releases_person_for_other_choices_without_orphaning_water(self):
        run = create_run(HotelStart("first_hotel", 70_000, 1, 4, 1), HotelSettings(seed=823))
        guest = run.people.get(code="guest-001")
        guest.thirst = Decimal("0.250")
        guest.location.activities = ["sleep"]
        guest.location.save(update_fields=["activities"])
        guest.save(update_fields=["thirst"])
        travel_choice = self._answered_water_choice(run, guest, "travel_to_water")
        _, _, result = apply_guest_choice(travel_choice.pk)
        journey = V3WaterJourney.objects.get(pk=result["water_journey_id"])
        arrival_at = journey.arrival_due_at
        run.refresh_from_db()
        run.simulation_time = arrival_at
        run.revision += 1
        run.save(update_fields=["simulation_time", "revision"])
        journey = settle_water_journey(journey.pk, at=arrival_at)
        self.assertEqual(journey.status, V3WaterJourney.Status.ARRIVED)
        self.assertIsNone(journey.active_person_id)

        journey.refresh_from_db()
        guest.refresh_from_db()
        run.refresh_from_db()
        drink_choice = self._answered_water_choice(run, guest, "local_pressure_action")
        _, _, drink_result = apply_guest_choice(drink_choice.pk)
        journey.refresh_from_db()
        self.assertEqual(drink_result["water_journey_id"], journey.pk)
        self.assertEqual(journey.status, V3WaterJourney.Status.DRINKING)
        self.assertEqual(journey.active_person_id, guest.pk)

    def test_active_water_travel_suppresses_due_guest_pressure_choice(self):
        run = create_run(HotelStart("first_hotel", 36_000, 1, 4, 1), HotelSettings(seed=824))
        run.v3_housekeeping_obligations.update(status=V3HousekeepingObligation.Status.COMPLETED)
        guest = run.people.get(code="guest-001")
        guest.thirst = Decimal("0.250")
        guest.location.activities = ["sleep"]
        guest.location.save(update_fields=["activities"])
        guest.save(update_fields=["thirst"])
        choice = self._answered_water_choice(run, guest, "travel_to_water")
        apply_guest_choice(choice.pk)
        guest.refresh_from_db()
        guest.hunger = Decimal("1")
        guest.save(update_fields=["hunger"])

        self.assertFalse(next_choice_available(Run.objects.get(pk=run.pk)))

    def test_active_water_drink_suppresses_housekeeper_work_choice(self):
        run = create_run(HotelStart("first_hotel", 36_000, 1, 4, 1), HotelSettings(seed=825))
        housekeeper = run.people.get(code="housekeeper-001")
        housekeeper.thirst = Decimal("0.250")
        housekeeper.save(update_fields=["thirst"])
        choice = freeze_staff_personal_choice(run.pk, housekeeper.pk)
        option = next(item for item in choice.packet["options"]
                      if item["kind"] == "local_pressure_action")
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": option["id"]}}
        choice.save(update_fields=["status", "answer"])
        apply_guest_choice(choice.pk)

        self.assertTrue(run.v3_housekeeping_obligations.filter(
            status=V3HousekeepingObligation.Status.AVAILABLE,
        ).exists())
        self.assertFalse(next_choice_available(Run.objects.get(pk=run.pk)))

    def test_worker_boundaries_make_arrival_then_drinking_durable(self):
        run = create_run(HotelStart("first_hotel", 70_000, 1, 4, 1), HotelSettings(seed=821))
        guest = run.people.get(code="guest-001")
        guest.thirst = Decimal("0.250")
        guest.location.activities = ["sleep"]
        guest.location.save(update_fields=["activities"])
        guest.save(update_fields=["thirst"])
        travel_choice = self._answered_water_choice(run, guest, "travel_to_water")
        _, _, travel_result = apply_guest_choice(travel_choice.pk)
        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        probe = runtime_from_sql_snapshot(
            run.pk, owner_id=owner, fencing_generation=generation,
        )
        arrival_at = travel_result["water_due_at"]
        self.assertEqual(probe.next_water_journey_due_at, arrival_at)
        release_run_lease(run.pk, owner, generation)
        connection.close()
        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        try:
            run.refresh_from_db()
            runtime = runtime_from_sql_snapshot(
                run.pk, owner_id=owner, fencing_generation=generation,
            )
            self.assertEqual(runtime.next_water_journey_due_at, arrival_at)
            command, _ = submit_run_command(
                run.pk, idempotency_key="water-arrive", kind=RunCommand.Kind.ADVANCE,
            )
            claim_next_run_command(run.pk, owner, generation)
            runtime.advance_to(arrival_at)
            arrived = commit_preparation_boundary(
                run.pk, runtime, arrival_at, owner_id=owner,
                fencing_generation=generation, command_id=command.pk,
            )
            journey = V3WaterJourney.objects.get(pk=travel_result["water_journey_id"])
            guest.refresh_from_db()
            self.assertEqual(arrived["settled_water"], [{
                "journey_id": journey.pk, "status": V3WaterJourney.Status.ARRIVED,
            }])
            self.assertEqual(guest.location_id, journey.source_location_id)
            self.assertGreater(guest.thirst, Decimal("0.250"))
            self.assertTrue(next_choice_available(Run.objects.get(pk=run.pk)))
            from world.v3.projections import serialize_run
            projected_guest = next(item for item in serialize_run(Run.objects.get(pk=run.pk))["people"]
                                   if item["code"] == guest.code)
            self.assertEqual(projected_guest["latest_water_outcome"]["status"],
                             V3WaterJourney.Status.ARRIVED)

            run.refresh_from_db()
            drink_choice = self._answered_water_choice(run, guest, "local_pressure_action")
            _, _, drink_result = apply_guest_choice(drink_choice.pk)
            runtime = runtime_from_sql_snapshot(
                run.pk, owner_id=owner, fencing_generation=generation,
            )
            drink_at = drink_result["water_due_at"]
            self.assertEqual(runtime.next_water_journey_due_at, drink_at)
            release_run_lease(run.pk, owner, generation)
            connection.close()
            owner = uuid4()
            generation = acquire_run_lease(run.pk, owner)
            runtime = runtime_from_sql_snapshot(
                run.pk, owner_id=owner, fencing_generation=generation,
            )
            self.assertEqual(runtime.next_water_journey_due_at, drink_at)
            run.refresh_from_db()
            run.observation_end_seconds = drink_at
            run.save(update_fields=["observation_end_seconds"])
            command, _ = submit_run_command(
                run.pk, idempotency_key="water-complete", kind=RunCommand.Kind.ADVANCE,
            )
            claim_next_run_command(run.pk, owner, generation)
            runtime.advance_to(drink_at)
            completed = commit_preparation_boundary(
                run.pk, runtime, drink_at, owner_id=owner,
                fencing_generation=generation, command_id=command.pk,
            )
            journey.refresh_from_db()
            guest.refresh_from_db()
            self.assertEqual(journey.status, V3WaterJourney.Status.COMPLETE)
            self.assertEqual(guest.thirst, Decimal("0"))
            self.assertEqual(completed["settled_water"], [{
                "journey_id": journey.pk, "status": V3WaterJourney.Status.COMPLETE,
            }])
            self.assertTrue(completed["observation_window_ended"])
            self.assertEqual(Run.objects.get(pk=run.pk).status, Run.Status.PAUSED)
            self.assertEqual(guest.known_evidence.filter(
                kind=EvidenceKind.EXPERIENCED.value,
            ).count(), 1)
        finally:
            release_run_lease(run.pk, owner, generation)

    def test_thirst_choice_offers_only_a_local_drink_when_current_room_has_water(self):
        run = create_run(HotelStart("first_hotel", 70_000, 1, 4, 1), HotelSettings(seed=815))
        guest = run.people.get(code="guest-001")
        guest.thirst = Decimal("0.250")
        guest.save(update_fields=["thirst"])
        Evidence.objects.filter(
            run=run, owner=guest, subject_code=guest.location.code,
            predicate="water_source_offered",
        ).delete()

        choice = freeze_guest_choice(run.pk, guest.pk)

        options = choice.packet["options"]
        self.assertIn("drink_water", {option["activity_code"] for option in options})
        self.assertNotIn("travel_to_water_source", {option["activity_code"] for option in options})
        packet = DecisionPacket.model_validate(choice.packet)
        selected = next(option for option in packet.options
                        if option.kind == "local_pressure_action")
        validate_water_choice(run, guest, selected)
        guest.location.activities = ["sleep"]
        guest.location.save(update_fields=["activities"])
        with self.assertRaisesMessage(DecisionError, "Local water is no longer offered or accessible"):
            validate_water_choice(run, guest, selected)

    def test_thirst_choice_uses_owner_known_reachable_source_when_local_water_is_absent(self):
        run = create_run(HotelStart("first_hotel", 70_000, 1, 4, 1), HotelSettings(seed=816))
        guest = run.people.get(code="guest-001")
        guest.thirst = Decimal("0.250")
        guest.location.activities = ["sleep"]
        guest.location.save(update_fields=["activities"])
        guest.save(update_fields=["thirst"])

        choice = freeze_guest_choice(run.pk, guest.pk)

        travel = [option for option in choice.packet["options"]
                  if option["kind"] == "travel_to_water"]
        self.assertTrue(travel)
        self.assertTrue(all(option["water_source_evidence_id"] for option in travel))
        self.assertTrue(all(option["water_source_event_sequence"] for option in travel))
        self.assertTrue(all(option["water_route"] for option in travel))
        self.assertTrue(all(option["target_location_id"] != guest.location.code for option in travel))
        self.assertTrue(all("drink_water" not in option["activity_code"] for option in travel))
        forged = json.loads(json.dumps(choice.packet))
        forged_option = next(option for option in forged["options"]
                             if option["kind"] == "travel_to_water")
        forged_option["water_route"][0]["travel_seconds"] += 1
        with self.assertRaisesRegex(ValueError, "water travel requires its own source, route"):
            DecisionPacket.model_validate(forged)
        packet = DecisionPacket.model_validate(choice.packet)
        self.assertEqual(packet.decision_envelope.phase, "action")
        self.assertEqual(packet.decision_envelope.active_intention, "quench_thirst")
        selected_event = run.events.get(person=guest, kind="v3.intention.selected")
        self.assertEqual(packet.decision_envelope.predecessor_boundary_sequence,
                         selected_event.sequence)
        selected = next(option for option in packet.options if option.kind == "travel_to_water")
        validate_water_choice(run, guest, selected)
        legacy_packet = json.loads(json.dumps(choice.packet))
        legacy_packet["contract_version"] = 39
        legacy_packet.pop("decision_envelope")
        for option in legacy_packet["options"]:
            if option["kind"] == "travel_to_water":
                option["intention_code"] = "get_water"
        legacy_packet["intention_definitions"]["get_water"] = legacy_packet[
            "intention_definitions"].pop("quench_thirst")
        DecisionPacket.model_validate(legacy_packet)
        foreign = Evidence.objects.get(
            owner=run.people.get(code="staff-manager"),
            subject_code=selected.target_location_id, predicate="water_source_offered",
        )
        with self.assertRaisesMessage(DecisionError, "Known water source changed or is not accessible"):
            validate_water_choice(
                run, guest, selected.model_copy(update={
                    "water_source_evidence_id": foreign.pk,
                    "water_source_event_sequence": foreign.event.sequence,
                }),
            )

    def test_thirst_choice_does_not_use_another_persons_source_knowledge(self):
        run = create_run(HotelStart("first_hotel", 70_000, 1, 4, 1), HotelSettings(seed=817))
        guest = run.people.get(code="guest-001")
        guest.thirst = Decimal("0.250")
        guest.location.activities = ["sleep"]
        guest.location.save(update_fields=["activities"])
        guest.save(update_fields=["thirst"])
        Evidence.objects.filter(run=run, owner=guest,
                                predicate="water_source_offered").delete()

        with self.assertRaisesMessage(DecisionError, "no current restaurant journey choice"):
            freeze_guest_choice(run.pk, guest.pk)

    def test_staff_personal_choice_includes_due_local_water(self):
        run = create_run(HotelStart("first_hotel", 70_000, 1, 4, 1), HotelSettings(seed=822))
        staff = run.people.get(code="staff-manager")
        staff.thirst = Decimal("0.250")
        staff.save(update_fields=["thirst"])

        choice = freeze_staff_personal_choice(run.pk, staff.pk)

        self.assertIn("drink_water", {option["activity_code"] for option in choice.packet["options"]})
        DecisionPacket.model_validate(choice.packet)

    def test_staff_personal_choice_excludes_private_guest_room_water(self):
        run = create_run(HotelStart("first_hotel", 70_000, 1, 4, 1), HotelSettings(seed=823))
        staff = run.people.get(code="staff-manager")
        room = run.locations.get(code="room-001")
        room.access_roles = [Person.Role.STAFF]
        room.activities = ["drink_water"]
        room.save(update_fields=["access_roles", "activities"])
        staff.location = room
        staff.thirst = Decimal("0.250")
        staff.save(update_fields=["location", "thirst"])
        fact = staff.known_evidence.filter(
            predicate="water_source_offered", value=True, subject_code=room.code,
        ).first()
        self.assertIsNotNone(fact)

        from world.v3.choices import _water_options
        water_options = _water_options(run, staff)[0]
        self.assertFalse(any(option.target_location_id.startswith("room-")
                             for option in water_options))
        self.assertNotIn("drink_water", {option.activity_code for option in water_options})

    def test_guest_cannot_reach_another_guests_private_water_source(self):
        run = create_run(HotelStart("first_hotel", 70_000, 2, 4, 1), HotelSettings(seed=828))
        guest = run.people.get(code="guest-001")
        other_guest = run.people.get(code="guest-002")
        other_room = other_guest.v3_room_assignment.room
        guest.thirst = Decimal("0.250")
        guest.location.activities = ["sleep"]
        guest.location.save(update_fields=["activities"])
        guest.save(update_fields=["thirst"])
        from world.v3.events import append_event
        event = append_event(
            run, "v3.test.water_source_known", person_id=guest.pk,
            actors=(guest.code,), location_id=guest.location_id,
            payload={"source_location_code": other_room.code},
        )
        Evidence.objects.create(
            run=run, owner=guest, subject_kind=EvidenceSubjectKind.WORLD.value,
            subject_code=other_room.code, predicate="water_source_offered", value=True,
            kind=EvidenceKind.OBSERVED.value, source="test", learned_at=run.simulation_time,
            effective_at=run.simulation_time, event=event,
        )

        from world.v3.choices import _water_options
        from world.v3.water import water_source_accessible
        options = _water_options(run, guest)[0]

        self.assertFalse(water_source_accessible(guest, other_room))
        self.assertNotIn(f"water:travel:{other_room.code}", {option.id for option in options})

    def test_repeated_evidence_for_one_source_creates_one_travel_option(self):
        run = create_run(HotelStart("first_hotel", 70_000, 1, 4, 1), HotelSettings(seed=829))
        guest = run.people.get(code="guest-001")
        guest.thirst = Decimal("0.250")
        guest.location.activities = ["sleep"]
        guest.location.save(update_fields=["activities"])
        guest.save(update_fields=["thirst"])
        restaurant = run.locations.get(code="restaurant")
        from world.v3.events import append_event
        event = append_event(
            run, "v3.water.drink_completed", person_id=guest.pk,
            actors=(guest.code,), location_id=restaurant.pk,
            payload={"source_location_code": restaurant.code, "thirst_after": "0"},
        )
        Evidence.objects.create(
            run=run, owner=guest, subject_kind=EvidenceSubjectKind.WORLD.value,
            subject_code=restaurant.code, predicate="water_source_offered", value=True,
            kind=EvidenceKind.EXPERIENCED.value, source="completed_water_drink",
            learned_at=run.simulation_time, effective_at=run.simulation_time, event=event,
        )

        choice = freeze_guest_choice(run.pk, guest.pk)
        travel_ids = [option["id"] for option in choice.packet["options"]
                      if option["id"].startswith("water:travel:")]

        self.assertEqual(len(travel_ids), len(set(travel_ids)))
        self.assertEqual(travel_ids.count("water:travel:restaurant"), 1)

    def test_inaccessible_guest_bedroom_is_rejected_again_at_travel_arrival(self):
        run = create_run(HotelStart("first_hotel", 70_000, 2, 4, 1), HotelSettings(seed=830))
        guest = run.people.get(code="guest-001")
        other_room = run.locations.get(code="room-002")
        guest.thirst = Decimal("0.250")
        guest.location.activities = ["sleep"]
        guest.location.save(update_fields=["activities"])
        guest.save(update_fields=["thirst"])
        choice = freeze_guest_choice(run.pk, guest.pk)
        journey = V3WaterJourney.objects.create(
            run=run, person=guest, active_person=guest, source_location=other_room,
            choice_request=choice, status=V3WaterJourney.Status.TRAVELLING,
            route=[{"origin_location_id": guest.location.code,
                    "destination_location_id": other_room.code, "travel_seconds": 60}],
            started_at=run.simulation_time, arrival_due_at=run.simulation_time + 60,
        )

        settled = settle_water_journey(journey.pk, at=journey.arrival_due_at)

        guest.refresh_from_db()
        self.assertEqual(settled.status, V3WaterJourney.Status.FAILED)
        self.assertEqual(guest.location.code, "room-001")
        self.assertFalse(run.events.filter(person=guest, kind="v3.water.arrived").exists())
        self.assertTrue(run.events.filter(person=guest, kind="v3.water.travel_failed").exists())

    def test_abandoning_an_intention_rolls_back_with_its_event_and_revision(self):
        run = create_run(HotelStart("first_hotel", 70_000, 1, 4, 1), HotelSettings(seed=831))
        guest = run.people.get(code="guest-001")
        guest.hunger = guest.hunger_tolerance
        guest.intention = "quench_thirst"
        guest.save(update_fields=["hunger", "intention"])
        from world.v3.events import append_event
        append_event(
            run, "v3.intention.selected", person_id=guest.pk,
            actors=(guest.code,), location_id=guest.location_id,
            payload={"intention_code": "quench_thirst", "selection_mode": "test"},
        )
        original_revision = run.revision

        with patch("world.v3.events.append_event", side_effect=RuntimeError("write failed")):
            with self.assertRaisesRegex(RuntimeError, "write failed"):
                freeze_guest_choice(run.pk, guest.pk)

        guest.refresh_from_db()
        run.refresh_from_db()
        self.assertEqual(guest.intention, "quench_thirst")
        self.assertEqual(run.revision, original_revision)
        self.assertFalse(run.events.filter(person=guest, kind="v3.intention.abandoned").exists())

    def test_stale_worker_cannot_commit_a_singleton_intention(self):
        run = create_run(HotelStart("first_hotel", 70_000, 1, 4, 1), HotelSettings(seed=832))
        guest = run.people.get(code="guest-001")
        guest.thirst = Decimal("0.250")
        guest.location.activities = ["sleep"]
        guest.location.save(update_fields=["activities"])
        guest.save(update_fields=["thirst"])
        stale_owner = uuid4()
        stale_generation = acquire_run_lease(run.pk, stale_owner)
        release_run_lease(run.pk, stale_owner, stale_generation)
        current_owner = uuid4()
        current_generation = acquire_run_lease(run.pk, current_owner)

        try:
            from world.v3.worker import resolve_guest_one
            with self.assertRaises(RunRuntimeOwnershipError):
                resolve_guest_one(
                    Run.objects.get(pk=run.pk), runtime=None, owner_id=stale_owner,
                    fencing_generation=stale_generation, command_id=None,
                )
        finally:
            release_run_lease(run.pk, current_owner, current_generation)

        guest.refresh_from_db()
        run.refresh_from_db()
        self.assertFalse(guest.intention)
        self.assertEqual(run.revision, 0)
        self.assertFalse(run.events.filter(person=guest, kind="v3.intention.selected").exists())

    def test_stale_worker_cannot_abandon_an_active_intention(self):
        run = create_run(HotelStart("first_hotel", 70_000, 1, 4, 1), HotelSettings(seed=833))
        guest = run.people.get(code="guest-001")
        guest.hunger = guest.hunger_tolerance
        guest.intention = "quench_thirst"
        guest.save(update_fields=["hunger", "intention"])
        from world.v3.events import append_event
        append_event(
            run, "v3.intention.selected", person_id=guest.pk,
            actors=(guest.code,), location_id=guest.location_id,
            payload={"intention_code": "quench_thirst", "selection_mode": "test"},
        )
        stale_owner = uuid4()
        stale_generation = acquire_run_lease(run.pk, stale_owner)
        release_run_lease(run.pk, stale_owner, stale_generation)
        current_owner = uuid4()
        current_generation = acquire_run_lease(run.pk, current_owner)

        try:
            from world.v3.worker import resolve_guest_one
            with self.assertRaises(RunRuntimeOwnershipError):
                resolve_guest_one(
                    Run.objects.get(pk=run.pk), runtime=None, owner_id=stale_owner,
                    fencing_generation=stale_generation, command_id=None,
                )
        finally:
            release_run_lease(run.pk, current_owner, current_generation)

        guest.refresh_from_db()
        self.assertEqual(guest.intention, "quench_thirst")
        self.assertFalse(run.events.filter(person=guest, kind="v3.intention.abandoned").exists())

    def test_guest_choice_selects_deduplicated_intentions_before_water_actions(self):
        run = create_run(HotelStart("first_hotel", 70_000, 1, 4, 1), HotelSettings(seed=825))
        guest = run.people.get(code="guest-001")
        guest.hunger = guest.hunger_tolerance
        guest.thirst = Decimal("0.250")
        guest.location.activities = ["sleep"]
        guest.location.save(update_fields=["activities"])
        guest.save(update_fields=["hunger", "thirst"])

        choice = freeze_guest_choice(run.pk, guest.pk)
        packet = DecisionPacket.model_validate(choice.packet)

        self.assertEqual(packet.decision_envelope.phase, "intention",
                         [(option.id, getattr(option, "intention_code", None))
                          for option in packet.options])
        self.assertTrue(all(option.kind == "intention" for option in packet.options))
        by_intention = {option.intention_code.value: option for option in packet.options}
        self.assertEqual(set(by_intention), {"obtain_food", "quench_thirst"})
        water = by_intention["quench_thirst"]
        self.assertTrue(any(action.startswith("water:travel:")
                            for action in water.feasible_action_ids))
        self.assertGreater(sum(action.startswith("water:travel:")
                               for action in water.feasible_action_ids), 1)
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": water.id}}
        choice.save(update_fields=["status", "answer"])
        _, _, selected = apply_guest_choice(choice.pk)
        guest.refresh_from_db()
        intention_event = run.events.get(
            person=guest, kind="v3.intention.selected",
            payload__intention_code="quench_thirst",
        )
        self.assertEqual(guest.intention, "quench_thirst")
        self.assertEqual(selected["simulation_time"], run.simulation_time)
        self.assertTrue(next_choice_available(Run.objects.get(pk=run.pk)))

        action_choice = freeze_guest_choice(run.pk, guest.pk)
        action_packet = DecisionPacket.model_validate(action_choice.packet)
        self.assertEqual(action_packet.decision_envelope.phase, "action")
        self.assertEqual(action_packet.decision_envelope.active_intention, "quench_thirst")
        self.assertEqual(action_packet.decision_envelope.predecessor_boundary_sequence,
                         intention_event.sequence)
        self.assertTrue(all(option.kind == "travel_to_water" for option in action_packet.options))

    def test_live_worker_choice_syncs_water_deadline_into_existing_runtime(self):
        from world.v3.worker import resolve_guest_one

        run = create_run(HotelStart("first_hotel", 70_000, 1, 4, 1), HotelSettings(seed=824))
        guest = run.people.get(code="guest-001")
        guest.thirst = Decimal("0.250")
        guest.location.activities = ["sleep"]
        guest.location.save(update_fields=["activities"])
        guest.save(update_fields=["thirst"])
        choice = freeze_guest_choice(run.pk, guest.pk)
        travel = next(item for item in choice.packet["options"] if item["kind"] == "travel_to_water")
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": travel["id"]}}
        choice.save(update_fields=["status", "answer"])
        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        try:
            runtime = runtime_from_sql_snapshot(
                run.pk, owner_id=owner, fencing_generation=generation,
            )
            self.assertIsNone(runtime.next_water_journey_due_at)
            resolved_runtime, result = resolve_guest_one(
                Run.objects.get(pk=run.pk), runtime=runtime, owner_id=owner,
                fencing_generation=generation, command_id=None,
            )
            self.assertIs(resolved_runtime, runtime)
            self.assertEqual(runtime.next_water_journey_due_at, result["water_due_at"])
            self.assertGreater(runtime.next_water_journey_due_at, runtime.env.now)
        finally:
            release_run_lease(run.pk, owner, generation)

    def test_committed_thirst_intention_rebuilds_action_phase_after_worker_restart(self):
        run = create_run(HotelStart("first_hotel", 70_000, 1, 4, 1), HotelSettings(seed=827))
        guest = run.people.get(code="guest-001")
        guest.hunger = guest.hunger_tolerance
        guest.thirst = Decimal("0.250")
        guest.save(update_fields=["hunger", "thirst"])
        intention_choice = freeze_guest_choice(run.pk, guest.pk)
        water_intention = next(option for option in intention_choice.packet["options"]
                               if option["intention_code"] == "quench_thirst")
        intention_choice.status = V3ChoiceRequest.Status.ANSWERED
        intention_choice.answer = {"answer": {"option_id": water_intention["id"]}}
        intention_choice.save(update_fields=["status", "answer"])
        apply_guest_choice(intention_choice.pk)
        run.provider = "scripted"
        run.save(update_fields=["provider"])
        connection.close()

        worker = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        try:
            from world.v3.worker import resolve_guest_one
            runtime, result = resolve_guest_one(
                Run.objects.get(pk=run.pk), runtime=worker.runtime,
                owner_id=worker.owner_id, fencing_generation=worker.generation,
                command_id=None,
            )
            journey = V3WaterJourney.objects.get(pk=result["water_journey_id"])
            self.assertEqual(runtime.next_water_journey_due_at, result["water_due_at"])
            self.assertEqual(journey.status, V3WaterJourney.Status.DRINKING)
            from world.v3.projections import serialize_run
            projected_guest = next(item for item in serialize_run(Run.objects.get(pk=run.pk))["people"]
                                   if item["code"] == guest.code)
            self.assertEqual(projected_guest["intention_label"], "Quench thirst")
            self.assertEqual(run.events.filter(
                person=guest, kind="v3.intention.selected",
                payload__intention_code="quench_thirst",
            ).count(), 1)
            action_choice = journey.drink_choice_request
            self.assertEqual(
                action_choice.packet["decision_envelope"]["predecessor_boundary_sequence"],
                run.events.get(person=guest, kind="v3.intention.selected").sequence,
            )
        finally:
            worker.close()

    def test_narrator_keeps_belief_history_typed_through_schema_and_render(self):
        from world.v3.narrator_contract import (
            NarratorBeliefMemory, NarratorHistoryEntry, NarratorOutput,
            ProposedBelief, narrator_input, output_schema_for,
        )
        from world.v3.presentation import _parse

        run = create_run(HotelStart("narrator-schema", 28800, 1, 4, 1),
                         HotelSettings(seed=287))
        guest = run.people.get(code="guest-001")
        guest.hunger = guest.hunger_tolerance
        guest.save(update_fields=["hunger"])
        choice = freeze_guest_choice(run.pk, guest.pk)
        prior_belief = NarratorBeliefMemory(
            id="prior-7", claim="The dining room may be busy before the afternoon.",
            uncertainty=0.35, status="active",
        )
        active_belief = NarratorBeliefMemory(
            id="active-4", claim="The dining room may be busy.",
            uncertainty=0.45, status="active",
        )
        prior_choice = NarratorHistoryEntry(
            id="choice:7", simulation_time=28000,
            selected_option_label="You chose to wait and look again later.",
            outcome="You later ate the standard meal you ordered.",
            beliefs=[prior_belief],
        )
        repeated_belief_history = NarratorHistoryEntry(
            id="choice:8", simulation_time=28100,
            selected_option_label="You chose to wait again.", beliefs=[active_belief],
        )
        facts = narrator_input(
            DecisionPacket.model_validate(choice.packet),
            recent_history=[prior_choice, repeated_belief_history],
            personal_beliefs=[active_belief],
        )
        schema = output_schema_for(facts)
        allowed_sources = {item.id for item in facts.source_references}
        source_ids = [item.id for item in facts.source_references]
        self.assertEqual(len(source_ids), len(set(source_ids)))
        self.assertIn("beliefs", schema["properties"])
        self.assertIn("beliefs", schema["required"])
        self.assertIn("belief:prior-7", allowed_sources)
        self.assertEqual(
            set(schema["$defs"]["ProposedBelief"]["properties"]["source_ids"]["items"]["enum"]),
            allowed_sources,
        )
        output = {
            "scene": "You are considering whether to eat while hungry.",
            "knowledge": [item.model_dump(mode="json") for item in facts.knowledge_references],
            "beliefs": [{
                "claim": "You expect the meal to help with hunger.",
                "uncertainty": 0.25,
                "source_ids": ["situation", "belief:prior-7", "belief:active-4"],
                "revision_of": "active-4",
            }],
            "options": [{"id": item.id, "description": item.label} for item in facts.options],
            "question": "What do you do?",
        }
        self.assertTrue(set(output["beliefs"][0]["source_ids"]) <= allowed_sources)
        _, rendered = _parse({
            "done": True, "done_reason": "stop", "response": json.dumps(output),
        }, facts)
        self.assertIn("Earlier, you chose: You chose to wait and look again later.", rendered)
        self.assertNotIn("Earlier, you chose: You chose to wait and look again later..", rendered)
        self.assertIn("You later experienced: You later ate the standard meal you ordered.", rendered)
        self.assertNotIn("You later experienced: You later ate the standard meal you ordered..", rendered)
        self.assertIn("You believe: You expect the meal to help with hunger.", rendered)
        repeated_active_belief = NarratorOutput(
            scene=("You are considering whether to eat. You hold the belief that "
                   "The dining room may be busy."),
            knowledge=[item.model_dump(mode="json") for item in facts.knowledge_references],
            beliefs=[ProposedBelief(
                claim=active_belief.claim, uncertainty=active_belief.uncertainty,
                source_ids=["belief:active-4"],
            )],
            options=[{"id": item.id, "description": item.label} for item in facts.options],
            question="What do you do?",
        )
        repeated_render = repeated_active_belief.render_for(facts)
        self.assertEqual(repeated_render.count(active_belief.claim), 1)
        self.assertNotIn("You currently believe:", repeated_render)
        self.assertNotIn("You believe:", repeated_render)
        duplicate_correction = NarratorOutput(
            scene="You are weighing two ways to describe the restaurant.",
            knowledge=[item.model_dump(mode="json") for item in facts.knowledge_references],
            beliefs=[
                ProposedBelief(
                    claim="You now think the restaurant could be calm.", uncertainty=0.3,
                    source_ids=["belief:active-4"], revision_of="active-4",
                ),
                ProposedBelief(
                    claim="You now expect the dining room may be quiet.", uncertainty=0.4,
                    source_ids=["belief:active-4"], revision_of="active-4",
                ),
            ],
            options=[{"id": item.id, "description": item.label} for item in facts.options],
            question="What do you do?",
        )
        with self.assertRaisesRegex(ValueError, "a personal belief can be revised only once per scene") as error:
            duplicate_correction.render_for(facts)
        from world.v3.presentation import _invalid_reason
        self.assertEqual(_invalid_reason(error.exception), "duplicate_belief_revision_target")
        unstored_claim = NarratorOutput(
            scene="You are deciding whether to eat. You suspect the restaurant may be crowded.",
            knowledge=[item.model_dump(mode="json") for item in facts.knowledge_references],
            options=[{"id": item.id, "description": item.label} for item in facts.options],
            question="What do you do?",
        )
        with self.assertRaisesRegex(ValueError, "personal belief in the scene must be structured"):
            unstored_claim.render_for(facts)
        unstored_claim.scene = (
            "You are deciding what to do. Your repeated experiences suggest leaving early "
            "could mean not getting the meal."
        )
        with self.assertRaisesRegex(ValueError, "personal belief in the scene must be structured"):
            unstored_claim.render_for(facts)

        empty_beliefs = NarratorOutput(
            scene="You are considering whether to eat while hungry.",
            knowledge=[item.model_dump(mode="json") for item in facts.knowledge_references],
            options=[{"id": item.id, "description": item.label} for item in facts.options],
            question="What do you do?",
        )
        self.assertEqual(empty_beliefs.beliefs, [])
        self.assertNotIn("You believe: You expect the meal to help with hunger.",
                         empty_beliefs.render_for(facts))

        foreign_source = NarratorOutput(
            scene="You are considering whether to eat while hungry.",
            knowledge=[item.model_dump(mode="json") for item in facts.knowledge_references],
            beliefs=[{
                "claim": "You expect a staff member to help.", "uncertainty": 0.7,
                "source_ids": ["foreign-person:belief-1"],
            }],
            options=[{"id": item.id, "description": item.label} for item in facts.options],
            question="What do you do?",
        )
        with self.assertRaisesRegex(ValueError, "belief source must belong to this person context"):
            foreign_source.render_for(facts)
        with self.assertRaisesRegex(ValueError, "belief uncertainty must be a finite number"):
            ProposedBelief(
                claim="A meal might help.", uncertainty=True, source_ids=["situation"],
            )

    def test_narrator_rejects_unsupported_and_internal_claims(self):
        from world.v3.narrator_contract import NarratorOutput, ProposedBelief, narrator_input

        run = create_run(HotelStart("narrator-claim-validation", 28800, 1, 4, 1),
                         HotelSettings(seed=286))
        guest = run.people.get(code="guest-001")
        guest.hunger = guest.hunger_tolerance
        guest.save(update_fields=["hunger"])
        choice = freeze_guest_choice(run.pk, guest.pk)
        facts = narrator_input(DecisionPacket.model_validate(choice.packet))
        self.assertEqual(facts.person.needs["hunger"], "high")
        self.assertFalse(hasattr(facts.person, "tolerances"))
        self.assertNotIn("0.800000", facts.model_dump_json())
        self.assertNotIn("growth_per_hour", facts.model_dump_json())
        output = NarratorOutput(
            scene="You are deciding whether to eat. The simulation records that you believe it is urgent.",
            knowledge=[],
            options=[{"id": option.id, "description": option.label} for option in facts.options],
            question="What will you do?",
        )

        with self.assertRaisesRegex(ValueError, "internal contract terms"):
            output.render_for(facts)

        output.scene = "You are deciding whether to eat while feeling hungry."
        self.assertIn("Go to the restaurant", output.render_for(facts))
        output.scene = ("You are deciding whether to eat. The simulation engine indicates "
                        "that you should reconsider in 900 seconds.")
        with self.assertRaisesRegex(ValueError, "internal contract terms"):
            output.render_for(facts)
        output.scene = "You are deciding whether to eat. Earlier choices are not recorded."
        with self.assertRaisesRegex(ValueError, "partial knowledge cannot establish exhaustive absence"):
            output.render_for(facts)
        output.scene = (
            "You are deciding whether to sleep. Your repeated experiences of leaving before a meal "
            "arrives suggest you should eat now."
        )
        with self.assertRaisesRegex(ValueError, "history-dependent scene claim has no supplied history"):
            output.render_for(facts)
        output.scene = "You are deciding whether to eat while hungry."
        output = output.model_copy(update={"beliefs": [ProposedBelief(
            claim="The prepared meal is available to eat.", uncertainty=0.2,
            source_ids=["situation"],
        )]})
        with self.assertRaisesRegex(ValueError, "belief cannot restate a current situational fact"):
            output.render_for(facts)
        output = output.model_copy(update={"beliefs": [ProposedBelief(
            claim=facts.options[0].reason, uncertainty=0.5, source_ids=["situation"],
        )]})
        with self.assertRaisesRegex(ValueError, "belief cannot restate a current situational fact"):
            output.render_for(facts)
        output = output.model_copy(update={"beliefs": [ProposedBelief(
            claim=("The standard meal is available at the restaurant as a response to hunger."),
            uncertainty=0.5, source_ids=["situation"],
        )]})
        with self.assertRaisesRegex(ValueError, "belief cannot restate a current situational fact") as error:
            output.render_for(facts)
        from world.v3.presentation import _invalid_reason
        self.assertEqual(_invalid_reason(error.exception), "belief_is_current_fact")
        output = output.model_copy(update={"beliefs": [ProposedBelief(
            claim="The meal might help settle your hunger.", uncertainty=0.5,
            source_ids=["situation"],
        )]})
        self.assertIn("You believe: The meal might help settle your hunger.",
                      output.render_for(facts))
        output = output.model_copy(update={"beliefs": [ProposedBelief(
            claim="The meal might be delayed.", uncertainty=0.5,
            source_ids=["situation"],
        )], "scene": "You are hungry. You suspect the meal may be delayed."})
        with self.assertRaisesRegex(ValueError, "personal beliefs must be kept out of scene prose") as error:
            output.render_for(facts)
        self.assertEqual(_invalid_reason(error.exception), "personal_belief_prose_invalid")

    def test_staff_narrator_projection_does_not_expose_break_schedule_times(self):
        from world.v3.choices import freeze_housekeeper_choice
        from world.v3.narrator_contract import narrator_input
        from world.v3.presentation import _parse, request_scene

        run = create_run(HotelStart("staff-narrator-scope", 28800, 1, 4, 1),
                         HotelSettings(seed=285))
        housekeeper = run.people.get(job_code="housekeeper")
        choice = freeze_housekeeper_choice(run.pk, housekeeper.pk)
        facts = narrator_input(DecisionPacket.model_validate(choice.packet))
        profile = facts.person.staff_profile.model_dump(mode="json")

        self.assertEqual(profile["duty_state"], "on_shift")
        self.assertNotIn("schedule_code", profile)
        self.assertNotIn("break_start_seconds", profile)
        self.assertNotIn("break_end_seconds", profile)
        self.assertNotIn("remaining_shift_seconds", profile)
        self.assertNotIn("remaining_shift_seconds", facts.options[0].details)
        with patch("world.v3.presentation.httpx.post") as post:
            post.return_value.json.return_value = {"response": "{}"}
            request_scene(facts)
        prompt = post.call_args.kwargs["json"]["prompt"]
        self.assertIsNone(profile["reports_to"])
        self.assertNotIn("Hotel manager is your direct supervisor", prompt)
        self.assertNotIn("Hotel manager reports to you", prompt)
        from world.v3.narrator_contract import NarratorOutput
        report_claim = NarratorOutput(
            scene=("You are deciding whether to clean a room. A situation report indicates "
                   "that guest room cleaning tasks are available."),
            knowledge=[item.model_dump(mode="json") for item in facts.knowledge_references],
            options=[{"id": item.id, "description": item.label} for item in facts.options],
            question="What do you do?",
        )
        with self.assertRaisesRegex(ValueError, "narrated report is not present in the owner evidence"):
            report_claim.render_for(facts)
        from world.codex import StaffJobName, StaffSupervisor
        supervised_profile = facts.person.staff_profile.model_copy(update={
            "reports_to": StaffSupervisor(
                id=housekeeper.supervisor.code, name=housekeeper.supervisor.name,
                job_code=StaffJobName(housekeeper.supervisor.job_code),
            ),
        })
        supervised_facts = facts.model_copy(update={
            "person": facts.person.model_copy(update={"staff_profile": supervised_profile}),
        })
        supervisor_reversal = NarratorOutput(
            scene="You are a housekeeper on shift. Hotel manager reports to you.",
            knowledge=[item.model_dump(mode="json") for item in facts.knowledge_references],
            options=[{"id": item.id, "description": item.label} for item in facts.options],
            question="What do you do?",
        )
        with self.assertRaisesRegex(ValueError, "staff supervisor direction is reversed"):
            supervisor_reversal.render_for(supervised_facts)
        _, rendered = _parse({
            "done": True,
            "done_reason": "stop",
            "response": json.dumps({
                "scene": "You are choosing whether to take available housekeeping work.",
                "knowledge": [item.model_dump(mode="json") for item in facts.knowledge_references],
                "options": [{"id": option.id, "description": option.label}
                            for option in facts.options],
                "question": "What do you do?",
            }),
        }, facts)
        self.assertIn("You are choosing whether to take available housekeeping work.", rendered)
        self.assertNotIn("staff private marker", rendered)

    def test_guest_narrator_prompt_omits_irrelevant_reporting_concepts(self):
        from world.v3.narrator_contract import narrator_input
        from world.v3.presentation import request_scene

        run = create_run(HotelStart("guest-narrator-grounding", 28800, 1, 4, 1),
                         HotelSettings(seed=2904))
        guest = run.people.get(code="guest-001")
        guest.hunger = guest.hunger_tolerance
        guest.save(update_fields=["hunger"])
        facts = narrator_input(DecisionPacket.model_validate(
            freeze_guest_choice(run.pk, guest.pk).packet,
        ))
        with patch("world.v3.presentation.httpx.post") as post:
            post.return_value.json.return_value = {"response": "{}"}
            request_scene(facts)

        prompt = post.call_args.kwargs["json"]["prompt"].casefold()
        self.assertNotIn("report", prompt)
        self.assertNotIn("owner_person_id", prompt)
        self.assertIn("do not add explanatory backstory", prompt)
        self.assertIn("offered option or its reason", prompt)
        self.assertIn("current option fact, not a personal belief", prompt)

    def test_reported_checkin_schedule_is_presented_with_its_source_uncertainty(self):
        from world.v3.narrator_contract import narrator_input
        from world.v3.presentation import request_scene

        run = _create_run(HotelStart("first_hotel", 70_000, 4, 4, 1),
                          HotelSettings(seed=2905))
        guest = run.people.get(code="guest-003")
        guest.hunger = guest.hunger_tolerance
        guest.recreation = Decimal("0")
        guest.save(update_fields=["hunger", "recreation"])
        packet = DecisionPacket.model_validate(freeze_guest_choice(run.pk, guest.pk).packet)
        schedule_fact = next(item for item in packet.known_evidence
                             if item.predicate == "meal_service_schedule")
        schedule_fact = schedule_fact.model_copy(update={
            "kind": EvidenceKind.REPORTED,
            "source": "v3.guest.checkin_completed",
        })
        reported_packet = packet.model_copy(update={
            "known_evidence": [schedule_fact],
        })
        facts = narrator_input(reported_packet)
        with patch("world.v3.presentation.httpx.post") as post:
            post.return_value.json.return_value = {"response": "{}"}
            request_scene(facts)

        prompt = post.call_args.kwargs["json"]["prompt"].casefold()
        self.assertIn("preserve the source and uncertainty", prompt)

    def test_frozen_packets_select_only_recent_active_beliefs_for_the_choice_owner(self):
        from world.models import ProviderInvocation, ProviderSubmission, V3PersonBelief

        run = create_run(HotelStart("belief-packet-privacy", 28800, 2, 4, 1),
                         HotelSettings(seed=288))
        run.provider_attempt_contract_version = 2
        run.save(update_fields=["provider_attempt_contract_version"])
        first_guest = run.people.get(code="guest-001")
        other_guest = run.people.get(code="guest-002")
        housekeeper = run.people.get(job_code="housekeeper")

        def record_belief(owner, claim):
            if owner.role == Person.Role.GUEST:
                owner.hunger = owner.hunger_tolerance
                owner.save(update_fields=["hunger"])
                origin = freeze_guest_choice(run.pk, owner.pk)
            else:
                from world.v3.choices import freeze_housekeeper_choice
                origin = freeze_housekeeper_choice(run.pk, owner.pk)
            origin.status = V3ChoiceRequest.Status.APPLIED
            origin.answer = {"answer": {"option_id": origin.packet["options"][0]["id"]}}
            origin.save(update_fields=["status", "answer"])
            invocation = ProviderInvocation.objects.create(
                run=run, v3_choice_request=origin, source_revision=run.revision,
                ordinal=1, owner_generation=1, claim_token=str(uuid4()),
                requested_provider="scripted", status=ProviderInvocation.Status.COMPLETED,
            )
            submission = ProviderSubmission.objects.create(
                invocation=invocation, ordinal=1,
                task=ProviderSubmission.Task.PERSON_PRESENTATION,
                provider=ProviderSubmission.Provider.OLLAMA, owner_generation=1,
                model_code="v3_narrator_qwen3_5_4b", status=ProviderSubmission.Status.ANSWERED,
            )
            belief = V3PersonBelief.objects.create(
                run=run, owner=owner, origin_choice=origin, origin_submission=submission,
                ordinal=1, claim=claim, uncertainty=Decimal("0.250"),
                source_ids=["situation"], source_input_digest="a" * 64,
                model_code="v3_narrator_qwen3_5_4b", prompt_version="typed-person-scene-v3",
                simulation_time=run.simulation_time,
            )
            run.refresh_from_db()
            run.revision += 1
            run.save(update_fields=["revision"])
            return belief

        first_beliefs = [record_belief(first_guest, f"first-owner-belief-{index}")
                         for index in range(7)]
        other_belief = record_belief(other_guest, "other-owner-private-marker")
        staff_belief = record_belief(housekeeper, "staff-owner-private-marker")
        first_choice = freeze_guest_choice(run.pk, first_guest.pk)
        other_choice = freeze_guest_choice(run.pk, other_guest.pk)
        from world.v3.choices import freeze_housekeeper_choice
        staff_choice = freeze_housekeeper_choice(run.pk, housekeeper.pk)
        first_packet = DecisionPacket.model_validate(first_choice.packet)
        other_packet = DecisionPacket.model_validate(other_choice.packet)
        staff_packet = DecisionPacket.model_validate(staff_choice.packet)
        from world.v3.narrator_contract import narrator_input
        from world.v3.presentation import _recent_history
        first_narrator_input = narrator_input(
            first_packet, recent_history=_recent_history(first_choice),
        )
        other_narrator_input = narrator_input(
            other_packet, recent_history=_recent_history(other_choice),
        )
        staff_narrator_input = narrator_input(
            staff_packet, recent_history=_recent_history(staff_choice),
        )

        self.assertEqual([belief.id for belief in first_packet.personal_beliefs],
                         [str(item.pk) for item in first_beliefs[-5:]])
        self.assertTrue(all(belief.claim.startswith("first-owner-belief-")
                            for belief in first_packet.personal_beliefs))
        self.assertEqual([belief.id for belief in other_packet.personal_beliefs],
                         [str(other_belief.pk)])
        self.assertEqual(other_packet.personal_beliefs[0].claim, "other-owner-private-marker")
        self.assertEqual(first_narrator_input.personal_beliefs[-1].claim,
                         first_beliefs[-1].claim)
        self.assertNotIn("other-owner-private-marker",
                         [item.claim for item in first_narrator_input.personal_beliefs])
        first_history_claims = [belief.claim for history in first_narrator_input.recent_history
                                for belief in history.beliefs]
        self.assertTrue(first_history_claims)
        self.assertNotIn("other-owner-private-marker", first_history_claims)
        self.assertNotIn("staff-owner-private-marker", first_history_claims)
        self.assertEqual(other_narrator_input.personal_beliefs[0].claim,
                         "other-owner-private-marker")
        self.assertEqual(staff_packet.personal_beliefs[0].claim,
                         "staff-owner-private-marker")
        self.assertEqual(staff_packet.personal_beliefs[0].id, str(staff_belief.pk))
        self.assertEqual(staff_narrator_input.personal_beliefs[0].claim,
                         "staff-owner-private-marker")
        self.assertNotIn("staff-owner-private-marker",
                         [item.claim for item in first_narrator_input.personal_beliefs])
        self.assertNotIn("other-owner-private-marker",
                         [item.claim for item in staff_narrator_input.personal_beliefs])
        self.assertTrue(any(
            belief.claim == "other-owner-private-marker"
            for history in other_narrator_input.recent_history for belief in history.beliefs
        ))
        self.assertTrue(any(
            belief.claim == "staff-owner-private-marker"
            for history in staff_narrator_input.recent_history for belief in history.beliefs
        ))
        self.assertNotIn("other-owner-private-marker", json.dumps(first_choice.packet))
        self.assertNotIn("staff-owner-private-marker", json.dumps(first_choice.packet))

        legacy_packet = first_choice.packet.copy()
        legacy_packet["contract_version"] = 42
        legacy_packet.pop("personal_beliefs", None)
        self.assertEqual(DecisionPacket.model_validate(legacy_packet).personal_beliefs, [])

        detail = self.client.get(reverse("runs:detail", args=[run.pk]))
        person_detail = self.client.get(reverse("people:detail", args=[run.pk, first_guest.code]))
        self.assertEqual(detail.status_code, 200, detail.json())
        self.assertEqual(person_detail.status_code, 200, person_detail.json())
        self.assertNotIn("other-owner-private-marker", detail.content.decode())
        self.assertNotIn("first-owner-belief-6", person_detail.content.decode())

    def test_legacy_run_projection_does_not_expose_v3_person_belief_rows(self):
        from world.models import (
            ProviderInvocation, ProviderSubmission, V3ChoiceRequest, V3PersonBelief,
        )
        run = create_run(HotelStart("legacy-run-projection", 64800, 1, 4, 1),
                         HotelSettings(seed=2881))
        run.execution_version = Run.ExecutionVersion.V2
        run.save(update_fields=["execution_version"])
        for location in run.locations.all():
            Location.objects.filter(pk=location.pk).update(
                map_geometry={"x": float(location.x), "y": float(location.y), "width": 80, "height": 55},
            )
        guest = run.people.get(code="guest-001")
        choice = V3ChoiceRequest.objects.create(
            run=run, person=guest, source_revision=0, packet={"request_id": "legacy-boundary"},
        )
        invocation = ProviderInvocation.objects.create(
            run=run, v3_choice_request=choice, source_revision=choice.source_revision,
            ordinal=1, owner_generation=1, claim_token=str(uuid4()),
            requested_provider="ollama", status=ProviderInvocation.Status.COMPLETED,
        )
        submission = ProviderSubmission.objects.create(
            invocation=invocation, ordinal=1,
            task=ProviderSubmission.Task.PERSON_PRESENTATION,
            provider=ProviderSubmission.Provider.OLLAMA, owner_generation=1,
            model_code="v3_narrator_qwen3_5_4b", status=ProviderSubmission.Status.ANSWERED,
        )
        V3PersonBelief.objects.create(
            run=run, owner=guest, origin_choice=choice, origin_submission=submission,
            ordinal=1, claim="legacy-private-belief-marker", uncertainty=Decimal("0.4"),
            source_ids=["situation"], source_input_digest="a" * 64,
            model_code="qwen", prompt_version="test", simulation_time=run.simulation_time,
        )
        detail = self.client.get(reverse("runs:detail", args=[run.pk]))

        self.assertEqual(detail.status_code, 200, detail.json())
        self.assertNotIn("personal_beliefs", detail.json())
        self.assertNotIn("legacy-private-belief-marker", detail.content.decode())

    def test_applied_qwen_belief_reaches_the_same_persons_next_decision(self):
        from world.models import ProviderInvocation, ProviderSubmission, V3PersonBelief
        from world.v3.fingerprints import canonical_json_digest

        run = create_run(HotelStart("belief-continuity", 28800, 1, 4, 1),
                         HotelSettings(seed=289))
        guest = run.people.get(code="guest-001")
        guest.hunger = guest.hunger_tolerance
        guest.save(update_fields=["hunger"])
        choice = freeze_guest_choice(run.pk, guest.pk)
        choice.answer = {"answer": {"option_id": "defer:hunger"}}
        choice.status = V3ChoiceRequest.Status.ANSWERED
        invocation = ProviderInvocation.objects.create(
            run=run, v3_choice_request=choice, source_revision=run.revision,
            ordinal=1, owner_generation=1, claim_token=str(uuid4()),
            requested_provider="ollama", status=ProviderInvocation.Status.COMPLETED,
        )
        submission = ProviderSubmission.objects.create(
            invocation=invocation, ordinal=1,
            task=ProviderSubmission.Task.PERSON_PRESENTATION,
            provider=ProviderSubmission.Provider.OLLAMA, owner_generation=1,
            model_code="v3_narrator_qwen3_5_4b", status=ProviderSubmission.Status.ANSWERED,
        )
        source_input = {"person": {"name": guest.name, "role": "guest"},
                        "source_references": [{"id": "situation"}]}
        choice.presentation = {
            "state": "ready", "source": "qwen", "version": "typed-person-scene-v3",
            "owner_person_id": guest.pk,
            "submission_id": str(submission.pk),
            "packet_digest": canonical_json_digest(choice.packet),
            "input_digest": canonical_json_digest(source_input), "input": source_input,
            "narration": {
                "beliefs": [{"claim": "You expect the restaurant to be calm right now.",
                             "uncertainty": 0.123456, "source_ids": ["situation"],
                             "revision_of": None}],
                "retractions": [],
            },
        }
        choice.save(update_fields=["answer", "status", "presentation"])

        self.assertFalse(V3PersonBelief.objects.filter(run=run, owner=guest).exists())
        apply_guest_choice(choice.pk)

        stored = V3PersonBelief.objects.get(origin_choice=choice, owner=guest)
        self.assertEqual(stored.origin_submission_id, submission.pk)
        self.assertEqual(stored.source_ids, ["situation"])
        self.assertEqual(stored.uncertainty, Decimal("0.123456"))
        next_choice = freeze_choice(run.pk, guest.pk, choice.packet)
        next_packet = DecisionPacket.model_validate(next_choice.packet)
        self.assertEqual(len(next_packet.personal_beliefs), 1)
        self.assertEqual(next_packet.personal_beliefs[0].id, str(stored.pk))
        self.assertEqual(next_packet.personal_beliefs[0].claim, stored.claim)
        self.assertAlmostEqual(next_packet.personal_beliefs[0].uncertainty, 0.123456)
        next_choice.status = V3ChoiceRequest.Status.ANSWERED
        next_choice.answer = {"answer": {"option_id": "meal:standard"}}
        invocation = ProviderInvocation.objects.create(
            run=run, v3_choice_request=next_choice, source_revision=run.revision,
            ordinal=1, owner_generation=1, claim_token=str(uuid4()),
            requested_provider="ollama", status=ProviderInvocation.Status.COMPLETED,
        )
        next_submission = ProviderSubmission.objects.create(
            invocation=invocation, ordinal=1,
            task=ProviderSubmission.Task.PERSON_PRESENTATION,
            provider=ProviderSubmission.Provider.OLLAMA, owner_generation=1,
            model_code="v3_narrator_qwen3_5_4b", status=ProviderSubmission.Status.ANSWERED,
        )
        next_source_input = {"person": {"name": guest.name, "role": "guest"},
                             "source_references": [{"id": f"belief:{stored.pk}"}]}
        next_choice.presentation = {
            "state": "ready", "source": "qwen", "version": "typed-person-scene-v3",
            "owner_person_id": guest.pk,
            "submission_id": str(next_submission.pk),
            "packet_digest": canonical_json_digest(next_choice.packet),
            "input_digest": canonical_json_digest(next_source_input), "input": next_source_input,
            "narration": {
                "beliefs": [{"claim": stored.claim,
                             "uncertainty": float(stored.uncertainty),
                             "source_ids": [f"belief:{stored.pk}"], "revision_of": None}],
                "retractions": [],
            },
        }
        next_choice.save(update_fields=["status", "answer", "presentation"])

        apply_guest_choice(next_choice.pk)

        stored.refresh_from_db()
        self.assertEqual(stored.status, V3PersonBelief.Status.ACTIVE)
        self.assertEqual(V3PersonBelief.objects.filter(run=run, owner=guest).count(), 1)

    def test_belief_origin_relationships_cannot_cross_run_or_person_boundaries(self):
        from django.core.exceptions import ValidationError
        from world.models import ProviderInvocation, ProviderSubmission, V3PersonBelief
        from world.v3.fingerprints import canonical_json_digest

        run = create_run(HotelStart("belief-origin-validation", 28800, 2, 4, 1),
                         HotelSettings(seed=2904))
        guest = run.people.get(code="guest-001")
        other_guest = run.people.get(code="guest-002")
        guest.hunger = guest.hunger_tolerance
        guest.save(update_fields=["hunger"])
        choice = freeze_guest_choice(run.pk, guest.pk)
        source_input = {"source_references": [{"id": "situation"}]}
        choice.presentation = {"input": source_input}
        choice.save(update_fields=["presentation"])
        invocation = ProviderInvocation.objects.create(
            run=run, v3_choice_request=choice, source_revision=choice.source_revision,
            ordinal=1, owner_generation=1, claim_token=str(uuid4()),
            requested_provider="ollama", status=ProviderInvocation.Status.COMPLETED,
        )
        submission = ProviderSubmission.objects.create(
            invocation=invocation, ordinal=1,
            task=ProviderSubmission.Task.PERSON_PRESENTATION,
            provider=ProviderSubmission.Provider.OLLAMA, owner_generation=1,
            model_code="v3_narrator_qwen3_5_4b", status=ProviderSubmission.Status.ANSWERED,
        )
        other_run = create_run(HotelStart("belief-origin-other-run", 28800, 1, 4, 1),
                               HotelSettings(seed=2905))

        other_guest.hunger = other_guest.hunger_tolerance
        other_guest.save(update_fields=["hunger"])
        other_choice = freeze_guest_choice(run.pk, other_guest.pk)
        other_source_input = {"source_references": [{"id": "situation"}]}
        other_choice.presentation = {"input": other_source_input}
        other_choice.save(update_fields=["presentation"])
        other_invocation = ProviderInvocation.objects.create(
            run=run, v3_choice_request=other_choice, source_revision=other_choice.source_revision,
            ordinal=1, owner_generation=1, claim_token=str(uuid4()),
            requested_provider="ollama", status=ProviderInvocation.Status.COMPLETED,
        )
        other_submission = ProviderSubmission.objects.create(
            invocation=other_invocation, ordinal=1,
            task=ProviderSubmission.Task.PERSON_PRESENTATION,
            provider=ProviderSubmission.Provider.OLLAMA, owner_generation=1,
            model_code="v3_narrator_qwen3_5_4b", status=ProviderSubmission.Status.ANSWERED,
        )

        def new_belief(**overrides):
            values = {
                "run": run, "owner": guest, "origin_choice": choice,
                "origin_submission": submission, "ordinal": 1,
                "claim": "A personal expectation.", "uncertainty": Decimal("0.400"),
                "source_ids": ["situation"], "source_input_digest": canonical_json_digest(source_input),
                "model_code": "qwen", "prompt_version": "test",
                "simulation_time": run.simulation_time,
            }
            values.update(overrides)
            return V3PersonBelief(**values)

        existing = new_belief()
        existing.full_clean()
        existing.save()
        other_owner_belief = V3PersonBelief(
            run=run, owner=other_guest, origin_choice=other_choice,
            origin_submission=other_submission, ordinal=1, claim="Another person's expectation.",
            uncertainty=Decimal("0.400"), source_ids=["situation"],
            source_input_digest=canonical_json_digest(other_source_input),
            model_code="qwen", prompt_version="test",
            simulation_time=run.simulation_time,
        )
        other_owner_belief.full_clean()
        other_owner_belief.save()
        inactive_belief = V3PersonBelief(
            run=run, owner=other_guest, origin_choice=other_choice,
            origin_submission=other_submission, ordinal=2, claim="A later expectation.",
            uncertainty=Decimal("0.400"), source_ids=["situation"],
            source_input_digest=canonical_json_digest(other_source_input),
            model_code="qwen", prompt_version="test",
            simulation_time=run.simulation_time,
        )
        inactive_belief.full_clean()
        inactive_belief.save()
        inactive_belief.status = V3PersonBelief.Status.RETRACTED
        inactive_belief.save(update_fields=["status"])

        other_run_guest = other_run.people.get(code="guest-001")
        other_run_guest.hunger = other_run_guest.hunger_tolerance
        other_run_guest.save(update_fields=["hunger"])
        other_run_choice = freeze_guest_choice(other_run.pk, other_run_guest.pk)
        other_run_source_input = {"source_references": [{"id": "situation"}]}
        other_run_choice.presentation = {"input": other_run_source_input}
        other_run_choice.save(update_fields=["presentation"])
        other_run_invocation = ProviderInvocation.objects.create(
            run=other_run, v3_choice_request=other_run_choice,
            source_revision=other_run_choice.source_revision, ordinal=1,
            owner_generation=1, claim_token=str(uuid4()), requested_provider="ollama",
            status=ProviderInvocation.Status.COMPLETED,
        )
        other_run_submission = ProviderSubmission.objects.create(
            invocation=other_run_invocation, ordinal=1,
            task=ProviderSubmission.Task.PERSON_PRESENTATION,
            provider=ProviderSubmission.Provider.OLLAMA, owner_generation=1,
            model_code="v3_narrator_qwen3_5_4b", status=ProviderSubmission.Status.ANSWERED,
        )
        other_run_belief = V3PersonBelief(
            run=other_run, owner=other_run_guest, origin_choice=other_run_choice,
            origin_submission=other_run_submission, ordinal=1,
            claim="A belief from another Run.", uncertainty=Decimal("0.400"),
            source_ids=["situation"], source_input_digest=canonical_json_digest(other_run_source_input),
            model_code="qwen", prompt_version="test", simulation_time=other_run.simulation_time,
        )
        other_run_belief.full_clean()
        other_run_belief.save()

        invalid_rows = [
            (new_belief(run=other_run, ordinal=2), "run"),
            (new_belief(owner=other_guest, ordinal=2), "owner"),
            (new_belief(origin_submission=other_submission, ordinal=2), "origin_submission"),
            (new_belief(source_ids=["not-in-saved-input"], ordinal=2), "source_ids"),
            (new_belief(source_input_digest="f" * 64, ordinal=2), "source_input_digest"),
            (new_belief(uncertainty=Decimal("1.001"), ordinal=2), "uncertainty"),
            (new_belief(revision_of=other_owner_belief, ordinal=2), "revision_of"),
            (new_belief(revision_of=other_run_belief, ordinal=2), "revision_of"),
            (new_belief(owner=other_guest, origin_choice=other_choice,
                        origin_submission=other_submission, revision_of=inactive_belief,
                        ordinal=3), "revision_of"),
            (new_belief(ordinal=1), "ordinal"),
        ]

        for belief, field in invalid_rows:
            with self.subTest(field=field):
                with self.assertRaises(ValidationError) as error:
                    belief.full_clean()
                self.assertTrue(
                    field in error.exception.message_dict
                    or field == "ordinal" and "__all__" in error.exception.message_dict,
                    error.exception.message_dict,
                )

        existing.revision_of = existing
        with self.assertRaises(ValidationError) as self_revision:
            existing.full_clean()
        self.assertIn("revision_of", self_revision.exception.message_dict)

    def test_applied_belief_correction_and_retraction_preserve_prior_provenance(self):
        from world.models import ProviderInvocation, ProviderSubmission, V3PersonBelief

        run = create_run(HotelStart("belief-correction-lifecycle", 28800, 1, 4, 1),
                         HotelSettings(seed=2901))
        guest = run.people.get(code="guest-001")
        guest.hunger = guest.hunger_tolerance
        guest.save(update_fields=["hunger"])

        def apply_scene(choice, source_ids, beliefs=(), retractions=()):
            from world.v3.fingerprints import canonical_json_digest

            choice.status = V3ChoiceRequest.Status.ANSWERED
            choice.answer = {"answer": {"option_id": "defer:hunger"}}
            invocation = ProviderInvocation.objects.create(
                run=run, v3_choice_request=choice, source_revision=choice.source_revision,
                ordinal=1, owner_generation=1, claim_token=str(uuid4()),
                requested_provider="ollama", status=ProviderInvocation.Status.COMPLETED,
            )
            submission = ProviderSubmission.objects.create(
                invocation=invocation, ordinal=1,
                task=ProviderSubmission.Task.PERSON_PRESENTATION,
                provider=ProviderSubmission.Provider.OLLAMA, owner_generation=1,
                model_code="v3_narrator_qwen3_5_4b", status=ProviderSubmission.Status.ANSWERED,
            )
            source_input = {"person": {"name": guest.name, "role": "guest"},
                            "source_references": [{"id": item} for item in source_ids]}
            choice.presentation = {
                "state": "ready", "source": "qwen", "version": "typed-person-scene-test",
                "owner_person_id": guest.pk,
                "submission_id": str(submission.pk),
                "packet_digest": canonical_json_digest(choice.packet),
                "input_digest": canonical_json_digest(source_input), "input": source_input,
                "narration": {"beliefs": list(beliefs), "retractions": list(retractions)},
            }
            choice.save(update_fields=["answer", "status", "presentation"])
            apply_guest_choice(choice.pk)

        first = freeze_guest_choice(run.pk, guest.pk)
        apply_scene(first, ["situation"], [{
            "claim": "You expect the restaurant to be calm.", "uncertainty": 0.4,
            "source_ids": ["situation"], "revision_of": None,
        }])
        original = V3PersonBelief.objects.get(origin_choice=first)
        original_text, original_sources, original_digest = (
            original.claim, original.source_ids, original.source_input_digest,
        )

        guest.refresh_from_db()
        guest.hunger = guest.hunger_tolerance
        guest.pressure_deferrals = {}
        guest.save(update_fields=["hunger", "pressure_deferrals"])
        correction = freeze_choice(run.pk, guest.pk, first.packet)
        apply_scene(correction, [f"belief:{original.pk}"], [{
            "claim": "You now suspect the restaurant may be busy.", "uncertainty": 0.7,
            "source_ids": [f"belief:{original.pk}"], "revision_of": str(original.pk),
        }, {
            "claim": "You now think the dining room might be crowded.", "uncertainty": 0.6,
            "source_ids": [f"belief:{original.pk}"], "revision_of": str(original.pk),
        }])
        corrected = V3PersonBelief.objects.get(origin_choice=correction)
        self.assertEqual(V3PersonBelief.objects.filter(origin_choice=correction).count(), 1)
        original.refresh_from_db()
        self.assertEqual(original.status, V3PersonBelief.Status.SUPERSEDED)
        self.assertEqual((original.claim, original.source_ids, original.source_input_digest),
                         (original_text, original_sources, original_digest))
        self.assertEqual(corrected.revision_of_id, original.pk)
        self.assertEqual(corrected.status, V3PersonBelief.Status.ACTIVE)
        self.assertEqual(corrected.source_ids, [f"belief:{original.pk}"])

        guest.refresh_from_db()
        guest.hunger = guest.hunger_tolerance
        guest.pressure_deferrals = {}
        guest.save(update_fields=["hunger", "pressure_deferrals"])
        retraction = freeze_choice(run.pk, guest.pk, correction.packet)
        apply_scene(retraction, [f"belief:{corrected.pk}"], retractions=[str(corrected.pk)])
        original.refresh_from_db()
        corrected.refresh_from_db()
        self.assertEqual(original.status, V3PersonBelief.Status.SUPERSEDED)
        self.assertEqual(corrected.status, V3PersonBelief.Status.RETRACTED)
        self.assertEqual((original.claim, original.source_ids, original.source_input_digest),
                         (original_text, original_sources, original_digest))

    def test_raw_fallback_cannot_persist_a_saved_belief(self):
        from world.models import ProviderInvocation, ProviderSubmission, V3PersonBelief
        from world.v3.fingerprints import canonical_json_digest

        run = create_run(HotelStart("belief-raw-fallback", 28800, 1, 4, 1),
                         HotelSettings(seed=2902))
        guest = run.people.get(code="guest-001")
        guest.hunger = guest.hunger_tolerance
        guest.save(update_fields=["hunger"])
        choice = freeze_guest_choice(run.pk, guest.pk)
        invocation = ProviderInvocation.objects.create(
            run=run, v3_choice_request=choice, source_revision=choice.source_revision,
            ordinal=1, owner_generation=1, claim_token=str(uuid4()),
            requested_provider="ollama", status=ProviderInvocation.Status.COMPLETED,
        )
        submission = ProviderSubmission.objects.create(
            invocation=invocation, ordinal=1,
            task=ProviderSubmission.Task.PERSON_PRESENTATION,
            provider=ProviderSubmission.Provider.OLLAMA, owner_generation=1,
            model_code="v3_narrator_qwen3_5_4b", status=ProviderSubmission.Status.ANSWERED,
        )
        source_input = {"person": {"name": guest.name, "role": "guest"},
                        "source_references": [{"id": "situation"}]}
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": "defer:hunger"}}
        choice.presentation = {
            "state": "ready", "source": "fallback_invalid", "version": "typed-person-scene-test",
            "owner_person_id": guest.pk,
            "submission_id": str(submission.pk),
            "packet_digest": canonical_json_digest(choice.packet),
            "input_digest": canonical_json_digest(source_input), "input": source_input,
            "narration": {"beliefs": [{
                "claim": "You expect the restaurant to be calm.", "uncertainty": 0.4,
                "source_ids": ["situation"], "revision_of": None,
            }], "retractions": []},
        }
        choice.save(update_fields=["status", "answer", "presentation"])

        apply_guest_choice(choice.pk)

        self.assertFalse(V3PersonBelief.objects.filter(run=run, owner=guest).exists())

    def test_saved_belief_rejects_mismatched_input_digest_and_person_owner(self):
        from world.models import ProviderInvocation, ProviderSubmission, V3PersonBelief
        from world.v3.fingerprints import canonical_json_digest

        run = create_run(HotelStart("belief-input-fence", 28800, 2, 4, 1),
                         HotelSettings(seed=2903))

        def apply_saved_belief(guest, saved_owner_id, input_digest):
            guest.hunger = guest.hunger_tolerance
            guest.pressure_deferrals = {}
            guest.save(update_fields=["hunger", "pressure_deferrals"])
            choice = freeze_guest_choice(run.pk, guest.pk)
            invocation = ProviderInvocation.objects.create(
                run=run, v3_choice_request=choice, source_revision=choice.source_revision,
                ordinal=1, owner_generation=1, claim_token=str(uuid4()),
                requested_provider="ollama", status=ProviderInvocation.Status.COMPLETED,
            )
            submission = ProviderSubmission.objects.create(
                invocation=invocation, ordinal=1,
                task=ProviderSubmission.Task.PERSON_PRESENTATION,
                provider=ProviderSubmission.Provider.OLLAMA, owner_generation=1,
                model_code="v3_narrator_qwen3_5_4b", status=ProviderSubmission.Status.ANSWERED,
            )
            source_input = {"person": {"name": guest.name, "role": "guest"},
                            "source_references": [{"id": "situation"}]}
            choice.status = V3ChoiceRequest.Status.ANSWERED
            choice.answer = {"answer": {"option_id": "defer:hunger"}}
            choice.presentation = {
                "state": "ready", "source": "qwen", "version": "typed-person-scene-test",
                "owner_person_id": saved_owner_id,
                "submission_id": str(submission.pk),
                "packet_digest": canonical_json_digest(choice.packet),
                "input_digest": input_digest(source_input), "input": source_input,
                "narration": {"beliefs": [{
                    "claim": "You expect the restaurant to be calm.", "uncertainty": 0.4,
                    "source_ids": ["situation"], "revision_of": None,
                }], "retractions": []},
            }
            choice.save(update_fields=["status", "answer", "presentation"])
            apply_guest_choice(choice.pk)

        first_guest = run.people.get(code="guest-001")
        apply_saved_belief(first_guest, first_guest.pk, lambda source: "0" * 64)
        second_guest = run.people.get(code="guest-002")
        apply_saved_belief(second_guest, first_guest.pk, canonical_json_digest)

        self.assertFalse(V3PersonBelief.objects.filter(run=run).exists())

    def test_applied_staff_work_scene_persists_owner_belief_without_changing_work(self):
        from world.models import ProviderInvocation, ProviderSubmission, V3PersonBelief
        from world.v3.choices import apply_housekeeper_choice, freeze_housekeeper_choice
        from world.v3.narrator_contract import NarratorOutput, narrator_input, narrator_payload
        from world.v3.fingerprints import canonical_json_digest

        run = create_run(HotelStart("housekeeper-belief-application", 28800, 1, 4, 1),
                         HotelSettings(seed=2905))
        housekeeper = run.people.get(job_code="housekeeper")
        choice = freeze_housekeeper_choice(run.pk, housekeeper.pk)
        facts = narrator_input(DecisionPacket.model_validate(choice.packet))
        output = NarratorOutput(
            scene="You are on shift and considering the available room cleaning work.",
            knowledge=[item.model_dump(mode="json") for item in facts.knowledge_references],
            options=[{"id": item.id, "description": item.label} for item in facts.options],
            question="What would you like to do?",
            beliefs=[{
                "claim": "You expect guests will have been using the rooms today.",
                "uncertainty": 0.55, "source_ids": ["situation"], "revision_of": None,
            }],
        )
        output.render_for(facts)
        source_input = narrator_payload(facts)
        invocation = ProviderInvocation.objects.create(
            run=run, v3_choice_request=choice, source_revision=choice.source_revision,
            ordinal=1, owner_generation=1, claim_token=str(uuid4()),
            requested_provider="ollama", status=ProviderInvocation.Status.COMPLETED,
        )
        submission = ProviderSubmission.objects.create(
            invocation=invocation, ordinal=1,
            task=ProviderSubmission.Task.PERSON_PRESENTATION,
            provider=ProviderSubmission.Provider.OLLAMA, owner_generation=1,
            model_code="v3_narrator_qwen3_5_4b", status=ProviderSubmission.Status.ANSWERED,
        )
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": "accept-v3-room-cleaning"}}
        choice.presentation = {
            "state": "ready", "source": "qwen", "version": "typed-person-scene-test",
            "owner_person_id": housekeeper.pk, "submission_id": str(submission.pk),
            "packet_digest": canonical_json_digest(choice.packet),
            "input_digest": canonical_json_digest(source_input), "input": source_input,
            "narration": output.model_dump(mode="json"),
        }
        choice.save(update_fields=["status", "answer", "presentation"])

        applied, visit, _ = apply_housekeeper_choice(choice.pk)

        self.assertEqual(applied.status, V3ChoiceRequest.Status.APPLIED)
        self.assertEqual(visit.status, V3HousekeepingVisit.Status.TRAVELLING)
        belief = V3PersonBelief.objects.get(origin_choice=choice, owner=housekeeper)
        self.assertEqual(belief.origin_submission_id, submission.pk)
        self.assertEqual(belief.source_ids, ["situation"])

    def test_recorded_meal_outcome_appears_in_owner_history(self):
        from world.v3.presentation import _recent_history

        run = create_run(HotelStart("narrator-history-outcome", 28800, 1, 4, 1),
                         HotelSettings(seed=290))
        guest = run.people.get(code="guest-001")
        guest.hunger = guest.hunger_tolerance
        guest.save(update_fields=["hunger"])
        first = freeze_guest_choice(run.pk, guest.pk)
        first.status = V3ChoiceRequest.Status.APPLIED
        first.answer = {"answer": {"option_id": "meal:standard"}}
        first.save(update_fields=["status", "answer"])
        order = V3RestaurantOrder.objects.create(
            run=run, person=guest, choice_request=first, arrival_order=1,
            arrived_at=run.simulation_time, patience_deadline=run.simulation_time + 600,
            status=V3RestaurantOrder.Status.SERVED, meal_outcome="consumed",
        )
        run.refresh_from_db()
        run.revision += 1
        run.save(update_fields=["revision"])
        next_choice = freeze_choice(run.pk, guest.pk, first.packet)

        history = _recent_history(next_choice)

        self.assertEqual(len(history), 1)
        self.assertEqual(history[0].selected_option_label, "Go to the restaurant for the standard meal")
        self.assertEqual(history[0].outcome, "You ate the standard meal you ordered.")
        order.meal_outcome = "unclaimed"
        order.save(update_fields=["meal_outcome"])
        self.assertEqual(
            _recent_history(next_choice)[0].outcome,
            "You left the restaurant before the meal was ready.",
        )
        order.meal_outcome = "service_closed"
        order.save(update_fields=["meal_outcome"])
        self.assertEqual(
            _recent_history(next_choice)[0].outcome,
            "The restaurant closed before you reached a table.",
        )

    def test_committed_scene_is_reused_after_owner_recovery_without_qwen_resubmission(self):
        from world.models import ProviderInvocation, ProviderSubmission, V3PersonBelief
        from world.provider_attempt_history import start_current_submission, finish_current_submission
        from world.v3.narrator_contract import narrator_input
        from world.v3.presentation import presentation_for

        run = create_run(HotelStart("scene-recovery", 64800, 1, 4, 1), HotelSettings(seed=283))
        run.provider = "scripted"
        run.save(update_fields=["provider"])
        guest = run.people.get(code="guest-001")
        guest.hunger = guest.hunger_tolerance
        guest.save(update_fields=["hunger"])
        choice = freeze_guest_choice(run.pk, guest.pk)
        facts = narrator_input(DecisionPacket.model_validate(choice.packet))
        narration = {
            "done": True, "done_reason": "stop",
            "response": json.dumps({
                "scene": "You are hungry and considering a meal.",
                "knowledge": [],
                "options": [{"id": item.id, "description": item.label} for item in facts.options],
                "question": "What do you do?",
                "beliefs": [{
                    "claim": "You expect your hunger to become harder to ignore if you wait.",
                    "uncertainty": 0.4, "source_ids": ["situation"], "revision_of": None,
                }],
                "retractions": [],
            }),
        }
        first = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        first_generation = first.generation
        try:
            with patch("world.v3.presentation.request_scene", return_value=narration) as writer:
                saved_scene = presentation_for(choice.pk, first.owner_id, first.generation)
            self.assertEqual(writer.call_count, 1)
            choice.refresh_from_db()
            self.assertEqual(choice.presentation["owner_person_id"], guest.pk)
        finally:
            first.close()

        received_d1 = []

        async def d1_after_recovery(_provider, packet):
            received_d1.append(packet.presentation)
            submission_id = await start_current_submission(
                provider=ProviderSubmission.Provider.SYSTEM_ONE,
                model="system_one_verified_v1",
            )
            await finish_current_submission(
                submission_id, provider=ProviderSubmission.Provider.SYSTEM_ONE,
                status=ProviderSubmission.Status.ANSWERED,
            )
            return ChoiceAnswer(request_id=packet.request_id,
                                option_id=packet.options[0].id, provider="system_one"), {}

        second = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        try:
            with patch.dict("os.environ", {"V3_SCENE_ENABLED": "1"}), \
                    patch("world.v3.presentation.request_scene",
                          side_effect=AssertionError("saved scene must be reused")), \
                    patch("world.v3.choices._choose", side_effect=d1_after_recovery):
                resolved = resolve_frozen_choice(
                    choice.pk, owner_id=second.owner_id,
                    fencing_generation=second.generation,
                )
                applied, _, _ = apply_guest_choice(
                    choice.pk, owner_id=second.owner_id,
                    fencing_generation=second.generation,
                )
        finally:
            second.close()

        invocation = ProviderInvocation.objects.get(v3_choice_request=choice)
        submissions = {row.task: row for row in invocation.submissions.all()}
        self.assertEqual(resolved.status, V3ChoiceRequest.Status.ANSWERED)
        self.assertEqual(applied.status, V3ChoiceRequest.Status.APPLIED)
        self.assertEqual(received_d1, [saved_scene])
        self.assertEqual(invocation.submissions.count(), 2)
        self.assertEqual(submissions[ProviderSubmission.Task.PERSON_PRESENTATION].owner_generation,
                         first_generation)
        self.assertEqual(submissions[ProviderSubmission.Task.PERSON_DECISION].owner_generation,
                         second.generation)
        self.assertEqual(invocation.owner_generation, second.generation)
        self.assertEqual(submissions[ProviderSubmission.Task.PERSON_PRESENTATION].status,
                         ProviderSubmission.Status.ANSWERED)
        belief = V3PersonBelief.objects.get(origin_choice=choice, owner=guest)
        self.assertEqual(belief.origin_submission_id,
                         submissions[ProviderSubmission.Task.PERSON_PRESENTATION].pk)
        self.assertEqual(belief.claim,
                         "You expect your hunger to become harder to ignore if you wait.")

    def test_saved_qwen_scene_and_frozen_d1_share_one_invocation_with_distinct_posts(self):
        from world.models import ProviderInvocation, ProviderSubmission
        from world.provider_attempt_history import start_current_submission, finish_current_submission
        from world.provider_attempt_history import reconcile_run_provider_attempts
        from world.v3.narrator_contract import narrator_input

        run = create_run(HotelStart("scene-ledger", 64800, 1, 4, 1), HotelSettings(seed=282))
        run.provider = "scripted"
        run.save(update_fields=["provider"])
        guest = run.people.get(code="guest-001")
        guest.hunger = guest.hunger_tolerance
        guest.save(update_fields=["hunger"])
        choice = freeze_guest_choice(run.pk, guest.pk)
        facts = narrator_input(DecisionPacket.model_validate(choice.packet))
        narration = {
            "done": True,
            "done_reason": "stop",
            "response": json.dumps({
                "scene": "You are in the restaurant and think it may be quieter later.",
                "knowledge": [item.model_dump(mode="json")
                              for item in facts.knowledge_references],
                "options": [{"id": option.id, "description": option.label}
                            for option in facts.options],
                "question": "What do you do?",
            }),
        }
        received_d1 = []

        async def recorded_d1(_provider, packet):
            received_d1.append(packet.presentation)
            submission_id = await start_current_submission(
                provider=ProviderSubmission.Provider.SYSTEM_ONE,
                model="system_one_verified_v1",
            )
            self.assertIsNotNone(submission_id)
            await finish_current_submission(
                submission_id, provider=ProviderSubmission.Provider.SYSTEM_ONE,
                status=ProviderSubmission.Status.ANSWERED, elapsed_ms=9,
            )
            return ChoiceAnswer(request_id=packet.request_id,
                                option_id=packet.options[0].id, provider="system_one"), {}

        owner = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        try:
            with patch.dict("os.environ", {"V3_SCENE_ENABLED": "1"}), \
                    patch("world.v3.presentation.request_scene", return_value=narration), \
                    patch("world.v3.choices._choose", side_effect=recorded_d1):
                resolved = resolve_frozen_choice(
                    choice.pk, owner_id=owner.owner_id,
                    fencing_generation=owner.generation,
                )
        finally:
            owner.close()

        invocation = ProviderInvocation.objects.get(v3_choice_request=choice)
        self.assertEqual(resolved.status, V3ChoiceRequest.Status.ANSWERED)
        self.assertEqual(len(received_d1), 1)
        self.assertIn("think it may be quieter later", received_d1[0])
        self.assertEqual(invocation.status, ProviderInvocation.Status.COMPLETED)
        self.assertEqual(set(invocation.submissions.values_list("task", flat=True)), {
            ProviderSubmission.Task.PERSON_PRESENTATION,
            ProviderSubmission.Task.PERSON_DECISION,
        })
        self.assertEqual(invocation.submissions.count(), 2)
        saved_presentation = choice.__class__.objects.get(pk=choice.pk).presentation
        self.assertEqual(saved_presentation["source"], "qwen")
        self.assertNotIn("beliefs", saved_presentation)
        self.assertEqual(reconcile_run_provider_attempts(run.pk)["coverage_status"], "verified")

    def test_narrator_history_is_bounded_to_same_person_applied_choices(self):
        from world.v3.narrator_contract import narrator_input, narrator_payload
        from world.v3.presentation import _recent_history, presentation_for

        run = create_run(HotelStart("choice-history-privacy", 64800, 2, 4, 1),
                         HotelSettings(seed=284))
        first_guest = run.people.get(code="guest-001")
        other_guest = run.people.get(code="guest-002")
        first_guest.hunger = first_guest.hunger_tolerance
        first_guest.save(update_fields=["hunger"])
        other_guest.hunger = other_guest.hunger_tolerance
        other_guest.save(update_fields=["hunger"])
        first_choice = freeze_guest_choice(run.pk, first_guest.pk)
        other_choice = freeze_guest_choice(run.pk, other_guest.pk)
        first_choice.status = V3ChoiceRequest.Status.APPLIED
        first_choice.source_revision = 1
        first_choice.answer = {"answer": {"option_id": "meal:standard"}}
        first_choice.presentation = None
        first_choice.save(update_fields=["status", "source_revision", "answer", "presentation"])
        other_choice.status = V3ChoiceRequest.Status.APPLIED
        other_choice.source_revision = 1
        other_choice.answer = {"answer": {"option_id": "meal:standard"}}
        other_choice.presentation = {"state": "ready", "source": "fallback_raw"}
        other_choice.save(update_fields=["status", "source_revision", "answer", "presentation"])
        earlier_choices = [first_choice]
        for source_revision in range(2, 7):
            earlier_choices.append(V3ChoiceRequest.objects.create(
                run=run, person=first_guest, source_revision=source_revision,
                packet=first_choice.packet, status=V3ChoiceRequest.Status.APPLIED,
                answer={"answer": {"option_id": "meal:standard"}},
            ))

        run.revision = 7
        run.save(update_fields=["revision"])
        next_first = freeze_guest_choice(run.pk, first_guest.pk)
        next_other = freeze_guest_choice(run.pk, other_guest.pk)

        first_history = _recent_history(next_first)
        other_history = _recent_history(next_other)
        self.assertEqual(len(first_history), 5)
        self.assertEqual(len(other_history), 1)
        self.assertEqual([item.id for item in first_history],
                         [f"choice:{choice.pk}" for choice in earlier_choices[1:]])
        self.assertEqual(other_history[0].id, f"choice:{other_choice.pk}")
        self.assertEqual(first_history[0].selected_option_label,
                         "Go to the restaurant for the standard meal")
        self.assertEqual(first_history[0].simulation_time, first_choice.packet["simulation_time"])
        current_facts = narrator_input(DecisionPacket.model_validate(next_first.packet))
        current_facts.recent_history = first_history
        payload = narrator_payload(current_facts)
        self.assertEqual([item["id"] for item in payload["recent_history"]],
                         [f"choice:{choice.pk}" for choice in earlier_choices[1:]])
        self.assertEqual(payload["recent_history"][0]["selected_option_label"],
                         "Go to the restaurant for the standard meal")
        self.assertNotIn(f"choice:{other_choice.pk}",
                         [item["id"] for item in payload["recent_history"]])

        owner = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        qwen_inputs = []

        def narrate(facts):
            qwen_inputs.append(narrator_payload(facts))
            return {
                "done": True,
                "done_reason": "stop",
                "response": json.dumps({
                    "scene": "You are considering another meal decision in your room.",
                    "knowledge": [],
                    "options": [{"id": option.id, "description": option.label}
                                for option in facts.options],
                    "question": "What do you do?",
                }),
            }

        try:
            with patch("world.v3.presentation.request_scene", side_effect=narrate):
                scene = presentation_for(next_first.pk, owner.owner_id, owner.generation)
        finally:
            owner.close()
        self.assertIsNotNone(scene)
        self.assertEqual(scene.count("Earlier, you chose:"), 5)
        saved_scene = V3ChoiceRequest.objects.get(pk=next_first.pk).presentation
        self.assertEqual(saved_scene["source"], "qwen")
        self.assertEqual([item["id"] for item in qwen_inputs[0]["recent_history"]],
                         [f"choice:{choice.pk}" for choice in earlier_choices[1:]])
        self.assertTrue(all(
            item["selected_option_label"] == "Go to the restaurant for the standard meal"
            for item in qwen_inputs[0]["recent_history"]
        ))

    def test_versioned_v3_choice_records_provider_post_and_answer_on_one_choice_invocation(self):
        from world.models import ProviderInvocation, ProviderSubmission
        from world.provider_attempt_history import (
            finish_current_submission, start_current_submission,
        )

        run = create_run(HotelStart("choice-ledger", 64800, 1, 4, 1), HotelSettings(seed=281))
        run.provider = "scripted"
        run.provider_attempt_contract_version = 2
        run.save(update_fields=["provider", "provider_attempt_contract_version"])
        guest = run.people.get(code="guest-001")
        packet = valid_d1_packet().model_dump(mode="json")
        packet["person"]["id"] = guest.code
        packet["simulation_time"] = run.simulation_time
        frozen = freeze_choice(run.pk, guest.pk, packet)
        owner = RunRuntimeWorker(run.pk, heartbeat_seconds=60)

        async def recorded_choice(_provider, _packet):
            submission_id = await start_current_submission(
                provider=ProviderSubmission.Provider.SYSTEM_ONE,
                model="system_one_verified_v1",
            )
            self.assertIsNotNone(submission_id)
            await finish_current_submission(
                submission_id, provider=ProviderSubmission.Provider.SYSTEM_ONE,
                status=ProviderSubmission.Status.ANSWERED, elapsed_ms=7,
            )
            answer = ChoiceAnswer(
                request_id=_packet.request_id, option_id="eat", provider="system_one",
            )
            return answer, {"requested_provider": "scripted", "attempts": []}

        try:
            with patch.dict("os.environ", {"V3_SCENE_ENABLED": "0"}), \
                    patch("world.v3.choices._choose", side_effect=recorded_choice):
                resolved = resolve_frozen_choice(
                    frozen.pk, owner_id=owner.owner_id,
                    fencing_generation=owner.generation,
                )
        finally:
            owner.close()

        invocation = ProviderInvocation.objects.get(v3_choice_request=frozen)
        submissions = list(invocation.submissions.order_by("ordinal"))
        self.assertEqual(invocation.status, ProviderInvocation.Status.COMPLETED)
        self.assertTrue(invocation.answer_persisted)
        self.assertEqual(len(submissions), 1)
        self.assertEqual(submissions[0].task, ProviderSubmission.Task.PERSON_DECISION)
        self.assertEqual(submissions[0].status, ProviderSubmission.Status.ANSWERED)
        self.assertEqual(resolved.status, V3ChoiceRequest.Status.ANSWERED)

    def test_historical_v2_run_remains_readable_but_cannot_reenter_execution(self):
        run = Run.objects.create(seed=81, scenario="historical-storm")

        detail = self.client.get(reverse("runs:detail", args=[run.pk]))
        advance = self.client.post(
            reverse("runs:advance", args=[run.pk]), data="{}",
            content_type="application/json", HTTP_IDEMPOTENCY_KEY="historical-v2-advance",
        )
        resolve = self.client.post(
            reverse("runs:resolve", args=[run.pk]), data="{}",
            content_type="application/json", HTTP_IDEMPOTENCY_KEY="historical-v2-resolve",
        )

        self.assertEqual(detail.status_code, 200, detail.json())
        self.assertEqual(detail.json()["id"], run.pk)
        self.assertEqual(advance.status_code, 409, advance.json())
        self.assertEqual(advance.json()["error"], "historical_run_read_only")
        self.assertEqual(resolve.status_code, 409, resolve.json())
        self.assertEqual(resolve.json()["error"], "historical_run_read_only")
        self.assertFalse(RunCommand.objects.filter(run=run).exists())

    def test_declared_rota_proves_qualified_coverage_across_both_shifts_and_breaks(self):
        validate_cook_coverage(COOK_ROTA)
        for second in range(0, 86_400, 60):
            self.assertGreaterEqual(cook_coverage_at(COOK_ROTA, second), 1, second)

    def test_v3_choice_freezes_owner_packet_and_persists_scripted_d1_answer(self):
        run = create_run(HotelStart("choice-test", 64800, 1, 4, 1), HotelSettings(seed=18))
        run.provider = "scripted"
        run.save(update_fields=["provider"])
        guest = run.people.get(code="guest-001")
        packet = valid_d1_packet().model_dump(mode="json")
        packet["person"]["id"] = guest.code
        packet["simulation_time"] = run.simulation_time

        frozen = freeze_choice(run.pk, guest.pk, packet)
        owner = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        try:
            resolved = resolve_frozen_choice(
                frozen.pk, owner_id=owner.owner_id, fencing_generation=owner.generation,
            )
        finally:
            owner.close()

        self.assertEqual(resolved.status, V3ChoiceRequest.Status.ANSWERED)
        self.assertEqual(resolved.packet, packet)
        self.assertIn(resolved.answer["answer"]["option_id"], {"eat", "drink_water"})

    def test_v3_choice_answer_is_rejected_and_marked_stale_after_run_revision_changes(self):
        run = create_run(HotelStart("stale-choice-test", 64800, 1, 4, 1), HotelSettings(seed=19))
        run.provider = "scripted"
        run.save(update_fields=["provider"])
        guest = run.people.get(code="guest-001")
        packet = valid_d1_packet().model_dump(mode="json")
        packet["person"]["id"] = guest.code
        packet["simulation_time"] = run.simulation_time
        frozen = freeze_choice(run.pk, guest.pk, packet)
        Run.objects.filter(pk=run.pk).update(revision=run.revision + 1)

        owner = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        try:
            with patch.dict("os.environ", {"V3_SCENE_ENABLED": "0"}), \
                    self.assertRaisesMessage(DecisionError, "Choice source changed"):
                resolve_frozen_choice(
                    frozen.pk, owner_id=owner.owner_id, fencing_generation=owner.generation,
                )
        finally:
            owner.close()

        frozen.refresh_from_db()
        self.assertEqual(frozen.status, V3ChoiceRequest.Status.STALE)
        self.assertIsNone(frozen.answer)

    def test_declared_start_persists_v3_identity_and_effective_settings_without_v2_rows(self):
        start = HotelStart(
            code="first-hotel-test", start_time=64800,
            guest_count=4, cook_count=4, housekeeper_count=1,
        )
        settings = HotelSettings(
            meal_preparation_seconds=720, room_cleaning_seconds=900,
            restaurant_tables=3, seed=481,
        )

        run = create_run(start, settings)
        run.refresh_from_db()

        self.assertEqual(run.execution_version, Run.ExecutionVersion.V3)
        self.assertEqual(run.simulation_time, start.start_time)
        self.assertEqual(run.seed, settings.seed)
        self.assertEqual(run.meal_preparation_seconds, settings.meal_preparation_seconds)
        self.assertEqual(run.guest_room_cleaning_seconds, settings.room_cleaning_seconds)
        self.assertEqual(run.v3_configuration["start"]["guest_count"], 4)
        self.assertEqual(
            run.v3_configuration["effective_settings"]["restaurant_tables"], 3,
        )
        self.assertEqual(run.people.filter(role=Person.Role.GUEST).count(), 4)
        self.assertEqual(run.v3_guest_room_assignments.count(), 4)
        self.assertEqual(run.v3_housekeeping_obligations.count(), 4)
        self.assertEqual(run.people.filter(job_code="cook").count(), 4)
        self.assertEqual(
            set(run.people.filter(job_code="cook").values_list("staff_schedule_code", flat=True)),
            {"day_cook_early", "day_cook_late", "overnight_cook_early", "overnight_cook_late"},
        )
        self.assertEqual(run.people.filter(job_code="housekeeper").count(), 1)
        self.assertEqual(run.locations.count(), 8)
        self.assertGreater(run.connections.count(), 0)
        self.assertEqual(run.restaurant_tables.count(), 3)
        self.assertEqual(run.locations.filter(code="kitchen").count(), 1)
        self.assertFalse(Boundary.objects.filter(run=run).exists())
        self.assertEqual(run.bootstrap_ruleset, "v3.declared_hotel.v3")

    def test_cook_deferral_is_unique_per_order_and_cook_and_links_choice(self):
        from world import models as world_models

        deferral_model = getattr(world_models, "V3CookWorkDeferral", None)
        self.assertIsNotNone(deferral_model, "durable cook deferrals must be modeled")
        run = create_run(HotelStart("first_hotel", 70_000, 1, 4, 1), HotelSettings(seed=619))
        cook = run.people.filter(job_code="cook").first()
        guest = run.people.get(role=Person.Role.GUEST)
        order = V3RestaurantOrder.objects.create(
            run=run, person=guest, arrival_order=1, arrived_at=run.simulation_time,
            patience_deadline=run.simulation_time + 900,
            status=V3RestaurantOrder.Status.SEATED,
        )
        choice = V3ChoiceRequest.objects.create(
            run=run, person=cook, source_revision=run.revision, packet={},
            status=V3ChoiceRequest.Status.APPLIED,
        )

        deferred = deferral_model.objects.create(
            order=order, cook=cook, choice=choice, deferred_at=run.simulation_time,
        )

        self.assertEqual(deferred.choice_id, choice.pk)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                deferral_model.objects.create(
                    order=order, cook=cook, choice=V3ChoiceRequest.objects.create(
                        run=run, person=cook, source_revision=run.revision + 1, packet={},
                        status=V3ChoiceRequest.Status.APPLIED,
                    ), deferred_at=run.simulation_time,
                )

    def test_v3_creation_route_uses_declared_contract(self):
        response = self.client.post(
            reverse("runs:create-v3"),
            data=json.dumps({
                "start": {
                    "code": "first_hotel", "start_time": 70000,
                    "guest_count": 4, "cook_count": 4, "housekeeper_count": 1,
                },
                "settings": {"seed": 712, "restaurant_tables": 2},
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 201, response.json())
        run = Run.objects.get(pk=response.json()["id"])
        self.assertEqual(run.execution_version, Run.ExecutionVersion.V3)
        self.assertEqual(run.scenario, "first_hotel")
        self.assertEqual(run.scenario_manifest, {
            "schema_version": 1,
            "scenario_code": "first_hotel",
            "definition_version": "23",
        })
        self.assertEqual(run.v3_configuration["effective_settings"]["meal_service_windows"], {
            "breakfast": {"start_seconds": 25_200, "end_seconds": 32_400},
            "lunch": {"start_seconds": 43_200, "end_seconds": 50_400},
            "dinner": {"start_seconds": 64_800, "end_seconds": 79_200},
        })
        self.assertEqual(run.bootstrap_ruleset, "v3.declared_hotel.v21")
        self.assertEqual(run.simulation_time, 70000)
        self.assertEqual(run.people.count(), 13)
        self.assertEqual(run.people.filter(job_code="head_chef").count(), 1)
        self.assertEqual(run.v3_guest_room_assignments.count(), 2)
        self.assertEqual(run.people.filter(role=Person.Role.GUEST).count(), 2)
        self.assertEqual(run.seed, 712)
        self.assertEqual(run.v3_configuration["effective_settings"]["seed"], 712)
        second_response = self.client.post(
            reverse("runs:create-v3"),
            data=json.dumps({
                "start": {
                    "code": "first_hotel", "start_time": 70000,
                    "guest_count": 4, "cook_count": 4, "housekeeper_count": 1,
                },
                "settings": {"seed": 713, "restaurant_tables": 2},
            }),
            content_type="application/json",
        )
        self.assertEqual(second_response.status_code, 201, second_response.json())
        second_run = Run.objects.get(pk=second_response.json()["id"])
        self.assertEqual(second_run.scenario, run.scenario)
        self.assertEqual(second_run.scenario_manifest, run.scenario_manifest)
        self.assertEqual(second_run.seed, 713)
        self.assertEqual(second_run.v3_configuration["effective_settings"]["seed"], 713)
        self.assertEqual(
            {key: value for key, value in second_run.v3_configuration["effective_settings"].items()
             if key != "seed"},
            {key: value for key, value in run.v3_configuration["effective_settings"].items()
             if key != "seed"},
        )
        detail = self.client.get(reverse("runs:detail", args=[run.pk]))
        self.assertEqual(detail.status_code, 200, detail.json())
        self.assertEqual(detail.json()["execution_version"], Run.ExecutionVersion.V3)
        self.assertEqual(detail.json()["scenario_manifest"], run.scenario_manifest)
        self.assertEqual(detail.json()["people"][0]["location_id"], "lobby")
        self.assertEqual(len(detail.json()["locations"]), run.locations.count())
        self.assertTrue(all("door" in connection for connection in detail.json()["connections"]))

    def test_v3_creation_rejects_boolean_table_count(self):
        response = self.client.post(
            reverse("runs:create-v3"),
            data=json.dumps({
                "start": {"code": "first_hotel", "start_time": 70000,
                          "guest_count": 1, "cook_count": 4, "housekeeper_count": 1},
                "settings": {"seed": 712, "restaurant_tables": True},
            }),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("restaurant_tables must be an integer", response.json()["message"])
        self.assertEqual(Run.objects.count(), 0)


class V3LifecycleApiTests(TestCase):
    def _snapshot_token(self, run):
        response = self.client.get(reverse("runs:mcp-summary", args=[run.pk]))
        self.assertEqual(response.status_code, 200, response.json())
        return response.json()

    def _resolve_with_snapshot(self, run, snapshot, key):
        return self.client.post(
            reverse("runs:resolve", args=[run.pk]),
            data=json.dumps({
                "expected_revision": snapshot["revision"],
                "expected_decision_state_version": snapshot["decision_state_version"],
            }),
            content_type="application/json", HTTP_IDEMPOTENCY_KEY=key,
        )

    def test_mcp_snapshot_returns_decision_version_with_choice_availability(self):
        run = create_run(
            HotelStart("mcp-snapshot-version", 64_800, 1, 4, 1),
            HotelSettings(seed=824),
        )

        snapshot = self._snapshot_token(run)

        self.assertEqual(snapshot["revision"], run.revision)
        self.assertEqual(snapshot["decision_state_version"], run.decision_state_version)
        self.assertFalse(snapshot["available_person_choice"])

    def test_resolve_rejects_decision_state_only_stale_snapshot_without_enqueue(self):
        run = create_run(
            HotelStart("mcp-stale-choice-snapshot", 64_800, 1, 4, 1),
            HotelSettings(seed=825),
        )
        Run.objects.filter(pk=run.pk).update(status=Run.Status.RUNNING)
        snapshot = self._snapshot_token(run)
        Run.objects.filter(pk=run.pk).update(
            decision_state_version=run.decision_state_version + 1,
        )
        current = Run.objects.get(pk=run.pk)
        self.assertEqual(current.revision, snapshot["revision"])
        self.assertNotEqual(current.decision_state_version, snapshot["decision_state_version"])

        response = self._resolve_with_snapshot(run, snapshot, "mcp-stale-choice-snapshot")

        self.assertEqual(response.status_code, 409, response.json())
        self.assertEqual(response.json()["error"], "stale_snapshot")
        self.assertFalse(RunCommand.objects.filter(run=run).exists())

    def test_resolve_with_matching_snapshot_and_no_choice_keeps_no_pending_result(self):
        run = create_run(
            HotelStart("mcp-no-choice-snapshot", 64_800, 1, 4, 1),
            HotelSettings(seed=826),
        )
        Run.objects.filter(pk=run.pk).update(status=Run.Status.RUNNING)
        snapshot = self._snapshot_token(run)

        response = self._resolve_with_snapshot(run, snapshot, "mcp-no-choice-snapshot")

        self.assertEqual(response.status_code, 409, response.json())
        self.assertEqual(response.json()["error"], "no_pending_boundary")
        self.assertFalse(RunCommand.objects.filter(run=run).exists())

    def test_resolve_rejects_partial_snapshot_token_without_enqueue(self):
        run = create_run(
            HotelStart("mcp-partial-choice-snapshot", 64_800, 1, 4, 1),
            HotelSettings(seed=827),
        )
        Run.objects.filter(pk=run.pk).update(status=Run.Status.RUNNING)

        response = self.client.post(
            reverse("runs:resolve", args=[run.pk]),
            data=json.dumps({"expected_revision": run.revision}),
            content_type="application/json", HTTP_IDEMPOTENCY_KEY="mcp-partial-choice-snapshot",
        )

        self.assertEqual(response.status_code, 400, response.json())
        self.assertFalse(RunCommand.objects.filter(run=run).exists())

        negative_version = self.client.post(
            reverse("runs:resolve", args=[run.pk]),
            data=json.dumps({
                "expected_revision": -1,
                "expected_decision_state_version": run.decision_state_version,
            }),
            content_type="application/json", HTTP_IDEMPOTENCY_KEY="mcp-negative-snapshot-version",
        )
        self.assertEqual(negative_version.status_code, 400, negative_version.json())
        self.assertFalse(RunCommand.objects.filter(run=run).exists())

    def test_accepted_resolve_retry_returns_original_receipt_after_snapshot_changes(self):
        run = create_run(
            HotelStart("mcp-resolve-retry-snapshot", 64_800, 1, 4, 1),
            HotelSettings(seed=828),
        )
        Run.objects.filter(pk=run.pk).update(status=Run.Status.RUNNING)
        guest = run.people.get(code="guest-001")
        V3ChoiceRequest.objects.create(
            run=run, person=guest, source_revision=run.revision, packet={},
            status=V3ChoiceRequest.Status.FROZEN,
        )
        snapshot = self._snapshot_token(run)
        self.assertTrue(snapshot["available_person_choice"])

        accepted = self._resolve_with_snapshot(run, snapshot, "mcp-resolve-retry-snapshot")
        self.assertEqual(accepted.status_code, 202, accepted.json())
        Run.objects.filter(pk=run.pk).update(
            revision=run.revision + 1,
            decision_state_version=run.decision_state_version + 1,
        )

        retried = self._resolve_with_snapshot(run, snapshot, "mcp-resolve-retry-snapshot")

        self.assertEqual(retried.status_code, 202, retried.json())
        self.assertEqual(retried.json()["command_id"], accepted.json()["command_id"])
        self.assertFalse(retried.json()["created"])
        self.assertEqual(RunCommand.objects.filter(run=run).count(), 1)

    def test_historical_v2_pause_and_resume_remain_read_only(self):
        run = Run.objects.create(scenario="historical-pause-contract")

        for route in ("runs:pause", "runs:resume"):
            response = self.client.post(
                reverse(route, args=[run.pk]), data="{}", content_type="application/json",
                HTTP_IDEMPOTENCY_KEY=f"historical-{route}",
            )
            self.assertEqual(response.status_code, 409, response.json())
            self.assertEqual(response.json()["error"], "historical_run_read_only")
        self.assertFalse(RunCommand.objects.filter(run=run).exists())

    def test_pending_pause_reserves_queue_against_later_advance(self):
        run = create_run(
            HotelStart("pause-queue-order", 64_800, 1, 4, 1),
            HotelSettings(seed=813),
        )
        Run.objects.filter(pk=run.pk).update(status=Run.Status.RUNNING)

        paused = self.client.post(
            reverse("runs:pause", args=[run.pk]),
            data="{}", content_type="application/json",
            HTTP_IDEMPOTENCY_KEY="pause-queue-order",
        )

        self.assertEqual(paused.status_code, 202, paused.json())
        self.assertEqual(paused.json()["status"], RunCommand.Status.QUEUED)
        advanced = self.client.post(
            reverse("runs:advance", args=[run.pk]),
            data="{}", content_type="application/json",
            HTTP_IDEMPOTENCY_KEY="advance-after-pause",
        )

        self.assertEqual(advanced.status_code, 409, advanced.json())
        self.assertEqual(RunCommand.objects.filter(run=run).count(), 1)
        self.assertEqual(RunCommand.objects.get(run=run).kind, RunCommand.Kind.PAUSE)

    def test_pause_receipt_survives_worker_replacement_and_resume_preserves_time(self):
        run = create_run(
            HotelStart("pause-resume-recovery", 64_800, 1, 4, 1),
            HotelSettings(seed=814),
        )
        Run.objects.filter(pk=run.pk).update(status=Run.Status.RUNNING)
        pause_response = self.client.post(
            reverse("runs:pause", args=[run.pk]),
            data="{}", content_type="application/json",
            HTTP_IDEMPOTENCY_KEY="pause-resume-recovery-pause",
        )
        self.assertEqual(pause_response.status_code, 202, pause_response.json())
        pause_id = pause_response.json()["command_id"]
        original_time = run.simulation_time

        worker = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        try:
            detail = self.client.get(reverse("runs:detail", args=[run.pk]))
            self.assertEqual(detail.json()["worker_lease"]["status"], "active")
            self.assertTrue(worker.run_once())
        finally:
            worker.close()
        run.refresh_from_db()
        detail = self.client.get(reverse("runs:detail", args=[run.pk]))
        self.assertEqual(detail.json()["worker_lease"]["status"], "unclaimed")
        lease = RunRuntimeLease.objects.get(run=run)
        lease.owner_id = uuid4()
        lease.lease_expires_at = timezone.now() - timedelta(seconds=1)
        lease.save(update_fields=["owner_id", "lease_expires_at"])
        detail = self.client.get(reverse("runs:detail", args=[run.pk]))
        self.assertEqual(detail.json()["worker_lease"]["status"], "expired")
        pause_command = RunCommand.objects.get(command_id=pause_id)
        self.assertEqual(run.status, Run.Status.PAUSED)
        self.assertEqual(run.simulation_time, original_time)
        self.assertEqual(pause_command.status, RunCommand.Status.COMPLETE)
        self.assertEqual(pause_command.result["status"], Run.Status.PAUSED)
        blocked_advance = self.client.post(
            reverse("runs:advance", args=[run.pk]), data="{}",
            content_type="application/json", HTTP_IDEMPOTENCY_KEY="advance-while-paused",
        )
        self.assertEqual(blocked_advance.status_code, 409, blocked_advance.json())
        self.assertEqual(blocked_advance.json()["error"], "run_paused")
        self.assertEqual(RunCommand.objects.filter(run=run).count(), 1)

        replacement = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        try:
            self.assertFalse(replacement.run_once())
            run.refresh_from_db()
            self.assertEqual(run.status, Run.Status.PAUSED)
            self.assertEqual(run.simulation_time, original_time)
            resume_response = self.client.post(
                reverse("runs:resume", args=[run.pk]),
                data=json.dumps({"observation_end_seconds": original_time + 3600}),
                content_type="application/json",
                HTTP_IDEMPOTENCY_KEY="pause-resume-recovery-resume",
            )
            self.assertEqual(resume_response.status_code, 202, resume_response.json())
            self.assertTrue(replacement.run_once())
        finally:
            replacement.close()

        run.refresh_from_db()
        resume_command = RunCommand.objects.get(command_id=resume_response.json()["command_id"])
        self.assertEqual(run.status, Run.Status.RUNNING)
        self.assertEqual(run.simulation_time, original_time)
        self.assertEqual(run.observation_end_seconds, original_time + 3600)
        detail = self.client.get(reverse("runs:detail", args=[run.pk]))
        self.assertEqual(detail.json()["observation_end_seconds"], original_time + 3600)
        self.assertFalse(detail.json()["observation_window_ended"])
        self.assertEqual(resume_command.status, RunCommand.Status.COMPLETE)
        self.assertEqual(resume_command.result["simulation_time"], original_time)

    def test_stale_fenced_owner_cannot_apply_resume(self):
        from world.v3.worker import transition_run_lifecycle

        run = create_run(
            HotelStart("stale-resume-owner", 64_800, 1, 4, 1),
            HotelSettings(seed=815),
        )
        Run.objects.filter(pk=run.pk).update(status=Run.Status.PAUSED)
        response = self.client.post(
            reverse("runs:resume", args=[run.pk]),
            data="{}", content_type="application/json",
            HTTP_IDEMPOTENCY_KEY="stale-resume-owner",
        )
        self.assertEqual(response.status_code, 202, response.json())
        worker = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        try:
            command = claim_next_run_command(run.pk, worker.owner_id, worker.generation)
            self.assertEqual(command.command_id.hex, response.json()["command_id"].replace("-", ""))
            with self.assertRaises(RunRuntimeOwnershipError):
                transition_run_lifecycle(
                    run.pk, command.pk, command.kind, command.payload,
                    owner_id=uuid4(), fencing_generation=worker.generation,
                )
            run.refresh_from_db()
            self.assertEqual(run.status, Run.Status.PAUSED)
            result = transition_run_lifecycle(
                run.pk, command.pk, command.kind, command.payload,
                owner_id=worker.owner_id, fencing_generation=worker.generation,
            )
        finally:
            worker.close()
        run.refresh_from_db()
        self.assertEqual(run.status, Run.Status.RUNNING)
        self.assertEqual(result["simulation_time"], run.simulation_time)

    def test_resume_rejects_observation_end_that_is_not_in_the_future(self):
        run = create_run(
            HotelStart("invalid-resume-end", 64_800, 1, 4, 1),
            HotelSettings(seed=816),
        )
        Run.objects.filter(pk=run.pk).update(status=Run.Status.PAUSED)
        response = self.client.post(
            reverse("runs:resume", args=[run.pk]),
            data=json.dumps({"observation_end_seconds": run.simulation_time}),
            content_type="application/json", HTTP_IDEMPOTENCY_KEY="invalid-resume-end",
        )

        self.assertEqual(response.status_code, 400, response.json())
        self.assertFalse(RunCommand.objects.filter(run=run).exists())

    def test_observation_end_caps_the_next_boundary_and_pauses_the_run(self):
        run = create_run(
            HotelStart("observation-end-cap", 64_800, 1, 4, 1),
            HotelSettings(seed=817),
        )
        end = run.simulation_time + 60
        Run.objects.filter(pk=run.pk).update(
            status=Run.Status.RUNNING, observation_end_seconds=end,
        )
        response = self.client.post(
            reverse("runs:advance", args=[run.pk]), data="{}",
            content_type="application/json", HTTP_IDEMPOTENCY_KEY="observation-end-cap",
        )
        self.assertEqual(response.status_code, 202, response.json())

        worker = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        try:
            self.assertTrue(worker.run_once())
        finally:
            worker.close()

        run.refresh_from_db()
        command = RunCommand.objects.get(command_id=response.json()["command_id"])
        self.assertEqual(run.simulation_time, end)
        self.assertEqual(run.status, Run.Status.PAUSED)
        self.assertTrue(command.result["observation_window_ended"])
        detail = self.client.get(reverse("runs:detail", args=[run.pk]))
        self.assertTrue(detail.json()["observation_window_ended"])

    def test_reached_observation_end_requires_explicit_resume_disposition(self):
        run = create_run(
            HotelStart("resume-observation-end", 64_800, 1, 4, 1),
            HotelSettings(seed=818),
        )
        Run.objects.filter(pk=run.pk).update(
            status=Run.Status.PAUSED, observation_end_seconds=run.simulation_time,
        )
        rejected = self.client.post(
            reverse("runs:resume", args=[run.pk]), data="{}",
            content_type="application/json", HTTP_IDEMPOTENCY_KEY="resume-end-missing",
        )
        self.assertEqual(rejected.status_code, 409, rejected.json())
        self.assertEqual(rejected.json()["error"], "observation_window_ended")
        self.assertFalse(RunCommand.objects.filter(run=run).exists())

        continued = self.client.post(
            reverse("runs:resume", args=[run.pk]),
            data=json.dumps({"observation_end_seconds": None}),
            content_type="application/json", HTTP_IDEMPOTENCY_KEY="resume-end-clear",
        )
        self.assertEqual(continued.status_code, 202, continued.json())

    def test_specialized_resolve_routes_reject_commands_queued_after_pause(self):
        run = create_run(
            HotelStart("pause-specialized-resolve", 64_800, 1, 4, 1),
            HotelSettings(seed=819),
        )
        Run.objects.filter(pk=run.pk).update(status=Run.Status.RUNNING)
        submit_run_command(
            run.pk, idempotency_key="pause-specialized-resolve",
            kind=RunCommand.Kind.PAUSE,
        )
        commands_before = RunCommand.objects.filter(run=run).count()
        payloads = (
            {"action": "housekeeping_consent", "visit_id": 1, "person_id": 1, "response": "allow"},
            {"action": "restaurant_departure", "order_id": 1, "person_id": 1},
        )
        for index, payload in enumerate(payloads):
            response = self.client.post(
                reverse("runs:resolve", args=[run.pk]), data=json.dumps(payload),
                content_type="application/json", HTTP_IDEMPOTENCY_KEY=f"resolve-after-pause-{index}",
            )
            self.assertEqual(response.status_code, 409, response.json())
            self.assertEqual(response.json()["error"], "pause_in_progress")
        self.assertEqual(RunCommand.objects.filter(run=run).count(), commands_before)


class V3RestaurantTests(TestCase):
    def setUp(self):
        self.run = create_run(
            HotelStart("restaurant-test", 79200, 2, 4, 1),
            HotelSettings(restaurant_tables=1, seed=98),
        )
        self.guests = list(self.run.people.filter(role=Person.Role.GUEST).order_by("code"))
        self.cook = self.run.people.filter(
            job_code="cook", staff_schedule_code="overnight_cook_early",
        ).first()
        self.first = arrive(self.run.pk, self.guests[0].pk, 79200, 30)
        self.waiter = arrive(self.run.pk, self.guests[1].pk, 79200, 100)

    def test_declared_arriving_guest_can_choose_the_single_standard_meal_at_any_hour(self):
        run = create_run(
            HotelStart("all-day-restaurant-choice", 8 * 3600, 1, 4, 1),
            HotelSettings(seed=98),
        )
        guest = run.people.get(role=Person.Role.GUEST)
        guest.hunger = guest.hunger_tolerance
        guest.save(update_fields=["hunger"])

        choice = freeze_guest_choice(run.pk, guest.pk)

        self.assertEqual(
            {option["id"] for option in choice.packet["options"]},
            {"meal:standard", "defer:hunger"},
        )
        self.assertEqual(choice.packet["meal_service_windows"], {})
        self.assertNotIn("meal_service_window", choice.packet["terms"])
        self.assertNotIn("meal_service_schedule", choice.packet["terms"])
        self.assertFalse(any(key.startswith("party_meal") or key == "party_roster"
                             for key in choice.packet["terms"]))
        self.assertIsNone(choice.packet["options"][0]["service_window"])

    def test_guest_profile_is_seeded_bounded_and_drives_its_own_choice_packet(self):
        run = create_run(
            HotelStart("individual-hunger-profile", 8 * 3600, 1, 4, 1),
            HotelSettings(seed=9901),
        )
        guest = run.people.get(role=Person.Role.GUEST)

        self.assertGreaterEqual(guest.hunger_growth_per_hour, Decimal("0.04000"))
        self.assertLessEqual(guest.hunger_growth_per_hour, Decimal("0.07000"))
        self.assertGreaterEqual(guest.hunger_tolerance, Decimal("0.250"))
        self.assertLessEqual(guest.hunger_tolerance, Decimal("0.550"))
        self.assertEqual(guest.hunger, Decimal("0.000"))
        guest.hunger = guest.hunger_tolerance
        guest.save(update_fields=["hunger"])

        choice = freeze_guest_choice(run.pk, guest.pk)

        self.assertEqual(
            choice.packet["person"]["pressure_tolerances"]["hunger"],
            float(guest.hunger_tolerance),
        )
        self.assertEqual(
            choice.packet["person"]["needs"]["hunger"],
            float(effective_hunger(guest.hunger, guest.hunger_growth_remainder)),
        )
        self.assertEqual(
            choice.packet["pressure_definitions"]["hunger"]["offers_at"],
            float(guest.hunger_tolerance),
        )
        self.assertEqual(
            choice.packet["pressure_definitions"]["hunger"]["growth_per_hour"],
            float(guest.hunger_growth_per_hour),
        )
        self.assertEqual(
            {option["id"] for option in choice.packet["options"]},
            {"meal:standard", "defer:hunger"},
        )
        self.assertEqual(profile_for(9901, guest.code).growth_per_hour,
                         guest.hunger_growth_per_hour)
        self.assertEqual(profile_for(9901, guest.code).tolerance, guest.hunger_tolerance)
        self.assertIn("pressure_tolerances", choice.packet["person"])
        body, criteria = build_decision_body(
            DecisionPacket.model_validate(choice.packet), "test-model",
        )
        instructions = body["questions"][choice.packet["request_id"]]["instructions"]
        self.assertIn("active goal", instructions)
        self.assertNotIn("staff break", instructions)
        self.assertNotIn("Meal service window", criteria["meal:standard"])

    def test_seeded_people_cross_tolerance_independently_and_growth_is_partition_exact(self):
        run = create_run(
            HotelStart("hunger-crossing-boundaries", 0, 4, 4, 1),
            HotelSettings(seed=1782),
        )
        guests = list(run.people.filter(role=Person.Role.GUEST).order_by("code"))
        crossings = [next_guest_hunger_boundary(person, 0) for person in guests]
        self.assertTrue(all(crossing is not None for crossing in crossings))
        self.assertGreater(len(set(crossings)), 1)
        person = guests[0]
        one_hour = grow_hunger(Decimal("0"), 0, person.hunger_growth_per_hour, 3600)
        split = (Decimal("0"), 0)
        for _ in range(60):
            split = grow_hunger(*split, person.hunger_growth_per_hour, 60)
        self.assertEqual(split, one_hour)
        self.assertEqual(
            effective_hunger(*split),
            Decimal(one_hour[0]) + Decimal(one_hour[1]) / Decimal(360_000_000),
        )

    def test_guest_deferral_schedules_later_reconsideration_without_same_time_loop(self):
        run = create_run(
            HotelStart("hunger-deferral-review", 8 * 3600, 1, 4, 1),
            HotelSettings(seed=332),
        )
        guest = run.people.get(role=Person.Role.GUEST)
        guest.hunger = guest.hunger_tolerance
        guest.save(update_fields=["hunger"])
        choice = freeze_guest_choice(run.pk, guest.pk)
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": "defer:hunger"}}
        choice.save(update_fields=["status", "answer"])

        applied, order, result = apply_guest_choice(choice.pk)

        guest.refresh_from_db()
        review_at = guest.pressure_deferrals["hunger"]["review_at"]
        self.assertEqual(applied.status, V3ChoiceRequest.Status.APPLIED)
        self.assertIsNone(order)
        self.assertGreater(review_at, run.simulation_time)
        self.assertEqual(result["deferred_until"], review_at)
        self.assertEqual(
            next_guest_hunger_boundary(guest, run.simulation_time), review_at,
        )

    def test_hunger_crossing_is_an_advance_boundary_when_no_service_timer_is_due(self):
        run = create_run(
            HotelStart("hunger-only-boundary", 0, 1, 4, 1),
            HotelSettings(seed=177),
        )
        run.provider = "scripted"
        run.save(update_fields=["provider"])
        guest = run.people.get(role=Person.Role.GUEST)
        from world.v3.hunger import next_staff_hunger_boundary
        crossing = min(
            boundary for boundary in (
                next_guest_hunger_boundary(guest, run.simulation_time),
                *(next_staff_hunger_boundary(staff, run.simulation_time)
                  for staff in run.people.filter(role=Person.Role.STAFF)),
            ) if boundary is not None
        )
        self.assertIsNotNone(crossing)
        worker = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        try:
            accepted = self.client.post(
                reverse("runs:advance", args=[run.pk]), data="{}",
                content_type="application/json", HTTP_IDEMPOTENCY_KEY="hunger-only-advance",
            )
            self.assertEqual(accepted.status_code, 202, accepted.json())
            self.assertTrue(worker.run_once())
            run.refresh_from_db()
            guest.refresh_from_db()
            self.assertEqual(run.simulation_time, crossing)
            from world.v3.hunger import staff_hunger_choice_due
            self.assertTrue(any(
                (staff_hunger_choice_due(person, run.simulation_time)
                 if person.role == Person.Role.STAFF
                 else person.hunger >= person.hunger_tolerance)
                for person in run.people.filter(role__in=(Person.Role.GUEST, Person.Role.STAFF))
            ))
            resolve = self.client.post(
                reverse("runs:resolve", args=[run.pk]), data="{}",
                content_type="application/json", HTTP_IDEMPOTENCY_KEY="hunger-crossing-choice",
            )
            self.assertEqual(resolve.status_code, 202, resolve.json())
        finally:
            worker.close()

    def test_hunger_pressure_is_not_applied_again_when_owner_reconstructs_after_crossing(self):
        run = create_run(
            HotelStart("hunger-crossing-recovery", 0, 2, 4, 1),
            HotelSettings(seed=1771),
        )
        run.provider = "scripted"
        run.save(update_fields=["provider"])
        guests = list(run.people.filter(role=Person.Role.GUEST).order_by("code"))
        from world.v3.hunger import next_staff_hunger_boundary
        crossing = min(
            boundary for boundary in (
                *(next_guest_hunger_boundary(guest, 0) for guest in guests),
                *(next_staff_hunger_boundary(staff, 0)
                  for staff in run.people.filter(role=Person.Role.STAFF)),
            ) if boundary is not None
        )
        advance = self.client.post(
            reverse("runs:advance", args=[run.pk]), data="{}",
            content_type="application/json", HTTP_IDEMPOTENCY_KEY="hunger-recovery-boundary",
        )
        self.assertEqual(advance.status_code, 202, advance.json())
        first_owner = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        try:
            self.assertTrue(first_owner.run_once())
        finally:
            first_owner.close()

        run.refresh_from_db()
        durable_hunger = {
            person.pk: (person.hunger, person.hunger_growth_remainder)
            for person in run.people.filter(role__in=(Person.Role.GUEST, Person.Role.STAFF)).order_by("code")
        }
        self.assertEqual(run.simulation_time, crossing)
        replacement = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        try:
            accepted = self.client.post(
                reverse("runs:resolve", args=[run.pk]), data="{}",
                content_type="application/json", HTTP_IDEMPOTENCY_KEY="hunger-recovery-choice",
            )
            self.assertEqual(accepted.status_code, 202, accepted.json())
            self.assertTrue(replacement.run_once())
            self.assertIsNotNone(replacement.runtime)
        finally:
            replacement.close()

        observed_hunger = {
            person.pk: (person.hunger, person.hunger_growth_remainder)
            for person in run.people.filter(role__in=(Person.Role.GUEST, Person.Role.STAFF)).order_by("code")
        }
        self.assertEqual(observed_hunger, durable_hunger)

    def test_guest_d1_choice_travels_to_seating_then_cook_choice_and_meal_keep_one_environment(self):
        run = create_run(
            HotelStart("first_hotel", 68400, 1, 4, 1),
            HotelSettings(restaurant_tables=1, seed=224),
        )
        run.provider = "scripted"
        run.save(update_fields=["provider"])
        guest = run.people.get(role=Person.Role.GUEST)
        guest.hunger = guest.hunger_tolerance
        guest.save(update_fields=["hunger"])
        self.assertNotEqual(guest.location.code, "restaurant")

        choice = self.client.post(
            reverse("runs:resolve", args=[run.pk]), data="{}",
            content_type="application/json", HTTP_IDEMPOTENCY_KEY="v3-guest-arrival",
        )
        self.assertEqual(choice.status_code, 202, choice.json())
        worker = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        try:
            self.assertTrue(worker.run_once())
            environment = worker.runtime.env
            guest.refresh_from_db()
            order = V3RestaurantOrder.objects.get(person=guest)
            self.assertEqual(guest.location_id, guest.v3_room_assignment.room_id)
            self.assertEqual(order.status, V3RestaurantOrder.Status.TRAVELLING)
            self.assertEqual(order.arrival_due_at, run.simulation_time + 60)

            arrival = self.client.post(
                reverse("runs:advance", args=[run.pk]), data="{}",
                content_type="application/json", HTTP_IDEMPOTENCY_KEY="v3-guest-arrival-boundary",
            )
            self.assertEqual(arrival.status_code, 202, arrival.json())
            self.assertTrue(worker.run_once())
            guest.refresh_from_db()
            order.refresh_from_db()
            self.assertEqual(guest.location.code, "restaurant")
            self.assertEqual(order.status, V3RestaurantOrder.Status.SEATED)
            self.assertIsNotNone(order.table_id)
            self.assertGreaterEqual(guest.hunger, guest.hunger_tolerance)

            cook_choice = self.client.post(
                reverse("runs:resolve", args=[run.pk]), data="{}",
                content_type="application/json", HTTP_IDEMPOTENCY_KEY="v3-cook-after-guest-arrival",
            )
            self.assertEqual(cook_choice.status_code, 202, cook_choice.json())
            self.assertTrue(worker.run_once())
            self.assertIs(worker.runtime.env, environment)
            cook_request = V3ChoiceRequest.objects.get(
                run=run, person__job_code="cook", status=V3ChoiceRequest.Status.APPLIED,
            )
            cook_packet = DecisionPacket.model_validate(cook_request.packet)
            cook_body, _ = build_decision_body(cook_packet, "test-model")
            cook_instructions = cook_body["questions"][cook_packet.request_id]["instructions"]
            self.assertIn("active goal", cook_instructions)
            self.assertNotIn("Use each option's stated service window", cook_instructions)
            self.assertEqual(cook_packet.meal_service_windows, {})
            self.assertNotIn("meal_service_window", cook_packet.terms)
            cook_work = run.events.get(
                person=cook_request.person, kind="v3.kitchen.work_accepted",
            )
            self.assertEqual(cook_work.payload["choice_request_id"], cook_request.pk)
            advance = self.client.post(
                reverse("runs:advance", args=[run.pk]), data="{}",
                content_type="application/json", HTTP_IDEMPOTENCY_KEY="v3-meal-completion",
            )
            self.assertEqual(advance.status_code, 202, advance.json())
            self.assertTrue(worker.run_once())
            order.refresh_from_db()
            guest.refresh_from_db()
            self.assertEqual(order.status, V3RestaurantOrder.Status.READY)
            self.assertGreaterEqual(guest.hunger, guest.hunger_tolerance)
            hunger_before_eating = guest.hunger
            table_id_before_eating = order.table_id
            eat = self.client.post(
                reverse("runs:resolve", args=[run.pk]), data="{}",
                content_type="application/json", HTTP_IDEMPOTENCY_KEY="v3-guest-eat-ready-meal",
            )
            self.assertEqual(eat.status_code, 202, eat.json())
            self.assertTrue(worker.run_once())
            order.refresh_from_db()
            guest.refresh_from_db()
            eating_started_at = Run.objects.get(pk=run.pk).simulation_time
            self.assertEqual(order.status, V3RestaurantOrder.Status.EATING)
            self.assertEqual(order.meal_outcome, "ready")
            self.assertEqual(order.table_id, table_id_before_eating)
            self.assertEqual(guest.hunger, hunger_before_eating)
            self.assertEqual(order.eating_due_at, eating_started_at + 600)
            self.assertIs(worker.runtime.env, environment)
            self.assertEqual(order.person_id, guest.pk)
            eating_advance = self.client.post(
                reverse("runs:advance", args=[run.pk]), data="{}",
                content_type="application/json", HTTP_IDEMPOTENCY_KEY="v3-eating-completion",
            )
            self.assertEqual(eating_advance.status_code, 202, eating_advance.json())
            self.assertTrue(worker.run_once())
            order.refresh_from_db()
            guest.refresh_from_db()
            self.assertEqual(order.status, V3RestaurantOrder.Status.SERVED)
            self.assertEqual(order.meal_outcome, "consumed")
            self.assertLess(guest.hunger, hunger_before_eating)
            meal_events = list(run.events.filter(person=guest).order_by("sequence"))
            self.assertEqual(
                [event.kind for event in meal_events],
                ["v3.scenario.water_sources_known", "v3.intention.selected",
                 "v3.restaurant.meal_chosen", "v3.restaurant.guest_arrived",
                 "v3.restaurant.guest_seated", "v3.kitchen.preparation_started",
                 "v3.kitchen.preparation_settled", "v3.restaurant.eating_started",
                 "v3.restaurant.meal_consumed",
                 "v3.intention.completed"],
            )
            self.assertEqual(
                [event.causal_event_sequence for event in meal_events[1:]],
                [event.sequence for event in meal_events[:-1]],
            )
            applied_choice = V3ChoiceRequest.objects.filter(
                run=run, person=guest, status=V3ChoiceRequest.Status.APPLIED,
            ).order_by("created_at").first()
            self.assertEqual(meal_events[2].payload["choice_request_id"], applied_choice.pk)
            self.assertEqual(order.choice_request_id, applied_choice.pk)
            retained = worker.runtime.env is environment and not worker.runtime.invalidated
        finally:
            worker.close()

        self.assertTrue(retained)

    def test_guest_departure_during_preparation_preserves_due_time_and_discards_meal(self):
        run = create_run(
            HotelStart("worker-guest-departure", 68400, 1, 4, 1),
            HotelSettings(restaurant_tables=1, seed=225),
        )
        run.provider = "scripted"
        run.save(update_fields=["provider"])
        guest = run.people.get(role=Person.Role.GUEST)
        worker = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        try:
            guest.hunger, guest.fatigue = 1.0, 0.1
            guest.save(update_fields=["hunger", "fatigue"])
            arrival = self.client.post(
                reverse("runs:resolve", args=[run.pk]), data="{}",
                content_type="application/json", HTTP_IDEMPOTENCY_KEY="v3-departure-arrival",
            )
            self.assertEqual(arrival.status_code, 202, arrival.json())
            self.assertTrue(worker.run_once())
            order = V3RestaurantOrder.objects.get(person=guest)
            travel = self.client.post(
                reverse("runs:advance", args=[run.pk]), data="{}",
                content_type="application/json", HTTP_IDEMPOTENCY_KEY="v3-departure-arrived",
            )
            self.assertEqual(travel.status_code, 202, travel.json())
            self.assertTrue(worker.run_once())

            cook = self.client.post(
                reverse("runs:resolve", args=[run.pk]), data="{}",
                content_type="application/json", HTTP_IDEMPOTENCY_KEY="v3-departure-cook",
            )
            self.assertEqual(cook.status_code, 202, cook.json())
            self.assertTrue(worker.run_once())
            environment = worker.runtime.env
            order.refresh_from_db()
            original_due_at = order.preparation_due_at
            table_id = order.table_id

            departure = self.client.post(
                reverse("runs:resolve", args=[run.pk]),
                data=json.dumps({"action": "restaurant_departure", "order_id": order.pk,
                                 "person_id": guest.pk}),
                content_type="application/json", HTTP_IDEMPOTENCY_KEY="v3-departure-leave",
            )
            self.assertEqual(departure.status_code, 202, departure.json())
            self.assertTrue(worker.run_once())
            order.refresh_from_db()
            guest.refresh_from_db()
            self.assertIsNone(order.table_id)
            self.assertEqual(guest.location_id, guest.v3_room_assignment.room_id)
            self.assertEqual(order.preparation_due_at, original_due_at)

            advance = self.client.post(
                reverse("runs:advance", args=[run.pk]), data="{}",
                content_type="application/json", HTTP_IDEMPOTENCY_KEY="v3-departure-finish",
            )
            self.assertEqual(advance.status_code, 202, advance.json())
            self.assertTrue(worker.run_once())
            retained = worker.runtime.env is environment and not worker.runtime.invalidated
        finally:
            worker.close()

        order.refresh_from_db()
        self.assertEqual(order.status, V3RestaurantOrder.Status.DISCARDED)
        self.assertEqual(order.meal_outcome, "unclaimed")
        self.assertEqual(order.preparation_due_at, original_due_at)
        self.assertNotEqual(table_id, None)
        self.assertTrue(retained)

    def test_worker_burns_at_original_due_when_responsible_cook_is_absent(self):
        run = create_run(
            HotelStart("worker-absent-cook", 79200, 1, 4, 1),
            HotelSettings(restaurant_tables=1, seed=226),
        )
        run.provider = "scripted"
        run.save(update_fields=["provider"])
        guest = run.people.get(role=Person.Role.GUEST)
        guest.location = run.locations.get(code="restaurant")
        guest.save(update_fields=["location"])
        order = arrive(run.pk, guest.pk, run.simulation_time, 600)
        worker = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        try:
            choice = self.client.post(
                reverse("runs:resolve", args=[run.pk]), data="{}",
                content_type="application/json", HTTP_IDEMPOTENCY_KEY="v3-absent-cook-choice",
            )
            self.assertEqual(choice.status_code, 202, choice.json())
            self.assertTrue(worker.run_once())
            order.refresh_from_db()
            cook = Person.objects.get(pk=order.cook_id)
            original_due_at = order.preparation_due_at
            cook.location = run.locations.get(code="lobby")
            cook.save(update_fields=["location"])

            advance = self.client.post(
                reverse("runs:advance", args=[run.pk]), data="{}",
                content_type="application/json", HTTP_IDEMPOTENCY_KEY="v3-absent-cook-finish",
            )
            self.assertEqual(advance.status_code, 202, advance.json())
            self.assertTrue(worker.run_once())
        finally:
            worker.close()

        order.refresh_from_db()
        self.assertEqual(order.preparation_due_at, original_due_at)
        self.assertEqual(order.status, V3RestaurantOrder.Status.BURNED)
        self.assertEqual(order.meal_outcome, "burned")

    def test_replacement_owner_restores_guest_travel_due_from_sql(self):
        run = create_run(
            HotelStart("worker-guest-travel-recovery", 68400, 1, 4, 1),
            HotelSettings(restaurant_tables=1, seed=227),
        )
        run.provider = "scripted"
        run.save(update_fields=["provider"])
        guest = run.people.get(role=Person.Role.GUEST)
        guest.hunger = guest.hunger_tolerance
        guest.save(update_fields=["hunger"])
        choice = self.client.post(
            reverse("runs:resolve", args=[run.pk]), data="{}",
            content_type="application/json", HTTP_IDEMPOTENCY_KEY="v3-travel-recovery-choice",
        )
        self.assertEqual(choice.status_code, 202, choice.json())
        first_owner = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        try:
            self.assertTrue(first_owner.run_once())
        finally:
            first_owner.close()

        order = V3RestaurantOrder.objects.get(person=guest)
        original_arrival_due = order.arrival_due_at
        advance = self.client.post(
            reverse("runs:advance", args=[run.pk]), data="{}",
            content_type="application/json", HTTP_IDEMPOTENCY_KEY="v3-travel-recovery-advance",
        )
        self.assertEqual(advance.status_code, 202, advance.json())
        replacement = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        try:
            self.assertTrue(replacement.run_once())
        finally:
            replacement.close()

        order.refresh_from_db()
        guest.refresh_from_db()
        run.refresh_from_db()
        self.assertEqual(order.status, V3RestaurantOrder.Status.SEATED)
        self.assertEqual(order.arrival_due_at, None)
        self.assertEqual(order.arrived_at, original_arrival_due)
        self.assertEqual(run.simulation_time, original_arrival_due)
        self.assertEqual(guest.location.code, "restaurant")
        self.assertGreaterEqual(guest.hunger, guest.hunger_tolerance)

    def test_fifo_waiter_wins_table_released_at_exact_patience_deadline(self):
        self.assertEqual(self.first.status, V3RestaurantOrder.Status.SEATED)
        self.assertEqual(self.waiter.status, V3RestaurantOrder.Status.WAITING)
        self.waiter.patience_deadline = 79210
        self.waiter.save(update_fields=["patience_deadline"])

        allocated = leave(self.first.pk, 79210)

        self.waiter.refresh_from_db()
        self.assertEqual(allocated, [self.waiter.pk])
        self.assertEqual(self.waiter.status, V3RestaurantOrder.Status.SEATED)

    def test_worker_exposes_continue_or_leave_choice_at_patience_deadline(self):
        from world.v3.choices import freeze_restaurant_wait_choice

        run = create_run(
            HotelStart("first_hotel", 7 * 3600, 4, 4, 1),
            HotelSettings(restaurant_tables=1, seed=98_021),
            scenario_definition_version="21",
        )
        from world.scenarios.manifest import run_supports_first_hotel_wait_expiry_choice
        self.assertTrue(run_supports_first_hotel_wait_expiry_choice(run),
                        f"{run.scenario_manifest} {run.bootstrap_ruleset}")
        guests = list(run.people.filter(role=Person.Role.GUEST).order_by("code"))
        first = arrive(run.pk, guests[0].pk, run.simulation_time, 600)
        from world.v3.restaurant import arrive_from_travel, begin_restaurant_journey
        travel = begin_restaurant_journey(
            run.pk, guests[1].pk, run.simulation_time,
            patience_seconds=600, meal_choice="standard",
        )
        waiter = arrive_from_travel(travel.pk, travel.arrival_due_at)
        run.simulation_time = waiter.arrived_at
        run.save(update_fields=["simulation_time"])
        initial_choice = freeze_restaurant_wait_choice(run.pk, waiter.pk)
        initial_choice.status = V3ChoiceRequest.Status.ANSWERED
        initial_choice.answer = {"answer": {"option_id": f"wait:{waiter.pk}"}}
        initial_choice.save(update_fields=["status", "answer"])
        _, waiter, _ = apply_guest_choice(initial_choice.pk)
        run.simulation_time = waiter.patience_deadline
        run.save(update_fields=["simulation_time"])
        self.assertEqual(first.status, V3RestaurantOrder.Status.SEATED)
        self.assertEqual(waiter.status, V3RestaurantOrder.Status.WAITING)
        from world.v3.restaurant import allocate_waiters
        allocate_waiters(run, waiter.patience_deadline)

        run.refresh_from_db()
        waiter.refresh_from_db()
        self.assertEqual(run.simulation_time, waiter.patience_deadline)
        self.assertEqual(waiter.status, V3RestaurantOrder.Status.WAIT_CHOICE)
        self.assertIsNone(waiter.arrival_due_at)
        expired = run.events.get(kind="v3.restaurant.wait_expired", person=waiter.person)
        self.assertNotIn("return_due_at", expired.payload)
        choice = freeze_restaurant_wait_choice(run.pk, waiter.pk)
        self.assertEqual(
            {option["id"] for option in choice.packet["options"]},
            {f"continue:{waiter.pk}", f"leave:{waiter.pk}"},
        )
        reasons = " ".join(option["reason"] for option in choice.packet["options"])
        self.assertIn("breakfast", reasons.lower())
        self.assertIn("09:00", reasons)

    def test_expired_wait_can_continue_without_losing_fifo_position(self):
        from world.v3.choices import apply_guest_choice, freeze_restaurant_wait_choice
        from world.v3.restaurant import allocate_waiters

        run = create_run(
            HotelStart("first_hotel", 7 * 3600, 4, 4, 1),
            HotelSettings(restaurant_tables=1, seed=98_022),
            scenario_definition_version="21",
        )
        from world.scenarios.manifest import run_supports_first_hotel_wait_expiry_choice
        self.assertTrue(run_supports_first_hotel_wait_expiry_choice(run),
                        f"{run.scenario_manifest} {run.bootstrap_ruleset}")
        guests = list(run.people.filter(role=Person.Role.GUEST).order_by("code"))
        seated = arrive(run.pk, guests[0].pk, run.simulation_time, 600)
        from world.v3.restaurant import arrive_from_travel, begin_restaurant_journey
        travel = begin_restaurant_journey(
            run.pk, guests[1].pk, run.simulation_time,
            patience_seconds=600, meal_choice="standard",
        )
        waiter = arrive_from_travel(travel.pk, travel.arrival_due_at)
        run.simulation_time = waiter.arrived_at
        run.save(update_fields=["simulation_time"])
        initial_choice = freeze_restaurant_wait_choice(run.pk, waiter.pk)
        initial_choice.status = V3ChoiceRequest.Status.ANSWERED
        initial_choice.answer = {"answer": {"option_id": f"wait:{waiter.pk}"}}
        initial_choice.save(update_fields=["status", "answer"])
        _, accepted, _ = apply_guest_choice(initial_choice.pk)
        original_sequence, original_arrived_at = accepted.arrival_order, accepted.arrived_at
        deadline = accepted.patience_deadline
        run.simulation_time = deadline
        run.save(update_fields=["simulation_time"])
        allocate_waiters(run, deadline)

        expiry_choice = freeze_restaurant_wait_choice(run.pk, waiter.pk)
        expiry_choice.status = V3ChoiceRequest.Status.ANSWERED
        expiry_choice.answer = {"answer": {
            "option_id": f"continue:{waiter.pk}",
        }}
        expiry_choice.save(update_fields=["status", "answer"])
        applied, continued, _ = apply_guest_choice(expiry_choice.pk)

        self.assertEqual(applied.status, V3ChoiceRequest.Status.APPLIED)
        self.assertEqual(continued.status, V3RestaurantOrder.Status.WAITING)
        self.assertEqual(continued.arrival_order, original_sequence)
        self.assertEqual(continued.arrived_at, original_arrived_at)
        self.assertEqual(continued.patience_deadline, deadline + 600)
        self.assertEqual(continued.wait_choice_request_id, expiry_choice.pk)
        self.assertEqual(seated.status, V3RestaurantOrder.Status.SEATED)

    def test_due_cook_absence_releases_table_before_simultaneous_guest_arrival(self):
        from world.v3.restaurant import begin_restaurant_journey

        run = create_run(
            HotelStart("simultaneous-arrival-and-table-release", 79200, 2, 4, 1),
            HotelSettings(restaurant_tables=1, seed=102),
        )
        guests = list(run.people.filter(role=Person.Role.GUEST).order_by("code"))
        arriving = begin_restaurant_journey(
            run.pk, guests[1].pk, run.simulation_time,
            patience_seconds=600, meal_choice="standard",
        )
        seated = arrive(run.pk, guests[0].pk, run.simulation_time, 600)
        guests[0].location = run.locations.get(code="restaurant")
        guests[0].save(update_fields=["location"])
        cook = run.people.get(staff_schedule_code="overnight_cook_early")
        cooking = start_preparation(seated.pk, cook.pk, run.simulation_time, 60)
        cook.location = run.locations.get(code="lobby")
        cook.save(update_fields=["location"])
        self.assertEqual(arriving.arrival_due_at, cooking.preparation_due_at)
        self.assertLess(arriving.arrival_order, cooking.arrival_order)
        response = self.client.post(
            reverse("runs:advance", args=[run.pk]), data="{}",
            content_type="application/json", HTTP_IDEMPOTENCY_KEY="v3-simultaneous-arrival-release",
        )
        self.assertEqual(response.status_code, 202, response.json())
        worker = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        try:
            self.assertTrue(worker.run_once())
        finally:
            worker.close()

        run.refresh_from_db()
        cooking.refresh_from_db()
        arriving.refresh_from_db()
        self.assertEqual(run.simulation_time, cooking.preparation_due_at)
        self.assertEqual(cooking.status, V3RestaurantOrder.Status.BURNED)
        self.assertEqual(arriving.status, V3RestaurantOrder.Status.SEATED)
        self.assertIsNotNone(arriving.table_id)

    def test_eating_ready_meal_releases_table_to_fifo_waiter(self):
        from world.v3.choices import apply_ready_meal_choice, freeze_ready_meal_choice
        from world.v3.restaurant import allocate_waiters, settle_eating

        self.run.simulation_time = 78_000
        self.run.save(update_fields=["simulation_time"])
        for order in (self.first, self.waiter):
            order.arrived_at = 78_000
            order.patience_deadline = 78_000 + (30 if order == self.first else 1_100)
            order.save(update_fields=["arrived_at", "patience_deadline"])
        guest = self.guests[0]
        guest.location = self.run.locations.get(code="restaurant")
        guest.save(update_fields=["location"])
        self.first.status = V3RestaurantOrder.Status.READY
        self.first.save(update_fields=["status"])
        choice = freeze_ready_meal_choice(self.run.pk, guest.pk)
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": f"consume:{self.first.pk}"}}
        choice.save(update_fields=["status", "answer"])

        apply_ready_meal_choice(choice.pk)

        self.first.refresh_from_db()
        self.waiter.refresh_from_db()
        self.assertEqual(self.first.status, V3RestaurantOrder.Status.EATING)
        self.assertEqual(self.waiter.status, V3RestaurantOrder.Status.WAITING)
        self.assertIsNotNone(self.first.table_id)
        eating_due_at = self.first.eating_due_at
        settle_eating(Run.objects.get(pk=self.run.pk), self.first, eating_due_at)
        allocate_waiters(self.run, eating_due_at)
        self.waiter.refresh_from_db()
        self.assertEqual(self.waiter.status, V3RestaurantOrder.Status.SEATED)
        self.assertIsNotNone(self.waiter.table_id)
        consumed = self.run.events.get(kind="v3.restaurant.meal_consumed", person=guest)
        seated = self.run.events.get(kind="v3.restaurant.guest_seated", person=self.waiter.person)
        self.assertLess(consumed.sequence, seated.sequence)

    def test_eating_retains_hunger_and_restores_its_absolute_deadline(self):
        from uuid import uuid4
        from world.v3.choices import apply_ready_meal_choice, freeze_ready_meal_choice
        from world.v3.restaurant_runtime import restaurant_timers, restore_restaurant_timers
        from world.v3.runtime import RunIdentity, RunRuntime

        guest = self.guests[0]
        guest.location = self.run.locations.get(code="restaurant")
        guest.hunger = Decimal("0.700")
        guest.save(update_fields=["location", "hunger"])
        self.first.status = V3RestaurantOrder.Status.READY
        self.first.save(update_fields=["status"])
        choice = freeze_ready_meal_choice(self.run.pk, guest.pk)
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": f"consume:{self.first.pk}"}}
        choice.save(update_fields=["status", "answer"])

        _, _, receipt = apply_ready_meal_choice(choice.pk)

        self.first.refresh_from_db()
        guest.refresh_from_db()
        self.assertEqual(receipt["eating_order_id"], self.first.pk)
        self.assertNotIn("consumed_order_id", receipt)
        self.assertEqual(self.first.status, V3RestaurantOrder.Status.EATING)
        self.assertEqual(guest.hunger, Decimal("0.700"))
        self.waiter.patience_deadline = self.first.eating_due_at + 100
        self.waiter.save(update_fields=["patience_deadline"])
        from world.v3.choices import next_choice_available
        self.assertFalse(next_choice_available(Run.objects.get(pk=self.run.pk)))
        self.assertEqual(restaurant_timers(self.run), {
            self.first.pk: self.first.eating_due_at,
            self.waiter.pk: self.waiter.patience_deadline,
        })
        current_run = Run.objects.get(pk=self.run.pk)
        runtime = RunRuntime(
            RunIdentity(current_run.pk, current_run.revision, str(uuid4()), 1,
                        current_run.decision_state_version),
            current_run.simulation_time,
        )
        restore_restaurant_timers(runtime, current_run)
        self.assertEqual(runtime.env.peek(), self.first.eating_due_at)

    def test_full_table_arrival_requires_a_diner_wait_or_leave_choice(self):
        from world.v3.choices import apply_guest_choice, freeze_restaurant_wait_choice
        from world.v3.restaurant import arrive_from_travel, begin_restaurant_journey

        run = create_run(
            HotelStart("restaurant-full-table-choice", 79200, 2, 4, 1),
            HotelSettings(restaurant_tables=1, seed=99),
        )
        diners = list(run.people.filter(role=Person.Role.GUEST).order_by("code"))
        arrive(run.pk, diners[0].pk, run.simulation_time, 600)
        travel = begin_restaurant_journey(
            run.pk, diners[1].pk, run.simulation_time,
            patience_seconds=600, meal_choice="standard",
        )

        arrived = arrive_from_travel(travel.pk, travel.arrival_due_at)

        self.assertEqual(arrived.status, "wait_choice")
        self.assertIsNone(arrived.table_id)
        run.simulation_time = arrived.arrived_at
        run.save(update_fields=["simulation_time"])
        choice = freeze_restaurant_wait_choice(run.pk, arrived.pk)
        self.assertEqual(
            {option["id"] for option in choice.packet["options"]},
            {f"wait:{arrived.pk}", f"leave:{arrived.pk}"},
        )
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": f"wait:{arrived.pk}"}}
        choice.save(update_fields=["status", "answer"])

        applied, accepted, _ = apply_guest_choice(choice.pk)

        self.assertEqual(applied.status, V3ChoiceRequest.Status.APPLIED)
        self.assertEqual(accepted.status, V3RestaurantOrder.Status.WAITING)
        self.assertEqual(accepted.arrived_at, run.simulation_time)
        self.assertEqual(accepted.patience_deadline, run.simulation_time + 600)
        self.assertEqual(accepted.wait_choice_request_id, choice.pk)
        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        try:
            snapshot = collect_runtime_snapshot(
                run.pk, owner_id=owner, fencing_generation=generation,
            )
        finally:
            release_run_lease(run.pk, owner, generation)
        self.assertIn((accepted.pk, accepted.patience_deadline), snapshot.restaurant_timers)

    def test_full_table_leave_choice_returns_guest_at_original_travel_due(self):
        from world.v3.choices import apply_guest_choice, freeze_restaurant_wait_choice
        from world.v3.restaurant import arrive_from_travel, begin_restaurant_journey
        from world.v3.restaurant_runtime import restore_restaurant_timers

        run = create_run(
            HotelStart("restaurant-full-table-leave", 79200, 2, 4, 1),
            HotelSettings(restaurant_tables=1, seed=100),
        )
        diners = list(run.people.filter(role=Person.Role.GUEST).order_by("code"))
        arrive(run.pk, diners[0].pk, run.simulation_time, 600)
        travel = begin_restaurant_journey(
            run.pk, diners[1].pk, run.simulation_time,
            patience_seconds=600, meal_choice="standard",
        )
        order = arrive_from_travel(travel.pk, travel.arrival_due_at)
        run.simulation_time = order.arrived_at
        run.save(update_fields=["simulation_time"])
        choice = freeze_restaurant_wait_choice(run.pk, order.pk)
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": f"leave:{order.pk}"}}
        choice.save(update_fields=["status", "answer"])

        applied, returning, _ = apply_guest_choice(choice.pk)

        self.assertEqual(applied.status, V3ChoiceRequest.Status.APPLIED)
        self.assertEqual(returning.status, V3RestaurantOrder.Status.RETURNING)
        self.assertEqual(returning.arrival_due_at, order.arrived_at + 60)
        self.assertEqual(returning.wait_choice_request_id, choice.pk)
        runtime = RunRuntime(
            RunIdentity(run.pk, run.revision + 1, str(uuid4()), 1), run.simulation_time,
        )
        restore_restaurant_timers(runtime, Run.objects.get(pk=run.pk))
        self.assertEqual(runtime.env.peek(), returning.arrival_due_at)
        run.refresh_from_db()
        run.simulation_time = returning.arrival_due_at
        run.save(update_fields=["simulation_time"])

        arrived = arrive_from_travel(returning.pk, returning.arrival_due_at)

        self.assertEqual(arrived.status, V3RestaurantOrder.Status.LEFT)
        self.assertEqual(arrived.person.location_id, arrived.person.v3_room_assignment.room_id)
        event = run.events.get(kind="v3.restaurant.guest_returned_to_room", person=diners[1])
        self.assertEqual(event.payload["choice_request_id"], choice.pk)

    def test_preparation_settles_attended_outcome_at_original_due_time(self):
        guest = self.guests[0]
        guest.location = self.run.locations.get(code="restaurant")
        guest.save(update_fields=["location"])
        started = start_preparation(self.first.pk, self.cook.pk, 79200, 15)
        self.assertEqual(started.preparation_due_at, 79215)

        result = settle_preparation(started.pk, 79215, attended=True)

        self.assertEqual(result.status, V3RestaurantOrder.Status.READY)
        self.assertEqual(result.meal_outcome, "ready")

    def test_departed_diner_does_not_burn_attended_preparation(self):
        started = start_preparation(self.first.pk, self.cook.pk, 79200, 15)
        leave(started.pk, 79205)

        result = settle_preparation(started.pk, 79215, attended=True)

        self.assertEqual(result.status, V3RestaurantOrder.Status.DISCARDED)
        self.assertEqual(result.meal_outcome, "unclaimed")
        self.assertIsNone(result.table_id)
        self.assertEqual(result.preparation_due_at, 79215)

    def test_absent_cook_burns_meal_even_when_diner_is_present(self):
        guest = self.guests[0]
        guest.location = self.run.locations.get(code="restaurant")
        guest.save(update_fields=["location"])
        started = start_preparation(self.first.pk, self.cook.pk, 79200, 15)

        result = settle_preparation(started.pk, 79215, attended=False)

        self.assertEqual(result.status, V3RestaurantOrder.Status.BURNED)
        self.assertEqual(result.meal_outcome, "burned")

    def test_cook_cannot_start_preparation_during_their_scheduled_break(self):
        with self.assertRaises(RestaurantRuleError):
            start_preparation(self.first.pk, self.cook.pk, 72000, 15)

    def test_cook_d1_choice_is_frozen_resolved_and_applied_to_real_order(self):
        run = create_run(
            HotelStart("cook-choice-test", 79200, 1, 4, 1),
            HotelSettings(restaurant_tables=1, seed=119),
        )
        run.provider = "scripted"
        run.save(update_fields=["provider"])
        guest = run.people.get(code="guest-001")
        guest.location = run.locations.get(code="restaurant")
        guest.save(update_fields=["location"])
        order = arrive(run.pk, guest.pk, run.simulation_time, 30)
        cook = run.people.get(staff_schedule_code="overnight_cook_early")
        response = self.client.post(
            reverse("runs:resolve", args=[run.pk]), data="{}", content_type="application/json",
            HTTP_IDEMPOTENCY_KEY="v3-cook-choice-resolve",
        )
        self.assertEqual(response.status_code, 202, response.json())
        worker = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        try:
            self.assertTrue(worker.run_once())
            retained = worker.runtime is not None and not worker.runtime.invalidated
        finally:
            worker.close()

        run.refresh_from_db()
        prepared = V3RestaurantOrder.objects.get(pk=order.pk)
        prepared.refresh_from_db()
        choice = V3ChoiceRequest.objects.get(run=run, person=cook)
        command = RunCommand.objects.get(command_id=response.json()["command_id"])
        self.assertEqual(choice.status, V3ChoiceRequest.Status.APPLIED)
        self.assertEqual(prepared.pk, order.pk)
        self.assertEqual(prepared.status, V3RestaurantOrder.Status.PREPARING)
        self.assertEqual(prepared.cook_id, cook.pk)
        self.assertEqual(prepared.preparation_due_at,
                         run.simulation_time + run.meal_preparation_seconds)
        self.assertEqual(command.status, RunCommand.Status.COMPLETE)
        self.assertEqual(command.result["prepared_order_id"], order.pk)
        self.assertTrue(retained)


    def test_worker_applies_saved_cook_answer_without_resubmitting_provider(self):
        run = create_run(
            HotelStart("cook-answer-recovery", 79200, 1, 4, 1),
            HotelSettings(restaurant_tables=1, seed=120),
        )
        run.provider = "scripted"
        run.save(update_fields=["provider"])
        guest = run.people.get(code="guest-001")
        guest.location = run.locations.get(code="restaurant")
        guest.save(update_fields=["location"])
        order = arrive(run.pk, guest.pk, run.simulation_time, 30)
        cook = run.people.get(staff_schedule_code="overnight_cook_early")
        owner = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        try:
            frozen = freeze_cook_choice(run.pk, cook.pk)
            self.assertEqual(frozen.packet["contract_version"], 54)
            self.assertIsNone(frozen.packet["person"]["staff_profile"]["reports_to"])
            answered = resolve_frozen_choice(
                frozen.pk,
                owner_id=owner.owner_id, fencing_generation=owner.generation,
            )
        finally:
            owner.close()
        self.assertEqual(answered.status, V3ChoiceRequest.Status.ANSWERED)

        response = self.client.post(
            reverse("runs:resolve", args=[run.pk]), data="{}", content_type="application/json",
            HTTP_IDEMPOTENCY_KEY="v3-cook-choice-recover-answer",
        )
        worker = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        try:
            with patch("world.v3.worker.resolve_frozen_choice",
                       side_effect=AssertionError("provider must not be called twice")):
                self.assertTrue(worker.run_once())
        finally:
            worker.close()

        order.refresh_from_db()
        self.assertEqual(response.status_code, 202, response.json())
        self.assertEqual(order.status, V3RestaurantOrder.Status.PREPARING)

    def test_cook_choice_is_staled_when_cook_leaves_before_application(self):
        run = create_run(
            HotelStart("stale-cook-choice", 79200, 1, 4, 1),
            HotelSettings(restaurant_tables=1, seed=121),
        )
        run.provider = "scripted"
        run.save(update_fields=["provider"])
        guest = run.people.get(code="guest-001")
        guest.location = run.locations.get(code="restaurant")
        guest.save(update_fields=["location"])
        order = arrive(run.pk, guest.pk, run.simulation_time, 30)
        cook = run.people.get(staff_schedule_code="overnight_cook_early")
        owner = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        try:
            choice = resolve_frozen_choice(
                freeze_cook_choice(run.pk, cook.pk).pk,
                owner_id=owner.owner_id, fencing_generation=owner.generation,
            )
        finally:
            owner.close()
        cook.location = run.locations.get(code="lobby")
        cook.save(update_fields=["location"])

        with self.assertRaisesMessage(DecisionError, "cook, or diner changed"):
            apply_cook_choice(choice.pk)

        choice.refresh_from_db()
        order.refresh_from_db()
        self.assertEqual(choice.status, V3ChoiceRequest.Status.STALE)
        self.assertEqual(order.status, V3RestaurantOrder.Status.SEATED)

    def test_preparation_timer_reconstructs_at_original_absolute_due_time(self):
        started = start_preparation(self.first.pk, self.cook.pk, 79200, 15)
        runtime = RunRuntime(RunIdentity(self.run.pk, self.run.revision, "owner", 1), 79200)
        restore_restaurant_timers(runtime, self.run)

        runtime.advance_to(79214)
        self.assertEqual(runtime.take_due_orders(79214), ())
        runtime.advance_to(79215)
        self.assertEqual(runtime.take_due_orders(79215), (started.pk,))

    def test_due_preparation_and_exact_command_receipt_commit_under_fence(self):
        started = start_preparation(self.first.pk, self.cook.pk, 79200, 15)
        owner = uuid4()
        generation = acquire_run_lease(self.run.pk, owner)
        command, _ = submit_run_command(
            self.run.pk, idempotency_key="v3-meal-boundary", kind=RunCommand.Kind.ADVANCE,
        )
        self.assertEqual(claim_next_run_command(self.run.pk, owner, generation).pk, command.pk)
        runtime = RunRuntime(RunIdentity(self.run.pk, self.run.revision, str(owner), generation), 79200)
        restore_restaurant_timers(runtime, self.run)
        runtime.advance_to(79215)

        result = commit_preparation_boundary(
            self.run.pk, runtime, 79215, owner_id=owner,
            fencing_generation=generation, command_id=command.pk,
        )

        started.refresh_from_db()
        command.refresh_from_db()
        self.assertEqual(result["settled_orders"], [started.pk])
        self.assertEqual(started.status, V3RestaurantOrder.Status.BURNED)
        self.assertEqual(command.status, RunCommand.Status.COMPLETE)
        self.assertEqual(command.result, result)
        self.assertEqual(runtime.identity.revision, result["revision"])

    def test_advance_api_and_worker_commit_v3_preparation_boundary(self):
        guest = self.guests[0]
        guest.location = self.run.locations.get(code="restaurant")
        guest.save(update_fields=["location"])
        start_preparation(self.first.pk, self.cook.pk, 79200, 15)
        response = self.client.post(
            reverse("runs:advance", args=[self.run.pk]), data="{}",
            content_type="application/json", HTTP_IDEMPOTENCY_KEY="v3-worker-advance",
        )
        self.assertEqual(response.status_code, 202, response.json())
        command_id = response.json()["command_id"]
        worker = RunRuntimeWorker(self.run.pk, heartbeat_seconds=60)
        try:
            self.assertTrue(worker.run_once())
            retained = worker.runtime is not None and not worker.runtime.invalidated
        finally:
            worker.close()

        self.run.refresh_from_db()
        command = RunCommand.objects.get(command_id=command_id)
        self.first.refresh_from_db()
        self.assertEqual(self.run.simulation_time, 79215)
        self.assertEqual(command.status, RunCommand.Status.COMPLETE)
        self.assertEqual(self.first.status, V3RestaurantOrder.Status.READY)
        self.assertTrue(retained)

    def test_advance_api_rejects_when_a_guest_choice_is_due(self):
        run = create_run(HotelStart("api-advance-over-choice", 79200, 1, 4, 1),
                         HotelSettings(seed=1201))
        guest = run.people.get(role=Person.Role.GUEST)
        guest.hunger = guest.hunger_tolerance
        guest.save(update_fields=["hunger"])

        response = self.client.post(
            reverse("runs:advance", args=[run.pk]), data="{}",
            content_type="application/json", HTTP_IDEMPOTENCY_KEY="v3-advance-over-choice",
        )

        self.assertEqual(response.status_code, 409, response.json())
        self.assertEqual(response.json()["error"], "person_choice_due")
        self.assertFalse(RunCommand.objects.filter(run=run).exists())

    def test_worker_rejects_queued_advance_when_a_guest_choice_is_due(self):
        run = create_run(HotelStart("worker-advance-over-choice", 79200, 1, 4, 1),
                         HotelSettings(seed=1202))
        guest = run.people.get(role=Person.Role.GUEST)
        guest.hunger = guest.hunger_tolerance
        guest.save(update_fields=["hunger"])
        command, _ = submit_run_command(
            run.pk, idempotency_key="v3-worker-advance-over-choice",
            kind=RunCommand.Kind.ADVANCE,
        )
        worker = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        try:
            self.assertTrue(worker.run_once())
        finally:
            worker.close()

        run.refresh_from_db()
        command.refresh_from_db()
        self.assertEqual(run.simulation_time, 79200)
        self.assertEqual(command.status, RunCommand.Status.FAILED)
        self.assertEqual(command.error_code, "person_choice_due")

    def test_definition_five_close_wins_ties_before_travel_arrival_or_waiter_seating(self):
        from world.v3.restaurant import (
            begin_restaurant_journey, close_unseated_orders_at_service_close,
        )
        from world.v3.worker import advance_one

        run = _create_run(
            HotelStart("first_hotel", 79_100, 12, 4, 1), HotelSettings(seed=8281),
            scenario_definition_version="5",
        )
        guests = [run.people.get(code=code) for code in ("guest-003", "guest-004")]
        choices = [V3ChoiceRequest.objects.create(
            run=run, person=guest, source_revision=run.revision, packet={},
            status=V3ChoiceRequest.Status.APPLIED,
        ) for guest in guests]
        travelling = begin_restaurant_journey(
            run.pk, guests[0].pk, run.simulation_time, 600, "standard",
            choice_request_id=choices[0].pk,
        )
        travelling.arrival_due_at = 79_200
        travelling.save(update_fields=["arrival_due_at"])
        guests[1].location = run.locations.get(code="restaurant")
        guests[1].save(update_fields=["location"])
        waiting = V3RestaurantOrder.objects.create(
            run=run, person=guests[1], choice_request=choices[1], arrival_order=2,
            arrived_at=79_100, patience_deadline=79_200, meal_choice="standard",
            status=V3RestaurantOrder.Status.WAITING,
        )
        seated_diner = run.people.get(code="guest-005")
        seated_diner.location = run.locations.get(code="restaurant")
        seated_diner.save(update_fields=["location"])
        active_cook = run.people.filter(job_code=StaffJobName.COOK.value).order_by("code").first()
        seated = V3RestaurantOrder.objects.create(
            run=run, person=seated_diner, arrival_order=3, arrived_at=79_100,
            patience_deadline=79_100, meal_choice="standard",
            status=V3RestaurantOrder.Status.PREPARING,
            table=RestaurantTable.objects.filter(run=run).order_by("code").first(),
            cook=active_cook, ordered_at=79_100, preparation_due_at=79_500,
        )
        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        command, _ = submit_run_command(
            run.pk, idempotency_key="v3-close-before-seating", kind=RunCommand.Kind.ADVANCE,
        )
        claim_next_run_command(run.pk, owner, generation)
        try:
            _runtime, result = advance_one(
                Run.objects.get(pk=run.pk), runtime=None, owner_id=owner,
                fencing_generation=generation, command_id=command.pk,
            )
        finally:
            release_run_lease(run.pk, owner, generation)

        travelling.refresh_from_db()
        waiting.refresh_from_db()
        seated.refresh_from_db()
        self.assertEqual(result["simulation_time"], 79_200)
        self.assertCountEqual(result["closed_before_seating"], [travelling.pk, waiting.pk])
        self.assertEqual(travelling.status, V3RestaurantOrder.Status.LEFT)
        self.assertEqual(waiting.status, V3RestaurantOrder.Status.RETURNING)
        self.assertIsNone(travelling.table_id)
        self.assertIsNone(waiting.table_id)
        self.assertGreater(waiting.arrival_due_at, 79_200)
        self.assertEqual(seated.status, V3RestaurantOrder.Status.PREPARING)
        self.assertEqual(seated.preparation_due_at, 79_500)
        events = list(WorldEvent.objects.filter(
            run=run, kind="v3.restaurant.meal_closed_before_seating",
        ).order_by("person__code"))
        self.assertEqual(len(events), 2)
        self.assertEqual({event.payload["choice_request_id"] for event in events},
                         {choice.pk for choice in choices})
        self.assertEqual(close_unseated_orders_at_service_close(run, 79_200), ())
        self.assertEqual(WorldEvent.objects.filter(
            run=run, kind="v3.restaurant.meal_closed_before_seating",
        ).count(), 2)
        returned_at = waiting.arrival_due_at
        replacement_owner = uuid4()
        replacement_generation = acquire_run_lease(run.pk, replacement_owner)
        return_command, _ = submit_run_command(
            run.pk, idempotency_key="v3-close-return-after-restart",
            kind=RunCommand.Kind.ADVANCE,
        )
        claim_next_run_command(run.pk, replacement_owner, replacement_generation)
        try:
            from world.v3.persistence import runtime_from_sql_snapshot
            return_runtime = runtime_from_sql_snapshot(
                run.pk, owner_id=replacement_owner,
                fencing_generation=replacement_generation,
            )
            _return_runtime, return_result = advance_one(
                Run.objects.get(pk=run.pk), runtime=return_runtime,
                owner_id=replacement_owner, fencing_generation=replacement_generation,
                command_id=return_command.pk,
            )
            preparation_command, _ = submit_run_command(
                run.pk, idempotency_key="v3-seated-preparation-after-close",
                kind=RunCommand.Kind.ADVANCE,
            )
            claim_next_run_command(run.pk, replacement_owner, replacement_generation)
            _finished_runtime, preparation_result = advance_one(
                Run.objects.get(pk=run.pk), runtime=_return_runtime,
                owner_id=replacement_owner, fencing_generation=replacement_generation,
                command_id=preparation_command.pk,
            )
        finally:
            release_run_lease(run.pk, replacement_owner, replacement_generation)
        waiting.refresh_from_db()
        guests[1].refresh_from_db()
        seated.refresh_from_db()
        self.assertEqual(return_result["simulation_time"], returned_at)
        self.assertEqual(preparation_result["simulation_time"], 79_500)
        self.assertEqual(waiting.status, V3RestaurantOrder.Status.LEFT)
        self.assertEqual(guests[1].location_id, guests[1].v3_room_assignment.room_id)
        self.assertEqual(seated.status, V3RestaurantOrder.Status.READY)
        self.assertEqual(seated.meal_outcome, "ready")
        self.assertEqual(WorldEvent.objects.filter(
            run=run, kind="v3.restaurant.guest_returned_to_room", person=guests[1],
        ).count(), 1)
        self.assertEqual(WorldEvent.objects.filter(
            run=run, kind="v3.kitchen.preparation_settled",
            payload__order_id=seated.pk,
        ).count(), 1)
        self.assertEqual(WorldEvent.objects.filter(
            run=run, kind="v3.restaurant.meal_closed_before_seating",
        ).count(), 2)

    def test_boundary_commit_rechecks_choice_due_after_worker_admission(self):
        run = create_run(HotelStart("commit-advance-over-choice", 79200, 2, 4, 1),
                         HotelSettings(restaurant_tables=1, seed=1203))
        guests = list(run.people.filter(role=Person.Role.GUEST).order_by("code"))
        guests[0].location = run.locations.get(code="restaurant")
        guests[0].save(update_fields=["location"])
        order = arrive(run.pk, guests[0].pk, run.simulation_time, 60)
        start_preparation(order.pk, run.people.get(staff_schedule_code="overnight_cook_early").pk,
                          run.simulation_time, 15)
        command, _ = submit_run_command(
            run.pk, idempotency_key="v3-commit-race-choice", kind=RunCommand.Kind.ADVANCE,
        )
        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        self.assertEqual(claim_next_run_command(run.pk, owner, generation).pk, command.pk)
        runtime = RunRuntime(
            RunIdentity(run.pk, run.revision, str(owner), generation, run.decision_state_version),
            run.simulation_time,
        )
        from world.v3 import worker as v3_worker
        from world.v3.persistence import commit_preparation_boundary as actual_commit

        def cross_choice_before_commit(*args, **kwargs):
            guest = Person.objects.get(pk=guests[1].pk)
            guest.hunger = guest.hunger_tolerance
            guest.save(update_fields=["hunger"])
            return actual_commit(*args, **kwargs)

        with patch.object(v3_worker, "commit_preparation_boundary",
                          side_effect=cross_choice_before_commit):
            with self.assertRaisesMessage(DecisionError, "Resolve the available v3 person choice"):
                v3_worker.advance_one(
                    run, runtime=runtime, owner_id=owner,
                    fencing_generation=generation, command_id=command.pk,
                )

        run.refresh_from_db()
        order.refresh_from_db()
        self.assertEqual(run.simulation_time, 79200)
        self.assertEqual(order.status, V3RestaurantOrder.Status.PREPARING)

    def test_replacement_owner_reconstructs_interrupted_preparation_timer(self):
        guest = self.guests[0]
        guest.location = self.run.locations.get(code="restaurant")
        guest.save(update_fields=["location"])
        started = start_preparation(self.first.pk, self.cook.pk, 79200, 15)
        command, _ = submit_run_command(
            self.run.pk, idempotency_key="v3-recovery-advance", kind=RunCommand.Kind.ADVANCE,
        )
        first_owner = uuid4()
        first_worker = RunRuntimeWorker(
            self.run.pk, owner_id=first_owner, heartbeat_seconds=60,
        )
        try:
            claimed = claim_next_run_command(self.run.pk, first_owner, first_worker.generation)
            self.assertEqual(claimed.pk, command.pk)
            first_worker.runtime = RunRuntime(
                RunIdentity(self.run.pk, self.run.revision, str(first_owner), first_worker.generation),
                self.run.simulation_time,
            )
            restore_restaurant_timers(first_worker.runtime, self.run)
            first_worker.runtime.advance_to(79210)
        finally:
            first_worker.close()

        replacement = RunRuntimeWorker(self.run.pk, heartbeat_seconds=60)
        try:
            self.assertTrue(replacement.run_once())
            retained = replacement.runtime is not None and not replacement.runtime.invalidated
        finally:
            replacement.close()

        self.run.refresh_from_db()
        started.refresh_from_db()
        command.refresh_from_db()
        self.assertEqual(self.run.simulation_time, 79215)
        self.assertEqual(started.status, V3RestaurantOrder.Status.READY)
        self.assertEqual(command.status, RunCommand.Status.COMPLETE)
        self.assertEqual(command.owner_generation, replacement.generation)
        self.assertEqual(command.result["settled_orders"], [started.pk])
        self.assertTrue(retained)


class V3HousekeepingTests(TestCase):
    def setUp(self):
        self.start_at = 8 * 3600
        self.run = create_run(
            HotelStart("housekeeping-visit-test", self.start_at, 1, 4, 1),
            HotelSettings(room_cleaning_seconds=30, seed=212),
        )
        self.run.provider = "scripted"
        self.run.save(update_fields=["provider"])
        self.housekeeper = self.run.people.get(job_code="housekeeper")
        self.housekeeper.location = self.run.locations.get(code="lobby")
        self.housekeeper.save(update_fields=["location"])
        self.guest = self.run.people.get(role=Person.Role.GUEST)
        self.guest.hunger = 0
        self.guest.save(update_fields=["hunger"])
        self.obligation = self.run.v3_housekeeping_obligations.get()

    def begin_visit(self):
        claimed = claim_room_obligation(self.run.pk, self.housekeeper.pk, self.start_at)
        visit = start_room_visit(claimed.pk, self.housekeeper.pk, self.start_at)
        return visit, arrive_at_room(visit.pk, visit.arrived_at)

    def test_run_projection_omits_private_post_entry_response_event(self):
        from world.v3.projections import serialize_run

        response = WorldEvent.objects.create(
            run=self.run, person=self.guest, sequence=999, simulation_time=self.start_at,
            kind="v3.housekeeping.entry_permission_responded", actors=[self.guest.code],
            payload={"response": "ask_to_leave"},
        )

        projection = serialize_run(self.run)

        self.assertNotIn(response.sequence, {event["sequence"] for event in projection["events"]})
        self.assertEqual(projection["counts"]["events"], self.run.events.exclude(
            kind="v3.housekeeping.entry_permission_responded",
        ).count())

    def test_run_projection_does_not_expose_shared_room_responses(self):
        from world.v3.projections import serialize_run

        def create_shared_run(seed):
            run = _create_run(
                HotelStart("first_hotel", self.start_at, 4, 4, 1),
                HotelSettings(room_cleaning_seconds=30, seed=seed),
                scenario_definition_version="7",
            )
            guests = list(run.people.filter(role=Person.Role.GUEST).order_by("code")[:2])
            room = guests[0].location
            guests[1].location = room
            guests[1].save(update_fields=["location"])
            housekeeper = run.people.get(job_code="housekeeper")
            housekeeper.location = run.locations.get(code="lobby")
            housekeeper.save(update_fields=["location"])
            obligation = run.v3_housekeeping_obligations.get(room=room)
            run.v3_housekeeping_obligations.exclude(pk=obligation.pk).update(
                status=V3HousekeepingObligation.Status.COMPLETED,
                completed_at=self.start_at,
            )
            return run, guests, housekeeper, obligation

        initial_run, initial_guests, housekeeper, obligation = create_shared_run(2140)
        visit = start_room_visit(
            claim_room_obligation(initial_run.pk, housekeeper.pk, self.start_at).pk,
            housekeeper.pk, self.start_at,
        )
        arrived = arrive_at_room(visit.pk, visit.arrived_at)
        respond_to_visit(arrived.pk, initial_guests[0].pk, "allow", arrived.arrived_at + 1)
        initial_projection = serialize_run(initial_run)
        initial_people = {item["id"]: item for item in initial_projection["people"]}
        initial_owner_detail = self.client.get(reverse("people:detail", args=[
            initial_run.pk, initial_guests[0].code,
        ]))
        initial_other_detail = self.client.get(reverse("people:detail", args=[
            initial_run.pk, initial_guests[1].code,
        ]))

        self.assertEqual(initial_run.v3_housekeeping_visits.get().status,
                         V3HousekeepingVisit.Status.ACCESS_PENDING)
        self.assertEqual(initial_owner_detail.json()["room_visit"]["response"],
                         V3HousekeepingConsent.Status.ALLOWED)
        self.assertEqual(initial_other_detail.json()["room_visit"]["response"],
                         V3HousekeepingConsent.Status.PENDING)
        for guest in initial_guests:
            room_visit = initial_people[guest.code]["room_visit"]
            self.assertEqual(room_visit["status"], V3HousekeepingVisit.Status.ACCESS_PENDING)
            self.assertNotIn("response", room_visit)

        entry_run, entry_guests, entry_housekeeper, entry_obligation = create_shared_run(2141)
        visit = start_room_visit(
            claim_room_obligation(entry_run.pk, entry_housekeeper.pk, self.start_at).pk,
            entry_housekeeper.pk, self.start_at,
        )
        arrived = arrive_at_room(visit.pk, visit.arrived_at)
        entered = expire_visit_access(arrived.pk, arrived.access_deadline_at)
        at = entered.entry_response_deadline_at - 1
        entry_run.simulation_time = at
        entry_run.save(update_fields=["simulation_time"])
        respond_to_entry_permission(entered.pk, entry_guests[0].pk, "allow_cleaning", at)
        entry_guests[0].intention = IntentionName.HANDLE_ROOM_VISIT.value
        entry_guests[0].save(update_fields=["intention"])
        entry_projection = serialize_run(entry_run)
        entry_people = {item["id"]: item for item in entry_projection["people"]}
        entry_owner_detail = self.client.get(reverse("people:detail", args=[
            entry_run.pk, entry_guests[0].code,
        ]))
        entry_other_detail = self.client.get(reverse("people:detail", args=[
            entry_run.pk, entry_guests[1].code,
        ]))
        entry_owner_mcp = self.client.get(reverse("people:mcp-summary", args=[
            entry_run.pk, entry_guests[0].code,
        ]))

        self.assertEqual(entered.entry_responses.get(occupant=entry_guests[0]).status,
                         V3HousekeepingEntryResponse.Status.ALLOWED)
        self.assertEqual(entered.entry_responses.get(occupant=entry_guests[1]).status,
                         V3HousekeepingEntryResponse.Status.PENDING)
        self.assertEqual(entry_owner_detail.json()["room_visit"]["response"],
                         V3HousekeepingEntryResponse.Status.ALLOWED)
        self.assertEqual(entry_other_detail.json()["room_visit"]["response"],
                         V3HousekeepingEntryResponse.Status.PENDING)
        self.assertEqual(entry_owner_mcp.status_code, 200)
        self.assertEqual(entry_owner_mcp.json()["room_visit"]["response"],
                         V3HousekeepingEntryResponse.Status.ALLOWED)
        self.assertIsNone(entry_people[entry_guests[0].code]["intention_label"])
        for guest in entry_guests:
            room_visit = entry_people[guest.code]["room_visit"]
            self.assertEqual(room_visit["status"],
                             V3HousekeepingVisit.Status.ENTRY_PERMISSION_PENDING)
            self.assertNotIn("response", room_visit)

        entered.status = V3HousekeepingVisit.Status.DND_EXITING
        entered.entry_response_deadline_at = None
        entered.exit_due_at = at + 30
        entered.save(update_fields=["status", "entry_response_deadline_at", "exit_due_at"])
        exit_projection = serialize_run(entry_run)
        exit_people = {item["id"]: item for item in exit_projection["people"]}
        owner_exit_detail = self.client.get(reverse("people:detail", args=[
            entry_run.pk, entry_guests[0].code,
        ]))
        for guest in entry_guests:
            self.assertEqual(exit_people[guest.code]["room_visit"]["status"],
                             V3HousekeepingVisit.Status.EXITING)
        self.assertEqual(exit_people[entry_housekeeper.code]["room_visit"]["status"],
                         V3HousekeepingVisit.Status.EXITING)
        self.assertEqual(owner_exit_detail.json()["room_visit"]["status"],
                         V3HousekeepingVisit.Status.DND_EXITING)

    def test_guest_action_phase_drops_cleaning_context_after_selecting_thirst(self):
        run = create_run(
            HotelStart("first_hotel", self.start_at, 1, 4, 1),
            HotelSettings(room_cleaning_seconds=30, seed=835),
        )
        guest = run.people.get(role=Person.Role.GUEST)
        housekeeper = run.people.get(job_code="housekeeper")
        guest.thirst = Decimal("0.250")
        guest.save(update_fields=["thirst"])
        claimed = claim_room_obligation(run.pk, housekeeper.pk, run.simulation_time)
        visit = start_room_visit(claimed.pk, housekeeper.pk, run.simulation_time)
        visit = arrive_at_room(visit.pk, visit.arrived_at)
        run.simulation_time = visit.arrived_at
        run.save(update_fields=["simulation_time"])
        respond_to_visit(visit.pk, guest.pk, "allow", visit.arrived_at)

        intention = freeze_guest_choice(run.pk, guest.pk)
        thirst = next(item for item in intention.packet["options"]
                      if item["intention_code"] == "quench_thirst")
        intention.status = V3ChoiceRequest.Status.ANSWERED
        intention.answer = {"answer": {"option_id": thirst["id"]}}
        intention.save(update_fields=["status", "answer"])
        apply_guest_choice(intention.pk)

        action = freeze_guest_choice(run.pk, guest.pk)

        self.assertEqual(action.packet["decision_envelope"]["phase"], "action")
        self.assertIsNone(action.packet["active_housekeeping_cleaning"])
        self.assertEqual([item["id"] for item in action.packet["options"]], ["water:drink-here"])

    def test_direct_housekeeping_start_is_rejected_in_favor_of_housekeeper_choice(self):
        response = self.client.post(
            reverse("runs:resolve", args=[self.run.pk]),
            data=json.dumps({"action": "housekeeping_start", "person_id": self.housekeeper.pk}),
            content_type="application/json", HTTP_IDEMPOTENCY_KEY="direct-housekeeping-start",
        )

        self.assertEqual(response.status_code, 409, response.json())
        self.assertEqual(response.json()["error"], "person_choice_required")
        self.assertFalse(RunCommand.objects.filter(run=self.run).exists())
        self.assertFalse(V3HousekeepingVisit.objects.filter(run=self.run).exists())

    def test_occupant_permission_starts_cleaning_and_due_timer_completes_obligation(self):
        visit, arrived = self.begin_visit()
        self.assertEqual(arrived.status, V3HousekeepingVisit.Status.ACCESS_PENDING)
        consent = arrived.consents.get(occupant=self.guest)

        cleaning = respond_to_visit(
            arrived.pk, self.guest.pk, "allow", arrived.arrived_at + 10,
        )

        self.assertEqual(cleaning.status, V3HousekeepingVisit.Status.CLEANING)
        self.assertEqual(cleaning.cleaning_due_at, arrived.arrived_at + 40)
        self.housekeeper.refresh_from_db()
        self.assertEqual(self.housekeeper.location_id, cleaning.obligation.room_id)
        completed = complete_cleaning(cleaning.pk, cleaning.cleaning_due_at)
        self.obligation.refresh_from_db()
        consent.refresh_from_db()
        self.assertEqual(completed.status, V3HousekeepingVisit.Status.COMPLETED)
        self.assertEqual(self.obligation.status, V3HousekeepingObligation.Status.COMPLETED)
        self.assertEqual(consent.status, V3HousekeepingConsent.Status.ALLOWED)

    def test_consent_at_exact_deadline_expires_without_entry_or_cleaning(self):
        visit, arrived = self.begin_visit()
        deadline = arrived.access_deadline_at

        with self.assertRaisesMessage(HousekeepingRuleError, "no longer answerable"):
            respond_to_visit(arrived.pk, self.guest.pk, "allow", deadline)
        expired = expire_visit_access(arrived.pk, deadline)

        self.obligation.refresh_from_db()
        consent = expired.consents.get(occupant=self.guest)
        self.assertEqual(expired.status, V3HousekeepingVisit.Status.EXPIRED)
        self.assertEqual(consent.status, V3HousekeepingConsent.Status.EXPIRED)
        self.assertEqual(self.obligation.status, V3HousekeepingObligation.Status.AVAILABLE)

    def test_definition7_silent_timeout_enters_and_waits_for_private_guest_permission(self):
        self.run.scenario_manifest = {
            "schema_version": 1, "scenario_code": "first_hotel", "definition_version": "7",
        }
        self.run.scenario = "first_hotel"
        self.run.bootstrap_ruleset = "v3.declared_hotel.v5"
        self.run.save(update_fields=["scenario", "scenario_manifest", "bootstrap_ruleset"])
        visit, arrived = self.begin_visit()

        entered = expire_visit_access(arrived.pk, arrived.access_deadline_at)

        self.assertEqual(entered.status, "entry_permission_pending")
        self.assertEqual(entered.cleaning_due_at, None)
        self.assertEqual(entered.entry_response_deadline_at,
                         arrived.access_deadline_at + ROOM_VISIT_RESPONSE_WINDOW_SECONDS)
        for kind in ("v3.housekeeping.access_requested", "v3.housekeeping.access_expired",
                     "v3.housekeeping.work_key_used"):
            event = self.run.events.get(kind=kind, payload__visit_id=entered.pk)
            self.assertNotIn(self.guest.code, json.dumps({
                "actors": event.actors, "payload": event.payload,
            }))
        self.housekeeper.refresh_from_db()
        self.obligation.refresh_from_db()
        self.assertEqual(self.housekeeper.location_id, self.obligation.room_id)
        self.assertEqual(self.obligation.status, V3HousekeepingObligation.Status.CLAIMED)
        with self.assertRaisesMessage(HousekeepingRuleError, "consent expires only"):
            expire_visit_access(entered.pk, arrived.access_deadline_at)
        self.assertEqual(self.run.events.filter(
            kind="v3.housekeeping.work_key_used", payload__visit_id=entered.pk,
        ).count(), 1)

    def test_definition7_guest_permission_starts_cleaning_only_after_key_entry(self):
        self.run.scenario = "first_hotel"
        self.run.scenario_manifest = {
            "schema_version": 1, "scenario_code": "first_hotel", "definition_version": "7",
        }
        self.run.bootstrap_ruleset = "v3.declared_hotel.v5"
        self.run.save(update_fields=["scenario", "scenario_manifest", "bootstrap_ruleset"])
        _, arrived = self.begin_visit()
        entry_deadline = arrived.access_deadline_at
        entered = expire_visit_access(arrived.pk, entry_deadline)
        self.run.simulation_time = entry_deadline
        self.run.save(update_fields=["simulation_time"])

        cleaning = respond_to_entry_permission(
            entered.pk, self.guest.pk, "allow_cleaning", entry_deadline,
        )

        self.assertEqual(cleaning.status, V3HousekeepingVisit.Status.CLEANING)
        self.assertEqual(cleaning.cleaning_started_at, entry_deadline)
        self.assertEqual(cleaning.entry_responses.get(occupant=self.guest).status,
                         V3HousekeepingEntryResponse.Status.ALLOWED)
        self.assertTrue(self.run.events.filter(
            kind="v3.housekeeping.cleaning_started", payload__visit_id=cleaning.pk,
        ).exists())
        with self.assertRaisesMessage(HousekeepingRuleError, "no longer answerable"):
            respond_to_entry_permission(
                entered.pk, self.guest.pk, "allow_cleaning", entry_deadline,
            )
        self.assertEqual(self.run.events.filter(
            kind="v3.housekeeping.cleaning_started", payload__visit_id=cleaning.pk,
        ).count(), 1)

    def test_definition7_permission_deadline_is_reconstructed_from_sql(self):
        self.run.scenario = "first_hotel"
        self.run.scenario_manifest = {
            "schema_version": 1, "scenario_code": "first_hotel", "definition_version": "7",
        }
        self.run.bootstrap_ruleset = "v3.declared_hotel.v5"
        self.run.save(update_fields=["scenario", "scenario_manifest", "bootstrap_ruleset"])
        _, arrived = self.begin_visit()
        entered = expire_visit_access(arrived.pk, arrived.access_deadline_at)
        self.run.simulation_time = arrived.access_deadline_at
        self.run.save(update_fields=["simulation_time"])
        owner = uuid4()
        generation = acquire_run_lease(self.run.pk, owner)
        try:
            restored = runtime_from_sql_snapshot(
                self.run.pk, owner_id=owner, fencing_generation=generation,
            )
            self.assertIn(
                (entered.pk, "expire_entry_permission", entered.entry_response_deadline_at),
                restored._scheduled_housekeeping,
            )
        finally:
            release_run_lease(self.run.pk, owner, generation)

    def test_definition7_every_current_guest_in_a_shared_room_must_allow_cleaning(self):
        run = _create_run(
            HotelStart("first_hotel", self.start_at, 4, 4, 1),
            HotelSettings(room_cleaning_seconds=30, seed=2131),
            scenario_definition_version="7",
        )
        guests = list(run.people.filter(role=Person.Role.GUEST).order_by("code"))
        room = guests[0].location
        guests[1].location = room
        guests[1].save(update_fields=["location"])
        housekeeper = run.people.get(job_code="housekeeper")
        housekeeper.location = run.locations.get(code="lobby")
        housekeeper.save(update_fields=["location"])
        obligation = run.v3_housekeeping_obligations.get(room=room)
        run.v3_housekeeping_obligations.exclude(pk=obligation.pk).update(
            status=V3HousekeepingObligation.Status.COMPLETED,
            completed_at=self.start_at,
        )
        visit = start_room_visit(
            claim_room_obligation(run.pk, housekeeper.pk, self.start_at).pk,
            housekeeper.pk, self.start_at,
        )
        arrived = arrive_at_room(visit.pk, visit.arrived_at)
        entry_deadline = arrived.access_deadline_at
        entered = expire_visit_access(arrived.pk, entry_deadline)
        run.simulation_time = entry_deadline
        run.save(update_fields=["simulation_time"])

        occupant_choice = freeze_guest_choice(run.pk, guests[1].pk)
        self.assertEqual(
            occupant_choice.packet["active_housekeeping_cleaning"]["phase"], "permission",
        )
        self.assertNotIn(guests[0].code, json.dumps(occupant_choice.packet))
        allow_option = next(
            item for item in occupant_choice.packet["options"]
            if item["id"] == f"housekeeping-allow:{visit.pk}"
        )
        occupant_choice.status = V3ChoiceRequest.Status.ANSWERED
        occupant_choice.answer = {"answer": {"option_id": allow_option["id"]}}
        occupant_choice.save(update_fields=["status", "answer"])
        apply_guest_choice(occupant_choice.pk)
        waiting = V3HousekeepingVisit.objects.get(pk=visit.pk)

        self.assertEqual(waiting.status, V3HousekeepingVisit.Status.ENTRY_PERMISSION_PENDING)
        self.assertEqual(waiting.entry_responses.get(occupant=guests[1]).status,
                         V3HousekeepingEntryResponse.Status.ALLOWED)
        cleaning = respond_to_entry_permission(
            entered.pk, guests[0].pk, "allow_cleaning", entry_deadline,
        )
        from world.v3.housekeeping import active_housekeeping_visit_for_occupant
        self.assertEqual(
            active_housekeeping_visit_for_occupant(run, guests[1]).pk, cleaning.pk,
        )

        self.assertEqual(cleaning.status, V3HousekeepingVisit.Status.CLEANING)
        self.assertEqual(cleaning.cleaning_started_at, entry_deadline)

    def test_definition7_unanswered_in_room_permission_sends_housekeeper_out(self):
        self.run.scenario = "first_hotel"
        self.run.scenario_manifest = {
            "schema_version": 1, "scenario_code": "first_hotel", "definition_version": "7",
        }
        self.run.bootstrap_ruleset = "v3.declared_hotel.v5"
        self.run.save(update_fields=["scenario", "scenario_manifest", "bootstrap_ruleset"])
        _, arrived = self.begin_visit()
        first_deadline = arrived.access_deadline_at
        entered = expire_visit_access(arrived.pk, first_deadline)
        second_deadline = entered.entry_response_deadline_at
        self.run.simulation_time = second_deadline
        self.run.save(update_fields=["simulation_time"])

        exiting = expire_entry_permission(entered.pk, second_deadline)

        self.assertEqual(exiting.status, V3HousekeepingVisit.Status.EXITING)
        self.assertIsNone(exiting.cleaning_due_at)
        self.assertEqual(exiting.entry_responses.get(occupant=self.guest).status,
                         V3HousekeepingEntryResponse.Status.EXPIRED)
        with self.assertRaisesMessage(HousekeepingRuleError, "in-room permission expires"):
            expire_entry_permission(exiting.pk, second_deadline)
        finished = finish_housekeeper_exit(exiting.pk, exiting.exit_due_at)
        self.assertEqual(finished.status, V3HousekeepingVisit.Status.STOPPED)
        self.assertEqual(eligible_room_obligations(
            self.run.pk, self.housekeeper.pk, second_deadline,
        ), [])
        self.assertFalse(self.run.events.filter(
            kind="v3.housekeeping.cleaning_started", payload__visit_id=finished.pk,
        ).exists())

    def test_definition7_empty_room_after_second_window_can_be_cleaned(self):
        self.run.scenario = "first_hotel"
        self.run.scenario_manifest = {
            "schema_version": 1, "scenario_code": "first_hotel", "definition_version": "7",
        }
        self.run.bootstrap_ruleset = "v3.declared_hotel.v5"
        self.run.save(update_fields=["scenario", "scenario_manifest", "bootstrap_ruleset"])
        _, arrived = self.begin_visit()
        entered = expire_visit_access(arrived.pk, arrived.access_deadline_at)
        deadline = entered.entry_response_deadline_at
        self.guest.location = self.run.locations.get(code="lobby")
        self.guest.save(update_fields=["location"])
        self.run.simulation_time = deadline
        self.run.save(update_fields=["simulation_time"])

        cleaning = expire_entry_permission(entered.pk, deadline)

        self.assertEqual(cleaning.status, V3HousekeepingVisit.Status.CLEANING)
        self.assertEqual(cleaning.cleaning_started_at, deadline)
        event = self.run.events.get(
            kind="v3.housekeeping.cleaning_started", payload__visit_id=cleaning.pk,
        )
        self.assertTrue(event.payload["room_empty_at_start"])

    def test_definition7_post_entry_deadline_settles_after_worker_reconstruction(self):
        from world.v3.worker import advance_one

        run = _create_run(
            HotelStart("first_hotel", self.start_at, 1, 4, 1),
            HotelSettings(room_cleaning_seconds=30, seed=2142),
            scenario_definition_version="7",
        )
        housekeeper = run.people.get(job_code="housekeeper")
        guest = run.people.get(role=Person.Role.GUEST)
        housekeeper.location = run.locations.get(code="lobby")
        housekeeper.save(update_fields=["location"])
        obligation = run.v3_housekeeping_obligations.get()
        visit = start_room_visit(
            claim_room_obligation(run.pk, housekeeper.pk, run.simulation_time).pk,
            housekeeper.pk, run.simulation_time,
        )

        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        runtime = None
        results = []
        permission_deadline = None
        try:
            for step in range(3):
                command, _ = submit_run_command(
                    run.pk,
                    idempotency_key=f"def7-post-entry-timeout-boundary-{step}",
                    kind=RunCommand.Kind.ADVANCE,
                )
                self.assertEqual(
                    claim_next_run_command(run.pk, owner, generation).pk, command.pk,
                )
                runtime, result = advance_one(
                    Run.objects.get(pk=run.pk), runtime=runtime,
                    owner_id=owner, fencing_generation=generation,
                    command_id=command.pk,
                )
                results.append(result)
                command.refresh_from_db()
                self.assertEqual(command.status, RunCommand.Status.COMPLETE)
                if step == 1:
                    visit.refresh_from_db()
                    permission_deadline = visit.entry_response_deadline_at
                    guest.location = run.locations.get(code="lobby")
                    guest.save(update_fields=["location"])
                    runtime = None
        finally:
            release_run_lease(run.pk, owner, generation)

        visit.refresh_from_db()
        guest.refresh_from_db()
        obligation.refresh_from_db()
        run.refresh_from_db()
        self.assertEqual(run.simulation_time, permission_deadline)
        self.assertEqual(visit.status, V3HousekeepingVisit.Status.CLEANING)
        self.assertEqual(visit.cleaning_started_at, permission_deadline)
        self.assertEqual(visit.entry_responses.get(occupant=guest).status,
                         V3HousekeepingEntryResponse.Status.DEPARTED)
        self.assertEqual(obligation.status, V3HousekeepingObligation.Status.CLEANING)
        self.assertEqual(results[-1]["settled_housekeeping"], [{
            "visit_id": visit.pk,
            "phase": "expire_entry_permission",
            "status": V3HousekeepingVisit.Status.CLEANING,
        }])
        self.assertEqual(run.events.filter(
            kind="v3.housekeeping.cleaning_started", payload__visit_id=visit.pk,
        ).count(), 1)

    def test_definition7_guest_can_ask_housekeeper_to_leave_before_cleaning(self):
        self.run.scenario = "first_hotel"
        self.run.scenario_manifest = {
            "schema_version": 1, "scenario_code": "first_hotel", "definition_version": "7",
        }
        self.run.bootstrap_ruleset = "v3.declared_hotel.v5"
        self.run.save(update_fields=["scenario", "scenario_manifest", "bootstrap_ruleset"])
        _, arrived = self.begin_visit()
        entered = expire_visit_access(arrived.pk, arrived.access_deadline_at)
        at = arrived.access_deadline_at + 1
        self.run.simulation_time = at
        self.run.save(update_fields=["simulation_time"])

        exiting = respond_to_entry_permission(
            entered.pk, self.guest.pk, "ask_to_leave", at,
        )

        self.assertEqual(exiting.status, V3HousekeepingVisit.Status.EXITING)
        self.assertEqual(exiting.entry_responses.get(occupant=self.guest).status,
                         V3HousekeepingEntryResponse.Status.ASKED_TO_LEAVE)
        self.assertFalse(self.run.events.filter(kind__in=(
            "v3.housekeeping.access_prompt_delivered",
            "v3.housekeeping.access_responded",
            "v3.housekeeping.key_entry_observed",
            "v3.housekeeping.entry_permission_responded",
            "v3.housekeeping.cleaning_started_observed",
        )).exists())
        housekeeper_history = self.client.get(reverse("history:person-history", args=[
            self.run.pk, self.housekeeper.code, "events",
        ]), {"limit": 100})
        self.assertEqual(housekeeper_history.status_code, 200)
        self.assertNotIn("v3.housekeeping.entry_permission_responded",
                         str(housekeeper_history.json()["records"]))
        self.assertFalse(self.run.events.filter(
            kind="v3.housekeeping.entry_permission_responded",
        ).exists())
        self.assertIsNone(exiting.cleaning_due_at)
        exit_at = exiting.exit_due_at
        finished = finish_housekeeper_exit(exiting.pk, exit_at)
        self.assertEqual(finished.status, V3HousekeepingVisit.Status.STOPPED)

    def test_definition7_dnd_after_key_entry_exits_without_cleaning_and_reconsiders_later(self):
        self.run.scenario = "first_hotel"
        self.run.scenario_manifest = {
            "schema_version": 1, "scenario_code": "first_hotel", "definition_version": "7",
        }
        self.run.bootstrap_ruleset = "v3.declared_hotel.v5"
        self.run.save(update_fields=["scenario", "scenario_manifest", "bootstrap_ruleset"])
        _, arrived = self.begin_visit()
        entered = expire_visit_access(arrived.pk, arrived.access_deadline_at)
        at = arrived.access_deadline_at + 1
        self.run.simulation_time = at
        self.run.save(update_fields=["simulation_time"])
        self.guest.v3_room_assignment.do_not_disturb = True
        self.guest.v3_room_assignment.save(update_fields=["do_not_disturb"])
        from world.v3.events import append_event
        sleep_event = append_event(
            self.run, "v3.sleep.started", at=at, person_id=self.guest.pk,
            actors=(self.guest.code,), location_id=self.obligation.room_id,
            payload={"test": "dnd-enablement"},
        )

        exit_key_entry_for_dnd(
            entered.pk, at, causal_event_sequence=sleep_event.sequence,
        )
        exiting = V3HousekeepingVisit.objects.get(pk=entered.pk)
        self.assertEqual(exiting.status, V3HousekeepingVisit.Status.DND_EXITING)
        self.assertIsNone(exiting.cleaning_due_at)
        exit_at = exiting.exit_due_at
        finished = finish_housekeeper_exit(exiting.pk, exit_at)
        self.assertEqual(finished.status, V3HousekeepingVisit.Status.DND_BLOCKED)
        self.assertEqual(eligible_room_obligations(
            self.run.pk, self.housekeeper.pk, exit_at,
        ), [])

        self.guest.v3_room_assignment.do_not_disturb = False
        self.guest.v3_room_assignment.save(update_fields=["do_not_disturb"])
        self.assertEqual(
            [item.pk for item in eligible_room_obligations(
                self.run.pk, self.housekeeper.pk, exit_at,
            )],
            [self.obligation.pk],
        )

    def test_definition7_refusal_in_shared_room_blocks_key_entry(self):
        run = _create_run(
            HotelStart("first_hotel", self.start_at, 4, 4, 1),
            HotelSettings(room_cleaning_seconds=30, seed=2130),
            scenario_definition_version="7",
        )
        guests = list(run.people.filter(role=Person.Role.GUEST).order_by("code")[:2])
        room = guests[0].location
        guests[1].location = room
        guests[1].save(update_fields=["location"])
        housekeeper = run.people.get(job_code="housekeeper")
        housekeeper.location = run.locations.get(code="lobby")
        housekeeper.save(update_fields=["location"])
        obligation = run.v3_housekeeping_obligations.get(room=room)
        run.v3_housekeeping_obligations.exclude(pk=obligation.pk).update(
            status=V3HousekeepingObligation.Status.COMPLETED,
            completed_at=self.start_at,
        )
        visit = start_room_visit(
            claim_room_obligation(run.pk, housekeeper.pk, self.start_at).pk,
            housekeeper.pk, self.start_at,
        )
        arrived = arrive_at_room(visit.pk, visit.arrived_at)

        refused = respond_to_visit(arrived.pk, guests[0].pk, "refuse", arrived.arrived_at + 1)

        self.assertEqual(refused.status, V3HousekeepingVisit.Status.REFUSED)
        self.assertEqual(refused.consents.get(occupant=guests[1]).status,
                         V3HousekeepingConsent.Status.PENDING)
        self.assertFalse(run.events.filter(
            kind="v3.housekeeping.work_key_used", payload__visit_id=visit.pk,
        ).exists())
        self.assertEqual(obligation.status, V3HousekeepingObligation.Status.AVAILABLE)
        self.assertEqual(
            eligible_room_obligations(run.pk, housekeeper.pk, arrived.arrived_at), [],
        )

    def test_definition7_partial_shared_room_consent_does_not_use_the_key(self):
        run = _create_run(
            HotelStart("first_hotel", self.start_at, 4, 4, 1),
            HotelSettings(room_cleaning_seconds=30, seed=2132),
            scenario_definition_version="7",
        )
        guests = list(run.people.filter(role=Person.Role.GUEST).order_by("code"))
        room = guests[0].location
        guests[1].location = room
        guests[1].save(update_fields=["location"])
        housekeeper = run.people.get(job_code="housekeeper")
        housekeeper.location = run.locations.get(code="lobby")
        housekeeper.save(update_fields=["location"])
        obligation = run.v3_housekeeping_obligations.get(room=room)
        run.v3_housekeeping_obligations.exclude(pk=obligation.pk).update(
            status=V3HousekeepingObligation.Status.COMPLETED,
            completed_at=self.start_at,
        )
        visit = start_room_visit(
            claim_room_obligation(run.pk, housekeeper.pk, self.start_at).pk,
            housekeeper.pk, self.start_at,
        )
        arrived = arrive_at_room(visit.pk, visit.arrived_at)
        respond_to_visit(arrived.pk, guests[0].pk, "allow", arrived.arrived_at + 1)

        expired = expire_visit_access(arrived.pk, arrived.access_deadline_at)

        self.assertEqual(expired.status, V3HousekeepingVisit.Status.EXPIRED)
        self.assertFalse(run.events.filter(
            kind="v3.housekeeping.work_key_used", payload__visit_id=visit.pk,
        ).exists())
        self.assertFalse(expired.entry_responses.exists())
        self.assertEqual(V3HousekeepingObligation.objects.get(pk=obligation.pk).status,
                         V3HousekeepingObligation.Status.AVAILABLE)

    def test_definition6_unanswered_timeout_keeps_the_saved_expiration_behavior(self):
        self.run.scenario = "first_hotel"
        self.run.scenario_manifest = {
            "schema_version": 1, "scenario_code": "first_hotel", "definition_version": "6",
        }
        self.run.bootstrap_ruleset = "v3.declared_hotel.v4"
        self.run.save(update_fields=["scenario", "scenario_manifest", "bootstrap_ruleset"])
        _, arrived = self.begin_visit()

        expired = expire_visit_access(arrived.pk, arrived.access_deadline_at)

        self.assertEqual(expired.status, V3HousekeepingVisit.Status.EXPIRED)
        self.assertFalse(self.run.events.filter(
            kind="v3.housekeeping.work_key_used", payload__visit_id=expired.pk,
        ).exists())
        self.assertFalse(expired.entry_responses.exists())

    def test_sleeping_guest_dnd_blocks_arrival_without_consent_request(self):
        claimed = claim_room_obligation(self.run.pk, self.housekeeper.pk, self.start_at)
        visit = start_room_visit(claimed.pk, self.housekeeper.pk, self.start_at)
        self.guest.v3_room_assignment.do_not_disturb = True
        self.guest.v3_room_assignment.save(update_fields=["do_not_disturb"])
        arrived = arrive_at_room(visit.pk, visit.arrived_at)

        self.assertEqual(arrived.status, V3HousekeepingVisit.Status.DND_BLOCKED)
        self.assertFalse(arrived.consents.exists())
        self.assertEqual(visit.housekeeper.location.code, "lobby")
        self.obligation.refresh_from_db()
        self.assertEqual(self.obligation.status, V3HousekeepingObligation.Status.AVAILABLE)
        self.assertEqual(
            eligible_room_obligations(self.run.pk, self.housekeeper.pk, visit.arrived_at), [],
        )
        self.guest.v3_room_assignment.do_not_disturb = False
        self.guest.v3_room_assignment.save(update_fields=["do_not_disturb"])
        self.assertEqual(
            [row.pk for row in eligible_room_obligations(
                self.run.pk, self.housekeeper.pk, visit.arrived_at,
            )],
            [self.obligation.pk],
        )

    def test_housekeeper_records_dnd_room_not_done_then_moves_to_another_due_room(self):
        run = create_run(
            HotelStart("housekeeping-dnd-rotation", self.start_at, 2, 4, 1),
            HotelSettings(seed=213),
        )
        housekeeper = run.people.get(job_code="housekeeper")
        housekeeper.location = run.locations.get(code="lobby")
        housekeeper.save(update_fields=["location"])
        sleeping_guest = run.people.get(code="guest-001")
        sleeping_guest.v3_room_assignment.do_not_disturb = True
        sleeping_guest.v3_room_assignment.save(update_fields=["do_not_disturb"])

        eligible = eligible_room_obligations(run.pk, housekeeper.pk, self.start_at)
        self.assertEqual([task.room.code for task in eligible], ["room-001", "room-002"])
        claimed = claim_room_obligation(run.pk, housekeeper.pk, self.start_at)
        visit = start_room_visit(claimed.pk, housekeeper.pk, self.start_at)
        blocked = arrive_at_room(visit.pk, visit.arrived_at)
        self.assertEqual(blocked.status, V3HousekeepingVisit.Status.DND_BLOCKED)
        self.assertFalse(blocked.consents.exists())
        blocked_event = WorldEvent.objects.get(
            run=run, kind="v3.housekeeping.dnd_blocked",
        )
        self.assertFalse(blocked_event.payload["knock_attempted"])
        self.assertEqual(blocked_event.payload["work_outcome"], "not_done_dnd")
        self.assertEqual(
            [task.room.code for task in eligible_room_obligations(
                run.pk, housekeeper.pk, blocked.arrived_at,
            )],
            ["room-002"],
        )
        next_claim = claim_room_obligation(run.pk, housekeeper.pk, blocked.arrived_at)
        next_visit = start_room_visit(next_claim.pk, housekeeper.pk, blocked.arrived_at)
        self.assertEqual(next_visit.obligation.room.code, "room-002")

    def test_housekeeper_history_records_dnd_outcome_without_claiming_cleaning(self):
        from world.v3.choices import apply_housekeeper_choice, freeze_housekeeper_choice
        from world.v3.presentation import _recent_history

        choice = freeze_housekeeper_choice(self.run.pk, self.housekeeper.pk)
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": "accept-v3-room-cleaning"}}
        choice.save(update_fields=["status", "answer"])
        _, visit, _ = apply_housekeeper_choice(choice.pk)

        self.guest.v3_room_assignment.do_not_disturb = True
        self.guest.v3_room_assignment.save(update_fields=["do_not_disturb"])
        blocked = arrive_at_room(visit.pk, visit.arrived_at)
        self.assertEqual(blocked.status, V3HousekeepingVisit.Status.DND_BLOCKED)
        blocked.obligation.refresh_from_db()
        self.assertEqual(blocked.obligation.status, V3HousekeepingObligation.Status.AVAILABLE)

        self.guest.v3_room_assignment.do_not_disturb = False
        self.guest.v3_room_assignment.save(update_fields=["do_not_disturb"])
        next_choice = freeze_housekeeper_choice(self.run.pk, self.housekeeper.pk)

        history = _recent_history(next_choice)
        self.assertEqual(len(history), 1)
        self.assertEqual(
            history[0].outcome,
            "You found a Do Not Disturb sign and moved on without knocking.",
        )

    def test_housekeeper_history_records_completed_cleaning_as_work_done(self):
        from world.v3.choices import apply_housekeeper_choice, freeze_housekeeper_choice
        from world.v3.presentation import _recent_history

        run = create_run(
            HotelStart("housekeeper-completed-history", self.start_at, 2, 4, 1),
            HotelSettings(room_cleaning_seconds=30, seed=2121),
        )
        housekeeper = run.people.get(job_code="housekeeper")
        housekeeper.location = run.locations.get(code="lobby")
        housekeeper.save(update_fields=["location"])
        guest = run.people.get(code="guest-001")
        choice = freeze_housekeeper_choice(run.pk, housekeeper.pk)
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": "accept-v3-room-cleaning"}}
        choice.save(update_fields=["status", "answer"])
        _, visit, _ = apply_housekeeper_choice(choice.pk)
        arrived = arrive_at_room(visit.pk, visit.arrived_at)
        consented = respond_to_visit(arrived.pk, guest.pk, "allow", arrived.arrived_at)
        complete_cleaning(consented.pk, consented.cleaning_due_at)
        cleaning_started = run.events.get(
            kind="v3.housekeeping.cleaning_started", payload__visit_id=consented.pk,
        )
        cleaning_completed = run.events.get(
            kind="v3.housekeeping.cleaning_completed", payload__visit_id=consented.pk,
        )
        self.assertEqual(cleaning_completed.causal_event_sequence, cleaning_started.sequence)

        next_choice = freeze_housekeeper_choice(run.pk, housekeeper.pk)

        history = _recent_history(next_choice)
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0].outcome, "You finished cleaning the assigned guest room.")

    def test_fenced_worker_runs_visit_consent_and_cleaning_on_one_retained_environment(self):
        worker = RunRuntimeWorker(self.run.pk, heartbeat_seconds=60)
        try:
            start = self.client.post(
                reverse("runs:resolve", args=[self.run.pk]),
                data="{}", content_type="application/json",
                HTTP_IDEMPOTENCY_KEY="v3-housekeeper-d1-choice",
            )
            self.assertEqual(start.status_code, 202, start.json())
            self.assertTrue(worker.run_once())
            visit = V3HousekeepingVisit.objects.get(run=self.run)
            accepted_choice = V3ChoiceRequest.objects.get(
                run=self.run, person=self.housekeeper, status=V3ChoiceRequest.Status.APPLIED,
            )
            self.assertEqual(accepted_choice.answer["answer"]["option_id"],
                             "accept-v3-room-cleaning")
            environment = worker.runtime.env
            first = self.client.post(
                reverse("runs:advance", args=[self.run.pk]), data="{}",
                content_type="application/json", HTTP_IDEMPOTENCY_KEY="v3-housekeeping-arrival",
            )
            self.assertEqual(first.status_code, 202, first.json())
            self.assertTrue(worker.run_once())
            visit.refresh_from_db()
            self.assertEqual(visit.status, V3HousekeepingVisit.Status.ACCESS_PENDING)
            self.assertEqual(visit.run.simulation_time, visit.arrived_at)
            guest_view = self.client.get(reverse("people:detail", args=[
                self.run.pk, self.guest.code,
            ])).json()
            self.assertEqual(guest_view["room_visit"]["role"], "occupant")
            self.assertEqual(guest_view["room_visit"]["response"], "pending")
            self.assertEqual(guest_view["room_visit"]["visit_id"], visit.pk)

            consent = self.client.post(
                reverse("runs:resolve", args=[self.run.pk]),
                data=json.dumps({"action": "housekeeping_consent", "visit_id": visit.pk,
                                 "person_id": self.guest.pk, "response": "allow"}),
                content_type="application/json", HTTP_IDEMPOTENCY_KEY="v3-housekeeping-consent",
            )
            self.assertEqual(consent.status_code, 202, consent.json())
            self.assertTrue(worker.run_once())
            cleaner_response = self.client.post(
                reverse("runs:resolve", args=[self.run.pk]), data="{}",
                content_type="application/json", HTTP_IDEMPOTENCY_KEY="v3-housekeeping-continue",
            )
            self.assertEqual(cleaner_response.status_code, 202, cleaner_response.json())
            self.assertTrue(worker.run_once())
            response_choice = V3ChoiceRequest.objects.get(
                run=self.run, person=self.guest, status=V3ChoiceRequest.Status.APPLIED,
                packet__active_housekeeping_cleaning__visit_id=visit.pk,
            )
            self.assertEqual(response_choice.answer["answer"]["option_id"],
                             f"housekeeping-continue:{visit.pk}")
            second = self.client.post(
                reverse("runs:advance", args=[self.run.pk]), data="{}",
                content_type="application/json", HTTP_IDEMPOTENCY_KEY="v3-housekeeping-complete",
            )
            self.assertEqual(second.status_code, 202, second.json())
            self.assertTrue(worker.run_once())
            retained = worker.runtime.env is environment and not worker.runtime.invalidated
        finally:
            worker.close()

        visit.refresh_from_db()
        self.obligation.refresh_from_db()
        self.run.refresh_from_db()
        self.assertEqual(visit.status, V3HousekeepingVisit.Status.COMPLETED,
                         f"status={visit.status} run_time={self.run.simulation_time} "
                         f"arrived={visit.arrived_at} clean_due={visit.cleaning_due_at}")
        self.assertEqual(self.obligation.status, V3HousekeepingObligation.Status.COMPLETED)
        self.assertEqual(self.run.simulation_time, visit.cleaning_due_at)
        work_events = list(self.run.events.filter(person=self.housekeeper).order_by("sequence"))
        access_request = self.run.events.get(
            kind="v3.housekeeping.access_requested", payload__visit_id=visit.pk,
        )
        self.assertFalse(self.run.events.filter(
            kind="v3.housekeeping.access_responded", payload__visit_id=visit.pk,
        ).exists())
        cleaning_started = self.run.events.get(
            person=self.housekeeper, kind="v3.housekeeping.cleaning_started",
            payload__visit_id=visit.pk,
        )
        self.assertEqual(cleaning_started.causal_event_sequence, access_request.sequence)
        self.assertEqual(work_events[0].payload["choice_request_id"], accepted_choice.pk)
        self.assertEqual(
            [event.kind for event in work_events],
            ["v3.housekeeping.work_accepted", "v3.housekeeping.access_requested",
             "v3.housekeeping.cleaning_started", "v3.housekeeping.cleaning_completed"],
        )
        self.assertEqual(work_events[1].causal_event_sequence, work_events[0].sequence)
        guest_continue = self.run.events.get(
            person=self.guest,
            kind="v3.housekeeping.guest_allowed_cleaning_to_continue",
            payload__visit_id=visit.pk,
        )
        self.assertEqual(guest_continue.causal_event_sequence, cleaning_started.sequence)
        self.assertEqual(work_events[-1].causal_event_sequence, guest_continue.sequence)
        self.assertEqual(work_events[-1].payload["choice_request_id"], response_choice.pk)
        self.assertTrue(retained)

    def test_housekeeper_chooses_category_then_engine_selects_most_overdue_room(self):
        run = create_run(
            HotelStart("housekeeping-category-selection", self.start_at, 2, 4, 1),
            HotelSettings(room_cleaning_seconds=30, seed=213),
        )
        run.provider = "scripted"
        run.save(update_fields=["provider"])
        run.people.filter(role=Person.Role.GUEST).update(hunger=0)
        housekeeper = run.people.get(job_code="housekeeper")
        housekeeper.location = run.locations.get(code="lobby")
        housekeeper.save(update_fields=["location"])
        expected = run.v3_housekeeping_obligations.get(
            room__v3_guest_assignments__person__code="guest-002",
        )
        expected.due_at = run.simulation_time - 120
        expected.save(update_fields=["due_at"])
        worker = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        try:
            accepted = self.client.post(
                reverse("runs:resolve", args=[run.pk]), data="{}",
                content_type="application/json", HTTP_IDEMPOTENCY_KEY="housekeeping-category-choice",
            )
            self.assertEqual(accepted.status_code, 202, accepted.json())
            self.assertTrue(worker.run_once())
            choice = V3ChoiceRequest.objects.get(run=run, person=housekeeper)
            visit = V3HousekeepingVisit.objects.get(run=run)
            self.assertEqual(choice.answer["answer"]["option_id"], "accept-v3-room-cleaning")
            self.assertEqual(visit.obligation_id, expected.pk)
        finally:
            worker.close()

    def test_guest_stop_keeps_cleaner_in_room_until_timed_exit_then_releases_obligation(self):
        worker = RunRuntimeWorker(self.run.pk, heartbeat_seconds=60)
        try:
            start = self.client.post(
                reverse("runs:resolve", args=[self.run.pk]), data="{}",
                content_type="application/json", HTTP_IDEMPOTENCY_KEY="housekeeping-stop-start",
            )
            self.assertEqual(start.status_code, 202, start.json())
            self.assertTrue(worker.run_once())
            visit = V3HousekeepingVisit.objects.get(run=self.run)
            arrival = self.client.post(
                reverse("runs:advance", args=[self.run.pk]), data="{}",
                content_type="application/json", HTTP_IDEMPOTENCY_KEY="housekeeping-stop-arrival",
            )
            self.assertEqual(arrival.status_code, 202, arrival.json())
            self.assertTrue(worker.run_once())

            consent = self.client.post(
                reverse("runs:resolve", args=[self.run.pk]),
                data=json.dumps({"action": "housekeeping_consent", "visit_id": visit.pk,
                                 "person_id": self.guest.pk, "response": "allow"}),
                content_type="application/json", HTTP_IDEMPOTENCY_KEY="housekeeping-stop-consent",
            )
            self.assertEqual(consent.status_code, 202, consent.json())
            self.assertTrue(worker.run_once())
            visit.refresh_from_db()
            self.housekeeper.refresh_from_db()
            self.assertEqual(visit.status, V3HousekeepingVisit.Status.CLEANING)
            self.assertEqual(self.housekeeper.location_id, visit.obligation.room_id)

            bypass = self.client.post(
                reverse("runs:resolve", args=[self.run.pk]),
                data=json.dumps({"action": "housekeeping_stop", "visit_id": visit.pk,
                                 "person_id": self.guest.pk}),
                content_type="application/json", HTTP_IDEMPOTENCY_KEY="housekeeping-stop-bypass",
            )
            self.assertEqual(bypass.status_code, 409, bypass.json())
            self.assertEqual(bypass.json()["error"], "person_choice_required")
            self.assertFalse(RunCommand.objects.filter(
                run=self.run, idempotency_key="housekeeping-stop-bypass",
            ).exists())
            self.assertTrue(next_choice_available(self.run))
            stop = self.client.post(
                reverse("runs:resolve", args=[self.run.pk]), data="{}",
                content_type="application/json", HTTP_IDEMPOTENCY_KEY="housekeeping-stop-request",
            )
            self.assertEqual(stop.status_code, 202, stop.json())
            class StopChoiceProvider:
                def choose(self, packet):
                    return ChoiceAnswer(
                        request_id=packet.request_id,
                        option_id=f"housekeeping-stop:{visit.pk}", provider="scripted",
                    ), {"provider": "scripted"}

            with patch("world.v3.choices.provider_for", return_value=StopChoiceProvider()):
                self.assertTrue(worker.run_once())
            choice = V3ChoiceRequest.objects.get(run=self.run, person=self.guest)
            self.assertEqual(
                {option["id"] for option in choice.packet["options"]},
                {f"housekeeping-stop:{visit.pk}", f"housekeeping-continue:{visit.pk}"},
            )
            self.assertEqual(choice.answer["answer"]["option_id"],
                             f"housekeeping-stop:{visit.pk}")
            visit.refresh_from_db()
            self.housekeeper.refresh_from_db()
            exit_due = visit.exit_due_at
            first_generation = worker.generation
            self.assertEqual(visit.status, V3HousekeepingVisit.Status.EXITING)
            self.assertGreater(exit_due, self.run.simulation_time)
            self.assertEqual(self.housekeeper.location_id, visit.obligation.room_id)
            guest_view = self.client.get(reverse("people:detail", args=[
                self.run.pk, self.guest.code,
            ])).json()
            self.assertEqual(guest_view["room_visit"]["status"],
                             V3HousekeepingVisit.Status.EXITING)
            self.assertEqual(guest_view["room_visit"]["response"],
                             V3HousekeepingVisit.Status.EXITING)
            worker.close()
            worker = RunRuntimeWorker(self.run.pk, heartbeat_seconds=60)
            self.assertGreater(worker.generation, first_generation)

            depart = self.client.post(
                reverse("runs:advance", args=[self.run.pk]), data="{}",
                content_type="application/json", HTTP_IDEMPOTENCY_KEY="housekeeping-stop-exit",
            )
            self.assertEqual(depart.status_code, 202, depart.json())
            self.assertTrue(worker.run_once())
            visit.refresh_from_db()
            self.housekeeper.refresh_from_db()
            self.obligation.refresh_from_db()
            self.run.refresh_from_db()
            self.assertEqual(self.run.simulation_time, exit_due)
            self.assertEqual(visit.status, V3HousekeepingVisit.Status.STOPPED)
            self.assertEqual(self.housekeeper.location.code, "lobby")
            self.assertEqual(self.obligation.status, V3HousekeepingObligation.Status.AVAILABLE)
            stop_event = self.run.events.get(
                person=self.guest, kind="v3.housekeeping.cleaner_stop_requested",
            )
            self.assertEqual(stop_event.payload["choice_request_id"], choice.pk)
            cleaning_started = self.run.events.get(
                kind="v3.housekeeping.cleaning_started", payload__visit_id=visit.pk,
            )
            self.assertEqual(stop_event.causal_event_sequence, cleaning_started.sequence)
            housekeeper_events = list(
                self.run.events.filter(person=self.housekeeper).order_by("sequence")
            )
            self.assertEqual(housekeeper_events[-1].kind,
                             "v3.housekeeping.cleaner_exited_after_stop")
            self.assertEqual(
                housekeeper_events[-1].causal_event_sequence,
                stop_event.sequence,
            )
            self.assertEqual(housekeeper_events[-1].payload["choice_request_id"], choice.pk)
            self.assertTrue(worker.runtime is not None and not worker.runtime.invalidated)
        finally:
            worker.close()

    def test_guest_can_let_active_cleaning_continue_without_repeated_stop_prompt(self):
        from world.v3.choices import next_choice_available
        from world.v3.housekeeping import active_cleaning_visit_for_occupant, start_room_visit
        from world.v3.housekeeping import complete_cleaning

        self.guest.fatigue = self.guest.fatigue_tolerance
        self.guest.save(update_fields=["fatigue"])
        claimed = claim_room_obligation(
            self.run.pk, self.housekeeper.pk, self.run.simulation_time,
        )
        visit = start_room_visit(claimed.pk, self.housekeeper.pk, self.run.simulation_time)
        visit = arrive_at_room(visit.pk, visit.arrived_at)
        self.run.simulation_time = visit.arrived_at
        self.run.save(update_fields=["simulation_time"])
        visit = respond_to_visit(visit.pk, self.guest.pk, "allow", visit.arrived_at)
        self.assertEqual(visit.status, V3HousekeepingVisit.Status.CLEANING)
        self.assertEqual(active_cleaning_visit_for_occupant(self.run, self.guest).pk, visit.pk)

        choice = freeze_guest_choice(self.run.pk, self.guest.pk)
        option_ids = {option["id"] for option in choice.packet["options"]}
        self.assertEqual(
            option_ids,
            {f"housekeeping-stop:{visit.pk}", f"housekeeping-continue:{visit.pk}"},
        )
        legacy_packet = dict(choice.packet, contract_version=48)
        legacy_context = dict(legacy_packet["active_housekeeping_cleaning"])
        legacy_context.pop("phase")
        legacy_context.pop("response_deadline_at")
        legacy_packet["active_housekeeping_cleaning"] = legacy_context
        self.assertEqual(DecisionPacket.model_validate(legacy_packet).contract_version, 48)
        self.assertFalse(any(option_id.startswith("sleep:") for option_id in option_ids))
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {
            "option_id": f"housekeeping-continue:{visit.pk}",
            "request_id": choice.packet["request_id"],
            "provider": "scripted",
        }}
        choice.save(update_fields=["status", "answer"])

        applied, order, _ = apply_guest_choice(choice.pk)

        visit.refresh_from_db()
        self.assertEqual(applied.status, V3ChoiceRequest.Status.APPLIED)
        self.assertIsNone(order)
        self.assertEqual(visit.status, V3HousekeepingVisit.Status.CLEANING)
        self.assertIsNone(active_cleaning_visit_for_occupant(self.run, self.guest))
        self.assertFalse(next_choice_available(Run.objects.get(pk=self.run.pk)))
        with self.assertRaisesMessage(DecisionError, "Guest has no current restaurant journey choice"):
            freeze_guest_choice(self.run.pk, self.guest.pk)
        self.run.simulation_time = visit.cleaning_due_at
        self.run.save(update_fields=["simulation_time"])
        complete_cleaning(visit.pk, visit.cleaning_due_at)
        cleaning_started = self.run.events.get(
            kind="v3.housekeeping.cleaning_started", payload__visit_id=visit.pk,
        )
        completion = self.run.events.get(
            kind="v3.housekeeping.cleaning_completed", payload__visit_id=visit.pk,
        )
        self.assertTrue(next_choice_available(Run.objects.get(pk=self.run.pk)))
        sleep_choice = freeze_guest_choice(self.run.pk, self.guest.pk)
        self.assertTrue(any(
            option["id"].startswith("sleep:") for option in sleep_choice.packet["options"]
        ))
        event = self.run.events.get(
            person=self.guest, kind="v3.housekeeping.guest_allowed_cleaning_to_continue",
        )
        self.assertEqual(event.payload["choice_request_id"], choice.pk)
        self.assertEqual(event.causal_event_sequence, cleaning_started.sequence)
        self.assertEqual(completion.causal_event_sequence, event.sequence)
        self.assertEqual(completion.payload["choice_request_id"], choice.pk)

    def test_replacement_owner_restores_housekeeping_arrival_timer_from_sql(self):
        first_worker = RunRuntimeWorker(self.run.pk, heartbeat_seconds=60)
        try:
            start = self.client.post(
                reverse("runs:resolve", args=[self.run.pk]), data="{}",
                content_type="application/json", HTTP_IDEMPOTENCY_KEY="housekeeping-recovery-start",
            )
            self.assertEqual(start.status_code, 202, start.json())
            self.assertTrue(first_worker.run_once())
            visit = V3HousekeepingVisit.objects.get(run=self.run)
            first_generation = first_worker.generation
        finally:
            first_worker.close()

        replacement = RunRuntimeWorker(self.run.pk, heartbeat_seconds=60)
        try:
            advance = self.client.post(
                reverse("runs:advance", args=[self.run.pk]), data="{}",
                content_type="application/json", HTTP_IDEMPOTENCY_KEY="housekeeping-recovery-arrival",
            )
            self.assertEqual(advance.status_code, 202, advance.json())
            self.assertTrue(replacement.run_once())
            restored_environment = replacement.runtime.env
        finally:
            replacement.close()

        visit.refresh_from_db()
        self.run.refresh_from_db()
        command = RunCommand.objects.get(idempotency_key="housekeeping-recovery-arrival")
        self.assertGreater(command.owner_generation, first_generation)
        self.assertEqual(visit.status, V3HousekeepingVisit.Status.ACCESS_PENDING)
        self.assertEqual(visit.run.simulation_time, visit.arrived_at)
        self.assertEqual(restored_environment.now, visit.arrived_at)

    def test_occupied_room_remains_a_visit_candidate_without_granting_entry(self):
        start_at = 8 * 3600
        run = create_run(
            HotelStart("occupied-housekeeping-test", start_at, 1, 4, 1),
            HotelSettings(seed=211),
        )
        housekeeper = run.people.get(job_code="housekeeper")
        housekeeper.location = run.locations.get(code="lobby")
        housekeeper.save(update_fields=["location"])
        guest = run.people.get(role=Person.Role.GUEST)
        assignment = guest.v3_room_assignment

        selected = select_room_obligation(run.pk, housekeeper.pk, start_at)

        self.assertEqual(selected.room_id, assignment.room_id)
        self.assertEqual(guest.location_id, assignment.room_id)
        self.assertIsNone(selected.owner_id)

    def test_room_selection_uses_overdue_then_nearest_then_stable_room_code(self):
        start_at = 8 * 3600
        run = create_run(
            HotelStart("housekeeping-priority-test", start_at, 2, 4, 1),
            HotelSettings(seed=210),
        )
        run.people.filter(role=Person.Role.GUEST).update(location=run.locations.get(code="lobby"))
        housekeeper = run.people.get(job_code="housekeeper")
        housekeeper.location = run.locations.get(code="lobby")
        housekeeper.save(update_fields=["location"])
        room_one = run.locations.get(code="room-001")
        room_two = run.locations.get(code="room-002")
        first = run.v3_housekeeping_obligations.get(room=room_one)
        second = run.v3_housekeeping_obligations.get(room=room_two)
        Connection.objects.filter(run=run, origin__code="lobby", destination=room_one).update(
            travel_seconds=100,
        )
        Connection.objects.filter(run=run, origin__code="lobby", destination=room_two).update(
            travel_seconds=10,
        )

        first.due_at = start_at - 200
        first.save(update_fields=["due_at"])
        second.due_at = start_at - 100
        second.save(update_fields=["due_at"])
        self.assertEqual(select_room_obligation(run.pk, housekeeper.pk, start_at).pk, first.pk)

        first.due_at = second.due_at
        first.save(update_fields=["due_at"])
        self.assertEqual(select_room_obligation(run.pk, housekeeper.pk, start_at).pk, second.pk)

        Connection.objects.filter(run=run, origin__code="lobby", destination=room_one).update(
            travel_seconds=10,
        )
        claimed = claim_room_obligation(run.pk, housekeeper.pk, start_at)

        self.assertEqual(claimed.pk, first.pk)
        self.assertEqual(claimed.status, V3HousekeepingObligation.Status.CLAIMED)
        self.assertEqual(claimed.owner_id, housekeeper.pk)


class V3McpResolveChoiceDispatchTests(TestCase):
    def setUp(self):
        self.run = create_run(
            HotelStart("resolve-dispatch", 8 * 3600, 1, 4, 1),
            HotelSettings(room_cleaning_seconds=30, seed=846),
        )
        self.run.provider = "scripted"
        self.run.save(update_fields=["provider"])
        Person.objects.filter(run=self.run).update(
            hunger=Decimal("0"), thirst=Decimal("0"), fatigue=Decimal("0"),
        )
        self.guest = self.run.people.get(code="guest-001")
        self.guest.location = self.run.locations.get(code="restaurant")
        self.guest.save(update_fields=["location"])
        self.order = V3RestaurantOrder.objects.create(
            run=self.run, person=self.guest, arrival_order=1,
            arrived_at=self.run.simulation_time,
            patience_deadline=self.run.simulation_time + 600,
            status=V3RestaurantOrder.Status.SEATED,
        )
        self.housekeeper = self.run.people.get(job_code="housekeeper")
        self.housekeeper.location = self.run.locations.get(code="lobby")
        self.housekeeper.save(update_fields=["location"])
        self.obligation = self.run.v3_housekeeping_obligations.get()

    def _answer_housekeeper_choice(self):
        from world.v3.choices import freeze_housekeeper_choice

        choice = freeze_housekeeper_choice(self.run.pk, self.housekeeper.pk)
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": "accept-v3-room-cleaning"}}
        choice.save(update_fields=["status", "answer"])
        return choice

    def _move_all_cooks_out_of_kitchen(self):
        staffroom = self.run.locations.get(code="staffroom")
        for cook in self.run.people.filter(job_code="cook"):
            cook.location = staffroom
            cook.save(update_fields=["location"])

    def test_generic_resolve_preserves_housekeeping_demand_while_housekeeper_sleeps(self):
        from world.v3.choices import next_choice_available

        self._move_all_cooks_out_of_kitchen()
        sleep_choice = V3ChoiceRequest.objects.create(
            run=self.run, person=self.housekeeper, source_revision=self.run.revision,
            packet={}, status=V3ChoiceRequest.Status.APPLIED,
        )
        wake_at = self.run.simulation_time + 60
        episode = V3SleepEpisode.objects.create(
            run=self.run, person=self.housekeeper, active_person=self.housekeeper,
            return_location=self.housekeeper.location, choice=sleep_choice,
            kind="natural", status=V3SleepEpisode.Status.SLEEPING,
            selected_at=self.run.simulation_time, sleep_started_at=self.run.simulation_time,
            wake_due_at=wake_at, initial_fatigue=self.housekeeper.fatigue,
            initial_fatigue_remainder=0, recovery_seconds=28_800,
            dnd_was_enabled=False, route=[],
        )

        self.assertFalse(next_choice_available(Run.objects.get(pk=self.run.pk)))
        command = self._run_generic_resolve_command("resolve-housekeeping-during-sleep")

        self.assertEqual(command.status, RunCommand.Status.FAILED)
        self.assertEqual(command.error_code, "no_eligible_housekeeper")
        self.assertEqual(episode.status, V3SleepEpisode.Status.SLEEPING)
        self.assertFalse(V3HousekeepingVisit.objects.filter(run=self.run).exists())
        self.obligation.refresh_from_db()
        self.assertEqual(self.obligation.status, V3HousekeepingObligation.Status.AVAILABLE)

        advance = submit_run_command(
            self.run.pk, idempotency_key="advance-housekeeping-after-staff-wake",
            kind=RunCommand.Kind.ADVANCE,
        )[0]
        worker = RunRuntimeWorker(self.run.pk, heartbeat_seconds=60)
        try:
            self.assertTrue(worker.run_once())
        finally:
            worker.close()
        advance.refresh_from_db()
        episode.refresh_from_db()
        self.run.refresh_from_db()
        self.assertEqual(advance.status, RunCommand.Status.COMPLETE)
        self.assertEqual(advance.result["simulation_time"], wake_at)
        self.assertEqual(advance.result["settled_sleep"], [{
            "episode_id": episode.pk,
            "status": V3SleepEpisode.Status.COMPLETE,
            "wake_due_at": wake_at,
        }])
        self.assertEqual(episode.status, V3SleepEpisode.Status.COMPLETE)
        self.assertTrue(next_choice_available(Run.objects.get(pk=self.run.pk)))

    def _run_generic_resolve_command(self, idempotency_key):
        command, created = submit_run_command(
            self.run.pk, idempotency_key=idempotency_key,
            kind=RunCommand.Kind.RESOLVE,
        )
        self.assertTrue(created)
        worker = RunRuntimeWorker(self.run.pk, heartbeat_seconds=60)
        try:
            self.assertTrue(worker.run_once())
        finally:
            worker.close()
        command.refresh_from_db()
        return command

    def test_generic_resolve_skips_ineligible_cook_for_due_housekeeping_choice(self):
        from world.v3.choices import next_choice_available

        self._move_all_cooks_out_of_kitchen()
        self._answer_housekeeper_choice()
        self.assertTrue(next_choice_available(Run.objects.get(pk=self.run.pk)))

        command = self._run_generic_resolve_command("resolve-housekeeping-with-no-cook")

        self.assertEqual(command.status, RunCommand.Status.COMPLETE)
        visit = V3HousekeepingVisit.objects.get(run=self.run)
        self.assertEqual(visit.housekeeper, self.housekeeper)
        self.assertEqual(visit.obligation, self.obligation)

    def test_generic_resolve_keeps_current_pending_cook_choice(self):
        from world.v3.choices import freeze_cook_choice, next_choice_available

        cook = self.run.people.filter(job_code="cook").order_by("code").first()
        choice = freeze_cook_choice(self.run.pk, cook.pk)
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": f"accept-v3-order-{self.order.pk}"}}
        choice.save(update_fields=["status", "answer"])
        self._answer_housekeeper_choice()
        cook.location = self.run.locations.get(code="staffroom")
        cook.save(update_fields=["location"])
        self._move_all_cooks_out_of_kitchen()
        self.assertTrue(next_choice_available(Run.objects.get(pk=self.run.pk)))

        command = self._run_generic_resolve_command("resolve-stale-cook-choice")

        self.assertEqual(command.status, RunCommand.Status.FAILED)
        self.assertEqual(command.error_code, "stale_cook_choice")
        self.assertFalse(V3HousekeepingVisit.objects.filter(run=self.run).exists())

    def test_generic_resolve_dispatches_current_frozen_cook_choice_before_housekeeping(self):
        from unittest.mock import patch

        from world.v3.choices import freeze_cook_choice, next_choice_available

        cook = self.run.people.filter(job_code="cook").order_by("code").first()
        choice = freeze_cook_choice(self.run.pk, cook.pk)
        self._answer_housekeeper_choice()
        self._move_all_cooks_out_of_kitchen()
        self.assertEqual(choice.status, V3ChoiceRequest.Status.FROZEN)
        self.assertTrue(next_choice_available(Run.objects.get(pk=self.run.pk)))

        result = {"owner": "cook"}
        with patch("world.v3.worker.resolve_cook_one", return_value=(None, result)) as resolve_cook:
            command = self._run_generic_resolve_command("resolve-frozen-cook-before-housekeeping")

        self.assertEqual(command.status, RunCommand.Status.COMPLETE)
        self.assertEqual(command.result, result)
        resolve_cook.assert_called_once()
        self.assertFalse(V3HousekeepingVisit.objects.filter(run=self.run).exists())


class V3IndependentWorkerConnectionTests(TransactionTestCase):
    def test_mcp_snapshot_projection_blocks_run_first_choice_writer(self):
        run = create_run(
            HotelStart("mcp-snapshot-concurrent-writer", 64_800, 1, 4, 1),
            HotelSettings(seed=949),
        )
        snapshot_projected = threading.Event()
        writer_attempting = threading.Event()
        writer_finished = threading.Event()
        reader_responses = []
        writer_errors = []

        from world.runs import mcp_projection
        actual_next_choice_available = mcp_projection.next_choice_available

        def pause_after_choice_check(locked_run):
            available = actual_next_choice_available(locked_run)
            snapshot_projected.set()
            if not writer_attempting.wait(10):
                raise AssertionError("independent writer did not attempt its Run lock")
            if writer_finished.wait(0.1):
                raise AssertionError("choice writer passed the locked MCP snapshot")
            return available

        def read_snapshot_from_independent_connection():
            close_old_connections()
            try:
                reader_responses.append(Client().get(reverse("runs:mcp-summary", args=[run.pk])))
            except Exception as error:
                writer_errors.append(error)
            finally:
                close_old_connections()

        def write_choice_from_independent_connection():
            close_old_connections()
            try:
                if not snapshot_projected.wait(10):
                    raise AssertionError("MCP reader did not reach its locked projection")
                writer_attempting.set()
                with transaction.atomic():
                    locked_run = Run.objects.select_for_update().get(pk=run.pk)
                    guest = locked_run.people.get(code="guest-001")
                    V3ChoiceRequest.objects.create(
                        run=locked_run, person=guest, source_revision=locked_run.revision,
                        packet={}, status=V3ChoiceRequest.Status.FROZEN,
                    )
                    locked_run.decision_state_version += 1
                    locked_run.save(update_fields=["decision_state_version"])
            except Exception as error:
                writer_errors.append(error)
            finally:
                writer_finished.set()
                close_old_connections()

        writer = threading.Thread(target=write_choice_from_independent_connection)
        with patch.object(mcp_projection, "next_choice_available", pause_after_choice_check):
            reader = threading.Thread(target=read_snapshot_from_independent_connection)
            writer.start()
            reader.start()
            reader.join(10)
            writer.join(10)

        self.assertFalse(reader.is_alive(), "MCP snapshot reader did not finish")
        self.assertFalse(writer.is_alive(), "independent choice writer did not finish")
        self.assertFalse(writer_errors, writer_errors)
        self.assertEqual(len(reader_responses), 1)
        response = reader_responses[0]
        self.assertEqual(response.status_code, 200, response.content)
        before = response.json()
        self.assertFalse(before["available_person_choice"])
        self.assertEqual(before["pending_decisions"], [])
        self.assertEqual(before["decision_state_version"], run.decision_state_version)

        after_response = Client().get(reverse("runs:mcp-summary", args=[run.pk]))
        after = after_response.json()
        self.assertTrue(after["available_person_choice"])
        self.assertEqual(after["decision_state_version"], before["decision_state_version"] + 1)

    def test_independent_choice_writer_invalidates_speculative_advance_before_commit(self):
        run = create_run(
            HotelStart("independent-commit-choice-race", 0, 2, 4, 1),
            HotelSettings(seed=948),
        )
        run.provider = "scripted"
        run.save(update_fields=["provider"])
        guests = list(run.people.filter(role=Person.Role.GUEST).order_by("code"))
        timer_guest, guest = guests
        for person in guests:
            person.fatigue = Decimal("0")
            person.hunger = Decimal("0")
            person.save(update_fields=["fatigue", "hunger"])
        timer_guest.hunger = max(
            Decimal("0"), timer_guest.hunger_tolerance - Decimal("0.1"),
        )
        timer_guest.location = run.locations.get(code="restaurant")
        timer_guest.save(update_fields=["hunger"])
        order = arrive(run.pk, timer_guest.pk, run.simulation_time, 600)
        from world.v3.hotel import cook_is_available
        cook = next(
            person for person in run.people.filter(job_code="cook").order_by("code")
            if cook_is_available(person.staff_schedule_code, run.simulation_time)
        )
        start_preparation(order.pk, cook.pk, run.simulation_time, 15)
        command, _ = submit_run_command(
            run.pk, idempotency_key="independent-commit-choice-race",
            kind=RunCommand.Kind.ADVANCE,
        )
        worker = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        writer_errors = []
        commit_started = threading.Event()
        from world.v3 import worker as v3_worker
        from world.v3.persistence import commit_preparation_boundary as actual_commit

        def commit_after_concurrent_choice(*args, **kwargs):
            commit_started.set()

            def create_choice_from_independent_connection():
                close_old_connections()
                try:
                    with transaction.atomic():
                        locked_run = Run.objects.select_for_update().get(pk=run.pk)
                        locked_guest = Person.objects.select_for_update().get(pk=guest.pk)
                        locked_guest.hunger = locked_guest.hunger_tolerance
                        locked_guest.save(update_fields=["hunger"])
                        freeze_guest_choice(locked_run.pk, locked_guest.pk)
                except Exception as error:
                    writer_errors.append(error)
                finally:
                    close_old_connections()

            writer = threading.Thread(target=create_choice_from_independent_connection)
            writer.start()
            writer.join(10)
            if writer.is_alive():
                raise AssertionError("independent choice writer did not finish")
            if writer_errors:
                raise writer_errors[0]
            return actual_commit(*args, **kwargs)

        with patch.object(v3_worker, "commit_preparation_boundary",
                          side_effect=commit_after_concurrent_choice):
            with self.assertRaises(RunRuntimeOwnershipError):
                worker.run_once()
        self.assertTrue(commit_started.is_set(), "advance did not reach its commit boundary")
        worker.close()

        replacement = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        try:
            self.assertTrue(replacement.run_once())
        finally:
            replacement.close()

        run.refresh_from_db()
        command.refresh_from_db()
        guest.refresh_from_db()
        self.assertEqual(run.simulation_time, 0)
        self.assertEqual(guest.hunger, guest.hunger_tolerance)
        self.assertEqual(V3ChoiceRequest.objects.get(run=run, person=guest).status,
                         V3ChoiceRequest.Status.FROZEN)
        self.assertEqual(command.status, RunCommand.Status.FAILED)
        self.assertEqual(command.error_code, "person_choice_due")

    def test_independent_worker_rechecks_choice_after_advance_was_queued_and_restart_keeps_time(self):
        run = create_run(
            HotelStart("independent-advance-choice-race", 8 * 3600, 1, 4, 1),
            HotelSettings(seed=947),
        )
        run.provider = "scripted"
        run.save(update_fields=["provider"])
        guest = run.people.get(role=Person.Role.GUEST)
        command, _ = submit_run_command(
            run.pk, idempotency_key="independent-advance-choice-race",
            kind=RunCommand.Kind.ADVANCE,
        )
        guest.hunger = guest.hunger_tolerance
        guest.save(update_fields=["hunger"])
        owner = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        outcomes, errors = [], []

        def independent_worker_connection():
            close_old_connections()
            try:
                outcomes.append(owner.run_once())
            except Exception as error:
                errors.append(error)
            finally:
                close_old_connections()

        thread = threading.Thread(target=independent_worker_connection)
        thread.start()
        thread.join(10)
        try:
            self.assertFalse(thread.is_alive())
            self.assertEqual(errors, [])
            self.assertEqual(outcomes, [True])
        finally:
            owner.close()

        replacement = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        try:
            self.assertFalse(replacement.run_once())
        finally:
            replacement.close()
        run.refresh_from_db()
        guest.refresh_from_db()
        command.refresh_from_db()
        self.assertEqual(run.simulation_time, 8 * 3600)
        self.assertEqual(guest.hunger, guest.hunger_tolerance)
        self.assertEqual(command.status, RunCommand.Status.FAILED)
        self.assertEqual(command.error_code, "person_choice_due")

    def test_old_provider_connection_cannot_finish_after_successor_fences_choice(self):
        from world.models import ProviderInvocation, ProviderSubmission
        from world.provider_attempt_history import start_current_submission, finish_current_submission

        run = create_run(
            HotelStart("independent-provider-fence", 8 * 3600, 1, 4, 1),
            HotelSettings(seed=945),
        )
        run.provider = "scripted"
        run.save(update_fields=["provider"])
        guest = run.people.get(role=Person.Role.GUEST)
        guest.hunger = guest.hunger_tolerance
        guest.save(update_fields=["hunger"])
        choice = freeze_guest_choice(run.pk, guest.pk)
        first = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        entered, resume = threading.Event(), threading.Event()
        outcomes, errors = [], []

        async def delayed_provider(_provider, packet):
            submission_id = await start_current_submission(
                provider=ProviderSubmission.Provider.SYSTEM_ONE,
                model="system_one_verified_v1",
            )
            entered.set()
            if not resume.wait(10):
                raise RuntimeError("provider was not released")
            await finish_current_submission(
                submission_id, provider=ProviderSubmission.Provider.SYSTEM_ONE,
                status=ProviderSubmission.Status.ANSWERED,
            )
            return ChoiceAnswer(request_id=packet.request_id,
                                option_id=packet.options[0].id, provider="system_one"), {}

        def old_provider_connection():
            close_old_connections()
            try:
                resolve_frozen_choice(
                    choice.pk, owner_id=first.owner_id,
                    fencing_generation=first.generation,
                )
                outcomes.append("answered")
            except Exception as error:
                errors.append(error)
            finally:
                close_old_connections()

        second = None
        with patch("world.v3.choices._choose", side_effect=delayed_provider):
            thread = threading.Thread(target=old_provider_connection)
            thread.start()
            try:
                self.assertTrue(entered.wait(10), "provider did not commit its write-ahead row")
                release_run_lease(run.pk, first.owner_id, first.generation)
                second = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
                resume.set()
                thread.join(10)
                with self.assertRaisesMessage(DecisionError, "Prior D1 submission prevents automatic recovery"):
                    resolve_frozen_choice(
                        choice.pk, owner_id=second.owner_id,
                        fencing_generation=second.generation,
                    )
            finally:
                resume.set()
                thread.join(10)
                try:
                    first.close()
                except RunRuntimeOwnershipError:
                    pass
                if second is not None:
                    second.close()
        self.assertFalse(thread.is_alive())
        self.assertEqual(outcomes, [])
        self.assertEqual(len(errors), 1)
        self.assertEqual(type(errors[0]).__name__, "RunRuntimeOwnershipError")
        invocation = ProviderInvocation.objects.get(v3_choice_request=choice)
        self.assertEqual(invocation.status, ProviderInvocation.Status.STARTED)
        decision_submission = invocation.submissions.get(
            task=ProviderSubmission.Task.PERSON_DECISION,
        )
        self.assertEqual(decision_submission.status, ProviderSubmission.Status.STARTED)
        choice.refresh_from_db()
        self.assertEqual(choice.status, V3ChoiceRequest.Status.FROZEN)
        self.assertIsNone(choice.answer)

    def test_stale_qwen_scene_writer_cannot_commit_after_successor_fences_run(self):
        from world.models import ProviderInvocation, ProviderSubmission, V3PersonBelief
        from world.v3.narrator_contract import narrator_input
        from world.v3.presentation import presentation_for

        run = create_run(
            HotelStart("independent-qwen-fence", 8 * 3600, 1, 4, 1),
            HotelSettings(seed=946),
        )
        guest = run.people.get(code="guest-001")
        guest.hunger = guest.hunger_tolerance
        guest.save(update_fields=["hunger"])
        choice = freeze_guest_choice(run.pk, guest.pk)
        facts = narrator_input(DecisionPacket.model_validate(choice.packet))
        narration = {
            "done": True,
            "done_reason": "stop",
            "response": json.dumps({
                "scene": "You are hungry and deciding whether to go for a meal.",
                "knowledge": [item.model_dump(mode="json") for item in facts.knowledge_references],
                "beliefs": [{
                    "claim": "You expect waiting may leave you hungry longer.",
                    "uncertainty": 0.6,
                    "source_ids": ["situation"],
                    "revision_of": None,
                }],
                "options": [{"id": item.id, "description": item.label} for item in facts.options],
                "question": "What do you do?",
            }),
        }
        first = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        entered, resume = threading.Event(), threading.Event()
        results, errors = [], []
        baseline_events = WorldEvent.objects.filter(run=run).count()
        source_revision = choice.source_revision

        def delayed_qwen(source):
            self.assertEqual(source.recent_history, [])
            entered.set()
            if not resume.wait(10):
                raise RuntimeError("Qwen response was not released")
            return narration

        def stale_writer_connection():
            close_old_connections()
            try:
                results.append(presentation_for(
                    choice.pk, first.owner_id, first.generation,
                ))
            except Exception as error:
                errors.append(error)
            finally:
                close_old_connections()

        successor = None
        with patch("world.v3.presentation.request_scene", side_effect=delayed_qwen) as writer:
            thread = threading.Thread(target=stale_writer_connection)
            thread.start()
            try:
                self.assertTrue(entered.wait(10), f"Qwen did not reach external call: {errors!r}")
                invocation = ProviderInvocation.objects.get(v3_choice_request=choice)
                scene_submission = invocation.submissions.get(
                    task=ProviderSubmission.Task.PERSON_PRESENTATION,
                )
                self.assertEqual(scene_submission.status, ProviderSubmission.Status.STARTED)
                release_run_lease(run.pk, first.owner_id, first.generation)
                successor = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
                resume.set()
                thread.join(10)
                with patch("world.v3.presentation.request_scene",
                           side_effect=AssertionError("ambiguous Qwen request must not retry")):
                    self.assertIsNone(presentation_for(
                        choice.pk, successor.owner_id, successor.generation,
                    ))
            finally:
                resume.set()
                thread.join(10)
                try:
                    first.close()
                except RunRuntimeOwnershipError:
                    pass
                if successor is not None:
                    successor.close()

        self.assertFalse(thread.is_alive())
        self.assertEqual(results, [])
        self.assertEqual(len(errors), 1)
        self.assertEqual(type(errors[0]).__name__, "RunRuntimeOwnershipError")
        writer.assert_called_once()
        choice.refresh_from_db()
        run.refresh_from_db()
        self.assertEqual(choice.status, V3ChoiceRequest.Status.FROZEN)
        self.assertEqual(run.revision, source_revision)
        self.assertEqual(choice.presentation["source"], "fallback_ambiguous")
        self.assertIsNone(choice.presentation.get("text"))
        self.assertIsNone(choice.presentation.get("narration"))
        self.assertIsNone(choice.answer)
        self.assertFalse(V3PersonBelief.objects.filter(run=run, owner=guest).exists())
        self.assertEqual(WorldEvent.objects.filter(run=run).count(), baseline_events)
        invocation = ProviderInvocation.objects.get(v3_choice_request=choice)
        self.assertEqual(invocation.submissions.count(), 1)
        self.assertEqual(invocation.submissions.get().status, ProviderSubmission.Status.AMBIGUOUS)

    def test_worker_processes_housekeeper_choice_from_an_independent_connection(self):
        run = create_run(
            HotelStart("independent-housekeeping-worker", 8 * 3600, 1, 4, 1),
            HotelSettings(room_cleaning_seconds=30, seed=943),
        )
        run.provider = "scripted"
        run.save(update_fields=["provider"])
        run.people.filter(role=Person.Role.GUEST).update(hunger=0)
        submission = Client().post(
            reverse("runs:resolve", args=[run.pk]), data="{}",
            content_type="application/json", HTTP_IDEMPOTENCY_KEY="independent-housekeeping-choice",
        )
        self.assertEqual(submission.status_code, 202, submission.content)
        outcome = []
        errors = []

        def execute_worker():
            close_old_connections()
            worker = None
            try:
                worker = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
                outcome.append(worker.run_once())
            except Exception as error:
                errors.append(error)
            finally:
                if worker is not None:
                    worker.close()
                close_old_connections()

        thread = threading.Thread(target=execute_worker)
        thread.start()
        thread.join(15)
        self.assertFalse(thread.is_alive(), "independent worker did not finish the command")
        self.assertEqual(errors, [])
        self.assertEqual(outcome, [True])

        command = RunCommand.objects.get(idempotency_key="independent-housekeeping-choice")
        choice = V3ChoiceRequest.objects.get(run=run, person__job_code="housekeeper")
        visit = V3HousekeepingVisit.objects.get(run=run)
        self.assertEqual(command.status, RunCommand.Status.COMPLETE)
        self.assertEqual(command.result["visit_id"], visit.pk)
        self.assertEqual(choice.status, V3ChoiceRequest.Status.APPLIED)
        self.assertEqual(visit.status, V3HousekeepingVisit.Status.TRAVELLING)

    def test_committed_snapshot_rejects_provider_answer_written_on_an_independent_connection(self):
        run = create_run(
            HotelStart("independent-decision-snapshot", 8 * 3600, 1, 4, 1),
            HotelSettings(seed=944),
        )
        run.provider = "scripted"
        run.save(update_fields=["provider"])
        guest = run.people.get(role=Person.Role.GUEST)
        guest.hunger = guest.hunger_tolerance
        guest.save(update_fields=["hunger"])
        choice = freeze_guest_choice(run.pk, guest.pk)
        owner = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        try:
            snapshot = collect_runtime_snapshot(
                run.pk, owner_id=owner.owner_id,
                fencing_generation=owner.generation,
            )
            self.assertTrue(runtime_snapshot_is_current(
                snapshot, owner_id=owner.owner_id,
                fencing_generation=owner.generation,
            ))
            outcome = []
            errors = []

            def answer_from_another_connection():
                close_old_connections()
                try:
                    outcome.append(resolve_frozen_choice(
                        choice.pk, owner_id=owner.owner_id,
                        fencing_generation=owner.generation,
                    ).status)
                except Exception as error:
                    errors.append(error)
                finally:
                    close_old_connections()

            thread = threading.Thread(target=answer_from_another_connection)
            thread.start()
            thread.join(15)
            self.assertFalse(thread.is_alive(), "provider answer did not finish on its own connection")
            self.assertEqual(errors, [])
            self.assertEqual(outcome, [V3ChoiceRequest.Status.ANSWERED])
            self.assertFalse(runtime_snapshot_is_current(
                snapshot, owner_id=owner.owner_id,
                fencing_generation=owner.generation,
            ))
        finally:
            owner.close()

    def test_committed_snapshot_rejects_qwen_scene_written_on_an_independent_connection(self):
        from world.v3.narrator_contract import narrator_input
        from world.v3.presentation import presentation_for

        run = create_run(
            HotelStart("independent-scene-snapshot", 8 * 3600, 1, 4, 1),
            HotelSettings(seed=948),
        )
        guest = run.people.get(code="guest-001")
        guest.hunger = guest.hunger_tolerance
        guest.save(update_fields=["hunger"])
        choice = freeze_guest_choice(run.pk, guest.pk)
        facts = narrator_input(DecisionPacket.model_validate(choice.packet))
        narration = {
            "done": True,
            "done_reason": "stop",
            "response": json.dumps({
                "scene": "You are hungry and considering the restaurant.",
                "knowledge": [item.model_dump(mode="json")
                              for item in facts.knowledge_references],
                "beliefs": [],
                "options": [{"id": item.id, "description": item.label}
                            for item in facts.options],
                "question": "What do you do?",
            }),
        }
        owner = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        try:
            snapshot = collect_runtime_snapshot(
                run.pk, owner_id=owner.owner_id,
                fencing_generation=owner.generation,
            )
            self.assertTrue(runtime_snapshot_is_current(
                snapshot, owner_id=owner.owner_id,
                fencing_generation=owner.generation,
            ))
            outcomes, errors = [], []

            def write_scene_from_another_connection():
                close_old_connections()
                try:
                    outcomes.append(presentation_for(
                        choice.pk, owner.owner_id, owner.generation,
                    ))
                except Exception as error:
                    errors.append(error)
                finally:
                    close_old_connections()

            with patch("world.v3.presentation.request_scene", return_value=narration) as writer:
                thread = threading.Thread(target=write_scene_from_another_connection)
                thread.start()
                thread.join(15)
                self.assertFalse(thread.is_alive(), "Qwen scene did not finish on its own connection")
                self.assertEqual(errors, [])
                self.assertEqual(len(outcomes), 1)
                writer.assert_called_once()
            choice.refresh_from_db()
            run.refresh_from_db()
            self.assertEqual(choice.presentation["source"], "qwen")
            self.assertGreater(run.decision_state_version, snapshot.decision_state_version)
            self.assertFalse(runtime_snapshot_is_current(
                snapshot, owner_id=owner.owner_id,
                fencing_generation=owner.generation,
            ))
        finally:
            owner.close()

    def test_fenced_snapshot_queries_finish_before_independent_scene_writer(self):
        from world.v3 import persistence as v3_persistence
        from world.v3.narrator_contract import narrator_input
        from world.v3.presentation import presentation_for

        run = create_run(
            HotelStart("independent-snapshot-lock-order", 8 * 3600, 1, 4, 1),
            HotelSettings(seed=949),
        )
        guest = run.people.get(code="guest-001")
        guest.hunger = guest.hunger_tolerance
        guest.save(update_fields=["hunger"])
        choice = freeze_guest_choice(run.pk, guest.pk)
        facts = narrator_input(DecisionPacket.model_validate(choice.packet))
        narration = {
            "done": True,
            "done_reason": "stop",
            "response": json.dumps({
                "scene": "You are hungry and considering the restaurant.",
                "knowledge": [item.model_dump(mode="json")
                              for item in facts.knowledge_references],
                "beliefs": [],
                "options": [{"id": item.id, "description": item.label}
                            for item in facts.options],
                "question": "What do you do?",
            }),
        }
        owner = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        snapshot_entered, release_snapshot = threading.Event(), threading.Event()
        writer_started, writer_finished = threading.Event(), threading.Event()
        snapshots, scene_results, errors = [], [], []
        actual_hunger_boundary = v3_persistence.next_guest_hunger_boundary
        snapshot_is_current = None

        def pause_during_snapshot(*args, **kwargs):
            snapshot_entered.set()
            if not release_snapshot.wait(10):
                raise RuntimeError("snapshot was not released")
            return actual_hunger_boundary(*args, **kwargs)

        def collect_on_independent_connection():
            close_old_connections()
            try:
                snapshots.append(collect_runtime_snapshot(
                    run.pk, owner_id=owner.owner_id,
                    fencing_generation=owner.generation,
                ))
            except Exception as error:
                errors.append(error)
            finally:
                close_old_connections()

        def write_scene_on_independent_connection():
            close_old_connections()
            writer_started.set()
            try:
                scene_results.append(presentation_for(
                    choice.pk, owner.owner_id, owner.generation,
                ))
            except Exception as error:
                errors.append(error)
            finally:
                writer_finished.set()
                close_old_connections()

        try:
            with patch.object(v3_persistence, "next_guest_hunger_boundary",
                              side_effect=pause_during_snapshot), \
                    patch("world.v3.presentation.request_scene", return_value=narration) as writer:
                snapshot_thread = threading.Thread(target=collect_on_independent_connection)
                snapshot_thread.start()
                self.assertTrue(snapshot_entered.wait(10), "snapshot did not reach its locked projection")
                scene_thread = threading.Thread(target=write_scene_on_independent_connection)
                scene_thread.start()
                self.assertTrue(writer_started.wait(10), "independent scene writer did not start")
                self.assertFalse(
                    writer_finished.wait(0.2),
                    "provider state changed while the snapshot held its Run lock",
                )
                release_snapshot.set()
                snapshot_thread.join(10)
                scene_thread.join(10)
                self.assertFalse(snapshot_thread.is_alive(), "snapshot collection did not finish")
                self.assertFalse(scene_thread.is_alive(), "scene writer did not finish after snapshot")
                self.assertEqual(errors, [])
                self.assertEqual(len(snapshots), 1)
                self.assertEqual(len(scene_results), 1)
                writer.assert_called_once()
            current = Run.objects.get(pk=run.pk)
            self.assertGreater(current.decision_state_version,
                               snapshots[0].decision_state_version)
            snapshot_is_current = runtime_snapshot_is_current(
                snapshots[0], owner_id=owner.owner_id,
                fencing_generation=owner.generation,
            )
        finally:
            release_snapshot.set()
            owner.close()

        self.assertFalse(snapshot_is_current)


class V3GuestTVRecreationTests(TransactionTestCase):
    def _run_with_tv_due(self):
        run = create_run(
            HotelStart("first_hotel", 70_000, 1, 4, 1),
            HotelSettings(seed=881_117), scenario_definition_version="11",
        )
        run.v3_housekeeping_obligations.update(
            status=V3HousekeepingObligation.Status.COMPLETED,
            completed_at=run.simulation_time,
        )
        return run, run.people.get(code="guest-001")

    def test_worker_resolves_due_tv_choice_when_housekeepers_are_off_shift(self):
        run = create_run(
            HotelStart("first_hotel", 64_800, 1, 4, 1),
            HotelSettings(seed=881_118), scenario_definition_version="11",
        )
        run.v3_housekeeping_obligations.update(
            status=V3HousekeepingObligation.Status.COMPLETED,
            completed_at=run.simulation_time,
        )
        guest = run.people.get(code="guest-001")
        self.assertTrue(next_choice_available(run))

        class WatchTVProvider:
            def choose(self, packet):
                option = next(item for item in packet.options
                              if item.id == "tv:assigned-room")
                return ChoiceAnswer(
                    request_id=packet.request_id, option_id=option.id, provider="scripted",
                ), {}

        command, _ = submit_run_command(
            run.pk, idempotency_key="guest-tv-off-shift-worker-reachability",
            kind=RunCommand.Kind.RESOLVE,
        )
        worker = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        try:
            with patch("world.v3.choices.provider_for", return_value=WatchTVProvider()):
                self.assertTrue(worker.run_once())

            command.refresh_from_db()
            self.assertEqual(command.status, RunCommand.Status.COMPLETE)
            result = command.result
            episode = V3RecreationEpisode.objects.get(pk=result["recreation_episode_id"])
            self.assertEqual(episode.person_id, guest.pk)
            self.assertEqual(episode.status, V3RecreationEpisode.Status.WATCHING)
            self.assertEqual(episode.choice.answer["answer"]["option_id"], "tv:assigned-room")
        finally:
            worker.close()

    def test_definition_11_offers_voluntary_tv_and_wait_then_applies_relief_once_after_recovery(self):
        from world.v3.choices import apply_guest_choice

        run, guest = self._run_with_tv_due()
        self.assertEqual(run.bootstrap_ruleset, "v3.declared_hotel.v9")
        self.assertEqual(run.scenario_manifest["definition_version"], "11")
        self.assertEqual(guest.recreation, Decimal("0.45"))
        from world.scenarios.manifest import run_supports_first_hotel_guest_tv_recreation
        self.assertTrue(run_supports_first_hotel_guest_tv_recreation(run))
        self.assertIn("watch_tv", guest.v3_room_assignment.room.activities)
        self.assertFalse(run.v3_recreation_episodes.exists())
        self.assertFalse(run.v3_restaurant_orders.exists())
        self.assertFalse(run.v3_sleep_episodes.exists())
        self.assertFalse(run.v3_water_journeys.exists())
        choice = freeze_guest_choice(run.pk, guest.pk)
        tv = next(item for item in choice.packet["options"] if item["id"] == "tv:assigned-room")
        wait = next(item for item in choice.packet["options"] if item["id"] == "defer:recreation")
        self.assertEqual(tv["activity_code"], "watch_tv")
        self.assertEqual(tv["estimated_duration_seconds"], 1800)
        self.assertEqual(wait["review_interval_seconds"], 900)
        self.assertIn("15 minutes", wait["reason"])
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": tv["id"]}}
        choice.save(update_fields=["status", "answer"])
        applied, _, result = apply_guest_choice(choice.pk)
        self.assertEqual(applied.status, V3ChoiceRequest.Status.APPLIED)
        episode = V3RecreationEpisode.objects.get(pk=result["recreation_episode_id"])
        self.assertEqual(episode.status, V3RecreationEpisode.Status.WATCHING)
        due_at = episode.watch_due_at
        self.assertEqual(due_at, run.simulation_time + 1800)

        command, _ = submit_run_command(
            run.pk, idempotency_key="guest-tv-recreation-after-worker-restart",
            kind=RunCommand.Kind.ADVANCE,
        )
        worker = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        try:
            self.assertTrue(worker.run_once())
        finally:
            worker.close()
        episode.refresh_from_db()
        guest.refresh_from_db()
        command.refresh_from_db()
        self.assertEqual(command.status, RunCommand.Status.COMPLETE)
        self.assertEqual(episode.status, V3RecreationEpisode.Status.COMPLETE)
        self.assertEqual(episode.completed_at, due_at)
        self.assertEqual(guest.recreation, Decimal("0.1500000000"))
        self.assertEqual(run.events.filter(
            kind="v3.guest.recreation_completed", payload__episode_id=episode.pk,
        ).count(), 1)
        from world.v3.projections import serialize_run
        detail = next(item for item in serialize_run(Run.objects.get(pk=run.pk))["people"]
                      if item["code"] == guest.code)
        self.assertEqual(detail["latest_recreation_outcome"], {
            "episode_id": episode.pk, "activity_code": "watch_tv",
            "room_code": episode.room.code, "completed_at": due_at,
        })
        self.assertEqual(command.result["settled_recreation"], [{
            "episode_id": episode.pk, "status": V3RecreationEpisode.Status.COMPLETE,
            "watch_due_at": due_at,
        }])

    def test_pressure_deferral_reason_names_the_actual_four_hour_interval(self):
        run, guest = self._run_with_tv_due()
        guest.pressure_deferrals = {"recreation": {"repeat_count": 4}}
        guest.save(update_fields=["pressure_deferrals"])

        choice = freeze_guest_choice(run.pk, guest.pk)

        wait = next(item for item in choice.packet["options"]
                    if item["id"] == "defer:recreation")
        self.assertEqual(wait["review_interval_seconds"], 14_400)
        self.assertEqual(wait["review_at"], run.simulation_time + 14_400)
        self.assertIn("4 hours", wait["reason"])
        self.assertNotIn("short interval", wait["reason"])

    def test_recreation_intention_keeps_food_and_rest_competing_options(self):
        run, guest = self._run_with_tv_due()
        guest.hunger = guest.hunger_tolerance
        guest.fatigue = guest.fatigue_tolerance
        guest.save(update_fields=["hunger", "fatigue"])

        choice = freeze_guest_choice(run.pk, guest.pk)

        self.assertEqual(choice.packet["decision_envelope"]["phase"], "intention")
        intentions = {item["intention_code"]: item for item in choice.packet["options"]}
        self.assertEqual(set(intentions), {"obtain_food", "rest", "recreation"})
        recreation_actions = set(intentions["recreation"]["feasible_action_ids"])
        self.assertIn("tv:assigned-room", recreation_actions)
        self.assertIn("defer:recreation", recreation_actions)

    def test_tv_offer_revalidates_saved_route_and_respects_room_offering(self):
        from world.v3.choices import apply_guest_choice

        run, guest = self._run_with_tv_due()
        lobby = run.locations.get(code="lobby")
        guest.location = lobby
        guest.save(update_fields=["location"])
        choice = freeze_guest_choice(run.pk, guest.pk)
        tv = next(item for item in choice.packet["options"] if item["id"] == "tv:assigned-room")
        self.assertEqual(tv["route_duration_seconds"], 60)
        edge = run.connections.get(origin=lobby, destination=guest.v3_room_assignment.room)
        edge.is_locked = True
        edge.save(update_fields=["is_locked"])
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": tv["id"]}}
        choice.save(update_fields=["status", "answer"])
        with self.assertRaises(DecisionError) as raised:
            apply_guest_choice(choice.pk)
        self.assertEqual(raised.exception.code, "recreation_route_changed")
        self.assertFalse(V3RecreationEpisode.objects.filter(run=run).exists())

        access_run, access_guest = self._run_with_tv_due()
        access_guest.location = access_run.locations.get(code="lobby")
        access_guest.save(update_fields=["location"])
        stale_access = freeze_guest_choice(access_run.pk, access_guest.pk)
        stale_tv = next(item for item in stale_access.packet["options"]
                        if item["id"] == "tv:assigned-room")
        room = access_guest.v3_room_assignment.room
        room.access_roles = ["staff"]
        room.save(update_fields=["access_roles"])
        stale_access.status = V3ChoiceRequest.Status.ANSWERED
        stale_access.answer = {"answer": {"option_id": stale_tv["id"]}}
        stale_access.save(update_fields=["status", "answer"])
        with self.assertRaises(DecisionError) as raised:
            apply_guest_choice(stale_access.pk)
        self.assertEqual(raised.exception.code, "recreation_unavailable")
        self.assertFalse(V3RecreationEpisode.objects.filter(run=access_run).exists())

        unavailable_run, unavailable_guest = self._run_with_tv_due()
        room = unavailable_guest.v3_room_assignment.room
        room.access_roles = ["guest", "staff"]
        room.activities = [activity for activity in room.activities if activity != "watch_tv"]
        room.save(update_fields=["activities", "access_roles"])
        with self.assertRaisesMessage(DecisionError, "no current restaurant journey choice"):
            freeze_guest_choice(unavailable_run.pk, unavailable_guest.pk)

    def test_tv_travel_and_watching_deadlines_continue_after_worker_replacement(self):
        from world.v3.choices import apply_guest_choice

        run, guest = self._run_with_tv_due()
        guest.location = run.locations.get(code="lobby")
        guest.save(update_fields=["location"])
        choice = freeze_guest_choice(run.pk, guest.pk)
        tv = next(item for item in choice.packet["options"] if item["id"] == "tv:assigned-room")
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": tv["id"]}}
        choice.save(update_fields=["status", "answer"])
        _, _, result = apply_guest_choice(choice.pk)
        episode = V3RecreationEpisode.objects.get(pk=result["recreation_episode_id"])
        arrival_due_at = episode.arrival_due_at
        self.assertEqual(episode.status, V3RecreationEpisode.Status.TRAVELLING)

        first_command, _ = submit_run_command(
            run.pk, idempotency_key="guest-tv-arrival", kind=RunCommand.Kind.ADVANCE,
        )
        first_worker = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        try:
            self.assertTrue(first_worker.run_once())
        finally:
            first_worker.close()
        episode.refresh_from_db()
        guest.refresh_from_db()
        first_command.refresh_from_db()
        self.assertEqual(first_command.status, RunCommand.Status.COMPLETE)
        self.assertEqual(episode.status, V3RecreationEpisode.Status.WATCHING)
        self.assertEqual(episode.watch_started_at, arrival_due_at)
        self.assertEqual(episode.watch_due_at, arrival_due_at + 1800)
        self.assertEqual(guest.location, episode.room)

        second_command, _ = submit_run_command(
            run.pk, idempotency_key="guest-tv-completion", kind=RunCommand.Kind.ADVANCE,
        )
        second_worker = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        try:
            self.assertTrue(second_worker.run_once())
        finally:
            second_worker.close()
        episode.refresh_from_db()
        guest.refresh_from_db()
        second_command.refresh_from_db()
        self.assertEqual(second_command.status, RunCommand.Status.COMPLETE)
        self.assertEqual(episode.status, V3RecreationEpisode.Status.COMPLETE)
        self.assertEqual(guest.recreation, Decimal("0.1500000000"))
        self.assertEqual(run.events.filter(
            kind="v3.guest.recreation_completed", payload__episode_id=episode.pk,
        ).count(), 1)

    def test_recreation_deferral_reopens_a_choice_at_its_persisted_review_time(self):
        from world.v3.choices import apply_guest_choice

        run, guest = self._run_with_tv_due()
        choice = freeze_guest_choice(run.pk, guest.pk)
        wait = next(item for item in choice.packet["options"] if item["id"] == "defer:recreation")
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": wait["id"]}}
        choice.save(update_fields=["status", "answer"])
        apply_guest_choice(choice.pk)
        self.assertFalse(next_choice_available(Run.objects.get(pk=run.pk)))
        command, _ = submit_run_command(
            run.pk, idempotency_key="guest-recreation-review", kind=RunCommand.Kind.ADVANCE,
        )
        worker = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        try:
            self.assertTrue(worker.run_once())
        finally:
            worker.close()
        command.refresh_from_db()
        run.refresh_from_db()
        guest.refresh_from_db()
        self.assertEqual(run.simulation_time, wait["review_at"])
        self.assertEqual(command.status, RunCommand.Status.COMPLETE)
        self.assertTrue(next_choice_available(run))
        self.assertEqual(guest.recreation, Decimal("0.45"))

    def test_guest_can_respond_to_in_room_housekeeping_while_tv_activity_is_interrupted(self):
        from world.v3.choices import apply_guest_choice
        from world.v3.events import append_event

        run, guest = self._run_with_tv_due()
        room = guest.v3_room_assignment.room
        guest.location = room
        guest.save(update_fields=["location"])
        tv_choice = freeze_guest_choice(run.pk, guest.pk)
        tv = next(item for item in tv_choice.packet["options"]
                  if item["id"] == "tv:assigned-room")
        tv_choice.status = V3ChoiceRequest.Status.ANSWERED
        tv_choice.answer = {"answer": {"option_id": tv["id"]}}
        tv_choice.save(update_fields=["status", "answer"])
        apply_guest_choice(tv_choice.pk)
        episode = V3RecreationEpisode.objects.get(choice=tv_choice)
        self.assertEqual(episode.status, V3RecreationEpisode.Status.WATCHING)

        housekeeper = run.people.get(job_code=StaffJobName.HOUSEKEEPER.value)
        housekeeper.location = room
        housekeeper.save(update_fields=["location"])
        visit = V3HousekeepingVisit.objects.create(
            run=run, obligation=run.v3_housekeeping_obligations.get(room=room),
            housekeeper=housekeeper, route=[room.code],
            started_at=run.simulation_time, arrived_at=run.simulation_time,
            entry_response_deadline_at=run.simulation_time + 300,
            status=V3HousekeepingVisit.Status.ENTRY_PERMISSION_PENDING,
        )
        V3HousekeepingEntryResponse.objects.create(visit=visit, occupant=guest)
        append_event(
            run, "v3.housekeeping.work_key_used", at=run.simulation_time,
            person_id=housekeeper.pk, actors=(housekeeper.code,), location_id=room.pk,
            payload={"visit_id": visit.pk},
        )

        housekeeping_choice = freeze_guest_choice(run.pk, guest.pk)
        leave = next(item for item in housekeeping_choice.packet["options"]
                     if item["id"] == f"housekeeping-stop:{visit.pk}")
        housekeeping_choice.status = V3ChoiceRequest.Status.ANSWERED
        housekeeping_choice.answer = {"answer": {"option_id": leave["id"]}}
        housekeeping_choice.save(update_fields=["status", "answer"])
        apply_guest_choice(housekeeping_choice.pk)

        episode.refresh_from_db()
        visit.refresh_from_db()
        self.assertEqual(episode.status, V3RecreationEpisode.Status.INTERRUPTED)
        self.assertEqual(guest.recreation, Decimal("0.45"))
        interruption = run.events.get(
            person=guest, kind="v3.guest.recreation_interrupted",
            payload__episode_id=episode.pk,
        )
        self.assertEqual(interruption.payload["choice_request_id"], housekeeping_choice.pk)
        self.assertEqual(visit.status, V3HousekeepingVisit.Status.EXITING)

    def test_definition_10_keeps_its_previous_room_and_pressure_behavior(self):
        run = create_run(
            HotelStart("first_hotel", 70_000, 1, 4, 1), HotelSettings(seed=881_118),
            scenario_definition_version="10",
        )
        guest = run.people.get(code="guest-001")
        room = guest.v3_room_assignment.room
        self.assertNotIn("watch_tv", room.activities)
        self.assertEqual(guest.recreation, Decimal("0"))
        with self.assertRaisesMessage(DecisionError, "no current restaurant journey choice"):
            freeze_guest_choice(run.pk, guest.pk)

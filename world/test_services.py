import asyncio
import copy
from datetime import timedelta
from unittest.mock import Mock, patch

from django.db.models import Max
from django.db.models.deletion import RestrictedError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from world.codex import (ActivityEventName, ActivityFailureReason, ActivityInterruptionReasonName,
                         ActivityKindName, ActivityName,
                         ActivityStageName, ActivityWaitReasonName, ChoiceAnswer,
                         DecisionEventName, DecisionPacket, IntentionChoiceOption, IntentionName,
                         MealRequestStatusName, MealServiceEventName, MealWindowName,
                         TraitName,
                         DecisionOption, PressureDeferralOption,
                         StaffRoomReleaseOption,
                         StaffDutyStateName,
                         StaffJobName, StaffScheduleName, StaffWorkCommitmentName,
                         RoomVisitAccessActionName, RoomVisitAccessOption, RoomVisitEventName,
                         RoomVisitResponseActionName, RoomVisitResponseOption,
                         StaffWorkActionName, StaffWorkName, StaffTaskOfferConflictName,
                         StaffTaskOfferActionName, StaffTaskOfferOption, StaffWorkOfferStatusName,
                         StaffScheduleEventName, StaffWorkEventName, StaffWorkOption,
                         StaffWorkStatusName, NoticeEventName, ScenarioEventName,
                         PersonHistoryEventName,
                         STAFF_WORK_DEFINITIONS)
from world.codex import staff_duty_context
from world.decision import (DecisionError, ScriptedProvider, SystemOneWithJevFallback,
                            build_decision_body)
from world.decision_composition import DomainCatalog
from world.engine import advance_to_next_boundary
from world.knowledge import (ActivityExperienceOutcome, EvidenceKind, EvidencePredicate,
                             EvidenceSubjectKind, RoomVisitExperienceOutcome)
from world.models import (Activity, AdvanceProviderWork, Boundary, Connection, DecisionRequest, Evidence, Location,
                          MealPreparation, MealRequest, Person, ReceptionInquiryNeed, RestaurantTable,
                          RestaurantTableClaim, RoomVisitRequest, RoomVisitResponse,
                          PhysicalExposureCandidate, Run, StaffRoomAllocation, StaffTask,
                          StaffRoomCoallocationRequest, StaffRoomCoallocationUpdate,
                          StaffTaskResponse, StaffWorkOffer, StaffWorkOfferCooldown, WorldEvent)
from world.provider_catalog import ProviderAttemptOutcome
from world.rules import DOMAIN_CATALOG
from world.people.roster_validation import StaffRosterEntry
from world.services import (_apply_boundary, _apply_meal_preparation_started,
                             _assign_meal_preparations, _person_state, _snapshot, advance_run,
                             create_run as _create_run,
                             create_run_runtime,
                             create_room_visit_request, freeze_decisions, resolve_decisions,
                             _finish_staff_room_coallocation,
                             _suppress_persisted_restaurant_passage_replays,
                             DECISION_CLAIM_LEASE, OPEN_ACTIVITY_STATUSES,
                             route_between, serialize_person, _adjacency, _knowledge_for_people,
                             serialize_run,
                             _interrupt_sleep_for_direct_offer,
                             _eligible_staff_codes, _record_activity_experiences, _resolve_one,
                             _scenario_event_schedule, _validate_staff_task_scope,
                             _ensure_housekeeping_work, _select_room_cleaning_task)
from world.scenario import (INJECTED_LOCKED_RESTAURANT_ENTRANCE_SCENARIO,
                            INJECTED_LOCKED_RECEPTION_DOOR_SCENARIO,
                            RATIO_STAFFED_HOTEL_SCENARIO, STORM_HOTEL_SCENARIO,
                            create_storm_hotel_run, staff_roster_for_scenario)
from world.scenario_contract import (INJECTED_RESTAURANT_ENTRANCE_SECURED_AT, LIVE_START,
                                     INJECTED_RECEPTION_DOOR_SECURED_AT,
                                     ROOM_VISIT_RESPONSE_WINDOW_SECONDS, SECONDS_PER_DAY)
from world.run_schedule import resolve_run_schedule
from world.test_staff_fixtures import add_kitchen_work_fixture, create_staff_work_run


def create_run(*args, **kwargs):
    """Create a legacy fixture for service tests unless they opt into v1 explicitly.

    Most tests in this module exercise established simulation mechanics through
    direct service calls. Version-1 provider work requires the same fenced owner
    context supplied by the runtime worker, so those cases live in the dedicated
    provider-attempt history tests instead of silently bypassing that contract.
    """
    run = _create_run(*args, **kwargs)
    Run.objects.filter(pk=run.pk).update(provider_attempt_contract_version=None)
    run.provider_attempt_contract_version = None
    return run


def _add_room_cleaning_fixture(run, target=None):
    if target is None:
        target = run.locations.filter(party_code__gt="").order_by("code").first()
    run.simulation_time = 12 * 3_600
    run.history_contract_version = None
    run.history_coverage_from = run.history_coverage_through = None
    run.history_coverage_through_sequence = None
    run.save(update_fields=["simulation_time", "history_contract_version", "history_coverage_from",
                            "history_coverage_through", "history_coverage_through_sequence"])
    return StaffTask.objects.create(
        run=run, code=f"fixture-clean:{target.code}",
        template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
        status=StaffTask.Status.AVAILABLE, target=target,
        available_at=run.simulation_time, expires_at=run.simulation_time + 86_400,
    )


def freeze_legacy_decisions(*args, **kwargs):
    """Freeze old joint packets for tests focused on established domain mechanics."""
    kwargs["decision_phase_enabled"] = False
    return freeze_decisions(*args, **kwargs)


class LegacyJointChoiceServiceTests:
    """Keep pre-phase service assertions on their explicit v39 packet contract."""

    def setUp(self):
        super().setUp()
        service_patch = patch("world.services.freeze_decisions", freeze_legacy_decisions)
        service_patch.start()
        self.addCleanup(service_patch.stop)


class MealServicePersistenceTests(LegacyJointChoiceServiceTests, TestCase):
    def setUp(self):
        super().setUp()
        self.run = create_storm_hotel_run(person_count=20, seed=202612110, provider="scripted")
        self.person = self.run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        self.location = self.run.locations.get(code="restaurant")
        self.event = self.run.events.order_by("sequence").first()
        self.decision = None
        self.activity = Activity.objects.create(
            run=self.run, person=self.person, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.EAT.value, status=Activity.Status.WAITING_RESOURCE,
            origin=self.person.location, target=self.location, route=[], route_index=0,
            stage=ActivityStageName.SERVICE.value, created_sequence=90,
            started_at=self.run.simulation_time, due_at=self.run.simulation_time + 600,
            duration_seconds=600, remaining_seconds=600, causal_decision=self.decision,
        )

    def test_meal_window_close_links_each_waiter_failure_to_shared_close(self):
        run = create_storm_hotel_run(
            person_count=20, seed=202612141, provider="scripted",
            restaurant_table_capacities=[1],
        )
        guests = list(run.people.filter(role=Person.Role.GUEST).order_by("code")[:3])
        waiter_a, waiter_b, admitted = guests
        restaurant = run.locations.get(code="restaurant")
        closing = run.schedule["meal_windows"][MealWindowName.DINNER.value]["end_seconds"]
        now = closing - 1
        run.simulation_time = now
        run.status = Run.Status.RUNNING
        run.save(update_fields=["simulation_time", "status"])
        Person.objects.filter(pk__in=[person.pk for person in guests]).update(location=restaurant)

        waiters = (waiter_a, waiter_b)
        waiter_activities = {}
        for index, person in enumerate(waiters):
            waiter_activities[person.pk] = Activity.objects.create(
                run=run, person=person, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
                activity_code=ActivityName.EAT.value, status=Activity.Status.WAITING_RESOURCE,
                origin=restaurant, target=restaurant, route=[], route_index=0,
                stage=ActivityStageName.SERVICE.value, created_sequence=900 + index,
                started_at=now, due_at=closing + 600, duration_seconds=600,
                remaining_seconds=600, service_window_code=MealWindowName.DINNER.value,
                wait_reason=ActivityWaitReasonName.SEATING.value,
                resource_requested_at=now, open_token=person.code,
            )

        table = RestaurantTable.objects.filter(run=run).order_by("code").first()
        self.assertIsNotNone(table)
        table_claim = RestaurantTableClaim.objects.create(
            run=run, table=table, cohort_code="causal-close-admitted-order",
            active_table_code=table.code, claimed_at=now - 600,
        )
        admitted_activity = Activity.objects.create(
            run=run, person=admitted, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.EAT.value, status=Activity.Status.RUNNING,
            origin=restaurant, target=restaurant, route=[], route_index=0,
            stage=ActivityStageName.SERVICE.value, created_sequence=902,
            started_at=now - 600, due_at=closing + 600, duration_seconds=1_200,
            remaining_seconds=601, service_window_code=MealWindowName.DINNER.value,
            wait_reason=ActivityWaitReasonName.MEAL_PREPARATION.value,
            open_token=admitted.code,
        )
        order_event = WorldEvent.objects.create(
            run=run, sequence=run.events.aggregate(value=Max("sequence"))["value"] + 1,
            simulation_time=now - 600, kind=MealServiceEventName.ORDER_PLACED.value,
            actors=[admitted.code], location=restaurant,
            payload={"activity_id": str(admitted_activity.pk)},
        )
        MealRequest.objects.create(
            run=run, person=admitted, activity=admitted_activity, service_location=restaurant,
            service_window=MealWindowName.DINNER.value, requested_at=now - 600, sequence=1,
            status=MealRequestStatusName.READY.value, ready_at=closing - 300,
            causal_event=order_event, table_claim=table_claim,
        )

        advance_run(run)

        run.refresh_from_db()
        close_events = list(WorldEvent.objects.filter(
            run=run, kind=MealServiceEventName.WINDOW_CLOSED.value,
            simulation_time=closing, payload__service_window=MealWindowName.DINNER.value,
        ))
        self.assertEqual(len(close_events), 1)
        close_event = close_events[0]
        self.assertEqual(close_event.actors, sorted(person.code for person in waiters))
        failures = list(WorldEvent.objects.filter(
            run=run, kind=ActivityEventName.FAILED.value,
            simulation_time=closing, payload__reason_code=ActivityFailureReason.MEAL_WINDOW_CLOSED.value,
        ))
        self.assertEqual(len(failures), 2)
        failures_by_owner = {event.actors[0]: event for event in failures}
        self.assertEqual(set(failures_by_owner), {person.code for person in waiters})
        for person in waiters:
            failure = failures_by_owner[person.code]
            self.assertEqual(failure.causal_event_sequence, close_event.sequence)
            self.assertEqual(str(failure.payload["activity_id"]), str(waiter_activities[person.pk].pk))
            evidence = Evidence.objects.get(
                run=run, owner=person, event=failure,
                predicate=EvidencePredicate.ACTIVITY_OUTCOME.value,
            )
            self.assertEqual(evidence.event_id, failure.pk)

        self.assertFalse(WorldEvent.objects.filter(
            run=run, kind=ActivityEventName.FAILED.value,
            payload__activity_id=str(admitted_activity.pk),
        ).exists())

    def test_completed_table_can_be_reclaimed_by_waiter_in_same_persisted_boundary(self):
        run = create_run(person_count=14, seed=202612131, provider="scripted",
                         restaurant_table_capacities=[2])
        resolve_decisions(run)
        Activity.objects.filter(run=run, status__in=OPEN_ACTIVITY_STATUSES).update(
            status=Activity.Status.CANCELLED, open_token=None,
        )
        restaurant = run.locations.get(code="restaurant")
        restaurant.capacities = {**restaurant.capacities, ActivityName.EAT.value: 2}
        restaurant.save(update_fields=["capacities"])
        holder, waiter = list(run.people.filter(role=Person.Role.GUEST).order_by("code")[:2])
        Person.objects.filter(pk__in=[holder.pk, waiter.pk]).update(location=restaurant)
        now = run.simulation_time
        table = RestaurantTable.objects.get(run=run, code="table-001")
        holder_activity = Activity.objects.create(
            run=run, person=holder, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.EAT.value, status=Activity.Status.RUNNING,
            origin=restaurant, target=restaurant, route=[], route_index=0,
            stage=ActivityStageName.SERVICE.value, created_sequence=900,
            started_at=now, due_at=now + 1, duration_seconds=600, remaining_seconds=1,
            service_window_code=MealWindowName.DINNER.value,
            wait_reason=ActivityWaitReasonName.MEAL_PREPARATION.value,
            open_token=holder.code,
        )
        waiter_activity = Activity.objects.create(
            run=run, person=waiter, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.EAT.value, status=Activity.Status.WAITING_RESOURCE,
            origin=restaurant, target=restaurant, route=[], route_index=0,
            stage=ActivityStageName.SERVICE.value, created_sequence=901,
            started_at=now, due_at=now + 600, duration_seconds=600, remaining_seconds=600,
            service_window_code=MealWindowName.DINNER.value,
            wait_reason=ActivityWaitReasonName.SEATING.value,
            resource_requested_at=now - 30, open_token=waiter.code,
        )
        table_claim = RestaurantTableClaim.objects.create(
            run=run, table=table, cohort_code=f"solo-{holder_activity.pk}",
            active_table_code=table.code, claimed_at=now - 600,
        )
        order_event = WorldEvent.objects.create(
            run=run, sequence=run.events.aggregate(value=Max("sequence"))["value"] + 1,
            simulation_time=now - 600, kind=MealServiceEventName.ORDER_PLACED.value,
            actors=[holder.code], location=restaurant,
            payload={"activity_id": str(holder_activity.pk)},
        )
        MealRequest.objects.create(
            run=run, person=holder, activity=holder_activity, service_location=restaurant,
            service_window=MealWindowName.DINNER.value, requested_at=now - 600, sequence=1,
            status=MealRequestStatusName.READY.value, ready_at=now - 1,
            causal_event=order_event, table_claim=table_claim,
        )

        advance_result = advance_run(run)

        run.refresh_from_db()
        holder_activity.refresh_from_db()
        waiter_activity.refresh_from_db()
        table_claim.refresh_from_db()
        waiter_order = MealRequest.objects.filter(activity=waiter_activity).first()
        self.assertIsNotNone(waiter_order, {
            "advance_result": advance_result,
            "simulation_time": run.simulation_time,
            "holder_status": holder_activity.status,
            "waiter_status": waiter_activity.status,
            "table_claim": {"released_at": table_claim.released_at,
                            "active_table_code": table_claim.active_table_code},
            "latest_boundary": run.boundaries.order_by("-sequence").values(
                "sequence", "status", "simulation_time",
            ).first(),
        })
        self.assertEqual(run.simulation_time, now + 1)
        self.assertEqual(holder_activity.status, Activity.Status.COMPLETE)
        self.assertEqual(table_claim.released_at, now + 1)
        self.assertIsNone(table_claim.active_table_code)
        self.assertEqual(waiter_order.table_claim.table_id, table.pk)
        self.assertEqual(waiter_order.table_claim.active_table_code, table.code)
        self.assertEqual(
            RestaurantTableClaim.objects.filter(run=run, active_table_code=table.code).count(), 1,
        )
        handoff_events = list(WorldEvent.objects.filter(
            run=run, simulation_time=now + 1,
            kind__in=[MealServiceEventName.TABLE_RELEASED.value,
                      MealServiceEventName.ORDER_PLACED.value],
        ).order_by("sequence"))
        self.assertEqual([event.kind for event in handoff_events], [
            MealServiceEventName.TABLE_RELEASED.value,
            MealServiceEventName.ORDER_PLACED.value,
        ])
        self.assertEqual(handoff_events[0].payload["table_code"], table.code)
        self.assertEqual(handoff_events[1].payload["table_code"], table.code)




    def test_choosing_water_cancels_only_the_unseated_request_and_creates_no_meal_order(self):
        run = create_storm_hotel_run(person_count=20, seed=202612443, provider="scripted")
        person = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        restaurant = run.locations.get(code="restaurant")
        person.location = restaurant
        person.hunger = 0
        person.thirst = 0.8
        person.fatigue = person.recreation = person.perceived_danger = 0
        person.save(update_fields=["location", "hunger", "thirst", "fatigue",
                                   "recreation", "perceived_danger"])
        activity = Activity.objects.create(
            run=run, person=person, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.EAT.value, status=Activity.Status.WAITING_RESOURCE,
            origin=restaurant, target=restaurant, route=[], route_index=0,
            stage=ActivityStageName.SERVICE.value, created_sequence=900,
            started_at=run.simulation_time, due_at=run.simulation_time + 600,
            duration_seconds=600, remaining_seconds=600,
            service_window_code=MealWindowName.DINNER.value,
            wait_reason=ActivityWaitReasonName.SEATING.value,
            resource_requested_at=run.simulation_time, open_token=person.code,
        )
        boundary = freeze_legacy_decisions(
            run, person_codes=[person.code], allow_open_activity_person_codes=[person.code],
            meal_seat_observations={str(activity.pk): {"people_ahead": 1}},
        )
        request = boundary.decisions.get(person=person)
        packet = DecisionPacket.model_validate(request.packet)
        water = next(option for option in packet.options
                     if isinstance(option, DecisionOption)
                     and option.activity_code == ActivityName.DRINK_WATER.value)
        self.assertEqual(water.interrupts_activity.activity_id, str(activity.pk))
        request.answer = {"option_id": water.id}
        request.status = DecisionRequest.Status.ANSWERED
        request.save(update_fields=["answer", "status"])

        _apply_boundary(boundary.pk)

        activity.refresh_from_db()
        self.assertEqual(activity.status, Activity.Status.INTERRUPTED)
        self.assertIsNone(activity.resource_requested_at)
        self.assertFalse(MealRequest.objects.filter(activity=activity).exists())
        interruption = run.events.get(kind=ActivityEventName.INTERRUPTED.value,
                                      payload__activity_id=str(activity.pk))
        self.assertEqual(interruption.payload["reason_code"],
                         ActivityInterruptionReasonName.DECISION_SELECTED_OTHER_ACTIVITY.value)
        replacement = person.activities.exclude(pk=activity.pk).get(open_token=person.code)
        self.assertEqual(replacement.activity_code, ActivityName.DRINK_WATER.value)
        self.assertFalse(MealRequest.objects.filter(person=person).exists())

    def test_patience_timeout_is_recorded_as_the_owner_experiencing_an_interruption(self):
        event = WorldEvent.objects.create(
            run=self.run, sequence=self.run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=self.run.simulation_time + 300,
            kind=MealServiceEventName.SEAT_WAIT_EXPIRED.value,
            actors=[self.person.code], location=self.location,
            payload={"activity_id": str(self.activity.pk),
                     "requested_at": self.run.simulation_time,
                     "deadline_at": self.run.simulation_time + 300,
                     "service_window_code": MealWindowName.DINNER.value,
                     "reason_code": ActivityInterruptionReasonName.MEAL_SEAT_PATIENCE_EXPIRED.value},
        )

        _record_activity_experiences(
            run=self.run, events=[event], activities_by_id={str(self.activity.pk): self.activity},
            people_by_id={self.person.pk: self.person},
        )

        experience = Evidence.objects.get(event=event, owner=self.person)
        self.assertEqual(experience.predicate, EvidencePredicate.ACTIVITY_OUTCOME.value)
        self.assertEqual(experience.value["outcome"], ActivityExperienceOutcome.INTERRUPTED.value)
        self.assertEqual(experience.value["reason_code"],
                         ActivityInterruptionReasonName.MEAL_SEAT_PATIENCE_EXPIRED.value)
        self.assertEqual(experience.value["wait_duration_seconds"], 300)
        self.assertEqual(experience.value["service_window_code"], MealWindowName.DINNER.value)

        self.activity.status = Activity.Status.INTERRUPTED
        self.activity.interrupted_at = event.simulation_time
        self.activity.open_token = None
        self.activity.resource_requested_at = None
        self.activity.wait_reason = ""
        self.activity.save(update_fields=["status", "interrupted_at", "open_token",
                                         "resource_requested_at", "wait_reason"])
        self.person.location = self.location
        self.person.hunger = 0.8
        self.person.known_location_codes = list(dict.fromkeys([*self.person.known_location_codes,
                                                                self.location.code]))
        self.person.save(update_fields=["location", "hunger", "known_location_codes"])
        self.run.simulation_time = event.simulation_time
        self.run.save(update_fields=["simulation_time"])
        boundary = freeze_legacy_decisions(self.run, person_codes=[self.person.code])
        packet = DecisionPacket.model_validate(boundary.decisions.get(person=self.person).packet)
        owner_history = [item for item in packet.known_evidence
                         if item.source_event_sequence == event.sequence]
        self.assertEqual(len(owner_history), 1)
        self.assertEqual(owner_history[0].value["reason_code"],
                         ActivityInterruptionReasonName.MEAL_SEAT_PATIENCE_EXPIRED.value)
        self.assertEqual(owner_history[0].value["wait_duration_seconds"], 300)
        body, _criteria = build_decision_body(packet, "d1:3b")
        provider_history = [item for item in body["state"]["known_evidence"]
                            if item["source_event_sequence"] == event.sequence]
        self.assertEqual(len(provider_history), 1)
        self.assertEqual(provider_history[0]["value"]["reason_code"],
                         ActivityInterruptionReasonName.MEAL_SEAT_PATIENCE_EXPIRED.value)
        self.assertIn("meal_seat_patience_expired", body["state"]["terms"])

    def test_selected_meal_keeps_its_window_on_the_travelling_activity(self):
        run = create_storm_hotel_run(person_count=12, seed=202612111, provider="scripted")
        person = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        person.hunger = 0.9
        person.thirst = person.fatigue = person.recreation = person.perceived_danger = 0
        person.known_location_codes = list(dict.fromkeys([*person.known_location_codes, "restaurant"]))
        person.save(update_fields=["hunger", "thirst", "fatigue", "recreation", "perceived_danger",
                                   "known_location_codes"])
        boundary = freeze_legacy_decisions(run, person_codes=[person.code])
        decision = boundary.decisions.get(person=person)
        packet = DecisionPacket.model_validate(decision.packet)
        meal = next(option for option in packet.options
                    if isinstance(option, DecisionOption) and option.activity_code == ActivityName.EAT.value)
        self.assertEqual(meal.service_window, MealWindowName.DINNER)

        decision.answer = {"option_id": meal.id}
        decision.status = DecisionRequest.Status.ANSWERED
        decision.save(update_fields=["answer", "status"])
        _apply_boundary(boundary.id)

        activity = person.activities.get(open_token=person.code)
        self.assertEqual(activity.activity_code, ActivityName.EAT.value)
        self.assertEqual(activity.service_window_code, MealWindowName.DINNER.value)
        self.assertFalse(MealRequest.objects.filter(activity=activity).exists())

    def test_service_entry_atomically_records_one_owner_scoped_meal_request(self):
        self.person.location = self.location
        self.person.save(update_fields=["location"])
        self.activity.origin = self.location
        self.activity.status = Activity.Status.RUNNING
        self.activity.service_window_code = MealWindowName.DINNER.value
        self.activity.wait_reason = ""
        self.activity.save(update_fields=["origin", "status", "service_window_code", "wait_reason"])

        advance_run(self.run)

        request = MealRequest.objects.get(activity=self.activity)
        self.assertEqual(request.run_id, self.run.id)
        self.assertEqual(request.person_id, self.person.id)
        self.assertEqual(request.service_location_id, self.location.id)
        self.assertEqual(request.service_window, MealWindowName.DINNER.value)
        self.assertEqual(request.status, MealRequestStatusName.PENDING.value)
        self.assertEqual(request.requested_at, request.causal_event.simulation_time)
        self.assertEqual(request.causal_decision_id, self.activity.causal_decision_id)
        self.assertEqual(request.causal_event.kind, MealServiceEventName.ORDER_PLACED.value)
        self.assertEqual(str(request.causal_event.payload["activity_id"]), str(self.activity.id))
        self.assertEqual(self.run.meal_requests.filter(activity=self.activity).count(), 1)

    def test_cook_work_exists_only_for_bounded_pending_meal_demand(self):
        from world.services import _ensure_meal_work

        self.person.location = self.location
        self.person.save(update_fields=["location"])
        self.activity.origin = self.location
        self.activity.service_window_code = MealWindowName.DINNER.value
        self.activity.save(update_fields=["origin", "service_window_code"])
        request = MealRequest.objects.create(
            run=self.run, person=self.person, activity=self.activity,
            service_location=self.location, service_window=MealWindowName.DINNER.value,
            requested_at=self.run.simulation_time, sequence=1,
            status=MealRequestStatusName.PENDING.value, causal_event=self.event,
        )

        actors = _ensure_meal_work(self.run)

        request.refresh_from_db()
        self.assertFalse(MealPreparation.objects.filter(request=request).exists())
        self.assertTrue(actors)
        task = self.run.staff_tasks.get(template_code=StaffWorkName.KITCHEN_PREPARATION.value)
        self.assertEqual(task.target.code, "kitchen")
        self.assertEqual(task.meal_service_location_id, self.location.pk)
        self.assertEqual(task.status, StaffTask.Status.AVAILABLE)
        self.assertGreater(task.expires_at, self.run.simulation_time)

        cook = self.run.people.filter(code__in=actors, job_code=StaffJobName.COOK.value).order_by("code").first()
        self.assertIsNotNone(cook)
        boundary = freeze_legacy_decisions(self.run, person_codes=[cook.code])
        decision = boundary.decisions.get(person=cook)
        packet = DecisionPacket.model_validate(decision.packet)
        self.assertEqual(packet.meal_slot_capacity, self.run.meal_slot_capacity)
        self.assertNotIn(TraitName.COOKING_SKILL.value, packet.person.traits)
        accept = next(option for option in packet.options
                      if isinstance(option, StaffWorkOption)
                      and option.task_id == task.code
                      and option.action == StaffWorkActionName.ACCEPT)
        decision.answer = {"option_id": accept.id}
        decision.status = DecisionRequest.Status.ANSWERED
        decision.save(update_fields=["answer", "status"])
        _apply_boundary(boundary.id)

        request.refresh_from_db()
        task.refresh_from_db()
        self.assertEqual(request.status, MealRequestStatusName.PENDING.value)
        self.assertFalse(MealPreparation.objects.filter(request=request).exists())
        self.assertEqual(task.owner_id, cook.id)

    def test_meal_assignment_failure_rolls_back_advance_and_can_retry_once(self):
        run = self.run
        Activity.objects.filter(
            run=run, person__role=Person.Role.GUEST, status__in=OPEN_ACTIVITY_STATUSES,
        ).update(status=Activity.Status.CANCELLED, open_token=None, wait_reason="")
        task = add_kitchen_work_fixture(run, code="atomic-meal-assignment")
        request = run.meal_requests.get(status=MealRequestStatusName.PENDING.value)
        cook = run.people.filter(
            code__in=task.causal_event.actors,
            role=Person.Role.STAFF,
            job_code__in=[StaffJobName.COOK.value, StaffJobName.HEAD_CHEF.value],
        ).order_by("code").first()
        self.assertIsNotNone(cook)
        Activity.objects.filter(
            run=run, person=cook, status__in=OPEN_ACTIVITY_STATUSES,
        ).update(status=Activity.Status.CANCELLED, open_token=None, wait_reason="")
        cook.location = run.locations.get(code="kitchen")
        cook.save(update_fields=["location"])

        boundary = freeze_legacy_decisions(run, person_codes=[cook.code])
        decision = boundary.decisions.get(person=cook)
        packet = DecisionPacket.model_validate(decision.packet)
        accept = next(option for option in packet.options
                      if isinstance(option, StaffWorkOption)
                      and option.task_id == task.code
                      and option.action == StaffWorkActionName.ACCEPT)
        decision.answer = {"option_id": accept.id}
        decision.status = DecisionRequest.Status.ANSWERED
        decision.save(update_fields=["answer", "status"])

        _apply_boundary(boundary.pk)
        original_save = MealPreparation.save

        def save_then_fail(preparation, *args, **kwargs):
            original_save(preparation, *args, **kwargs)
            raise RuntimeError("injected preparation persistence failure")

        failed_at = None
        failed_runtime = None
        runtime = None
        with patch.object(MealPreparation, "save", new=save_then_fail):
            for _ in range(8):
                if runtime is None or runtime.invalidated:
                    runtime = create_run_runtime(run)
                run.refresh_from_db()
                before = (run.simulation_time, run.revision)
                try:
                    advance_run(run, runtime=runtime)
                except RuntimeError as error:
                    self.assertEqual(str(error), "injected preparation persistence failure")
                    failed_at = before
                    failed_runtime = runtime
                    break
        self.assertIsNotNone(failed_at, "the real engine never reached meal preparation persistence")
        self.assertIsNotNone(failed_runtime)
        self.assertTrue(
            failed_runtime.invalidated,
            "a direct advance_run caller must discard its already-advanced runtime after rollback",
        )

        request.refresh_from_db()
        task.refresh_from_db()
        run.refresh_from_db()
        slot = run.meal_cook_slots.filter(cook=cook).order_by("slot_number").first()
        slot.refresh_from_db()
        self.assertEqual(request.status, MealRequestStatusName.PENDING.value)
        self.assertFalse(MealPreparation.objects.filter(request=request).exists())
        self.assertIsNone(slot.current_preparation_id)
        self.assertFalse(run.events.filter(
            kind=MealServiceEventName.ORDER_ASSIGNED.value, payload__request_id=request.pk,
        ).exists())
        self.assertEqual((run.simulation_time, run.revision), failed_at)
        self.assertEqual(task.status, StaffTask.Status.CLAIMED)
        self.assertEqual(task.owner_id, cook.id)

        runtime = create_run_runtime(run)
        advance_run(run, runtime=runtime)
        self.assertTrue(run.events.filter(
            kind=MealServiceEventName.PREPARATION_STARTED.value,
            payload__task_id=task.code,
        ).exists())

        request.refresh_from_db()
        task.refresh_from_db()
        run.refresh_from_db()
        slot.refresh_from_db()
        self.assertEqual(request.status, MealRequestStatusName.PREPARING.value)
        self.assertEqual(MealPreparation.objects.filter(request=request).count(), 1)
        self.assertIsNotNone(slot.current_preparation_id)
        self.assertEqual(run.events.filter(
            kind=MealServiceEventName.ORDER_ASSIGNED.value, payload__request_id=request.pk,
        ).count(), 1)
        self.assertEqual(task.status, StaffTask.Status.CLAIMED)
        self.assertEqual(task.owner_id, cook.id)
        self.assertGreater(run.revision, failed_at[1])

        for _ in range(12):
            run.refresh_from_db()
            if runtime.invalidated:
                runtime = create_run_runtime(run)
            advance_run(run, runtime=runtime)
            request.refresh_from_db()
            if request.status in (
                    MealRequestStatusName.READY.value,
                    MealRequestStatusName.SERVED.value,
            ):
                break
        self.assertIn(request.status, (
            MealRequestStatusName.READY.value,
            MealRequestStatusName.SERVED.value,
        ))
        self.assertEqual(MealPreparation.objects.filter(request=request).count(), 1)
        self.assertEqual(run.events.filter(
            kind=MealServiceEventName.ORDER_READY.value,
            payload__request_id=request.pk,
        ).count(), 1)

    def test_new_cook_start_assigns_pending_orders_through_advance_run(self):
        from world.services import _eligible_staff_codes, _ensure_meal_work

        run = self.run
        now = run.simulation_time
        run.meal_slot_capacity = 2
        run.save(update_fields=["meal_slot_capacity"])
        restaurant = run.locations.get(code="restaurant")
        kitchen = run.locations.get(code="kitchen")
        guests = list(run.people.filter(role=Person.Role.GUEST).order_by("code")[:2])
        active_table_ids = run.restaurant_table_claims.filter(
            released_at__isnull=True,
        ).values_list("table_id", flat=True)
        tables = list(run.restaurant_tables.exclude(pk__in=active_table_ids).order_by("code")[:2])
        self.assertEqual(len(tables), 2)

        request_sequence = (run.meal_requests.aggregate(value=Max("sequence"))["value"] or 0) + 1
        event_sequence = (run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1
        requests = []
        for offset, (guest, table) in enumerate(zip(guests[:1], tables[:1], strict=True)):
            Activity.objects.filter(
                run=run, person=guest, status__in=OPEN_ACTIVITY_STATUSES,
            ).update(status=Activity.Status.CANCELLED, open_token=None, wait_reason="")
            guest.location = restaurant
            guest.save(update_fields=["location"])
            activity = Activity.objects.create(
                run=run, person=guest, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
                activity_code=ActivityName.EAT.value, status=Activity.Status.WAITING_RESOURCE,
                origin=restaurant, target=restaurant, route=[], route_index=0,
                stage=ActivityStageName.SERVICE.value, created_sequence=900 + offset,
                started_at=now, due_at=now + 600, duration_seconds=600,
                remaining_seconds=600, service_window_code=MealWindowName.DINNER.value,
                wait_reason=ActivityWaitReasonName.MEAL_PREPARATION.value,
                open_token=guest.code,
            )
            table_claim = RestaurantTableClaim.objects.create(
                run=run, table=table, cohort_code=f"cook-start-{guest.code}",
                active_table_code=table.code, claimed_at=now,
            )
            order_event = WorldEvent.objects.create(
                run=run, sequence=event_sequence + offset, simulation_time=now,
                kind=MealServiceEventName.ORDER_PLACED.value,
                actors=[guest.code], location=restaurant,
                payload={"activity_id": str(activity.pk), "table_code": table.code,
                         "table_claim_code": table_claim.cohort_code},
            )
            requests.append(MealRequest.objects.create(
                run=run, person=guest, activity=activity, service_location=restaurant,
                service_window=MealWindowName.DINNER.value, requested_at=now,
                sequence=request_sequence + offset,
                status=MealRequestStatusName.PENDING.value,
                causal_event=order_event, table_claim=table_claim,
            ))

        available_actors = _ensure_meal_work(run)
        on_shift_cooks = set(_eligible_staff_codes(
            run, STAFF_WORK_DEFINITIONS[StaffWorkName.KITCHEN_PREPARATION],
        ))
        available_cooks = list(run.people.filter(
            code__in=available_actors & on_shift_cooks,
            job_code=StaffJobName.COOK.value,
        ).order_by("code"))
        self.assertGreaterEqual(len(available_cooks), 2)
        cook = available_cooks[0]
        Activity.objects.filter(
            run=run, person=cook, status__in=OPEN_ACTIVITY_STATUSES,
        ).update(status=Activity.Status.CANCELLED, open_token=None, wait_reason="")
        cook.location = kitchen
        cook.save(update_fields=["location"])
        task = run.staff_tasks.get(
            template_code=StaffWorkName.KITCHEN_PREPARATION.value,
            status=StaffTask.Status.AVAILABLE,
            meal_service_location=restaurant,
        )

        boundary = freeze_legacy_decisions(run, person_codes=[cook.code])
        decision = boundary.decisions.get(person=cook)
        packet = DecisionPacket.model_validate(decision.packet)
        accepted = next(option for option in packet.options
                        if isinstance(option, StaffWorkOption)
                        and option.task_id == task.code
                        and option.action == StaffWorkActionName.ACCEPT)
        decision.answer = {"option_id": accepted.id}
        decision.status = DecisionRequest.Status.ANSWERED
        decision.save(update_fields=["answer", "status"])
        _apply_boundary(boundary.id)

        task.refresh_from_db()
        self.assertEqual(task.owner_id, cook.id)
        self.assertEqual(task.causal_decision_id, decision.id)
        task_activity = Activity.objects.get(run=run, staff_task=task, person=cook)
        self.assertEqual(task_activity.target_id, kitchen.id)
        for request in requests:
            request.refresh_from_db()
            self.assertEqual(request.status, MealRequestStatusName.PENDING.value)
        self.assertFalse(run.meal_preparations.exists())

        runtime = None
        for _ in range(8):
            if runtime is None or runtime.invalidated:
                runtime = create_run_runtime(run)
            advance_run(run, runtime=runtime)
            run.refresh_from_db()
            started = [event for event in run.events.filter(
                kind=MealServiceEventName.PREPARATION_STARTED.value,
            ) if event.payload.get("task_id") == task.code]
            if started:
                break
            for request in requests:
                request.refresh_from_db()
                self.assertEqual(request.status, MealRequestStatusName.PENDING.value)
            self.assertFalse(run.meal_preparations.filter(task=task).exists())
        self.assertEqual(len(started), 1)
        start_event = started[0]
        task_activity.refresh_from_db()
        self.assertEqual(start_event.actors, [cook.code])
        self.assertEqual(str(start_event.payload["activity_id"]), str(task_activity.pk))
        self.assertEqual(task_activity.status, Activity.Status.RUNNING)
        self.assertEqual(start_event.simulation_time, run.simulation_time)
        self.assertEqual(start_event.simulation_time, task_activity.started_at)
        self.assertTrue(
            runtime.invalidated,
            "persisting new meal preparation timers must rebuild the retained environment",
        )

        preparations = list(run.meal_preparations.filter(task=task).select_related(
            "request__causal_event", "slot", "causal_event",
        ).order_by("sequence"))
        self.assertEqual(len(preparations), 1)
        self.assertEqual([item.request.sequence for item in preparations],
                         [item.sequence for item in requests])
        for request in requests:
            request.refresh_from_db()
            self.assertEqual(request.status, MealRequestStatusName.PREPARING.value)
        self.assertEqual({item.status for item in preparations},
                         {MealPreparation.Status.PREPARING})
        self.assertTrue(all(item.completed_at is None for item in preparations))
        self.assertEqual(run.meal_requests.count(), 1)
        self.assertEqual(run.events.filter(
            kind=MealServiceEventName.PREPARATION_STARTED.value,
            payload__task_id=task.code,
        ).count(), 1)
        assignments = list(run.events.filter(
            kind=MealServiceEventName.ORDER_ASSIGNED.value,
            causal_decision=decision,
        ).order_by("sequence"))
        self.assertEqual(len(assignments), 1)
        self.assertEqual({event.causal_decision_id for event in assignments}, {decision.id})
        self.assertEqual([event.causal_event_sequence for event in assignments],
                         [request.causal_event.sequence for request in requests])
        self.assertEqual([event.payload["request_id"] for event in assignments],
                         [request.id for request in requests])
        self.assertEqual({event.payload["task_id"] for event in assignments}, {task.code})
        self.assertEqual({event.payload["cook_person_id"] for event in assignments}, {cook.code})
        self.assertEqual(len({event.payload["slot_number"] for event in assignments}), 1)
        for preparation, assignment in zip(preparations, assignments, strict=True):
            preparation.refresh_from_db()
            preparation.slot.refresh_from_db()
            self.assertEqual(preparation.causal_event_id, assignment.id)
            self.assertEqual(preparation.task_id, task.id)
            self.assertEqual(preparation.slot.cook_id, cook.id)
            self.assertEqual(preparation.slot.current_preparation_id, preparation.id)
            self.assertEqual(assignment.payload["slot_number"], preparation.slot.slot_number)

        late_guest = guests[1]
        Activity.objects.filter(
            run=run, person=late_guest, status__in=OPEN_ACTIVITY_STATUSES,
        ).update(status=Activity.Status.CANCELLED, open_token=None, wait_reason="")
        late_guest.location = restaurant
        late_guest.save(update_fields=["location"])
        late_activity = Activity.objects.create(
            run=run, person=late_guest, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.EAT.value, status=Activity.Status.RUNNING,
            origin=restaurant, target=restaurant, route=[], route_index=0,
            stage=ActivityStageName.SERVICE.value,
            created_sequence=10_000, started_at=run.simulation_time,
            due_at=run.simulation_time + 600, duration_seconds=600,
            remaining_seconds=600, service_window_code=MealWindowName.DINNER.value,
            open_token=late_guest.code,
        )

        advance_run(run)

        late_request = MealRequest.objects.get(activity=late_activity)
        start_event.refresh_from_db()
        late_order_event = late_request.causal_event
        self.assertEqual(late_order_event.simulation_time, start_event.simulation_time)
        self.assertLess(start_event.sequence, late_order_event.sequence)
        late_request.refresh_from_db()
        self.assertEqual(late_request.status, MealRequestStatusName.PENDING.value)
        self.assertFalse(run.meal_preparations.filter(request=late_request).exists())
        self.assertFalse(run.events.filter(
            kind=MealServiceEventName.ORDER_ASSIGNED.value,
            payload__request_id=late_request.pk,
        ).exists())
        later_task = run.staff_tasks.filter(
            template_code=StaffWorkName.KITCHEN_PREPARATION.value,
            status=StaffTask.Status.AVAILABLE,
            meal_service_location=restaurant,
        ).exclude(pk=task.pk).first()
        self.assertIsNotNone(later_task)
        self.assertGreater(later_task.causal_event.sequence, late_order_event.sequence)

    def test_pending_orders_use_free_slots_of_an_already_claimed_cook(self):
        from world.services import _ensure_meal_work

        restaurant = self.run.locations.get(code="restaurant")
        guests = list(self.run.people.filter(role=Person.Role.GUEST).order_by("code")[:2])
        for sequence, guest in enumerate(guests, start=1):
            activity = Activity.objects.create(
                run=self.run, person=guest, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
                activity_code=ActivityName.EAT.value, status=Activity.Status.WAITING_RESOURCE,
                origin=restaurant, target=restaurant, route=[], route_index=0,
                stage=ActivityStageName.SERVICE.value, created_sequence=900 + sequence,
                started_at=self.run.simulation_time, due_at=self.run.simulation_time + 600,
                duration_seconds=600, remaining_seconds=600,
                service_window_code=MealWindowName.DINNER.value,
            )
            MealRequest.objects.create(
                run=self.run, person=guest, activity=activity, service_location=restaurant,
                service_window=MealWindowName.DINNER.value, requested_at=self.run.simulation_time,
                sequence=sequence, status=MealRequestStatusName.PENDING.value,
                causal_event=self.event,
            )
        cook = self.run.people.filter(job_code=StaffJobName.COOK.value).order_by("code").first()
        kitchen = self.run.locations.get(code="kitchen")
        task = StaffTask.objects.create(
            run=self.run, code="already-claimed-cook", template_code=StaffWorkName.KITCHEN_PREPARATION.value,
            status=StaffTask.Status.CLAIMED, target=kitchen, meal_service_location=restaurant,
            meal_service_window=MealWindowName.DINNER.value,
            available_at=self.run.simulation_time, expires_at=self.run.simulation_time + 3600,
            owner=cook, causal_event=self.event,
        )
        Activity.objects.create(
            run=self.run, person=cook, kind=ActivityKindName.STAFF_WORK.value,
            activity_code=StaffWorkName.KITCHEN_PREPARATION.value, staff_task=task,
            status=Activity.Status.RUNNING, origin=kitchen, target=kitchen,
            route=[], route_index=0, stage=ActivityStageName.SERVICE.value,
            created_sequence=990, started_at=self.run.simulation_time,
            due_at=self.run.simulation_time + 3600, duration_seconds=3600,
            remaining_seconds=3600, open_token=cook.code,
        )
        self.assertEqual(self.run.meal_cook_slots.filter(cook=cook, current_preparation__isnull=True).count(),
                         self.run.meal_slot_capacity)

        _ensure_meal_work(self.run)

        self.assertEqual(self.run.staff_tasks.filter(
            template_code=StaffWorkName.KITCHEN_PREPARATION.value,
            status=StaffTask.Status.AVAILABLE,
        ).count(), 0)
        assigned = _assign_meal_preparations(self.run, task, self.event)
        self.assertEqual(assigned, 2)
        self.assertEqual(self.run.meal_preparations.filter(task=task).count(), 2)
        self.assertEqual(self.run.meal_requests.filter(
            status=MealRequestStatusName.PREPARING.value,
        ).count(), 2)

        for sequence in (3, 4):
            guest = self.run.people.filter(role=Person.Role.GUEST).order_by("code")[sequence - 1]
            activity = Activity.objects.create(
                run=self.run, person=guest, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
                activity_code=ActivityName.EAT.value, status=Activity.Status.WAITING_RESOURCE,
                origin=restaurant, target=restaurant, route=[], route_index=0,
                stage=ActivityStageName.SERVICE.value, created_sequence=900 + sequence,
                started_at=self.run.simulation_time, due_at=self.run.simulation_time + 600,
                duration_seconds=600, remaining_seconds=600,
                service_window_code=MealWindowName.DINNER.value,
            )
            MealRequest.objects.create(
                run=self.run, person=guest, activity=activity, service_location=restaurant,
                service_window=MealWindowName.DINNER.value, requested_at=self.run.simulation_time,
                sequence=sequence, status=MealRequestStatusName.PENDING.value,
                causal_event=self.event,
            )
        self.assertEqual(_assign_meal_preparations(self.run, task, self.event), 2)

        guest = self.run.people.filter(role=Person.Role.GUEST).order_by("code")[4]
        activity = Activity.objects.create(
            run=self.run, person=guest, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.EAT.value, status=Activity.Status.WAITING_RESOURCE,
            origin=restaurant, target=restaurant, route=[], route_index=0,
            stage=ActivityStageName.SERVICE.value, created_sequence=905,
            started_at=self.run.simulation_time, due_at=self.run.simulation_time + 600,
            duration_seconds=600, remaining_seconds=600,
            service_window_code=MealWindowName.DINNER.value,
        )
        MealRequest.objects.create(
            run=self.run, person=guest, activity=activity, service_location=restaurant,
            service_window=MealWindowName.DINNER.value, requested_at=self.run.simulation_time,
            sequence=5, status=MealRequestStatusName.PENDING.value, causal_event=self.event,
        )
        _ensure_meal_work(self.run)
        self.assertEqual(self.run.staff_tasks.filter(
            template_code=StaffWorkName.KITCHEN_PREPARATION.value,
            meal_service_location=restaurant, status=StaffTask.Status.AVAILABLE,
        ).count(), 1)

    def test_scheduled_meal_task_covers_its_pending_occurrence_without_duplicate(self):
        from world.services import _ensure_meal_work

        opening_at, closing_at = 18 * 3_600, 20 * 3_600
        self.activity.service_window_code = MealWindowName.DINNER.value
        self.activity.save(update_fields=["service_window_code"])
        request = MealRequest.objects.create(
            run=self.run, person=self.person, activity=self.activity, service_location=self.location,
            service_window=MealWindowName.DINNER.value, requested_at=self.run.simulation_time,
            occurrence_open_at=opening_at, occurrence_close_at=closing_at,
            sequence=1, status=MealRequestStatusName.PENDING.value, causal_event=self.event,
        )
        task = StaffTask.objects.create(
            run=self.run, code="scheduled-dinner-task",
            template_code=StaffWorkName.KITCHEN_PREPARATION.value,
            status=StaffTask.Status.SCHEDULED, target=self.run.locations.get(code="kitchen"),
            meal_service_location=self.location, meal_service_window=MealWindowName.DINNER.value,
            meal_window_open_at=opening_at, meal_window_close_at=closing_at,
            available_at=self.run.simulation_time + 1, expires_at=closing_at,
            causal_event=self.event,
        )

        affected = _ensure_meal_work(self.run)

        self.assertEqual(self.run.staff_tasks.filter(
            template_code=StaffWorkName.KITCHEN_PREPARATION.value,
            meal_service_location=self.location, meal_service_window=MealWindowName.DINNER.value,
            meal_window_open_at=opening_at, meal_window_close_at=closing_at,
        ).count(), 1)
        self.assertEqual(affected, set())
        self.assertEqual(request.status, MealRequestStatusName.PENDING.value)
        task.refresh_from_db()
        self.assertEqual(task.status, StaffTask.Status.SCHEDULED)

    def test_cook_task_does_not_claim_meal_orders_before_a_cook_accepts(self):
        from world.services import _ensure_meal_work

        self.person.location = self.location
        self.person.save(update_fields=["location"])
        self.activity.origin = self.location
        self.activity.service_window_code = MealWindowName.DINNER.value
        self.activity.save(update_fields=["origin", "service_window_code"])
        request = MealRequest.objects.create(
            run=self.run, person=self.person, activity=self.activity,
            service_location=self.location, service_window=MealWindowName.DINNER.value,
            requested_at=self.run.simulation_time, sequence=1,
            status=MealRequestStatusName.PENDING.value, causal_event=self.event,
        )

        actors = _ensure_meal_work(self.run)

        request.refresh_from_db()
        self.assertFalse(MealPreparation.objects.filter(request=request).exists())
        task = self.run.staff_tasks.get(template_code=StaffWorkName.KITCHEN_PREPARATION.value)
        self.assertEqual(task.status, StaffTask.Status.AVAILABLE)
        self.assertEqual(task.target.code, "kitchen")
        self.assertEqual(task.meal_service_location_id, self.location.pk)
        self.assertTrue(actors)

    def test_accepted_cook_fills_independent_slots_from_oldest_orders(self):
        from world.services import _ensure_meal_work

        run = create_storm_hotel_run(
            person_count=20, seed=202612112, provider="scripted", meal_slot_capacity=2,
        )
        restaurant = run.locations.get(code="restaurant")
        guests = list(run.people.filter(role=Person.Role.GUEST).order_by("code")[:5])
        cause = run.events.order_by("sequence").first()
        for sequence, guest in enumerate(guests, start=1):
            activity = Activity.objects.create(
                run=run, person=guest, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
                activity_code=ActivityName.EAT.value, status=Activity.Status.WAITING_RESOURCE,
                origin=restaurant, target=restaurant, route=[], route_index=0,
                stage=ActivityStageName.SERVICE.value, created_sequence=200 + sequence,
                started_at=run.simulation_time, due_at=run.simulation_time + 600,
                duration_seconds=600, remaining_seconds=600,
                service_window_code=MealWindowName.DINNER.value,
            )
            MealRequest.objects.create(
                run=run, person=guest, activity=activity, service_location=restaurant,
                service_window=MealWindowName.DINNER.value, requested_at=run.simulation_time,
                sequence=sequence, status=MealRequestStatusName.PENDING.value, causal_event=cause,
            )

        actors = _ensure_meal_work(run)
        tasks = list(run.staff_tasks.filter(
            template_code=StaffWorkName.KITCHEN_PREPARATION.value,
            status=StaffTask.Status.AVAILABLE,
        ).order_by("code"))
        cooks = list(run.people.filter(code__in=actors, job_code=StaffJobName.COOK.value).order_by("code"))
        self.assertGreaterEqual(len(tasks), 2)
        self.assertGreaterEqual(len(cooks), 2)
        boundary = freeze_legacy_decisions(run, person_codes=[person.code for person in cooks[:2]])
        for cook, task in zip(cooks[:2], tasks[:2]):
            decision = boundary.decisions.get(person=cook)
            packet = DecisionPacket.model_validate(decision.packet)
            option = next(option for option in packet.options
                          if isinstance(option, StaffWorkOption)
                          and option.task_id == task.code
                          and option.action == StaffWorkActionName.ACCEPT)
            decision.answer = {"option_id": option.id}
            decision.status = DecisionRequest.Status.ANSWERED
            decision.save(update_fields=["answer", "status"])

        _apply_boundary(boundary.id)
        with self.assertRaisesRegex(DecisionError, "already applied"):
            _apply_boundary(boundary.id)

        tasks = list(run.staff_tasks.filter(
            template_code=StaffWorkName.KITCHEN_PREPARATION.value,
            owner__in=cooks[:2], status=StaffTask.Status.CLAIMED,
        ).select_related("owner").order_by("code"))
        self.assertEqual(len(tasks), 2)
        for cook, task in zip(cooks[:2], tasks):
            with transaction.atomic():
                _assign_meal_preparations(run, task, task.causal_event)
        preparations = list(run.meal_preparations.select_related("request", "slot").order_by("sequence"))
        self.assertEqual([item.request.sequence for item in preparations], [1, 2, 3, 4])
        self.assertEqual([item.slot.slot_number for item in preparations], [1, 2, 1, 2])
        self.assertEqual(run.meal_requests.filter(status=MealRequestStatusName.PENDING.value).count(), 1)
        self.assertEqual(run.meal_cook_slots.filter(current_preparation__isnull=False).count(), 4)

    def test_later_order_waits_for_a_distinct_task_when_a_cook_slot_frees(self):
        run = create_storm_hotel_run(
            person_count=20, seed=202612113, provider="scripted", meal_slot_capacity=2,
            restaurant_table_capacities=[1, 1],
        )
        now = run.simulation_time
        restaurant = run.locations.get(code="restaurant")
        kitchen = run.locations.get(code="kitchen")
        guests = list(run.people.filter(role=Person.Role.GUEST).order_by("code")[:2])
        prior_guest, arriving_guest = guests
        for guest in guests:
            guest.location = restaurant
            guest.save(update_fields=["location"])

        prior_activity = Activity.objects.create(
            run=run, person=prior_guest, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.EAT.value, status=Activity.Status.WAITING_RESOURCE,
            origin=restaurant, target=restaurant, route=[], route_index=0,
            stage=ActivityStageName.SERVICE.value,
            created_sequence=1, started_at=now, due_at=now + 3_600,
            duration_seconds=3_600, remaining_seconds=3_600,
            service_window_code=MealWindowName.DINNER.value,
            wait_reason=ActivityWaitReasonName.MEAL_PREPARATION.value,
            resource_requested_at=now, open_token=prior_guest.code,
        )
        order_event = WorldEvent.objects.create(
            run=run, sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
            simulation_time=now, kind=MealServiceEventName.ORDER_PLACED.value,
            actors=[prior_guest.code], location=restaurant,
            payload={"activity_id": str(prior_activity.pk),
                     "service_window": MealWindowName.DINNER.value},
        )
        prior_table = run.restaurant_tables.order_by("code").first()
        prior_claim = RestaurantTableClaim.objects.create(
            run=run, table=prior_table, cohort_code="late-order-prior-cohort",
            active_table_code=prior_table.code, claimed_at=now,
        )
        prior_request = MealRequest.objects.create(
            run=run, person=prior_guest, activity=prior_activity, service_location=restaurant,
            service_window=MealWindowName.DINNER.value, requested_at=now, sequence=1,
            status=MealRequestStatusName.PREPARING.value, causal_event=order_event,
            table_claim=prior_claim,
        )
        cook = run.people.get(code="staff-cook-3")
        cook.location = kitchen
        cook.save(update_fields=["location"])
        task = StaffTask.objects.create(
            run=run, code="late-order-active-cook", template_code=StaffWorkName.KITCHEN_PREPARATION.value,
            status=StaffTask.Status.CLAIMED, target=kitchen, meal_service_location=restaurant,
            available_at=now, expires_at=now + 7_200, owner=cook, causal_event=order_event,
        )
        occupied_slot = run.meal_cook_slots.get(cook=cook, slot_number=1)
        prior_preparation = MealPreparation.objects.create(
            run=run, code="late-order-prior-preparation", sequence=1, request=prior_request,
            active_request=prior_request,
            task=task, slot=occupied_slot, status=MealPreparation.Status.PREPARING,
            started_at=now, due_at=now, duration_seconds=3_600,
            remaining_seconds=0, causal_event=order_event,
        )
        occupied_slot.current_preparation = prior_preparation
        occupied_slot.save(update_fields=["current_preparation"])
        task_activity = Activity.objects.create(
            run=run, person=cook, kind=ActivityKindName.STAFF_WORK.value,
            activity_code=StaffWorkName.KITCHEN_PREPARATION.value, staff_task=task,
            status=Activity.Status.RUNNING, origin=kitchen, target=kitchen,
            route=[], route_index=0, stage=ActivityStageName.SERVICE.value,
            created_sequence=2, started_at=now, due_at=now + 7_200,
            duration_seconds=7_200, remaining_seconds=7_200, open_token=cook.code,
        )
        task_start_event = WorldEvent.objects.create(
            run=run, sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
            simulation_time=now, kind=MealServiceEventName.PREPARATION_STARTED.value,
            actors=[cook.code], location=kitchen,
            payload={"task_id": task.code, "task_code": task.template_code,
                     "activity_id": str(task_activity.pk)},
        )
        arriving_activity = Activity.objects.create(
            run=run, person=arriving_guest, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.EAT.value, status=Activity.Status.RUNNING,
            origin=restaurant, target=restaurant, route=[], route_index=0,
            stage=ActivityStageName.SERVICE.value, created_sequence=3,
            started_at=now, due_at=now + 3_600, duration_seconds=3_600,
            remaining_seconds=3_600, service_window_code=MealWindowName.DINNER.value,
            open_token=arriving_guest.code,
        )

        advance_run(run)

        late_request = MealRequest.objects.get(activity=arriving_activity)
        late_request.refresh_from_db()
        free_slot = run.meal_cook_slots.get(cook=cook, slot_number=2)
        prior_preparation.refresh_from_db()
        self.assertGreater(late_request.causal_event.sequence, task_start_event.sequence)
        self.assertEqual(late_request.status, MealRequestStatusName.PENDING.value)
        self.assertFalse(MealPreparation.objects.filter(request=late_request).exists())
        self.assertIsNone(free_slot.current_preparation_id)
        self.assertEqual(prior_preparation.slot_id, occupied_slot.pk)
        self.assertEqual(occupied_slot.current_preparation_id, prior_preparation.pk)
        self.assertFalse(run.events.filter(kind=MealServiceEventName.ORDER_ASSIGNED.value,
                                           payload__request_id=late_request.pk).exists())

        prior_preparation.refresh_from_db()
        task.refresh_from_db()
        late_request.refresh_from_db()
        self.assertEqual(prior_preparation.status, MealPreparation.Status.COMPLETE)
        self.assertEqual(task.status, StaffTask.Status.COMPLETE)
        self.assertIsNone(task.owner_id)
        self.assertEqual(late_request.status, MealRequestStatusName.PENDING.value)
        self.assertFalse(MealPreparation.objects.filter(request=late_request).exists())
        self.assertTrue(run.staff_tasks.filter(
            template_code=StaffWorkName.KITCHEN_PREPARATION.value,
            status=StaffTask.Status.AVAILABLE,
            meal_service_location=restaurant,
        ).exclude(pk=task.pk).exists())

    def test_stale_meal_task_is_expired_without_claiming_an_order(self):
        from world.services import _ensure_meal_work

        self.person.location = self.location
        self.person.save(update_fields=["location"])
        self.activity.origin = self.location
        self.activity.service_window_code = MealWindowName.DINNER.value
        self.activity.save(update_fields=["origin", "service_window_code"])
        request = MealRequest.objects.create(
            run=self.run, person=self.person, activity=self.activity,
            service_location=self.location, service_window=MealWindowName.DINNER.value,
            requested_at=self.run.simulation_time, sequence=1,
            status=MealRequestStatusName.PENDING.value, causal_event=self.event,
        )
        actors = _ensure_meal_work(self.run)
        task = self.run.staff_tasks.get(template_code=StaffWorkName.KITCHEN_PREPARATION.value)
        cook = self.run.people.filter(code__in=actors, job_code=StaffJobName.COOK.value).order_by("code").first()
        boundary = freeze_legacy_decisions(self.run, person_codes=[cook.code])
        decision = boundary.decisions.get(person=cook)
        packet = DecisionPacket.model_validate(decision.packet)
        accept = next(option for option in packet.options
                      if isinstance(option, StaffWorkOption)
                      and option.task_id == task.code
                      and option.action == StaffWorkActionName.ACCEPT)
        decision.answer = {"option_id": accept.id}
        decision.status = DecisionRequest.Status.ANSWERED
        decision.save(update_fields=["answer", "status"])
        request.status = MealRequestStatusName.CANCELLED.value
        request.save(update_fields=["status"])

        _apply_boundary(boundary.id)

        task.refresh_from_db()
        request.refresh_from_db()
        self.assertEqual(task.status, StaffTask.Status.EXPIRED)
        self.assertIsNone(task.owner_id)
        self.assertFalse(MealPreparation.objects.filter(request=request).exists())
        self.assertFalse(task.activities.exists())
        conflict = self.run.events.get(kind=StaffWorkEventName.CLAIM_CONFLICT.value)
        self.assertEqual(conflict.payload["conflict_reason"],
                         StaffTaskOfferConflictName.TASK_UNAVAILABLE.value)

    def test_pending_meal_waits_without_duplicate_preparation_when_all_on_shift_cooks_are_busy(self):
        from world.services import _ensure_meal_work

        self.person.location = self.location
        self.person.save(update_fields=["location"])
        self.activity.origin = self.location
        self.activity.service_window_code = MealWindowName.DINNER.value
        self.activity.save(update_fields=["origin", "service_window_code"])
        request = MealRequest.objects.create(
            run=self.run, person=self.person, activity=self.activity,
            service_location=self.location, service_window=MealWindowName.DINNER.value,
            requested_at=self.run.simulation_time, sequence=1,
            status=MealRequestStatusName.PENDING.value, causal_event=self.event,
        )
        cooks = [person for person in self.run.people.filter(
            job_code=StaffJobName.COOK.value,
        ).order_by("code") if staff_duty_context(person.staff_schedule_code, self.run.simulation_time)[1]
                          != StaffDutyStateName.OFF_SHIFT]
        self.assertTrue(cooks)
        kitchen = self.run.locations.get(code="kitchen")
        existing_task_count = self.run.staff_tasks.count()
        busy_tasks = [StaffTask.objects.create(
            run=self.run, code=f"busy-cook:{cook.code}",
            template_code=StaffWorkName.KITCHEN_PREPARATION.value,
            status=StaffTask.Status.CLAIMED, target=kitchen,
            meal_service_location=None,
            available_at=self.run.simulation_time, expires_at=self.run.simulation_time + 3600,
            owner=cook, causal_event=self.event,
        ) for cook in cooks]

        actors = _ensure_meal_work(self.run)

        request.refresh_from_db()
        self.assertEqual(actors, set())
        self.assertFalse(MealPreparation.objects.filter(request=request).exists())
        self.assertEqual(self.run.meal_preparations.count(), 0)
        self.assertEqual(self.run.staff_tasks.count(), existing_task_count + len(busy_tasks))

        busy_tasks[0].status = StaffTask.Status.COMPLETE
        busy_tasks[0].owner = None
        busy_tasks[0].save(update_fields=["status", "owner"])
        actors = _ensure_meal_work(self.run)

        request.refresh_from_db()
        self.assertTrue(actors)
        self.assertFalse(MealPreparation.objects.filter(request=request).exists())
        self.assertEqual(self.run.meal_preparations.count(), 0)
        self.assertEqual(self.run.staff_tasks.filter(
            template_code=StaffWorkName.KITCHEN_PREPARATION.value,
            meal_service_location=self.location,
            status=StaffTask.Status.AVAILABLE,
        ).count(), 1)

    def test_pending_meal_waits_until_qualified_cooks_return_from_break(self):
        from world.services import _ensure_meal_work

        run = self.run
        run.simulation_time = SECONDS_PER_DAY + 10 * 3_600 + 30 * 60
        run.save(update_fields=["simulation_time"])
        Person.objects.filter(run=run, job_code=StaffJobName.COOK.value).update(
            staff_schedule_code=StaffScheduleName.DAY_COOK_EARLY.value,
        )
        self.activity.service_window_code = MealWindowName.DINNER.value
        self.activity.save(update_fields=["service_window_code"])
        MealRequest.objects.create(
            run=run, person=self.person, activity=self.activity,
            service_location=self.location, service_window=MealWindowName.DINNER.value,
            requested_at=run.simulation_time, sequence=1,
            status=MealRequestStatusName.PENDING.value, causal_event=self.event,
        )

        self.assertEqual(_ensure_meal_work(run), set())
        self.assertEqual(run.meal_preparations.count(), 0)

        run.simulation_time = SECONDS_PER_DAY + 11 * 3_600
        run.save(update_fields=["simulation_time"])
        actors = _ensure_meal_work(run)

        self.assertTrue(actors)
        self.assertEqual(run.meal_preparations.count(), 0)
        self.assertFalse(MealPreparation.objects.filter(request=run.meal_requests.get()).exists())
        self.assertEqual(run.staff_tasks.filter(
            template_code=StaffWorkName.KITCHEN_PREPARATION.value,
            meal_service_location=self.location,
            status=StaffTask.Status.AVAILABLE,
        ).count(), 1)

    def test_pending_meal_creates_work_for_on_shift_cooks_in_interruptible_leisure(self):
        from world.services import _ensure_meal_work

        self.person.location = self.location
        self.person.save(update_fields=["location"])
        self.activity.origin = self.location
        self.activity.service_window_code = MealWindowName.DINNER.value
        self.activity.save(update_fields=["origin", "service_window_code"])
        MealRequest.objects.create(
            run=self.run, person=self.person, activity=self.activity,
            service_location=self.location, service_window=MealWindowName.DINNER.value,
            requested_at=self.run.simulation_time, sequence=1,
            status=MealRequestStatusName.PENDING.value, causal_event=self.event,
        )
        on_shift_cooks = [person for person in self.run.people.filter(
            job_code=StaffJobName.COOK.value,
        ) if staff_duty_context(person.staff_schedule_code, self.run.simulation_time)[1]
             != StaffDutyStateName.OFF_SHIFT]
        kitchen = self.run.locations.get(code="kitchen")
        Activity.objects.bulk_create([
            Activity(run=self.run, person=cook, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
                     activity_code=ActivityName.READ.value, status=Activity.Status.RUNNING,
                     origin=kitchen, target=kitchen, route=[], route_index=0,
                     stage=ActivityStageName.SERVICE.value, created_sequence=100 + index,
                     started_at=self.run.simulation_time, due_at=self.run.simulation_time + 600,
                     duration_seconds=600, remaining_seconds=600, open_token=cook.code)
            for index, cook in enumerate(on_shift_cooks)
        ])

        actors = _ensure_meal_work(self.run)

        self.assertEqual(self.run.meal_preparations.count(), 0)
        self.assertFalse(MealPreparation.objects.filter(request=self.run.meal_requests.get()).exists())
        task = self.run.staff_tasks.get(template_code=StaffWorkName.KITCHEN_PREPARATION.value)
        self.assertEqual(task.meal_service_location_id, self.location.pk)
        self.assertTrue({cook.code for cook in on_shift_cooks}.issubset(actors))

        cook = on_shift_cooks[0]
        boundary = freeze_legacy_decisions(
            self.run, person_codes=actors, allow_open_activity_person_codes=actors,
        )
        decision = boundary.decisions.get(person=cook)
        packet = DecisionPacket.model_validate(decision.packet)
        self.assertEqual(packet.active_activity.activity_code, ActivityName.READ)
        self.assertTrue(any(isinstance(option, StaffWorkOption)
                            and option.task_id == task.code
                            and option.action == StaffWorkActionName.ACCEPT
                            for option in packet.options))

    def test_new_scenario_does_not_seed_recurring_kitchen_preparation(self):
        self.assertFalse(self.run.staff_tasks.filter(
            template_code=StaffWorkName.KITCHEN_PREPARATION.value,
        ).exists())

    def test_cook_completion_releases_its_slot_and_eating_serves_once(self):
        guest = self.person
        guest.location = self.location
        guest.hunger = 0.9
        guest.save(update_fields=["location", "hunger"])
        self.activity.origin = self.location
        self.activity.target = self.location
        self.activity.status = Activity.Status.WAITING_RESOURCE
        self.activity.stage = ActivityStageName.SERVICE.value
        self.activity.service_window_code = MealWindowName.DINNER.value
        self.activity.wait_reason = ActivityWaitReasonName.MEAL_PREPARATION.value
        self.activity.duration_seconds = 1
        self.activity.remaining_seconds = 1
        self.activity.save(update_fields=["origin", "target", "status", "stage", "service_window_code",
                                          "wait_reason", "duration_seconds", "remaining_seconds"])
        request = MealRequest.objects.create(
            run=self.run, person=guest, activity=self.activity, service_location=self.location,
            service_window=MealWindowName.DINNER.value, requested_at=self.run.simulation_time,
            sequence=1, status=MealRequestStatusName.PENDING.value, causal_event=self.event,
        )
        cook = self.run.people.filter(job_code=StaffJobName.COOK.value).order_by("code").first()
        kitchen = self.run.locations.get(code="kitchen")
        cook.location = kitchen
        cook.save(update_fields=["location"])
        task = StaffTask.objects.create(
            run=self.run, code="meal-task-completion-test",
            template_code=StaffWorkName.KITCHEN_PREPARATION.value,
            status=StaffTask.Status.CLAIMED, target=kitchen, meal_service_location=self.location,
            available_at=self.run.simulation_time, expires_at=self.run.simulation_time + 3600,
            owner=cook, causal_event=self.event,
        )
        slot = self.run.meal_cook_slots.get(cook=cook, slot_number=1)
        preparation = MealPreparation.objects.create(
            run=self.run, code="meal-preparation-completion-test", sequence=1, request=request,
            active_request=request,
            task=task, slot=slot, status=MealPreparation.Status.PREPARING,
            started_at=self.run.simulation_time, due_at=self.run.simulation_time + 1,
            duration_seconds=1, remaining_seconds=1, causal_event=self.event,
        )
        slot.current_preparation = preparation
        slot.save(update_fields=["current_preparation"])
        request.status = MealRequestStatusName.PREPARING.value
        request.save(update_fields=["status"])
        cook_activity = Activity.objects.create(
            run=self.run, person=cook, kind=ActivityKindName.STAFF_WORK.value,
            activity_code=StaffWorkName.KITCHEN_PREPARATION.value,
            staff_task=task, status=Activity.Status.RUNNING, origin=kitchen, target=kitchen,
            route=[], route_index=0, stage=ActivityStageName.SERVICE.value,
            created_sequence=91, started_at=self.run.simulation_time,
            due_at=self.run.simulation_time + 1, duration_seconds=1, remaining_seconds=1,
            open_token=cook.code,
        )

        advance_run(self.run)

        request.refresh_from_db()
        preparation.refresh_from_db()
        slot.refresh_from_db()
        task.refresh_from_db()
        cook_activity.refresh_from_db()
        self.assertEqual(preparation.status, MealPreparation.Status.COMPLETE)
        self.assertIsNone(slot.current_preparation_id)
        self.assertEqual(request.status, MealRequestStatusName.READY.value)
        self.assertEqual(request.ready_at, self.run.simulation_time + 1)
        ready_event = self.run.events.get(
            kind=MealServiceEventName.ORDER_READY.value,
            payload__preparation_id=preparation.code,
        )
        self.assertEqual(task.status, StaffTask.Status.COMPLETE)
        self.assertIsNone(task.owner_id)
        self.assertEqual(task.completed_at, self.run.simulation_time + 1)
        self.assertEqual(cook_activity.status, Activity.Status.COMPLETE)
        self.assertEqual(cook_activity.completed_at, self.run.simulation_time + 1)
        staff_completion = self.run.events.get(
            kind=StaffWorkEventName.COMPLETED.value,
            payload__task_id=task.code,
        )
        activity_completion = self.run.events.get(
            kind=ActivityEventName.COMPLETED.value,
            activity_pk=cook_activity.pk,
        )
        self.assertLess(ready_event.sequence, staff_completion.sequence)
        self.assertLess(staff_completion.sequence, activity_completion.sequence)
        self.assertEqual(staff_completion.causal_event_sequence, ready_event.sequence)
        self.assertEqual(activity_completion.causal_event_sequence, staff_completion.sequence)
        self.assertGreaterEqual(float(guest.__class__.objects.get(pk=guest.pk).hunger), 0.9)

        resolve_decisions(self.run)
        advance_run(self.run)

        request.refresh_from_db()
        guest.refresh_from_db()
        self.assertEqual(request.status, MealRequestStatusName.SERVED.value)
        self.assertLess(float(guest.hunger), 0.9)
        self.assertEqual(self.run.events.filter(kind=MealServiceEventName.SERVED.value).count(), 1)
        served_event = self.run.events.get(
            kind=MealServiceEventName.SERVED.value, payload__request_id=request.pk,
        )
        eating_completion = self.run.events.get(
            kind=ActivityEventName.COMPLETED.value, activity_pk=self.activity.pk,
        )
        self.assertEqual(served_event.causal_event_sequence, eating_completion.sequence)
        self.assertEqual(served_event.actors, [guest.code])
        self.assertEqual(served_event.location_id, request.service_location_id)
        self.assertEqual(served_event.payload, {
            "request_id": request.pk,
            "preparation_id": preparation.code,
            "cook_id": cook.code,
            "preparation_seconds": preparation.duration_seconds,
        })

    def test_completed_preparation_refill_matches_rebuilt_runtime_outcome(self):
        run = self.run
        now = run.simulation_time
        run.meal_slot_capacity = 1
        run.meal_preparation_seconds = 10 * 60
        run.save(update_fields=["meal_slot_capacity", "meal_preparation_seconds"])

        prior_guest = self.person
        next_guest = run.people.filter(role=Person.Role.GUEST).exclude(pk=prior_guest.pk).order_by("code").first()
        self.assertIsNotNone(next_guest)
        Activity.objects.filter(
            run=run, person=next_guest, status__in=OPEN_ACTIVITY_STATUSES,
        ).update(status=Activity.Status.CANCELLED, open_token=None, wait_reason="")
        prior_guest.location = self.location
        prior_guest.save(update_fields=["location"])
        next_guest.location = self.location
        next_guest.save(update_fields=["location"])

        self.activity.status = Activity.Status.WAITING_RESOURCE
        self.activity.stage = ActivityStageName.SERVICE.value
        self.activity.service_window_code = MealWindowName.DINNER.value
        self.activity.wait_reason = ActivityWaitReasonName.MEAL_PREPARATION.value
        self.activity.duration_seconds = 600
        self.activity.remaining_seconds = 600
        self.activity.open_token = prior_guest.code
        self.activity.save(update_fields=[
            "status", "stage", "service_window_code", "wait_reason", "duration_seconds",
            "remaining_seconds", "open_token",
        ])
        next_activity = Activity.objects.create(
            run=run, person=next_guest, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.EAT.value, status=Activity.Status.WAITING_RESOURCE,
            origin=self.location, target=self.location, route=[], route_index=0,
            stage=ActivityStageName.SERVICE.value, created_sequence=902,
            started_at=now, due_at=now + 600, duration_seconds=600, remaining_seconds=600,
            service_window_code=MealWindowName.DINNER.value,
            wait_reason=ActivityWaitReasonName.MEAL_PREPARATION.value,
            open_token=next_guest.code,
        )

        def add_pending_request(activity, guest, sequence):
            event_sequence = (run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1
            order_event = WorldEvent.objects.create(
                run=run, sequence=event_sequence, simulation_time=now,
                kind=MealServiceEventName.ORDER_PLACED.value, actors=[guest.code],
                location=self.location,
                payload={"activity_id": str(activity.pk),
                         "service_window": MealWindowName.DINNER.value},
            )
            return MealRequest.objects.create(
                run=run, person=guest, activity=activity, service_location=self.location,
                service_window=MealWindowName.DINNER.value, requested_at=now,
                sequence=sequence, status=MealRequestStatusName.PENDING.value,
                causal_event=order_event,
            )

        prior_request = add_pending_request(self.activity, prior_guest, 1)
        next_request = add_pending_request(next_activity, next_guest, 2)
        prior_request.status = MealRequestStatusName.PREPARING.value
        prior_request.save(update_fields=["status"])

        cook = run.people.filter(job_code=StaffJobName.COOK.value).order_by("code").first()
        kitchen = run.locations.get(code="kitchen")
        cook.location = kitchen
        cook.save(update_fields=["location"])
        task = StaffTask.objects.create(
            run=run, code="meal-runtime-refill-task",
            template_code=StaffWorkName.KITCHEN_PREPARATION.value,
            status=StaffTask.Status.CLAIMED, target=kitchen, meal_service_location=self.location,
            meal_service_window=MealWindowName.DINNER.value,
            available_at=now, expires_at=now + 7_200, owner=cook, causal_event=self.event,
        )
        cook_activity = Activity.objects.create(
            run=run, person=cook, kind=ActivityKindName.STAFF_WORK.value,
            activity_code=StaffWorkName.KITCHEN_PREPARATION.value, staff_task=task,
            status=Activity.Status.RUNNING, origin=kitchen, target=kitchen,
            route=[], route_index=0, stage=ActivityStageName.SERVICE.value,
            created_sequence=903, started_at=now, due_at=now + 7_200,
            duration_seconds=7_200, remaining_seconds=7_200, open_token=cook.code,
        )
        start_event = WorldEvent.objects.create(
            run=run, sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
            simulation_time=now, kind=MealServiceEventName.PREPARATION_STARTED.value,
            actors=[cook.code], location=kitchen,
            payload={"task_id": task.code, "task_code": task.template_code,
                     "activity_id": str(cook_activity.pk)},
        )
        slot = run.meal_cook_slots.get(cook=cook, slot_number=1)
        prior_preparation = MealPreparation.objects.create(
            run=run, code="meal-runtime-refill-prior", sequence=1,
            request=prior_request, active_request=prior_request, task=task, slot=slot,
            status=MealPreparation.Status.PREPARING, started_at=now,
            due_at=now + run.meal_preparation_seconds,
            duration_seconds=run.meal_preparation_seconds,
            remaining_seconds=run.meal_preparation_seconds, causal_event=start_event,
        )
        slot.current_preparation = prior_preparation
        slot.save(update_fields=["current_preparation"])

        task_start_count = run.events.filter(
            kind=MealServiceEventName.PREPARATION_STARTED.value,
            payload__task_id=task.code,
        ).count()
        runtime = create_run_runtime(run)
        with patch("world.services.freeze_decisions", return_value=None):
            advance_result = advance_run(run, runtime=runtime)

        self.assertEqual(advance_result["new_decisions"], 0)
        prior_preparation.refresh_from_db()
        next_request.refresh_from_db()
        run.refresh_from_db()
        self.assertEqual(prior_preparation.status, MealPreparation.Status.COMPLETE)
        self.assertEqual(next_request.status, MealRequestStatusName.PREPARING.value)
        replacement = MealPreparation.objects.get(request=next_request)
        self.assertEqual(replacement.status, MealPreparation.Status.PREPARING.value)
        self.assertEqual(replacement.started_at, run.simulation_time)
        self.assertEqual(
            replacement.due_at, run.simulation_time + run.meal_preparation_seconds,
        )
        self.assertEqual(replacement.slot.current_preparation_id, replacement.pk)
        self.assertEqual(run.events.filter(
            kind=MealServiceEventName.PREPARATION_STARTED.value,
            payload__task_id=task.code,
        ).count(), task_start_count)
        assigned = run.events.get(
            kind=MealServiceEventName.ORDER_ASSIGNED.value,
            payload__request_id=next_request.pk,
        )
        self.assertEqual(assigned.causal_event_sequence, next_request.causal_event.sequence)

        rebuilt = create_run_runtime(run)
        from dataclasses import replace
        from world.kitchen.runtime_projection import project_committed_kitchen_preparations
        duplicate_projection = project_committed_kitchen_preparations(
            run, revision=run.revision,
        )
        source_revision = run.revision - 1
        runtime.owner_id = "current-runtime-owner"
        runtime.fencing_generation = 7
        wrong_owner_projection = replace(
            duplicate_projection, owner_id="stale-runtime-owner", fencing_generation=8,
        )
        with patch.object(runtime.engine, "deliver_committed_meal_preparations") as deliver:
            with self.assertRaisesRegex(RuntimeError, "stale owner generation"):
                runtime.reconcile_committed_meal_preparations(
                    wrong_owner_projection, source_revision=source_revision,
                    owner_id="stale-runtime-owner", fencing_generation=8,
                )
            deliver.assert_not_called()
        runtime.owner_id = None
        runtime.fencing_generation = None
        runtime.reconcile_committed_meal_preparations(
            duplicate_projection, source_revision=source_revision,
        )

        def next_ready_events(candidate):
            for _ in range(8):
                state = candidate.advance_one_boundary(run_id=run.pk, revision=candidate.revision)
                events = [item for item in state["events"]
                          if item["kind"] in (
                              MealServiceEventName.ORDER_READY.value,
                              MealServiceEventName.PREPARATION_BURNT.value,
                          ) and item.get("preparation_id") == replacement.code]
                if events or state["simulation_time"] >= replacement.due_at:
                    return events
            return []

        warm_events = next_ready_events(runtime)
        rebuilt_events = next_ready_events(rebuilt)
        self.assertEqual(len(rebuilt_events), 1,
                         "the SQL rebuild must schedule one committed refill outcome")
        self.assertEqual(len(warm_events), 1,
                         "duplicate delivery must not schedule a second refill outcome")
        self.assertEqual(
            warm_events,
            rebuilt_events,
            "the retained runtime must observe the same replacement preparation outcome as SQL rebuild",
        )

        self.assertEqual(warm_events[0]["kind"], MealServiceEventName.ORDER_READY.value)
        self.assertEqual(warm_events[0]["preparation_id"], replacement.code)
        conflicting_fact = replace(
            duplicate_projection.preparations[0], due_at=duplicate_projection.preparations[0].due_at + 1,
        )
        conflicting_projection = replace(
            duplicate_projection, preparations=(conflicting_fact,),
        )
        with self.assertRaisesRegex(RuntimeError, "Conflicting committed kitchen facts"):
            runtime.reconcile_committed_meal_preparations(
                conflicting_projection, source_revision=source_revision,
            )
        self.assertTrue(runtime.invalidated)

        run.refresh_from_db()
        delivery_failure_runtime = create_run_runtime(run)
        source_time = run.simulation_time
        source_revision = run.revision
        with (
            patch("world.services.freeze_decisions", return_value=None),
            patch(
                "world.run_runtime.RunRuntime.reconcile_committed_meal_preparations",
                side_effect=RuntimeError("injected post-commit delivery failure"),
            ) as failed_delivery,
        ):
            committed_result = advance_run(run, runtime=delivery_failure_runtime)
        failed_delivery.assert_called_once()
        run.refresh_from_db()
        self.assertFalse(committed_result["no_future_work"])
        self.assertTrue(delivery_failure_runtime.invalidated)
        self.assertGreater(run.simulation_time, source_time)
        self.assertEqual(run.revision, source_revision + 1)
        recovered = create_run_runtime(run)
        self.assertEqual(recovered.initial_snapshot["simulation_time"], run.simulation_time)
        replacement.refresh_from_db()
        if replacement.status == MealPreparation.Status.PREPARING:
            self.assertTrue(any(
                item["id"] == replacement.code
                for item in recovered.initial_snapshot["meal_preparations"]
            ))
        else:
            self.assertEqual(run.events.filter(
                kind=MealServiceEventName.ORDER_READY.value,
                payload__preparation_id=replacement.code,
            ).count(), 1)
    def test_preparing_meal_survives_database_boundary_reconstruction(self):
        guest = self.person
        guest.location = self.location
        guest.hunger = 0.9
        guest.save(update_fields=["location", "hunger"])
        self.activity.origin = self.location
        self.activity.target = self.location
        self.activity.status = Activity.Status.WAITING_RESOURCE
        self.activity.stage = ActivityStageName.SERVICE.value
        self.activity.service_window_code = MealWindowName.DINNER.value
        self.activity.wait_reason = ActivityWaitReasonName.MEAL_PREPARATION.value
        self.activity.duration_seconds = 600
        self.activity.remaining_seconds = 600
        self.activity.save(update_fields=["origin", "target", "status", "stage", "service_window_code",
                                          "wait_reason", "duration_seconds", "remaining_seconds"])
        cook = next(person for person in self.run.people.filter(
            job_code=StaffJobName.COOK.value,
        ).order_by("code") if staff_duty_context(person.staff_schedule_code, self.run.simulation_time)[1]
                    != StaffDutyStateName.OFF_SHIFT)
        kitchen = self.run.locations.get(code="kitchen")
        cook.location = kitchen
        cook.save(update_fields=["location"])
        task = StaffTask.objects.create(
            run=self.run, code="meal-task-reconstruction-test",
            template_code=StaffWorkName.KITCHEN_PREPARATION.value,
            status=StaffTask.Status.CLAIMED, target=kitchen, meal_service_location=self.location,
            available_at=self.run.simulation_time, expires_at=self.run.simulation_time + 3600,
            owner=cook, causal_event=self.event,
        )
        slot = self.run.meal_cook_slots.get(cook=cook, slot_number=1)
        table = RestaurantTable.objects.filter(run=self.run).order_by("seat_capacity", "code").first()
        table_claim = RestaurantTableClaim.objects.create(
            run=self.run, table=table, cohort_code=f"solo-{self.activity.pk}",
            active_table_code=table.code, claimed_at=self.run.simulation_time,
        )
        request = MealRequest.objects.create(
            run=self.run, person=guest, activity=self.activity, service_location=self.location,
            service_window=MealWindowName.DINNER.value, requested_at=self.run.simulation_time,
            sequence=1, status=MealRequestStatusName.PREPARING.value,
            causal_event=self.event, table_claim=table_claim,
        )
        preparation = MealPreparation.objects.create(
            run=self.run, code="meal-preparation-reconstruction-test", sequence=1,
            request=request, active_request=request, task=task, slot=slot,
            status=MealPreparation.Status.PREPARING,
            started_at=self.run.simulation_time, due_at=self.run.simulation_time + 600,
            duration_seconds=600, remaining_seconds=600, causal_event=self.event,
        )
        slot.current_preparation = preparation
        slot.save(update_fields=["current_preparation"])
        Activity.objects.create(
            run=self.run, person=cook, kind=ActivityKindName.STAFF_WORK.value,
            activity_code=StaffWorkName.KITCHEN_PREPARATION.value,
            staff_task=task, status=Activity.Status.RUNNING, origin=kitchen, target=kitchen,
            route=[], route_index=0, stage=ActivityStageName.SERVICE.value,
            created_sequence=91, started_at=self.run.simulation_time,
            due_at=self.run.simulation_time, duration_seconds=0, remaining_seconds=0,
            open_token=cook.code,
        )
        other_guest = self.run.people.filter(role=Person.Role.GUEST).exclude(pk=guest.pk).order_by("code").first()
        lounge = self.run.locations.get(code="lounge")
        other_guest.location = lounge
        other_guest.save(update_fields=["location"])
        Activity.objects.create(
            run=self.run, person=other_guest, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.WATCH_TV.value, status=Activity.Status.RUNNING,
            origin=lounge, target=lounge, route=[], route_index=0,
            stage=ActivityStageName.SERVICE.value, created_sequence=92,
            started_at=self.run.simulation_time, due_at=self.run.simulation_time + 5,
            duration_seconds=5, remaining_seconds=5, open_token=other_guest.code,
        )

        advance_run(self.run)

        self.run.refresh_from_db()
        request.refresh_from_db()
        preparation.refresh_from_db()
        cook_activity = Activity.objects.get(staff_task=task)
        self.assertEqual(self.run.simulation_time, self.activity.started_at + 5)
        self.assertEqual(request.status, MealRequestStatusName.PREPARING.value)
        self.assertEqual(preparation.status, MealPreparation.Status.PREPARING)
        self.assertEqual(preparation.remaining_seconds, 595)
        self.assertEqual(cook_activity.status, Activity.Status.RUNNING)
        self.assertEqual(cook_activity.remaining_seconds, 0)
        self.assertGreaterEqual(float(Person.objects.get(pk=guest.pk).hunger), 0.9)

        boundary = Boundary.objects.filter(run=self.run).order_by("-sequence").first()
        if boundary and boundary.status not in (Boundary.Status.APPLIED, Boundary.Status.STALE):
            resolve_decisions(self.run)
        for _ in range(120):
            advance_run(self.run)
            self.run.refresh_from_db()
            request.refresh_from_db()
            if request.status == MealRequestStatusName.SERVED.value:
                break
            boundary = Boundary.objects.filter(run=self.run).order_by("-sequence").first()
            if boundary and boundary.status not in (Boundary.Status.APPLIED, Boundary.Status.STALE):
                resolve_decisions(self.run)
        else:
            self.fail("meal did not complete within 120 persisted event boundaries")

        self.run.refresh_from_db()
        request.refresh_from_db()
        preparation.refresh_from_db()
        task.refresh_from_db()
        guest.refresh_from_db()
        self.assertEqual(request.status, MealRequestStatusName.SERVED.value)
        self.assertEqual(preparation.status, MealPreparation.Status.COMPLETE)
        self.assertEqual(task.status, StaffTask.Status.COMPLETE)
        self.assertEqual(self.activity.__class__.objects.get(pk=self.activity.pk).status, Activity.Status.COMPLETE)
        self.assertLess(float(guest.hunger), 0.9)
        self.assertEqual(self.run.events.filter(
            kind=MealServiceEventName.ORDER_READY.value, payload__preparation_id=preparation.code,
        ).count(), 1)
        self.assertEqual(self.run.events.filter(
            kind=MealServiceEventName.SERVED.value, payload__preparation_id=preparation.code,
        ).count(), 1)

    def test_meal_orders_are_unique_by_activity_and_run_sequence(self):
        request = MealRequest.objects.create(
            run=self.run, person=self.person, activity=self.activity,
            service_location=self.location, service_window=MealWindowName.DINNER.value,
            requested_at=self.run.simulation_time, sequence=1, status=MealRequestStatusName.PENDING.value,
            causal_decision=self.decision, causal_event=self.event,
        )

        with self.assertRaises(IntegrityError), transaction.atomic():
            MealRequest.objects.create(
                run=self.run, person=self.person, activity=self.activity,
                service_location=self.location, service_window=MealWindowName.DINNER.value,
                requested_at=self.run.simulation_time, sequence=2, status=MealRequestStatusName.PENDING.value,
                causal_decision=self.decision, causal_event=self.event,
            )

        other_activity = Activity.objects.create(
            run=self.run, person=self.person, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.EAT.value, origin=self.person.location, target=self.location,
            route=[], created_sequence=91, stage=ActivityStageName.SERVICE.value,
            started_at=self.run.simulation_time, due_at=self.run.simulation_time + 600,
            duration_seconds=600, remaining_seconds=600,
        )
        with self.assertRaises(IntegrityError), transaction.atomic():
            MealRequest.objects.create(
                run=self.run, person=self.person, activity=other_activity,
                service_location=self.location, service_window=MealWindowName.DINNER.value,
                requested_at=self.run.simulation_time, sequence=1, status=MealRequestStatusName.PENDING.value,
                causal_decision=self.decision, causal_event=self.event,
            )

        request.refresh_from_db()
        self.assertEqual(request.activity_id, self.activity.id)
        self.assertEqual(request.person_id, self.person.id)

    def test_meal_request_status_requires_matching_durable_milestones(self):
        invalid_states = [
            (MealRequestStatusName.READY.value, None, None),
            (MealRequestStatusName.PENDING.value, self.run.simulation_time, None),
            (MealRequestStatusName.SERVED.value, self.run.simulation_time, None),
        ]
        for sequence, (status, ready_at, served_at) in enumerate(invalid_states, start=1):
            with self.subTest(status=status, ready_at=ready_at, served_at=served_at):
                with self.assertRaises(IntegrityError), transaction.atomic():
                    MealRequest.objects.create(
                        run=self.run, person=self.person, activity=self.activity,
                        service_location=self.location, service_window=MealWindowName.DINNER.value,
                        requested_at=self.run.simulation_time, sequence=sequence,
                        status=status, ready_at=ready_at, served_at=served_at,
                        causal_decision=self.decision, causal_event=self.event,
                    )

class PhysicalExposureCandidatePersistenceTests(TestCase):
    def setUp(self):
        self.run = create_storm_hotel_run(person_count=20, seed=202612160, provider="scripted")
        self.actor, self.recipient = list(
            self.run.people.filter(role=Person.Role.GUEST).order_by("code")[:2]
        )
        self.destination = self.run.locations.get(code="reception")
        self.origin = self.run.locations.get(code="lobby")
        self.actor.location = self.origin
        self.actor.save(update_fields=["location"])
        self.recipient.location = self.destination
        self.recipient.save(update_fields=["location"])

    def _arrival_result(self, *, include_metadata=True):
        result = _snapshot(self.run)
        arrival_time = self.run.simulation_time + 30
        result["simulation_time"] = arrival_time
        next(person for person in result["people"] if person["id"] == self.actor.code)[
            "location_id"
        ] = self.destination.code
        result["events"] = [{
            "kind": "physical_candidate_test_preceding_event", "time": arrival_time,
        }, {
            "kind": "person_arrived", "time": arrival_time,
            "person_id": self.actor.code, "location_id": self.destination.code,
        }]
        if include_metadata:
            result["_physical_exposure_recipients_by_event_index"] = [{
                "event_index": 1, "recipient_codes": [self.recipient.code],
            }]
        return result

    def _apply_result(self, result):
        empty_boundary = Mock()
        empty_boundary.decisions.count.return_value = 0
        with patch("world.services.advance_to_next_boundary", return_value=result), \
                patch("world.services.freeze_decisions", return_value=empty_boundary):
            return advance_run(self.run)

    def test_arrival_candidate_links_exact_persisted_event_and_coverage_cursor(self):
        source_time = self.run.simulation_time
        source_sequence = self.run.events.aggregate(value=Max("sequence"))["value"] or 0
        result = self._arrival_result()

        self._apply_result(result)

        source = WorldEvent.objects.get(run=self.run, kind="person_arrived")
        candidate = PhysicalExposureCandidate.objects.get(run=self.run)
        self.run.refresh_from_db()
        self.assertEqual(candidate.source_event_id, source.pk)
        self.assertEqual(candidate.recipient_id, self.recipient.pk)
        self.assertEqual(candidate.location_id, self.destination.pk)
        self.assertEqual(candidate.candidate_at, source.simulation_time)
        self.assertEqual(source.person_id, self.actor.pk)
        self.assertEqual(source.sequence, source_sequence + 2)
        self.assertEqual(source.actors, [self.actor.code])
        self.assertNotIn("_physical_exposure_recipients_by_event_index", source.payload)
        self.assertEqual(self.run.physical_candidate_contract_version, 1)
        self.assertEqual(self.run.physical_candidate_coverage_from, source_time)
        self.assertEqual(self.run.physical_candidate_coverage_from_sequence, source_sequence)
        self.assertEqual(self.run.physical_candidate_coverage_through, result["simulation_time"])
        self.assertEqual(self.run.physical_candidate_coverage_through_sequence,
                         self.run.events.aggregate(value=Max("sequence"))["value"])
        person_detail = serialize_person(self.run, self.actor.code)
        self.assertNotIn("physical_exposure_candidates", person_detail)
        self.assertNotIn("_physical_exposure_recipients_by_event_index", str(person_detail))

        with self.assertRaises(IntegrityError), transaction.atomic():
            PhysicalExposureCandidate.objects.create(
                run=self.run, source_event=source, recipient=self.recipient,
                location=self.destination, candidate_at=source.simulation_time,
            )

    def test_candidate_coverage_cursor_includes_late_event_on_both_advance_paths(self):
        for ended in (False, True):
            with self.subTest(observation_window_ended=ended):
                run = create_storm_hotel_run(
                    person_count=20, seed=202612160 + int(ended), provider="scripted",
                )
                self.run = run
                self.actor, self.recipient = list(
                    run.people.filter(role=Person.Role.GUEST).order_by("code")[:2]
                )
                self.destination = run.locations.get(code="reception")
                result = self._arrival_result()
                result["observation_window_ended"] = ended
                late_events = []

                def append_late_history_event(current_run, advance_result, *_args):
                    last_sequence = current_run.events.aggregate(value=Max("sequence"))["value"] or 0
                    late_events.append(WorldEvent.objects.create(
                        run=current_run, sequence=last_sequence + 1,
                        simulation_time=advance_result["simulation_time"],
                        kind="candidate_coverage_late_history_marker", actors=[],
                        location=self.destination,
                    ))

                with patch("world.services._record_typed_notice_observations",
                           side_effect=append_late_history_event):
                    self._apply_result(result)

                self.run.refresh_from_db()
                self.assertTrue(late_events)
                self.assertEqual(
                    self.run.physical_candidate_coverage_through_sequence,
                    late_events[0].sequence,
                )

    def test_candidate_restricts_source_and_location_but_allows_run_cascade(self):
        source_run = Run.objects.create(seed=202612161)
        recipient_run = Run.objects.create(seed=202612162)
        location = Location.objects.create(
            run=source_run, code="candidate-cleanup-target", name="Candidate cleanup target",
            x=0, y=0,
        )
        recipient_location = Location.objects.create(
            run=recipient_run, code="candidate-cleanup-recipient", name="Recipient location",
            x=1, y=1,
        )
        recipient = Person.objects.create(
            run=recipient_run, code="candidate-cleanup-recipient", name="Cleanup recipient",
            role=Person.Role.GUEST, age=30, gender="unspecified", location=recipient_location,
        )
        source = WorldEvent.objects.create(
            run=source_run, sequence=1, simulation_time=source_run.simulation_time,
            kind="person_arrived", location=location,
        )
        candidate = PhysicalExposureCandidate.objects.create(
            run=source_run, source_event=source, recipient=recipient,
            location=location, candidate_at=source_run.simulation_time,
        )

        with self.assertRaises(RestrictedError):
            source.delete()
        with self.assertRaises(RestrictedError):
            location.delete()
        self.assertTrue(WorldEvent.objects.filter(pk=source.pk).exists())
        self.assertTrue(Location.objects.filter(pk=location.pk).exists())

        source_run.delete()

        self.assertFalse(Run.objects.filter(pk=source_run.pk).exists())
        self.assertFalse(WorldEvent.objects.filter(pk=source.pk).exists())
        self.assertFalse(Location.objects.filter(pk=location.pk).exists())
        self.assertFalse(PhysicalExposureCandidate.objects.filter(pk=candidate.pk).exists())
        self.assertTrue(Person.objects.filter(pk=recipient.pk).exists())
    def test_completed_provider_work_replays_private_recipients_without_public_payload(self):
        result = self._arrival_result()
        AdvanceProviderWork.objects.create(
            run=self.run, source_revision=self.run.revision,
            status=AdvanceProviderWork.Status.COMPLETED, result=result,
        )
        empty_boundary = Mock()
        empty_boundary.decisions.count.return_value = 0
        with patch("world.services.advance_to_next_boundary", return_value=self._arrival_result()), \
                patch("world.services._advance_has_notice_provider_work", return_value=True), \
                patch("world.services.freeze_decisions", return_value=empty_boundary):
            advance_run(self.run)

        source = WorldEvent.objects.get(run=self.run, kind="person_arrived")
        candidate = PhysicalExposureCandidate.objects.get(run=self.run)
        cached = AdvanceProviderWork.objects.get(run=self.run)
        self.assertEqual(candidate.source_event_id, source.pk)
        self.assertEqual(cached.result["_physical_exposure_recipients_by_event_index"][0][
            "recipient_codes"], [self.recipient.code])
        self.assertNotIn("_physical_exposure_recipients_by_event_index", source.payload)
        self.assertNotIn(self.recipient.code, source.actors)

    def test_coverage_cursor_includes_events_written_later_in_the_boundary_transaction(self):
        result = self._arrival_result()
        empty_boundary = Mock()
        empty_boundary.decisions.count.return_value = 0
        marker = {}

        def freeze_after_marker(run, **_kwargs):
            next_sequence = (run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1
            marker["event"] = WorldEvent.objects.create(
                run=run, sequence=next_sequence, simulation_time=result["simulation_time"],
                kind="physical_candidate_boundary_commit_marker",
            )
            return empty_boundary

        with patch("world.services.advance_to_next_boundary", return_value=result), \
                patch("world.services.freeze_decisions", side_effect=freeze_after_marker):
            advance_run(self.run)

        self.run.refresh_from_db()
        self.assertEqual(self.run.physical_candidate_coverage_through_sequence,
                         marker["event"].sequence)
        self.assertEqual(self.run.physical_candidate_coverage_through, result["simulation_time"])

    def test_arriving_actor_cannot_be_accepted_as_its_own_candidate_recipient(self):
        result = self._arrival_result()
        result["_physical_exposure_recipients_by_event_index"][0]["recipient_codes"] = [
            self.actor.code,
        ]
        with patch("world.services.advance_to_next_boundary", return_value=result), \
                self.assertRaises(DecisionError) as raised:
            advance_run(self.run)

        self.assertEqual(raised.exception.code, "physical_candidate_recipient_invalid")
        self.run.refresh_from_db()
        self.assertEqual(self.run.revision, 0)
        self.assertFalse(self.run.events.filter(kind="person_arrived").exists())
        self.assertFalse(PhysicalExposureCandidate.objects.filter(run=self.run).exists())

    def test_legacy_cached_arrival_breaks_candidate_coverage_without_inference(self):
        self.run.physical_candidate_contract_version = 1
        self.run.physical_candidate_coverage_from = self.run.simulation_time - 10
        self.run.physical_candidate_coverage_from_sequence = 0
        self.run.physical_candidate_coverage_through = self.run.simulation_time
        self.run.physical_candidate_coverage_through_sequence = 0
        self.run.save(update_fields=[
            "physical_candidate_contract_version", "physical_candidate_coverage_from",
            "physical_candidate_coverage_from_sequence", "physical_candidate_coverage_through",
            "physical_candidate_coverage_through_sequence",
        ])
        legacy_result = self._arrival_result(include_metadata=False)
        AdvanceProviderWork.objects.create(
            run=self.run, source_revision=self.run.revision,
            status=AdvanceProviderWork.Status.COMPLETED, result=legacy_result,
        )
        empty_boundary = Mock()
        empty_boundary.decisions.count.return_value = 0
        with patch("world.services.advance_to_next_boundary", return_value=self._arrival_result()), \
                patch("world.services._advance_has_notice_provider_work", return_value=True), \
                patch("world.services.freeze_decisions", return_value=empty_boundary):
            advance_run(self.run)

        self.run.refresh_from_db()
        self.assertEqual(self.run.events.filter(kind="person_arrived").count(), 1)
        self.assertFalse(PhysicalExposureCandidate.objects.filter(run=self.run).exists())
        self.assertIsNone(self.run.physical_candidate_contract_version)
        self.assertIsNone(self.run.physical_candidate_coverage_from)
        self.assertIsNone(self.run.physical_candidate_coverage_through)

    def test_candidate_coverage_accepts_contract_v2_and_rejects_unknown_versions(self):
        self.run.physical_candidate_contract_version = 2
        self.run.physical_candidate_coverage_from = self.run.simulation_time
        self.run.physical_candidate_coverage_from_sequence = 0
        self.run.physical_candidate_coverage_through = self.run.simulation_time
        self.run.physical_candidate_coverage_through_sequence = 0
        self.run.save(update_fields=[
            "physical_candidate_contract_version", "physical_candidate_coverage_from",
            "physical_candidate_coverage_from_sequence", "physical_candidate_coverage_through",
            "physical_candidate_coverage_through_sequence",
        ])

        with self.assertRaises(IntegrityError), transaction.atomic():
            Run.objects.filter(pk=self.run.pk).update(physical_candidate_contract_version=3)

        self.run.refresh_from_db()
        self.assertEqual(self.run.physical_candidate_contract_version, 2)

    def test_candidate_result_rejects_boolean_contract_version_atomically(self):
        result = self._arrival_result()
        result["_physical_exposure_candidate_contract_version"] = True
        before_events = self.run.events.count()

        with self.assertRaises(DecisionError) as raised:
            self._apply_result(result)

        self.assertEqual(raised.exception.code, "physical_candidate_contract_version_invalid")
        self.run.refresh_from_db()
        self.assertEqual(self.run.events.count(), before_events)
        self.assertIsNone(self.run.physical_candidate_contract_version)

    def test_candidate_write_and_source_event_roll_back_with_run_boundary(self):
        result = self._arrival_result()
        source_state = (self.run.simulation_time, self.run.revision,
                        self.run.events.count(), self.run.physical_candidate_contract_version)
        empty_boundary = Mock()
        empty_boundary.decisions.count.return_value = 0
        with patch("world.services.advance_to_next_boundary", return_value=result), \
                patch("world.services.freeze_decisions", side_effect=RuntimeError("freeze failed")):
            with self.assertRaisesRegex(RuntimeError, "freeze failed"):
                advance_run(self.run)

        self.run.refresh_from_db()
        self.assertEqual((self.run.simulation_time, self.run.revision,
                          self.run.events.count(), self.run.physical_candidate_contract_version),
                         source_state)
        self.assertFalse(PhysicalExposureCandidate.objects.filter(run=self.run).exists())


class EventEvidenceIdentityTests(TestCase):
    def test_event_facts_are_unique_without_collapsing_source_less_facts(self):
        run = create_run(person_count=12, seed=20261210, provider="scripted")
        owner = run.people.first()
        source_event = run.events.first()
        if source_event is None:
            source_event = WorldEvent.objects.create(
                run=run,
                sequence=1,
                simulation_time=run.simulation_time,
                kind="test_event",
            )

        fact = {
            "run": run,
            "owner": owner,
            "subject_kind": "event",
            "subject_code": "activity-1",
            "predicate": "activity_outcome",
            "value": {"outcome": "completed"},
            "kind": "experienced",
            "source": "simulation",
            "learned_at": run.simulation_time,
            "effective_at": run.simulation_time,
            "event": source_event,
        }
        original = Evidence.objects.create(**fact)

        with self.assertRaises(IntegrityError), transaction.atomic():
            Evidence.objects.create(**fact)

        distinct_fact = Evidence.objects.create(**{**fact, "predicate": "different_outcome_fact"})
        self.assertNotEqual(original.pk, distinct_fact.pk)

        source_less = {**fact, "event": None, "predicate": "generated_history"}
        first_generated = Evidence.objects.create(**source_less)
        second_generated = Evidence.objects.create(**source_less)
        self.assertNotEqual(first_generated.pk, second_generated.pk)


class LockedDoorPersistenceTests(TestCase):
    def test_persisted_entrance_lock_is_not_scheduled_again(self):
        run = create_storm_hotel_run(
            person_count=12, seed=20261219, provider="scripted",
            scenario=INJECTED_LOCKED_RESTAURANT_ENTRANCE_SCENARIO,
        )
        restaurant = run.locations.get(code="restaurant")
        source_time = INJECTED_RESTAURANT_ENTRANCE_SECURED_AT
        WorldEvent.objects.create(
            run=run,
            sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
            simulation_time=source_time,
            kind=ScenarioEventName.RESTAURANT_ENTRANCE_SECURED.value,
            location=restaurant,
            payload={"source": "scenario_injection",
                     "event_key": f"scenario:restaurant-entrance:secured:{source_time}",
                     "door_id": "restaurant-entrance:corridor-f0:restaurant"},
        )

        scheduled, _ = _scenario_event_schedule(run)

        self.assertFalse(any(item["kind"] == ScenarioEventName.RESTAURANT_ENTRANCE_SECURED.value
                             for item in scheduled))
        self.assertEqual(sum(item["kind"] == ScenarioEventName.RESTAURANT_ENTRANCE_REOPENED.value
                             for item in scheduled), 1)

    def test_reception_request_hits_locked_door_and_only_owner_receives_outcome(self):
        run = create_storm_hotel_run(
            person_count=12, seed=202612221, provider="scripted",
            scenario=INJECTED_LOCKED_RECEPTION_DOOR_SCENARIO,
        )
        boundary_time = INJECTED_RECEPTION_DOOR_SECURED_AT
        run.simulation_time = boundary_time - 5
        run.status = Run.Status.RUNNING
        run.save(update_fields=["simulation_time", "status"])
        owner = run.people.get(code="staff-cook-1")
        # Make the ordinary accommodation request's eligibility premises explicit:
        # at 18:25 the day cook is off shift, has no personal room, and knows
        # reception. The seeded run may already have assigned this cook a room.
        run.staff_room_allocations.filter(person=owner).delete()
        # Start at the approach endpoint so this test isolates the actual
        # lobby-to-reception crossing from same-time completion of prior legs.
        owner.location = run.locations.get(code="lobby")
        owner.fatigue = 0.8
        owner.intention = ""
        owner.known_location_codes = sorted(set(owner.known_location_codes) | {"reception"})
        owner.save(update_fields=["location", "fatigue", "intention", "known_location_codes"])
        bystander = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        self.assertFalse(Activity.objects.filter(
            run=run, person=bystander, status__in=OPEN_ACTIVITY_STATUSES,
        ).exists())
        bystander.location = run.locations.get(code="lobby")
        bystander.save(update_fields=["location"])
        active_person_ids = Activity.objects.filter(
            run=run, status__in=OPEN_ACTIVITY_STATUSES,
        ).values("person_id")
        in_flight_person = run.people.exclude(
            pk__in=active_person_ids,
        ).exclude(pk__in=[owner.pk, bystander.pk]).order_by("code").first()
        self.assertIsNotNone(in_flight_person)
        in_flight_person.location = run.locations.get(code="lobby")
        in_flight_person.save(update_fields=["location"])
        Activity.objects.create(
            run=run, person=in_flight_person, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.READ.value, status=Activity.Status.RUNNING,
            origin=run.locations.get(code="lobby"), target=run.locations.get(code="corridor-f0"),
            route=[{"from": "lobby", "to": "corridor-f0", "seconds": 30}],
            route_index=0, stage=ActivityStageName.TRAVEL.value,
            created_sequence=9001, started_at=boundary_time - 5, due_at=boundary_time + 25,
            duration_seconds=30, remaining_seconds=30, open_token=in_flight_person.code,
        )
        # Keep the candidate assertion focused: only the named stationary
        # bystander and the named in-flight person remain at the approach.
        run.people.filter(location__code="lobby").exclude(
            pk__in=[owner.pk, bystander.pk],
        ).exclude(pk__in=active_person_ids).update(
            location=run.locations.get(code="corridor-f0"),
        )

        boundary = freeze_decisions(run, person_codes=[owner.code])
        decision = boundary.decisions.get(person=owner)
        intention = next(item for item in decision.packet["options"]
                         if item.get("kind") == "intention"
                         and item.get("intention_code")
                         == IntentionName.REST.value)
        decision.answer = {"option_id": intention["id"], "provider": "scripted",
                           "model": "reception-door-test"}
        decision.status = DecisionRequest.Status.ANSWERED
        decision.save(update_fields=["answer", "status"])
        _apply_boundary(boundary.pk)

        action_result = advance_run(run)
        self.assertEqual(action_result["decision_phase"], "action")
        boundary = Boundary.objects.filter(run=run).order_by("-sequence").first()
        decision = boundary.decisions.get(person=owner)
        request_options = [item for item in decision.packet["options"]
                           if item.get("kind") == "staff_accommodation_request"]
        self.assertTrue(
            request_options,
            "Choosing the accommodation intention must offer the eligible reception request; "
            f"options={decision.packet['options']!r}",
        )
        option = request_options[0]
        decision.answer = {"option_id": option["id"], "provider": "scripted",
                           "model": "reception-door-test"}
        decision.status = DecisionRequest.Status.ANSWERED
        decision.save(update_fields=["answer", "status"])
        _apply_boundary(boundary.pk)

        inquiry = ReceptionInquiryNeed.objects.get(run=run, requester=owner)
        activity = Activity.objects.get(run=run, person=owner, reception_inquiry=inquiry)
        self.assertEqual(inquiry.question_code, "staff_accommodation")
        self.assertEqual(activity.target.code, "reception")
        self.assertEqual(activity.origin.code, "lobby")
        self.assertEqual([leg["to"] for leg in activity.route], ["reception"])

        advance_run(run)
        run.refresh_from_db()
        self.assertEqual(run.simulation_time, boundary_time)
        source = run.events.get(
            kind=ScenarioEventName.CONNECTION_DOOR_SECURED.value,
            payload__door_id="connection-door:lobby:reception",
        )
        self.assertEqual(source.actors, [])
        scheduled, _ = _scenario_event_schedule(run)
        self.assertFalse(any(item["kind"] == ScenarioEventName.CONNECTION_DOOR_SECURED.value
                             for item in scheduled))
        self.assertEqual(sum(item["kind"] == ScenarioEventName.CONNECTION_DOOR_REOPENED.value
                             for item in scheduled), 1)
        self.assertFalse(run.events.filter(
            kind__in=(NoticeEventName.RESTAURANT_ENTRANCE_SIGN_POSTED.value,
                      NoticeEventName.RESTAURANT_ENTRANCE_SIGN_UPDATED.value,
                      NoticeEventName.RESTAURANT_ENTRANCE_SIGN_READ.value),
            payload__sign_id="reception-entrance-sign",
        ).exists())

        advance_run(run)
        run.refresh_from_db()
        owner.refresh_from_db()
        bystander.refresh_from_db()
        activity.refresh_from_db()
        source.refresh_from_db()
        self.assertEqual(owner.location.code, "lobby")
        self.assertEqual(activity.status, Activity.Status.FAILED)
        blocked = run.events.get(
            kind=ActivityEventName.FAILED.value,
            activity_pk=activity.pk,
            payload__reason_code=ActivityFailureReason.PHYSICAL_DOOR_LOCKED.value,
        )
        self.assertEqual(blocked.actors, [owner.code])
        self.assertEqual(blocked.location.code, "lobby")
        self.assertEqual(blocked.payload["from_location_code"], "lobby")
        self.assertEqual(blocked.payload["to_location_code"], "reception")
        self.assertEqual(blocked.payload["door_id"], "connection-door:lobby:reception")
        self.assertEqual(blocked.causal_event_sequence, source.sequence)
        self.assertLess((source.simulation_time, source.sequence),
                        (blocked.simulation_time, blocked.sequence))
        self.assertEqual(run.events.filter(
            kind=ActivityEventName.FAILED.value, activity_pk=activity.pk,
        ).count(), 1)
        departure_events = list(run.events.filter(
            kind=PersonHistoryEventName.DEPARTED.value,
            person=owner,
            activity_pk=activity.pk,
            payload__from_location_code="lobby", payload__to_location_code="reception",
        ).order_by("sequence"))
        self.assertEqual(len(departure_events), 1)
        self.assertLess((departure_events[0].simulation_time, departure_events[0].sequence),
                        (source.simulation_time, source.sequence))
        self.assertFalse(run.events.filter(
            kind=PersonHistoryEventName.ARRIVED.value, location=run.locations.get(code="reception"),
            payload__activity_id=str(activity.pk),
        ).exists())

        owner_evidence = Evidence.objects.get(
            run=run, owner=owner, event=blocked,
            predicate=EvidencePredicate.ACTIVITY_OUTCOME.value,
        )
        self.assertEqual(owner_evidence.value["activity_code"],
                         ActivityKindName.RECEPTION_INQUIRY.value)
        self.assertEqual(owner_evidence.value["reason_code"],
                         ActivityFailureReason.PHYSICAL_DOOR_LOCKED.value)
        self.assertFalse(Evidence.objects.filter(run=run, event=blocked).exclude(owner=owner).exists())
        candidate_rows = PhysicalExposureCandidate.objects.filter(
            run=run, source_event=blocked,
        ).order_by("recipient__code")
        self.assertEqual(list(candidate_rows.values_list(
            "recipient__code", "location__code", "candidate_at",
        )), [(bystander.code, "lobby", blocked.simulation_time)])
        next_boundary = Boundary.objects.filter(run=run).order_by("-sequence").first()
        owner_packet = next_boundary.decisions.get(person=owner).packet
        self.assertTrue(any(item["predicate"] == EvidencePredicate.ACTIVITY_OUTCOME.value
                            and item["subject_id"] == str(activity.pk)
                            and item["value"].get("reason_code")
                            == ActivityFailureReason.PHYSICAL_DOOR_LOCKED.value
                            for item in owner_packet["known_evidence"]))
        bystander_knowledge = _knowledge_for_people(run, [bystander], run.simulation_time)
        self.assertEqual(bystander.location.code, "lobby")
        self.assertFalse(any(item.predicate == EvidencePredicate.ACTIVITY_OUTCOME.value
                             and item.subject_id == str(activity.pk)
                             for item in bystander_knowledge[bystander.code]))

    def test_reception_request_is_rejected_if_its_route_disappears_before_apply(self):
        run = create_storm_hotel_run(
            person_count=12, seed=202612222, provider="scripted",
            scenario=INJECTED_LOCKED_RECEPTION_DOOR_SCENARIO,
        )
        run.simulation_time = INJECTED_RECEPTION_DOOR_SECURED_AT - 300
        run.status = Run.Status.RUNNING
        run.save(update_fields=["simulation_time", "status"])
        owner = run.people.get(code="staff-cook-1")
        run.staff_room_allocations.filter(person=owner).delete()
        owner.location = run.locations.get(code="corridor-f0")
        owner.fatigue = 0.8
        owner.intention = ""
        owner.known_location_codes = sorted(set(owner.known_location_codes) | {"reception"})
        owner.save(update_fields=["location", "fatigue", "intention", "known_location_codes"])

        boundary = freeze_decisions(run, person_codes=[owner.code])
        decision = boundary.decisions.get(person=owner)
        intention = next(item for item in decision.packet["options"]
                         if item.get("kind") == "intention"
                         and item.get("intention_code")
                         == IntentionName.REST.value)
        decision.answer = {"option_id": intention["id"], "provider": "scripted",
                           "model": "reception-route-disappears-test"}
        decision.status = DecisionRequest.Status.ANSWERED
        decision.save(update_fields=["answer", "status"])
        _apply_boundary(boundary.pk)

        action_result = advance_run(run)
        self.assertEqual(action_result["decision_phase"], "action")
        action_boundary = Boundary.objects.filter(run=run).order_by("-sequence").first()
        action_decision = action_boundary.decisions.get(person=owner)
        request_option = next(item for item in action_decision.packet["options"]
                              if item.get("kind") == "staff_accommodation_request")
        run.connections.filter(origin__code="reception").delete()
        run.connections.filter(destination__code="reception").delete()
        self.assertIsNone(route_between(_adjacency(run), owner.location.code, "reception"))
        inquiry_count = ReceptionInquiryNeed.objects.filter(run=run, requester=owner).count()
        activity_ids = set(Activity.objects.filter(run=run, person=owner).values_list("pk", flat=True))
        action_decision.answer = {"option_id": request_option["id"], "provider": "scripted",
                                  "model": "reception-route-disappears-test"}
        action_decision.status = DecisionRequest.Status.ANSWERED
        action_decision.save(update_fields=["answer", "status"])

        with self.assertRaisesRegex(DecisionError, "no longer eligible"):
            _apply_boundary(action_boundary.pk)

        self.assertEqual(ReceptionInquiryNeed.objects.filter(
            run=run, requester=owner,
        ).count(), inquiry_count)
        self.assertEqual(set(Activity.objects.filter(
            run=run, person=owner,
        ).values_list("pk", flat=True)), activity_ids)
        self.assertFalse(run.events.filter(
            kind=ScenarioEventName.CONNECTION_DOOR_SECURED.value,
        ).exists())
        self.assertFalse(run.events.filter(
            kind=ActivityEventName.FAILED.value, actors__contains=[owner.code],
        ).exists())
        self.assertFalse(Evidence.objects.filter(
            run=run, owner=owner, predicate=EvidencePredicate.ACTIVITY_OUTCOME.value,
        ).exists())

    def test_reception_lock_source_endpoint_mismatch_rolls_back(self):
        run = create_storm_hotel_run(
            person_count=12, seed=202612223, provider="scripted",
            scenario=INJECTED_LOCKED_RECEPTION_DOOR_SCENARIO,
        )
        boundary = INJECTED_RECEPTION_DOOR_SECURED_AT
        run.simulation_time = boundary - 1
        run.status = Run.Status.RUNNING
        run.save(update_fields=["simulation_time", "status"])
        before_event_count = run.events.count()
        original_advance = advance_to_next_boundary

        def corrupt_reception_source(snapshot, **kwargs):
            result = original_advance(snapshot, **kwargs)
            source = next(item for item in result["events"]
                          if item["kind"] == ScenarioEventName.CONNECTION_DOOR_SECURED.value)
            source["destination_code"] = "corridor-f0"
            return result

        with patch("world.services.advance_to_next_boundary",
                   side_effect=corrupt_reception_source):
            with self.assertRaises(DecisionError) as raised:
                advance_run(run)

        self.assertEqual(raised.exception.code, "invalid_connection_door_transition")
        run.refresh_from_db()
        self.assertEqual(run.simulation_time, boundary - 1)
        self.assertEqual(run.events.count(), before_event_count)
        self.assertFalse(run.events.filter(
            kind=ScenarioEventName.CONNECTION_DOOR_SECURED.value,
        ).exists())
        pair = run.connections.filter(
            origin__code__in=("lobby", "reception"),
            destination__code__in=("lobby", "reception"),
        )
        self.assertEqual(pair.count(), 2)
        self.assertTrue(all(not edge.is_locked for edge in pair))

    def test_reception_lock_source_after_failure_sequence_rolls_back(self):
        run = create_storm_hotel_run(
            person_count=12, seed=202612224, provider="scripted",
            scenario=STORM_HOTEL_SCENARIO,
        )
        boundary = INJECTED_RECEPTION_DOOR_SECURED_AT
        run.simulation_time = boundary
        run.status = Run.Status.RUNNING
        run.save(update_fields=["simulation_time", "status"])
        owner = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        lobby = run.locations.get(code="lobby")
        reception = run.locations.get(code="reception")
        source = WorldEvent.objects.create(
            run=run,
            sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
            simulation_time=boundary + 1,
            kind=ScenarioEventName.CONNECTION_DOOR_SECURED.value,
            location=lobby,
            payload={
                "source": "scenario_injection",
                "event_key": "scenario:connection-door:lobby:reception:secured:future",
                "door_id": "connection-door:lobby:reception",
                "origin_code": "lobby",
                "destination_code": "reception",
            },
        )
        pair = list(run.connections.filter(
            origin__code__in=("lobby", "reception"),
            destination__code__in=("lobby", "reception"),
        ))
        self.assertEqual(len(pair), 2)
        for edge in pair:
            edge.is_locked = True
            edge.save(update_fields=["is_locked"])
        owner.location = lobby
        owner.save(update_fields=["location"])
        activity = Activity.objects.create(
            run=run, person=owner, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.READ.value, status=Activity.Status.RUNNING,
            origin=lobby, target=reception,
            route=[{"from": "lobby", "to": "reception", "seconds": 5}],
            route_index=0, stage=ActivityStageName.TRAVEL.value,
            created_sequence=9022, started_at=boundary, due_at=boundary + 5,
            duration_seconds=5, remaining_seconds=5, open_token=owner.code,
        )
        before_event_count = run.events.count()
        with self.assertRaises(DecisionError) as raised:
            advance_run(run)

        self.assertEqual(raised.exception.code, "invalid_locked_door_activity_failure")
        run.refresh_from_db()
        activity.refresh_from_db()
        self.assertEqual(run.simulation_time, boundary)
        self.assertEqual(run.events.count(), before_event_count)
        self.assertEqual(activity.status, Activity.Status.RUNNING)
        self.assertFalse(run.events.filter(
            kind=ActivityEventName.FAILED.value,
            payload__reason_code=ActivityFailureReason.PHYSICAL_DOOR_LOCKED.value,
        ).exists())
        source.refresh_from_db()
        self.assertEqual(source.simulation_time, boundary + 1)
        pair = list(run.connections.filter(
            origin__code__in=("lobby", "reception"),
            destination__code__in=("lobby", "reception"),
        ))
        self.assertEqual(len(pair), 2)
        self.assertTrue(all(edge.is_locked for edge in pair))

    def test_scenario_lock_sign_and_owner_failure_persist_as_separate_causal_facts(self):
        run = create_storm_hotel_run(
            person_count=12, seed=20261216, provider="scripted",
            scenario=INJECTED_LOCKED_RESTAURANT_ENTRANCE_SCENARIO,
        )
        owner = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        bystander = run.people.filter(role=Person.Role.STAFF).order_by("code").first()
        lobby = run.locations.get(code="lobby")
        approach = run.locations.get(code="corridor-f0")
        restaurant = run.locations.get(code="restaurant")
        boundary = INJECTED_RESTAURANT_ENTRANCE_SECURED_AT
        run.simulation_time = boundary - 5
        run.status = Run.Status.RUNNING
        run.save(update_fields=["simulation_time", "status"])
        owner.location = lobby
        owner.save(update_fields=["location"])
        bystander.location = approach
        bystander.save(update_fields=["location"])
        activity = Activity.objects.create(
            run=run, person=owner, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.EAT.value, status=Activity.Status.RUNNING,
            origin=lobby, target=restaurant,
            route=[{"from": "lobby", "to": "corridor-f0", "seconds": 5},
                   {"from": "corridor-f0", "to": "restaurant", "seconds": 10}],
            route_index=0, stage=ActivityStageName.TRAVEL.value,
            created_sequence=900, started_at=boundary - 5, due_at=boundary,
            duration_seconds=15, remaining_seconds=5, open_token=owner.code,
            service_window_code=MealWindowName.DINNER.value,
        )

        advance_run(run)

        run.refresh_from_db()
        owner.refresh_from_db()
        activity.refresh_from_db()
        secured = run.events.get(
            kind=ScenarioEventName.RESTAURANT_ENTRANCE_SECURED.value,
            simulation_time=boundary,
        )
        sign = run.events.get(
            kind=NoticeEventName.RESTAURANT_ENTRANCE_SIGN_POSTED.value,
            causal_event_sequence=secured.sequence,
        )
        blocked = run.events.get(
            kind=ActivityEventName.FAILED.value,
            activity_pk=activity.pk,
            simulation_time=boundary,
            payload__reason_code=ActivityFailureReason.PHYSICAL_DOOR_LOCKED.value,
        )
        candidate = PhysicalExposureCandidate.objects.get(
            run=run, source_event=blocked, recipient=bystander,
        )

        self.assertEqual(secured.actors, [])
        self.assertEqual(secured.payload["source"], "scenario_injection")
        self.assertEqual(sign.payload["door_state"], "closed")
        self.assertEqual(sign.payload["text"], "Restaurant entrance closed")
        self.assertEqual(sign.actors, [])
        self.assertEqual(sign.location, approach)
        self.assertEqual(blocked.causal_event_sequence, secured.sequence)
        self.assertLess(secured.sequence, sign.sequence)
        self.assertLess(sign.sequence, blocked.sequence)
        self.assertEqual(blocked.actors, [owner.code])
        self.assertEqual(blocked.location, approach)
        self.assertEqual(blocked.payload["from_location_code"], "corridor-f0")
        self.assertEqual(blocked.payload["to_location_code"], "restaurant")
        self.assertEqual(candidate.location, approach)
        self.assertEqual(candidate.candidate_at, blocked.simulation_time)
        self.assertEqual(blocked.causal_event_sequence, secured.sequence)
        self.assertEqual(candidate.source_event_id, blocked.pk)
        self.assertEqual(candidate.recipient_id, bystander.pk)
        self.assertFalse(Evidence.objects.filter(run=run, owner=bystander, event=blocked).exists())
        self.assertEqual(owner.location, approach)
        self.assertEqual(activity.status, Activity.Status.FAILED)
        run.refresh_from_db()
        self.assertEqual(run.physical_candidate_contract_version, 2)
        self.assertEqual(list(run.events.filter(
            kind=ScenarioEventName.RESTAURANT_ENTRANCE_SECURED.value,
            simulation_time=boundary,
        ).values_list("pk", flat=True)), [secured.pk])
        self.assertEqual(list(run.events.filter(
            kind__in=(NoticeEventName.RESTAURANT_ENTRANCE_SIGN_POSTED.value,
                      NoticeEventName.RESTAURANT_ENTRANCE_SIGN_UPDATED.value),
            causal_event_sequence=secured.sequence,
        ).values_list("pk", flat=True)), [sign.pk])
        doorway = [run.connections.get(origin=approach, destination=restaurant),
                   run.connections.get(origin=restaurant, destination=approach)]
        self.assertTrue(all(edge.is_locked for edge in doorway))
        evidence = Evidence.objects.get(
            run=run, owner=owner, event=blocked,
            predicate=EvidencePredicate.ACTIVITY_OUTCOME.value,
        )
        self.assertEqual(evidence.value["reason_code"],
                         ActivityFailureReason.PHYSICAL_DOOR_LOCKED.value)
        self.assertEqual(evidence.subject_code, str(activity.pk))
        self.assertFalse(Evidence.objects.filter(run=run, event=blocked).exclude(owner=owner).exists())
        self.assertFalse(run.events.filter(kind__in=(
            ScenarioEventName.RESTAURANT_MEAL_SERVICE_CLOSED.value,
            ScenarioEventName.HEAD_CHEF_REPORTED_FOOD_STOCKOUT.value,
        ), simulation_time=boundary).exists())

    def test_locked_failure_without_v2_recipient_metadata_rolls_back(self):
        run = create_storm_hotel_run(
            person_count=12, seed=20261221, provider="scripted",
            scenario=INJECTED_LOCKED_RESTAURANT_ENTRANCE_SCENARIO,
        )
        owner = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        bystander = run.people.filter(role=Person.Role.STAFF).order_by("code").first()
        lobby = run.locations.get(code="lobby")
        approach = run.locations.get(code="corridor-f0")
        restaurant = run.locations.get(code="restaurant")
        boundary = INJECTED_RESTAURANT_ENTRANCE_SECURED_AT
        run.simulation_time = boundary - 5
        run.status = Run.Status.RUNNING
        run.save(update_fields=["simulation_time", "status"])
        owner.location = lobby
        owner.save(update_fields=["location"])
        bystander.location = approach
        bystander.save(update_fields=["location"])
        activity = Activity.objects.create(
            run=run, person=owner, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.EAT.value, status=Activity.Status.RUNNING,
            origin=lobby, target=restaurant,
            route=[{"from": "lobby", "to": "corridor-f0", "seconds": 5},
                   {"from": "corridor-f0", "to": "restaurant", "seconds": 10}],
            route_index=0, stage=ActivityStageName.TRAVEL.value,
            created_sequence=902, started_at=boundary - 5, due_at=boundary,
            duration_seconds=15, remaining_seconds=5, open_token=owner.code,
            service_window_code=MealWindowName.DINNER.value,
        )
        before_events = run.events.count()
        original_advance = advance_to_next_boundary

        def drop_failure_candidate_metadata(snapshot, **kwargs):
            result = original_advance(snapshot, **kwargs)
            failure_index = next(index for index, item in enumerate(result["events"])
                                 if item["kind"] == ActivityEventName.FAILED.value
                                 and item.get("reason_code")
                                 == ActivityFailureReason.PHYSICAL_DOOR_LOCKED.value)
            result["_physical_exposure_recipients_by_event_index"] = [
                entry for entry in result["_physical_exposure_recipients_by_event_index"]
                if entry["event_index"] != failure_index
            ]
            return result

        with patch("world.services.advance_to_next_boundary",
                   side_effect=drop_failure_candidate_metadata):
            with self.assertRaises(DecisionError) as raised:
                advance_run(run)

        self.assertEqual(raised.exception.code, "physical_candidate_metadata_incomplete")
        run.refresh_from_db()
        activity.refresh_from_db()
        self.assertEqual(run.simulation_time, boundary - 5)
        self.assertEqual(run.events.count(), before_events)
        self.assertEqual(activity.status, Activity.Status.RUNNING)
        self.assertFalse(PhysicalExposureCandidate.objects.filter(run=run).exists())
        self.assertFalse(run.events.filter(
            kind=ActivityEventName.FAILED.value,
            payload__reason_code=ActivityFailureReason.PHYSICAL_DOOR_LOCKED.value,
        ).exists())

    def test_same_time_lock_source_after_failure_sequence_is_rejected(self):
        run = create_storm_hotel_run(
            person_count=12, seed=20261218, provider="scripted",
            scenario=INJECTED_LOCKED_RESTAURANT_ENTRANCE_SCENARIO,
        )
        owner = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        lobby = run.locations.get(code="lobby")
        restaurant = run.locations.get(code="restaurant")
        boundary = INJECTED_RESTAURANT_ENTRANCE_SECURED_AT
        run.simulation_time = boundary - 5
        run.status = Run.Status.RUNNING
        run.save(update_fields=["simulation_time", "status"])
        owner.location = lobby
        owner.save(update_fields=["location"])
        activity = Activity.objects.create(
            run=run, person=owner, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.EAT.value, status=Activity.Status.RUNNING,
            origin=lobby, target=restaurant,
            route=[{"from": "lobby", "to": "corridor-f0", "seconds": 5},
                   {"from": "corridor-f0", "to": "restaurant", "seconds": 10}],
            route_index=0, stage=ActivityStageName.TRAVEL.value,
            created_sequence=901, started_at=boundary - 5, due_at=boundary,
            duration_seconds=15, remaining_seconds=5, open_token=owner.code,
            service_window_code=MealWindowName.DINNER.value,
        )
        original_events = run.events.count()
        original_advance = advance_to_next_boundary

        def reverse_lock_and_failure(snapshot, **kwargs):
            result = original_advance(snapshot, **kwargs)
            events = result["events"]
            locked_index = next(index for index, item in enumerate(events)
                                if item["kind"] == ScenarioEventName.RESTAURANT_ENTRANCE_SECURED.value)
            failure_index = next(index for index, item in enumerate(events)
                                 if item["kind"] == ActivityEventName.FAILED.value
                                 and item.get("reason_code")
                                 == ActivityFailureReason.PHYSICAL_DOOR_LOCKED.value)
            events[locked_index], events[failure_index] = events[failure_index], events[locked_index]
            return result

        with patch("world.services.advance_to_next_boundary", side_effect=reverse_lock_and_failure):
            with self.assertRaises(DecisionError) as raised:
                advance_run(run)

        self.assertEqual(raised.exception.code, "invalid_locked_door_activity_failure")
        self.assertEqual(run.events.count(), original_events)
        self.assertFalse(run.events.filter(
            kind=ScenarioEventName.RESTAURANT_ENTRANCE_SECURED.value,
            simulation_time=boundary,
        ).exists())
        run.refresh_from_db()
        activity.refresh_from_db()
        self.assertEqual(run.simulation_time, boundary - 5)
        self.assertEqual(activity.status, Activity.Status.RUNNING)

    def test_entrance_transition_revalidates_prior_state_and_geometry_atomically(self):
        boundary = INJECTED_RESTAURANT_ENTRANCE_SECURED_AT
        original_advance = advance_to_next_boundary
        for corruption in ("prior_state", "door_geometry"):
            with self.subTest(corruption=corruption):
                run = create_storm_hotel_run(
                    person_count=12, seed=20261220, provider="scripted",
                    scenario=INJECTED_LOCKED_RESTAURANT_ENTRANCE_SCENARIO,
                )
                run.simulation_time = boundary - 5
                run.status = Run.Status.RUNNING
                run.save(update_fields=["simulation_time", "status"])
                before_event_count = run.events.count()
                approach = run.locations.get(code="corridor-f0")
                restaurant = run.locations.get(code="restaurant")

                def change_persisted_input_after_engine(snapshot, **kwargs):
                    result = original_advance(snapshot, **kwargs)
                    entrance = list(Connection.objects.filter(
                        run=run,
                        origin__code__in=(approach.code, restaurant.code),
                        destination__code__in=(approach.code, restaurant.code),
                    ).select_related("origin", "destination"))
                    if corruption == "prior_state":
                        for edge in entrance:
                            edge.is_locked = True
                            edge.save(update_fields=["is_locked"])
                    else:
                        for edge in entrance:
                            edge.door = {"axis": "vertical", "x": 1, "y": 1}
                            edge.save(update_fields=["door"])
                    return result

                with patch("world.services.advance_to_next_boundary",
                           side_effect=change_persisted_input_after_engine):
                    with self.assertRaises(DecisionError) as raised:
                        with transaction.atomic():
                            advance_run(run)

                self.assertEqual(raised.exception.code, "invalid_restaurant_entrance_transition")
                run.refresh_from_db()
                self.assertEqual(run.simulation_time, boundary - 5)
                self.assertEqual(run.events.count(), before_event_count)
                self.assertTrue(all(not edge.is_locked for edge in Connection.objects.filter(
                    run=run, origin__code__in=(approach.code, restaurant.code),
                    destination__code__in=(approach.code, restaurant.code),
                )))
                self.assertFalse(run.events.filter(kind__in=(
                    ScenarioEventName.RESTAURANT_ENTRANCE_SECURED.value,
                    NoticeEventName.RESTAURANT_ENTRANCE_SIGN_POSTED.value,
                ), simulation_time=boundary).exists())
                if corruption == "door_geometry":
                    door_rows = Connection.objects.filter(
                        run=run, origin__code__in=(approach.code, restaurant.code),
                        destination__code__in=(approach.code, restaurant.code),
                    )
                    self.assertTrue(all(edge.door != {"axis": "vertical", "x": 1, "y": 1}
                                        for edge in door_rows))


class BoundaryRecoveryTests(LegacyJointChoiceServiceTests, TestCase):
    def test_pressure_deferral_is_saved_with_its_review_event_cause_and_visible_option(self):
        run = create_storm_hotel_run(person_count=12, seed=202612120, provider="scripted")
        Person.objects.filter(run=run).update(hunger=0, thirst=0, fatigue=0, recreation=0,
                                              perceived_danger=0, pressure_deferrals={})
        person = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        room = run.locations.filter(party_code=person.party_code).order_by("code").first()
        room.activities = [ActivityName.DRINK_WATER.value]
        room.save(update_fields=["activities"])
        person.location = room
        person.known_location_codes = [room.code]
        person.thirst = 0.4
        person.save(update_fields=["location", "known_location_codes", "thirst"])
        boundary = freeze_legacy_decisions(run, person_codes=[person.code])
        decision = boundary.decisions.get(person=person)
        packet = DecisionPacket.model_validate(decision.packet)
        self.assertEqual(len(packet.options), 2)
        deferral = next(option for option in packet.options if isinstance(option, PressureDeferralOption))

        class DeferringProvider:
            name = "scripted"
            calls = 0

            def choose(self, frozen_packet):
                type(self).calls += 1
                selected = next(option for option in frozen_packet.options
                                if isinstance(option, DecisionOption)) if type(self).calls > 1 else next(
                                    option for option in frozen_packet.options
                                    if isinstance(option, PressureDeferralOption))
                return (ChoiceAnswer(request_id=frozen_packet.request_id, option_id=selected.id,
                                     provider=self.name), {"selected_option": selected.id})

        with patch("world.services.provider_for", return_value=DeferringProvider()):
            result = resolve_decisions(run)

        self.assertTrue(result["applied"])
        person.refresh_from_db()
        self.assertEqual(person.pressure_deferrals["thirst"]["review_at"], deferral.review_at)
        self.assertEqual(person.pressure_deferrals["thirst"]["repeat_count"], 1)
        self.assertFalse(person.activities.filter(status__in=(Activity.Status.QUEUED,
                                                               Activity.Status.RUNNING,
                                                               Activity.Status.WAITING_RESOURCE,
                                                               Activity.Status.WAITING_ACCESS)).exists())
        applied = run.events.get(causal_decision=decision)
        self.assertEqual(applied.payload["deferred_pressure"], "thirst")
        self.assertEqual(applied.payload["review_at"], deferral.review_at)
        person_detail = serialize_person(run, person.code)
        self.assertEqual(person_detail["pressure_deferrals"]["thirst"]["review_at"], deferral.review_at)
        self.assertEqual(person_detail["decision_history"][-1]["selected_option"]["label"], deferral.label)

        advance_run(run)
        run.refresh_from_db()
        person.refresh_from_db()
        self.assertEqual(run.simulation_time, deferral.review_at)
        self.assertIsNone(person.pressure_deferrals["thirst"]["review_at"])
        review_event = run.events.get(kind="pressure_deferral_review_due")
        self.assertEqual(review_event.actors, [person.code])
        self.assertEqual(review_event.causal_decision_id, decision.pk)
        review_boundary = run.boundaries.order_by("-sequence").first()
        review_decision = review_boundary.decisions.get(person=person)
        review_packet = DecisionPacket.model_validate(review_decision.packet)
        self.assertEqual(len(review_packet.options), 2)
        self.assertEqual(review_packet.person.pressure_deferrals["thirst"].repeat_count, 1)

        with patch("world.services.provider_for", return_value=DeferringProvider()):
            resolve_decisions(run)
        person.refresh_from_db()
        self.assertEqual(person.pressure_deferrals, {})
        self.assertTrue(person.activities.filter(activity_code=ActivityName.DRINK_WATER.value).exists())
        self.assertEqual(DeferringProvider.calls, 2)


    def test_local_fallback_answer_and_provider_attempts_persist_together(self):
        run = create_run(person_count=12, seed=20261296, provider="scripted")
        decision = run.boundaries.get(status=Boundary.Status.FROZEN).decisions.order_by("id").first()

        class LocalProvider:
            name = "system_one"
            model = "d1:3b"

            async def choose(self, _packet):
                raise DecisionError("local_context_limit", "Outside local context")

        class HostedProvider:
            name = "jev"
            model = "jev-test"

            async def choose(self, packet):
                return (ChoiceAnswer(request_id=packet.request_id, option_id=packet.options[0].id,
                                     provider=self.name, model=self.model,
                                     probabilities={item.id: float(item.id == packet.options[0].id)
                                                    for item in packet.options}), {})

        provider = SystemOneWithJevFallback(
            local_provider=LocalProvider(), hosted_provider=HostedProvider(), deadline_seconds=1,
        )

        _resolve_one(decision.id, provider)

        decision.refresh_from_db()
        self.assertEqual(decision.status, DecisionRequest.Status.ANSWERED)
        self.assertEqual(decision.answer["provider"], "jev")
        self.assertEqual(decision.provider_evidence["requested_provider"], "system_one")
        self.assertEqual([item["provider"] for item in decision.provider_evidence["attempts"]],
                         ["system_one", "jev"])
        self.assertEqual(decision.provider_evidence["winner"]["provider"], "jev")
        self.assertEqual(decision.provider_evidence["attempts"][-1]["probabilities"],
                         decision.answer["probabilities"])

    def test_deadline_failure_is_persisted_and_reclaimable_before_the_lease(self):
        run = create_run(person_count=12, seed=20261298, provider="scripted")
        decision = run.boundaries.get(status=Boundary.Status.FROZEN).decisions.order_by("id").first()
        cancelled = []

        class SlowLocalProvider:
            name = "system_one"
            model = "d1:3b"

            async def choose(self, _packet):
                try:
                    await asyncio.Event().wait()
                finally:
                    cancelled.append(True)

        def never_hosted():
            raise AssertionError("deadline expiry must not start hosted Jev")

        provider = SystemOneWithJevFallback(
            local_provider=SlowLocalProvider(), hosted_factory=never_hosted, deadline_seconds=0.02,
        )
        with self.assertRaises(DecisionError) as error:
            _resolve_one(decision.id, provider)

        decision.refresh_from_db()
        failed_token = decision.claim_token
        self.assertTrue(cancelled)
        self.assertEqual(decision.status, DecisionRequest.Status.FAILED)
        self.assertEqual(decision.error_code, "provider_deadline_exceeded")
        self.assertEqual(decision.provider_evidence["attempts"][0]["outcome"],
                         ProviderAttemptOutcome.DEADLINE_EXCEEDED.value)
        self.assertEqual(error.exception.provider_evidence, decision.provider_evidence)

        _resolve_one(decision.id, ScriptedProvider())

        decision.refresh_from_db()
        self.assertEqual(decision.status, DecisionRequest.Status.ANSWERED)
        self.assertNotEqual(decision.claim_token, failed_token)
        self.assertEqual(decision.attempt_count, 2)

    def test_late_provider_answer_cannot_overwrite_a_new_claim_owner(self):
        run = create_run(person_count=12, seed=20261297, provider="scripted")
        decision = run.boundaries.get(status=Boundary.Status.FROZEN).decisions.order_by("id").first()
        new_owner_token = "new-owner-token"

        class ProviderThatLosesItsClaim:
            name = "scripted"

            def choose(self, packet):
                DecisionRequest.objects.filter(pk=decision.id).update(
                    status=DecisionRequest.Status.CLAIMED,
                    claim_token=new_owner_token,
                    claimed_at=timezone.now(),
                )
                return (ChoiceAnswer(request_id=packet.request_id, option_id=packet.options[0].id,
                                     provider=self.name, model="late"), {})

        with self.assertRaises(DecisionError) as error:
            _resolve_one(decision.id, ProviderThatLosesItsClaim())

        decision.refresh_from_db()
        self.assertEqual(error.exception.code, "stale_claim")
        self.assertEqual(decision.claim_token, new_owner_token)
        self.assertEqual(decision.status, DecisionRequest.Status.CLAIMED)
        self.assertIsNone(decision.answer)

    def test_failed_local_and_hosted_attempts_are_persisted_under_the_claim(self):
        run = create_run(person_count=12, seed=20261299, provider="system_one")

        class LocalProvider:
            name = "system_one"
            model = "d1:3b"

            async def choose(self, _packet):
                raise DecisionError("local_context_limit", "Outside local context")

        class HostedProvider:
            name = "jev"
            model = "jev-test"

            async def choose(self, _packet):
                raise DecisionError("provider_unavailable", "Hosted provider unavailable", retryable=True)

        provider = SystemOneWithJevFallback(
            local_provider=LocalProvider(), hosted_provider=HostedProvider(), deadline_seconds=1,
        )
        boundary = run.boundaries.get(status=Boundary.Status.FROZEN)

        with patch("world.services.provider_for", return_value=provider):
            with self.assertRaises(DecisionError):
                resolve_decisions(run)

        failed = boundary.decisions.get(status=DecisionRequest.Status.FAILED)
        self.assertEqual(failed.error_code, "provider_unavailable")
        self.assertTrue(failed.claim_token)
        self.assertEqual(failed.provider_evidence["requested_provider"], "system_one")
        self.assertEqual([item["provider"] for item in failed.provider_evidence["attempts"]],
                         ["system_one", "jev"])
        self.assertEqual([item["outcome"] for item in failed.provider_evidence["attempts"]], [
            ProviderAttemptOutcome.CONTEXT_LIMIT.value, ProviderAttemptOutcome.UNAVAILABLE.value,
        ])

    def test_snapshot_carries_each_persisted_staff_schedule_into_the_simpy_working_state(self):
        run = create_storm_hotel_run(person_count=12, seed=20261270, provider="scripted")

        snapshot_people = {person["id"]: person for person in _snapshot(run)["people"]}
        staff = run.people.filter(role=Person.Role.STAFF)

        for person in staff:
            with self.subTest(person=person.code):
                self.assertEqual(snapshot_people[person.code]["staff_schedule_code"],
                                 person.staff_schedule_code)

    def test_same_time_shift_and_pressure_events_queue_one_decision_for_the_person(self):
        run = create_storm_hotel_run(person_count=12, seed=20261271, provider="scripted")
        staff = run.people.get(code="staff-cook-3")
        run.simulation_time = 18 * 3_600 - 1
        run.save(update_fields=["simulation_time"])
        task = add_kitchen_work_fixture(run)
        task.status = StaffTask.Status.SCHEDULED
        task.available_at = 18 * 3_600
        task.expires_at = 22 * 3_600
        task.save(update_fields=["status", "available_at", "expires_at"])
        result = _snapshot(run)
        result["simulation_time"] = 18 * 3_600
        next(item for item in result["staff_tasks"] if item["id"] == task.code)["status"] = \
            StaffTask.Status.AVAILABLE
        result["events"] = [
            {"kind": StaffScheduleEventName.SHIFT_STARTED.value,
             "time": result["simulation_time"], "person_id": staff.code,
             "schedule_code": staff.staff_schedule_code},
            {"kind": "pressure_threshold_reached", "time": result["simulation_time"],
             "person_id": staff.code, "pressure": "hunger"},
            {"kind": StaffWorkEventName.AVAILABLE.value,
             "time": result["simulation_time"], "task_id": task.code,
             "task_code": task.template_code, "actor_ids": [staff.code],
             "location_id": task.target.code},
        ]
        boundary = Mock()
        boundary.decisions.count.return_value = 0

        with patch("world.services.advance_to_next_boundary", return_value=result), \
                patch("world.services.freeze_decisions", return_value=boundary) as freeze:
            advance_run(run)

        freeze.assert_called_once()
        args, kwargs = freeze.call_args
        self.assertEqual(args, (run,))
        self.assertEqual(kwargs["person_codes"], {staff.code})
        self.assertNotIn(staff.code, kwargs["break_only_person_codes"])

    def test_break_window_opening_is_recorded_without_waking_an_unpressured_employee(self):
        run = create_storm_hotel_run(person_count=12, seed=20261272, provider="scripted")
        staff = run.people.get(code="staff-reception")
        run.simulation_time = SECONDS_PER_DAY + 10 * 3_600 - 1
        run.save(update_fields=["simulation_time"])
        Person.objects.filter(run=run).update(
            hunger=0, thirst=0, fatigue=0, recreation=0, perceived_danger=0,
        )
        staff.location = run.locations.get(code="lounge")
        staff.save(update_fields=["location"])
        activity = Activity.objects.create(
            run=run, person=staff, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code="read", status=Activity.Status.RUNNING,
            origin=staff.location, target=staff.location, route=[], route_index=0,
            stage=ActivityStageName.SERVICE.value, created_sequence=1,
            started_at=run.simulation_time - 600, due_at=run.simulation_time + 600,
            duration_seconds=1_200, remaining_seconds=600, open_token=staff.code,
        )

        advance_run(run)

        activity.refresh_from_db()
        self.assertEqual(activity.status, Activity.Status.RUNNING)
        self.assertEqual(activity.remaining_seconds, 599)
        self.assertFalse(run.boundaries.filter(decisions__person=staff).exists())

    def test_free_unpressured_staff_are_not_given_a_break_decision(self):
        run = create_storm_hotel_run(person_count=12, seed=20261277, provider="scripted")
        staff = run.people.get(code="staff-reception")
        run.simulation_time = SECONDS_PER_DAY + 10 * 3_600 - 1
        run.save(update_fields=["simulation_time"])
        Person.objects.filter(run=run).update(
            hunger=0, thirst=0, fatigue=0, recreation=0, perceived_danger=0,
        )

        advance_run(run)

        self.assertFalse(run.boundaries.filter(decisions__person=staff).exists())

    def test_break_opening_does_not_wake_unpressured_staff_for_existing_work(self):
        run = create_storm_hotel_run(person_count=12, seed=20261278, provider="scripted")
        staff = run.people.get(code="staff-cook-1")
        run.simulation_time = SECONDS_PER_DAY + 10 * 3_600 - 1
        run.save(update_fields=["simulation_time"])
        Person.objects.filter(run=run).update(
            hunger=0, thirst=0, fatigue=0, recreation=0, perceived_danger=0,
        )
        kitchen = run.locations.get(code="kitchen")
        staff.location = kitchen
        staff.save(update_fields=["location"])

        advance_run(run)

        self.assertFalse(run.boundaries.filter(decisions__person=staff).exists())

    def test_meal_work_waits_for_break_end_then_wakes_the_returning_cook(self):
        run = create_storm_hotel_run(person_count=12, seed=20261279, provider="scripted")
        Person.objects.filter(run=run, job_code=StaffJobName.COOK.value).update(
            staff_schedule_code=StaffScheduleName.DAY_COOK_EARLY.value,
        )
        cook = run.people.get(code="staff-cook-1")
        for person in run.people.all():
            person.hunger = person.thirst = person.fatigue = person.recreation = person.perceived_danger = 0
            person.save(update_fields=["hunger", "thirst", "fatigue", "recreation", "perceived_danger"])

        definition = STAFF_WORK_DEFINITIONS[StaffWorkName.KITCHEN_PREPARATION]
        run.simulation_time = SECONDS_PER_DAY + 10 * 3_600 - 1
        run.save(update_fields=["simulation_time"])
        task = add_kitchen_work_fixture(run)
        self.assertEqual(run.meal_preparations.count(), 0)
        self.assertEqual(run.meal_requests.filter(status=MealRequestStatusName.PENDING.value).count(), 1)

        run.simulation_time += 3_600
        run.save(update_fields=["simulation_time"])
        self.assertEqual(_eligible_staff_codes(run, definition), [])
        Activity.objects.filter(run=run, person=cook, status__in=OPEN_ACTIVITY_STATUSES).update(
            status=Activity.Status.CANCELLED, open_token=None,
        )
        lounge = run.locations.get(code="lounge")
        cook.location = lounge
        cook.save(update_fields=["location"])
        Activity.objects.create(
            run=run, person=cook, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.READ.value, status=Activity.Status.RUNNING,
            origin=lounge, target=lounge, route=[], route_index=0, stage=ActivityStageName.SERVICE.value,
            created_sequence=999, started_at=run.simulation_time, due_at=run.simulation_time + 600,
            duration_seconds=600, remaining_seconds=600, open_token=cook.code,
        )
        result = _snapshot(run)
        result["simulation_time"] += 1
        result["events"] = [{
            "kind": StaffScheduleEventName.BREAK_CLOSED.value,
            "time": result["simulation_time"],
            "person_id": cook.code,
            "schedule_code": cook.staff_schedule_code,
        }]

        with patch("world.services.advance_to_next_boundary", return_value=result):
            advance_run(run)

        boundary = run.boundaries.order_by("-sequence").first()
        self.assertIsNotNone(boundary)
        request = boundary.decisions.get(person=cook)
        packet = DecisionPacket.model_validate(request.packet)
        self.assertEqual(packet.person.staff_profile.duty_state, StaffDutyStateName.ON_SHIFT)
        self.assertTrue(any(isinstance(option, StaffWorkOption)
                            and option.task_id == task.code
                            and option.action == StaffWorkActionName.ACCEPT
                            for option in packet.options))

    def test_break_window_opening_wakes_free_staff_with_a_grounded_pressure(self):
        run = create_storm_hotel_run(person_count=12, seed=20261274, provider="scripted")
        staff = run.people.get(code="staff-reception")
        run.simulation_time = SECONDS_PER_DAY + 10 * 3_600 - 1
        run.save(update_fields=["simulation_time"])
        Person.objects.filter(run=run).update(
            hunger=0, thirst=0, fatigue=0, recreation=0, perceived_danger=0,
        )
        staff.location = run.locations.get(code="staff-room")
        staff.fatigue = 0.8
        staff.save(update_fields=["location", "fatigue"])

        result = advance_run(run)

        self.assertEqual(result["simulation_time"], SECONDS_PER_DAY + 10 * 3_600)
        boundary = run.boundaries.order_by("-sequence").first()
        self.assertIsNotNone(boundary, "a pressure-backed break option should freeze a decision")
        request = boundary.decisions.get(person=staff)
        packet = DecisionPacket.model_validate(request.packet)
        self.assertTrue(any(isinstance(option, DecisionOption)
                            and option.id == "rest:staff-room" for option in packet.options))

    def test_work_completion_during_break_offers_pressure_backed_staff_room_choices(self):
        run = create_storm_hotel_run(person_count=12, seed=20261273, provider="scripted")
        run.simulation_time = SECONDS_PER_DAY + 10 * 3_600 + 30 * 60 - 1
        run.save(update_fields=["simulation_time"])
        Person.objects.filter(run=run).update(
            hunger=0, thirst=0, fatigue=0, recreation=0, perceived_danger=0,
        )
        staff = run.people.get(code="staff-cook-1")
        staff.fatigue = 0.8
        staff.recreation = 0.8
        staff.save(update_fields=["fatigue", "recreation"])
        task = add_kitchen_work_fixture(run)
        task.status = StaffTask.Status.CLAIMED
        task.owner = staff
        task.save(update_fields=["status", "owner"])
        meal_request = run.meal_requests.get()
        meal_slot = run.meal_cook_slots.get(cook=staff, slot_number=1)
        preparation = MealPreparation.objects.create(
            run=run, code="break-completion-prep", sequence=1, request=meal_request,
            active_request=meal_request,
            task=task, slot=meal_slot, status=MealPreparation.Status.PREPARING,
            started_at=run.simulation_time - 1, due_at=run.simulation_time + 1,
            duration_seconds=2, remaining_seconds=2, causal_event=task.causal_event,
        )
        meal_slot.current_preparation = preparation
        meal_slot.save(update_fields=["current_preparation"])
        meal_request.status = MealRequestStatusName.PREPARING.value
        meal_request.save(update_fields=["status"])
        kitchen = run.locations.get(code="kitchen")
        staff.location = kitchen
        staff.save(update_fields=["location"])
        Activity.objects.create(
            run=run, person=staff, kind=ActivityKindName.STAFF_WORK.value,
            activity_code=StaffWorkName.KITCHEN_PREPARATION.value, status=Activity.Status.RUNNING,
            origin=kitchen, target=kitchen, route=[], route_index=0,
            stage=ActivityStageName.SERVICE.value, created_sequence=1,
            started_at=run.simulation_time - 1, due_at=run.simulation_time + 1,
            duration_seconds=1_800, remaining_seconds=1, open_token=staff.code, staff_task=task,
        )

        advance_run(run)

        task.refresh_from_db()
        self.assertEqual(task.status, StaffTask.Status.COMPLETE)
        boundary = run.boundaries.order_by("-sequence").first()
        request = boundary.decisions.get(person=staff)
        packet = DecisionPacket.model_validate(request.packet)
        self.assertEqual(packet.person.staff_profile.duty_state, StaffDutyStateName.BREAK_AVAILABLE)
        self.assertTrue(any(isinstance(option, DecisionOption) and option.activity_code == "rest"
                            and option.target_location_id == "staff-room" for option in packet.options))

    def test_resource_holder_and_queue_order_survive_database_snapshot_and_boundary_commit(self):
        run = create_run(person_count=20, seed=20261230, provider="scripted")
        resolve_decisions(run)
        run.refresh_from_db()
        Activity.objects.filter(run=run).update(status=Activity.Status.CANCELLED, open_token=None)
        fixture_task = add_kitchen_work_fixture(run)
        fixture_request = fixture_task.run.meal_requests.get()
        fixture_activity = fixture_request.activity
        fixture_request.delete()
        fixture_activity.delete()
        fixture_task.status = StaffTask.Status.COMPLETE
        fixture_task.save(update_fields=["status"])
        location = run.locations.get(code="restaurant")
        # This persistence case intentionally tests a single-seat resource.
        # Keep the new fixed table inventory consistent with that capacity.
        run.restaurant_table_claims.all().delete()
        tables = list(run.restaurant_tables.order_by("code"))
        table = tables[0]
        run.restaurant_tables.exclude(pk=table.pk).delete()
        table.seat_capacity = 1
        table.save(update_fields=["seat_capacity"])
        location.capacities = {**location.capacities, "eat": 1}
        location.save(update_fields=["capacities"])
        waiter_person = run.people.get(code="guest-001")
        holder_person = run.people.get(code="guest-002")
        Person.objects.filter(pk__in=[waiter_person.pk, holder_person.pk]).update(location=location)
        waiter_requested_at = run.simulation_time - 10
        holder_requested_at = run.simulation_time - 20
        waiter = Activity.objects.create(
            run=run, person=waiter_person, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code="eat", status=Activity.Status.WAITING_RESOURCE, origin=location,
            target=location, route=[], route_index=0, stage=ActivityStageName.SERVICE.value,
            created_sequence=900, resource_requested_at=waiter_requested_at,
            started_at=run.simulation_time - 30, due_at=run.simulation_time + 10,
            duration_seconds=10, remaining_seconds=10, open_token=waiter_person.code,
            service_window_code=MealWindowName.DINNER.value,
        )
        holder = Activity.objects.create(
            run=run, person=holder_person, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code="eat", status=Activity.Status.RUNNING, origin=location,
            target=location, route=[], route_index=0, stage=ActivityStageName.SERVICE.value,
            created_sequence=901, resource_requested_at=holder_requested_at,
            started_at=run.simulation_time - 24, due_at=run.simulation_time + 4,
            duration_seconds=10, remaining_seconds=4, open_token=holder_person.code,
            service_window_code=MealWindowName.DINNER.value,
        )
        for sequence, activity, person in ((1, waiter, waiter_person), (2, holder, holder_person)):
            source = WorldEvent.objects.create(
                run=run, sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
                simulation_time=run.simulation_time, kind=MealServiceEventName.ORDER_PLACED.value,
                actors=[person.code], location=location,
                payload={"activity_id": str(activity.pk), "service_window": MealWindowName.DINNER.value},
            )
            MealRequest.objects.create(
                run=run, person=person, activity=activity, service_location=location,
                service_window=MealWindowName.DINNER.value, requested_at=run.simulation_time,
                sequence=sequence, status=MealRequestStatusName.READY.value,
                ready_at=run.simulation_time, causal_event=source,
            )

        snapshot = _snapshot(run)
        snapshot_activities = {item["id"]: item for item in snapshot["activities"]}
        snapshot_people = {item["id"]: item for item in snapshot["people"]}
        self.assertEqual(snapshot_people[waiter_person.code]["traits"], waiter_person.traits)
        self.assertIn("patience", snapshot_people[waiter_person.code]["traits"])
        self.assertEqual(snapshot_activities[waiter.pk]["resource_requested_at"], waiter_requested_at)
        self.assertEqual(snapshot_activities[holder.pk]["resource_requested_at"], holder_requested_at)

        engine_results = []

        def capture_boundary(snapshot, **kwargs):
            result = advance_to_next_boundary(snapshot, **kwargs)
            engine_results.append(result)
            return result

        with patch("world.services.advance_to_next_boundary", side_effect=capture_boundary):
            advance_run(run)

        run.refresh_from_db()
        waiter.refresh_from_db()
        holder.refresh_from_db()
        self.assertEqual(run.simulation_time, snapshot["simulation_time"] + 4)
        self.assertEqual(holder.status, Activity.Status.COMPLETE)
        self.assertIsNone(holder.resource_requested_at)
        self.assertEqual(waiter.status, Activity.Status.RUNNING)
        engine_activities = {item["id"]: item for item in engine_results[0]["activities"]}
        self.assertEqual(engine_activities[waiter.pk]["remaining_seconds"], 10,
                         msg=f"time={engine_results[0]['simulation_time']} "
                             f"start={snapshot['simulation_time']} "
                             f"events={engine_results[0]['events']} "
                             f"activity={engine_activities[waiter.pk]}")
        self.assertEqual(waiter.remaining_seconds, 10)
        self.assertEqual(waiter.resource_requested_at, waiter_requested_at)

    def test_restart_reuses_saved_answers_and_reclaims_only_expired_claims(self):
        run = create_run(person_count=12, seed=20261231, provider="scripted")
        boundary = run.boundaries.get(status=Boundary.Status.FROZEN)
        decisions = list(boundary.decisions.order_by("id"))
        saved = decisions[0]
        saved_option_id = saved.packet["options"][0]["id"]
        saved_answer = {"request_id": saved.packet["request_id"], "option_id": saved_option_id,
                        "provider": "scripted", "model": "saved-before-restart"}
        saved.answer = saved_answer
        saved.status = DecisionRequest.Status.ANSWERED
        saved.save(update_fields=["answer", "status"])

        stale = decisions[1]
        original_token = "abandoned-process-token"
        stale.status = DecisionRequest.Status.CLAIMED
        stale.claim_token = original_token
        stale.claimed_at = timezone.now() - DECISION_CLAIM_LEASE - timedelta(seconds=1)
        stale.attempt_count = 1
        stale.save(update_fields=["status", "claim_token", "claimed_at", "attempt_count"])

        class CountingProvider:
            name = "counting"

            def __init__(self):
                self.requests = []

            def choose(self, packet):
                self.requests.append(packet.request_id)
                return (ChoiceAnswer(request_id=packet.request_id, option_id=packet.options[0].id,
                                     provider=self.name, model="test"), {"provider": self.name})

        provider = CountingProvider()
        with patch("world.services.provider_for", return_value=provider):
            result = resolve_decisions(run)

        saved.refresh_from_db()
        stale.refresh_from_db()
        boundary.refresh_from_db()
        self.assertTrue(result["applied"])
        self.assertEqual(len(provider.requests), len(decisions) - 1)
        self.assertNotIn(saved.packet["request_id"], provider.requests)
        self.assertEqual(saved.answer, saved_answer)
        self.assertEqual(saved.status, DecisionRequest.Status.APPLIED)
        self.assertEqual(stale.attempt_count, 2)
        self.assertNotEqual(stale.claim_token, original_token)
        self.assertEqual(stale.status, DecisionRequest.Status.APPLIED)
        self.assertEqual(boundary.status, Boundary.Status.APPLIED)

    def test_restart_does_not_reclaim_a_fresh_decision_claim(self):
        run = create_run(person_count=12, seed=20261232, provider="scripted")
        boundary = run.boundaries.get(status=Boundary.Status.FROZEN)
        decisions = list(boundary.decisions.order_by("id"))
        claimed = decisions[0]
        original_token = "active-process-token"
        claimed.status = DecisionRequest.Status.CLAIMED
        claimed.claim_token = original_token
        claimed.claimed_at = timezone.now()
        claimed.attempt_count = 1
        claimed.save(update_fields=["status", "claim_token", "claimed_at", "attempt_count"])

        class CountingProvider:
            name = "counting"

            def __init__(self):
                self.requests = []

            def choose(self, packet):
                self.requests.append(packet.request_id)
                return (ChoiceAnswer(request_id=packet.request_id, option_id=packet.options[0].id,
                                     provider=self.name, model="test"), {"provider": self.name})

        provider = CountingProvider()
        with patch("world.services.provider_for", return_value=provider):
            result = resolve_decisions(run)

        claimed.refresh_from_db()
        self.assertTrue(result["waiting_for_provider"])
        self.assertEqual(len(provider.requests), len(decisions) - 1)
        self.assertEqual(claimed.claim_token, original_token)
        self.assertEqual(claimed.attempt_count, 1)

    def test_interrupted_activity_is_persisted_and_reopens_only_its_owner_for_choice(self):
        run = create_run(person_count=12, seed=20261214, provider="scripted")
        resolve_decisions(run)
        run.refresh_from_db()
        snapshot = _snapshot(run)
        activity_state = snapshot["activities"][0]
        activity = Activity.objects.get(pk=activity_state["id"])
        person = activity.person
        prior_decision_id = activity.causal_decision_id
        snapshot["simulation_time"] += 5
        activity_state["status"] = Activity.Status.INTERRUPTED
        activity_state["remaining_seconds"] = 10
        snapshot["events"] = [{
            "kind": "activity_interrupted", "time": snapshot["simulation_time"],
            "person_id": person.code, "activity_id": activity.id, "reason": "urgent_need",
        }]

        with patch("world.services.advance_to_next_boundary", return_value=snapshot):
            advance_run(run)

        activity.refresh_from_db()
        event = WorldEvent.objects.get(run=run, kind="activity_interrupted")
        boundary = Boundary.objects.order_by("-sequence").first()
        self.assertEqual(activity.status, Activity.Status.INTERRUPTED)
        self.assertEqual(activity.remaining_seconds, 10)
        self.assertIsNone(activity.open_token)
        self.assertEqual(event.causal_decision_id, prior_decision_id)
        self.assertEqual(list(boundary.decisions.values_list("person_id", flat=True)), [person.id])


class PersonalActivityExperienceTests(LegacyJointChoiceServiceTests, TestCase):
    def _run_with_activity(self, *, activity_code=ActivityName.READ.value, duration=10):
        run = create_storm_hotel_run(person_count=20, seed=20261210, provider="scripted")
        owner = run.people.filter(role=Person.Role.GUEST).order_by("id").first()
        bystander = run.people.filter(role=Person.Role.GUEST).exclude(pk=owner.pk).order_by("id").first()
        lobby = run.locations.get(code="lobby")
        owner.location = lobby
        owner.recreation = 0.9
        owner.save(update_fields=["location", "recreation"])
        bystander.location = lobby
        bystander.save(update_fields=["location"])
        run.status = Run.Status.RUNNING
        run.save(update_fields=["status"])
        activity = Activity.objects.create(
            run=run, person=owner, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=activity_code, status=Activity.Status.RUNNING,
            origin=lobby, target=lobby, stage=ActivityStageName.SERVICE.value,
            created_sequence=1, started_at=LIVE_START, due_at=LIVE_START + duration,
            duration_seconds=duration, remaining_seconds=duration, open_token="history-read",
        )
        return run, owner, bystander, activity

    def test_completed_activity_creates_owner_only_experience_before_freezing_next_decision(self):
        run, owner, bystander, activity = self._run_with_activity()
        lobby = activity.target

        advance_run(run)

        event = run.events.get(kind=ActivityEventName.COMPLETED.value,
                               payload__activity_id=activity.pk)
        evidence = Evidence.objects.get(event=event, owner=owner,
                                        predicate=EvidencePredicate.ACTIVITY_OUTCOME.value)
        self.assertEqual(evidence.subject_kind, "event")
        self.assertEqual(evidence.subject_code, str(activity.pk))
        self.assertEqual(evidence.kind, EvidenceKind.EXPERIENCED.value)
        self.assertEqual(evidence.source, event.kind)
        self.assertEqual(evidence.learned_at, event.simulation_time)
        self.assertEqual(evidence.effective_at, event.simulation_time)
        self.assertEqual(evidence.value, {
            "activity_code": ActivityName.READ.value,
            "outcome": ActivityExperienceOutcome.COMPLETED.value,
            "target_location_code": lobby.code,
        })
        self.assertFalse(Evidence.objects.filter(event=event, owner=bystander).exists())

        decision = DecisionRequest.objects.get(boundary__run=run, person=owner)
        self.assertIn({
            "subject_kind": "event", "subject_id": str(activity.pk),
            "predicate": EvidencePredicate.ACTIVITY_OUTCOME.value,
            "value": evidence.value, "kind": EvidenceKind.EXPERIENCED.value,
            "source": event.kind, "learned_at": event.simulation_time,
            "effective_at": event.simulation_time, "source_event_sequence": event.sequence,
            "corrects_event_sequence": None,
        }, decision.packet["known_evidence"])
        self.assertFalse(DecisionRequest.objects.filter(boundary__run=run, person=bystander).exists())
        _record_activity_experiences(
            run=run, events=[event], activities_by_id={str(activity.pk): activity},
            people_by_id={owner.pk: owner},
        )
        evidence.refresh_from_db()
        self.assertEqual(Evidence.objects.filter(event=event, owner=owner,
                                                 predicate=EvidencePredicate.ACTIVITY_OUTCOME.value).count(), 1)
        original_value = evidence.value
        event.payload = {**event.payload, "activity_code": "a-conflicting-replay"}
        with self.assertRaisesRegex(ValueError, "Conflicting personal experience"):
            _record_activity_experiences(
                run=run, events=[event], activities_by_id={str(activity.pk): activity},
                people_by_id={owner.pk: owner},
            )
        evidence.refresh_from_db()
        self.assertEqual(evidence.value, original_value)

    def test_open_sleep_suppresses_routine_need_decisions_and_keeps_wake_time_on_snapshot(self):
        run = create_storm_hotel_run(person_count=20, seed=20261211, provider="scripted")
        owner = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        bedroom = run.locations.get(party_code=owner.party_code)
        owner.location = bedroom
        owner.fatigue = 0.8
        owner.hunger = 0.299
        owner.thirst = 0.249
        owner.recreation = 0.449
        owner.save(update_fields=["location", "fatigue", "hunger", "thirst", "recreation"])
        run.status = Run.Status.RUNNING
        run.save(update_fields=["status"])
        wake_at = run.simulation_time + 7 * 3_600
        activity = Activity.objects.create(
            run=run, person=owner, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.SLEEP.value, status=Activity.Status.RUNNING,
            origin=bedroom, target=bedroom, route=[], route_index=0,
            stage=ActivityStageName.SERVICE.value, created_sequence=90,
            started_at=run.simulation_time, due_at=wake_at,
            duration_seconds=7 * 3_600, remaining_seconds=7 * 3_600, open_token=owner.code,
        )

        boundary = freeze_legacy_decisions(run, person_codes=[owner.code],
                                    allow_open_activity_person_codes=[owner.code])
        advance_run(run)
        run.refresh_from_db()
        activity.refresh_from_db()
        snapshot = _snapshot(run)

        self.assertIsNone(boundary)
        self.assertGreater(run.simulation_time, LIVE_START)
        self.assertEqual(activity.status, Activity.Status.RUNNING)
        self.assertFalse(DecisionRequest.objects.filter(boundary__run=run, person=owner).exists(),
                         list(DecisionRequest.objects.filter(boundary__run=run, person=owner)
                              .values_list("boundary__simulation_time", "packet")))
        saved = next(item for item in snapshot["activities"] if item["id"] == activity.pk)
        self.assertEqual(saved["due_at"], wake_at)
        self.assertEqual(saved["remaining_seconds"], wake_at - run.simulation_time)

    def test_failed_activity_records_the_owner_known_outcome(self):
        run, owner, _bystander, activity = self._run_with_activity(activity_code="not_offered")

        advance_run(run)

        event = run.events.get(kind=ActivityEventName.FAILED.value,
                               payload__activity_id=activity.pk)
        evidence = Evidence.objects.get(event=event, owner=owner,
                                        predicate=EvidencePredicate.ACTIVITY_OUTCOME.value)
        self.assertEqual(evidence.value, {
            "activity_code": "not_offered",
            "outcome": ActivityExperienceOutcome.FAILED.value,
            "target_location_code": activity.target.code,
            "reason_code": ActivityFailureReason.OFFERING_UNAVAILABLE.value,
        })

    def test_travel_arrival_does_not_create_terminal_activity_experience(self):
        run = create_storm_hotel_run(person_count=20, seed=20261213, provider="scripted")
        owner = run.people.filter(role=Person.Role.GUEST).order_by("id").first()
        origin = run.locations.filter(code__startswith="room-").order_by("code").first()
        owner.location = origin
        owner.save(update_fields=["location"])
        target = run.locations.get(code="lobby")
        route = route_between(_adjacency(run), origin.code, target.code)
        self.assertGreater(len(route), 1)
        run.status = Run.Status.RUNNING
        run.save(update_fields=["status"])
        activity = Activity.objects.create(
            run=run, person=owner, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.READ.value, status=Activity.Status.RUNNING,
            origin=origin, target=target, route=route, stage=ActivityStageName.TRAVEL.value,
            created_sequence=1, started_at=LIVE_START, due_at=LIVE_START + route[0]["seconds"],
            duration_seconds=10, remaining_seconds=route[0]["seconds"], open_token="history-travel",
        )

        advance_run(run)

        arrival = run.events.get(kind="person_arrived", payload__activity_id=activity.pk)
        self.assertFalse(Evidence.objects.filter(event=arrival, owner=owner).exists())

    def test_interrupted_activity_records_its_owner_without_copying_interrupt_reason(self):
        run, owner, _bystander, activity = self._run_with_activity(duration=100)
        advance = advance_to_next_boundary

        def advance_with_interruption(state, **kwargs):
            state["interruptions"] = [{
                "time": state["simulation_time"] + 5,
                "sequence": 1,
                "person_id": owner.code,
                "reason": "private_interrupt_reason",
            }]
            return advance(state, **kwargs)

        with patch("world.services.advance_to_next_boundary", side_effect=advance_with_interruption):
            advance_run(run)

        event = run.events.get(kind=ActivityEventName.INTERRUPTED.value,
                               payload__activity_id=activity.pk)
        evidence = Evidence.objects.get(event=event, owner=owner,
                                        predicate=EvidencePredicate.ACTIVITY_OUTCOME.value)
        self.assertEqual(evidence.value, {
            "activity_code": ActivityName.READ.value,
            "outcome": ActivityExperienceOutcome.INTERRUPTED.value,
            "target_location_code": activity.target.code,
        })
        self.assertNotIn("private_interrupt_reason", str(evidence.value))

    def test_room_visit_knock_records_the_interrupted_guest_experience_before_freezing_response(self):
        run = create_storm_hotel_run(person_count=20, seed=20261212, provider="scripted")
        housekeeper = run.people.get(job_code=StaffJobName.HOUSEKEEPER.value)
        guest, bystander = list(run.people.filter(role=Person.Role.GUEST).order_by("code")[:2])
        task = _add_room_cleaning_fixture(run)
        room = task.target
        guest.location = room
        guest.recreation = 0.9
        guest.save(update_fields=["location", "recreation"])
        bystander.location = run.locations.exclude(pk=room.pk).filter(code__startswith="room-").first()
        bystander.save(update_fields=["location"])
        housekeeper.location = room
        housekeeper.save(update_fields=["location"])
        task.status = StaffTask.Status.CLAIMED
        task.owner = housekeeper
        task.save(update_fields=["status", "owner"])
        Activity.objects.create(
            run=run, person=housekeeper, kind=ActivityKindName.STAFF_WORK.value,
            activity_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status=Activity.Status.RUNNING, origin=room, target=room, route=[],
            stage=ActivityStageName.ACCESS_CHECK.value, created_sequence=1,
            started_at=LIVE_START, due_at=LIVE_START + 600, duration_seconds=600,
            remaining_seconds=600, open_token=housekeeper.code, staff_task=task,
        )
        guest_activity = Activity.objects.create(
            run=run, person=guest, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.READ.value, status=Activity.Status.RUNNING,
            origin=room, target=room, route=[], stage=ActivityStageName.SERVICE.value,
            created_sequence=2, started_at=LIVE_START, due_at=LIVE_START + 240,
            duration_seconds=1200, remaining_seconds=240, open_token=guest.code,
        )

        advance_run(run)

        interruption = run.events.get(kind=ActivityEventName.INTERRUPTED.value,
                                      payload__activity_id=str(guest_activity.pk))
        evidence = Evidence.objects.get(event=interruption, owner=guest,
                                        predicate=EvidencePredicate.ACTIVITY_OUTCOME.value)
        self.assertEqual(interruption.actors, [guest.code])
        self.assertEqual(evidence.value["outcome"], ActivityExperienceOutcome.INTERRUPTED.value)
        self.assertFalse(Evidence.objects.filter(event=interruption, owner__in=[housekeeper, bystander]).exists())
        self.assertFalse(Evidence.objects.filter(
            event__kind=RoomVisitEventName.ARRIVED.value, owner=housekeeper,
            predicate=EvidencePredicate.ACTIVITY_OUTCOME.value,
        ).exists())
        decision = DecisionRequest.objects.get(boundary__run=run, person=guest)
        self.assertIn(interruption.sequence, [item["source_event_sequence"]
                                             for item in decision.packet["known_evidence"]])

    def test_staff_task_completion_records_the_specific_staff_owners_experience(self):
        run = create_storm_hotel_run(person_count=20, seed=20261211, provider="scripted")
        owner = run.people.get(job_code=StaffJobName.COOK.value,
                               staff_schedule_code=StaffScheduleName.OVERNIGHT_COOK_EARLY.value)
        kitchen = run.locations.get(code="kitchen")
        owner.location = kitchen
        owner.save(update_fields=["location"])
        run.status = Run.Status.RUNNING
        run.save(update_fields=["status"])
        task = StaffTask.objects.create(
            run=run, code="history-kitchen-task", template_code=StaffWorkName.KITCHEN_PREPARATION.value,
            status=StaffWorkStatusName.CLAIMED.value, target=kitchen,
            available_at=LIVE_START, expires_at=LIVE_START + 3_600, owner=owner,
        )
        activity = Activity.objects.create(
            run=run, person=owner, kind=ActivityKindName.STAFF_WORK.value,
            activity_code="", status=Activity.Status.RUNNING,
            origin=kitchen, target=kitchen, route=[], stage=ActivityStageName.SERVICE.value,
            created_sequence=1, started_at=LIVE_START, due_at=LIVE_START + 10,
            duration_seconds=10, remaining_seconds=10, open_token="history-staff-task",
            staff_task=task,
        )

        advance_run(run)

        event = run.events.get(kind=StaffWorkEventName.COMPLETED.value,
                               payload__activity_id=activity.pk)
        evidence = Evidence.objects.get(event=event, owner=owner,
                                        predicate=EvidencePredicate.ACTIVITY_OUTCOME.value)
        self.assertEqual(evidence.value["activity_code"], StaffWorkName.KITCHEN_PREPARATION.value)
        self.assertEqual(evidence.value["outcome"], ActivityExperienceOutcome.COMPLETED.value)
        self.assertEqual(evidence.value["target_location_code"], kitchen.code)

    def test_evidence_write_failure_rolls_back_activity_and_event_and_retry_records_once(self):
        run, owner, _bystander, activity = self._run_with_activity()
        initial_revision = run.revision
        initial_event_count = run.events.count()

        with patch("world.services.Evidence.objects.bulk_create", side_effect=IntegrityError("simulated")):
            with self.assertRaises(IntegrityError):
                advance_run(run)

        run.refresh_from_db()
        activity.refresh_from_db()
        self.assertEqual(run.revision, initial_revision)
        self.assertEqual(run.simulation_time, LIVE_START)
        self.assertEqual(run.events.count(), initial_event_count)
        self.assertEqual(activity.status, Activity.Status.RUNNING)

        advance_run(run)

        event = run.events.get(kind=ActivityEventName.COMPLETED.value,
                               payload__activity_id=activity.pk)
        self.assertEqual(Evidence.objects.filter(event=event, owner=owner,
                                                 predicate=EvidencePredicate.ACTIVITY_OUTCOME.value).count(), 1)


class StaffWorkOpportunityTests(LegacyJointChoiceServiceTests, TestCase):
    @staticmethod
    def _rewind_fixture_run(run, simulation_time):
        # These focused fixtures start at an earlier synthetic clock than the
        # persisted live-start baseline, so they cannot claim continuous history.
        run.simulation_time = simulation_time
        run.history_contract_version = None
        run.history_coverage_from = None
        run.history_coverage_through = None
        run.history_coverage_through_sequence = None
        run.save(update_fields=["simulation_time", "history_contract_version",
                                "history_coverage_from", "history_coverage_through",
                                "history_coverage_through_sequence"])
    def test_manager_category_offer_keeps_tasks_open_until_housekeeper_accepts(self):
        run = create_storm_hotel_run(person_count=20, seed=202612133, provider="scripted")
        self._rewind_fixture_run(run, 13 * 3_600)  # manager's paid break, housekeeper remains on shift
        manager = run.people.get(code="staff-manager")
        housekeeper = run.people.get(code="staff-housekeeping")
        rooms = list(run.locations.filter(code__startswith="room-").order_by("code")[:2])
        housekeeper.known_location_codes = sorted(set(housekeeper.known_location_codes)
                                                   | {room.code for room in rooms})
        housekeeper.save(update_fields=["known_location_codes"])
        tasks = [StaffTask.objects.create(
            run=run, code=f"room-cleaning:category-{index}",
            template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status=StaffTask.Status.AVAILABLE, target=room,
            available_at=run.simulation_time, expires_at=run.simulation_time + 3_600,
        ) for index, room in enumerate(rooms, start=1)]

        manager_boundary = freeze_legacy_decisions(run, person_codes=[manager.code])
        manager_request = manager_boundary.decisions.get(person=manager)
        manager_packet = DecisionPacket.model_validate(manager_request.packet)
        offer_choice = next(option for option in manager_packet.options
                            if isinstance(option, StaffTaskOfferOption)
                            and option.task_id is None
                            and option.action == StaffTaskOfferActionName.OFFER)
        self.assertEqual(offer_choice.candidate_task_ids, sorted(task.code for task in tasks))
        manager_request.answer = {"option_id": offer_choice.id}
        manager_request.status = DecisionRequest.Status.ANSWERED
        manager_request.save(update_fields=["answer", "status"])

        _apply_boundary(manager_boundary.pk)

        offer = StaffWorkOffer.objects.get(run=run, offered_to=housekeeper)
        self.assertEqual(offer.status, StaffWorkOfferStatusName.PENDING.value)
        self.assertTrue(all(task.status == StaffTask.Status.AVAILABLE
                            for task in StaffTask.objects.filter(pk__in=[item.pk for item in tasks])))
        housekeeper_request = DecisionRequest.objects.filter(
            boundary__run=run, person=housekeeper, status=DecisionRequest.Status.PENDING,
        ).order_by("-boundary__sequence").first()
        self.assertIsNotNone(housekeeper_request)
        housekeeper_packet = DecisionPacket.model_validate(housekeeper_request.packet)
        accept = next(option for option in housekeeper_packet.options
                      if isinstance(option, StaffTaskOfferOption)
                      and option.offer_id == offer.code
                      and option.action == StaffTaskOfferActionName.ACCEPT)
        housekeeper_request.answer = {"option_id": accept.id}
        housekeeper_request.status = DecisionRequest.Status.ANSWERED
        housekeeper_request.save(update_fields=["answer", "status"])

        _apply_boundary(housekeeper_request.boundary_id)

        offer.refresh_from_db()
        self.assertEqual(offer.status, StaffWorkOfferStatusName.ACCEPTED.value)
        claimed = StaffTask.objects.get(owner=housekeeper)
        self.assertIn(claimed.code, offer.candidate_task_codes)
        self.assertEqual(claimed.status, StaffTask.Status.CLAIMED)
        self.assertEqual(claimed.activities.count(), 1)
        self.assertEqual(StaffTask.objects.filter(pk__in=[item.pk for item in tasks],
                                                  status=StaffTask.Status.AVAILABLE).count(), 1)
        with self.assertRaisesRegex(DecisionError, "already applied"):
            _apply_boundary(housekeeper_request.boundary_id)
        self.assertEqual(claimed.activities.count(), 1)

    def test_off_shift_night_housekeeper_cannot_volunteer_for_daytime_cleaning(self):
        run = create_storm_hotel_run(person_count=12, seed=202612181, provider="scripted")
        self._rewind_fixture_run(run, 12 * 3_600)
        housekeeper = run.people.get(job_code=StaffJobName.HOUSEKEEPER.value)
        housekeeper.staff_schedule_code = StaffScheduleName.R_NIGHT_HOUSEKEEPER.value
        housekeeper.known_location_codes = list(dict.fromkeys(
            [*housekeeper.known_location_codes, *run.locations.filter(
                party_code__gt="").values_list("code", flat=True)]))
        housekeeper.save(update_fields=["staff_schedule_code", "known_location_codes"])
        task = _add_room_cleaning_fixture(run)
        boundary = freeze_legacy_decisions(run, person_codes=[housekeeper.code])
        packet = DecisionPacket.model_validate(boundary.decisions.get(person=housekeeper).packet)
        self.assertFalse(any(isinstance(option, StaffWorkOption)
                             and option.task_code == StaffWorkName.GUEST_ROOM_CLEANING
                             and option.action == StaffWorkActionName.ACCEPT
                             for option in packet.options))

        selected, _route = _select_room_cleaning_task(
            run, housekeeper, [task.code], _adjacency(run), StaffWorkCommitmentName.VOLUNTARY,
        )

        self.assertIsNone(selected)

    def test_overdue_room_cleaning_is_selected_before_recently_cleaned_room(self):
        run = create_storm_hotel_run(person_count=100, seed=202612182, provider="scripted")
        self._rewind_fixture_run(run, 2 * 86_400 + 12 * 3_600)
        housekeeper = run.people.get(job_code=StaffJobName.HOUSEKEEPER.value)
        recent_room, overdue_room = list(
            run.locations.filter(party_code__gt="").order_by("code")[:2]
        )
        housekeeper.known_location_codes = sorted(
            set(housekeeper.known_location_codes) | {recent_room.code, overdue_room.code}
        )
        housekeeper.save(update_fields=["known_location_codes"])
        now = run.simulation_time
        for room, completed_at in ((recent_room, now - 86_399), (overdue_room, now - 86_401)):
            StaffTask.objects.create(
                run=run, code=f"prior-clean:{room.code}",
                template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
                status=StaffTask.Status.COMPLETE, target=room,
                available_at=0, expires_at=1, completed_at=completed_at,
            )
        recent_task, overdue_task = [
            StaffTask.objects.create(
                run=run, code=f"fixture-clean:{room.code}",
                template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
                status=StaffTask.Status.AVAILABLE, target=room,
                available_at=run.simulation_time, expires_at=run.simulation_time + 86_400,
            )
            for room in (recent_room, overdue_room)
        ]

        selected, _route = _select_room_cleaning_task(
            run, housekeeper, [recent_task.code, overdue_task.code], _adjacency(run),
            StaffWorkCommitmentName.SHIFT_DUTY,
        )

        self.assertEqual(selected.pk, overdue_task.pk)

    def _pending_category_offer(self, *, offer_lifetime=60, task_lifetime=3_600):
        run = create_storm_hotel_run(person_count=20, seed=202612134, provider="scripted")
        self._rewind_fixture_run(run, 13 * 3_600)
        Person.objects.filter(run=run).update(
            hunger=0, thirst=0, fatigue=0, recreation=0, perceived_danger=0,
        )
        Activity.objects.filter(run=run, status__in=OPEN_ACTIVITY_STATUSES).update(
            status=Activity.Status.CANCELLED, open_token=None,
        )
        manager = run.people.get(code="staff-manager")
        housekeeper = run.people.get(code="staff-housekeeping")
        room = run.locations.filter(code__startswith="room-").order_by("code").first()
        housekeeper.known_location_codes = sorted(set(housekeeper.known_location_codes) | {room.code})
        housekeeper.save(update_fields=["known_location_codes"])
        task = StaffTask.objects.create(
            run=run, code="room-cleaning:category-expiry", template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status=StaffTask.Status.AVAILABLE, target=room,
            available_at=run.simulation_time, expires_at=run.simulation_time + task_lifetime,
        )
        event = WorldEvent.objects.create(
            run=run, sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
            simulation_time=run.simulation_time, kind=StaffWorkEventName.OFFER_CREATED.value,
            actors=sorted([manager.code, housekeeper.code]),
            payload={"category_offer_id": "room-work:fixture", "task_id": task.code},
        )
        offer = StaffWorkOffer.objects.create(
            run=run, code="room-work:fixture", template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            offered_by=manager, offered_to=housekeeper, candidate_task_codes=[task.code],
            created_at=run.simulation_time, expires_at=run.simulation_time + offer_lifetime,
            status=StaffWorkOfferStatusName.PENDING.value,
            active_key=f"{housekeeper.code}:{StaffWorkName.GUEST_ROOM_CLEANING.value}",
            causal_event=event,
        )
        return run, manager, housekeeper, task, offer

    def test_declining_category_offer_resolves_offer_and_records_bounded_cooldown(self):
        run, manager, housekeeper, task, offer = self._pending_category_offer()
        source_event_sequence = offer.causal_event.sequence
        boundary = freeze_legacy_decisions(run, person_codes=[housekeeper.code])
        request = boundary.decisions.get(person=housekeeper)
        packet = DecisionPacket.model_validate(request.packet)
        decline = next(option for option in packet.options
                       if isinstance(option, StaffTaskOfferOption)
                       and option.offer_id == offer.code
                       and option.action == StaffTaskOfferActionName.DECLINE)
        request.answer = {"option_id": decline.id}
        request.status = DecisionRequest.Status.ANSWERED
        request.save(update_fields=["answer", "status"])

        _apply_boundary(boundary.pk)

        offer.refresh_from_db()
        task.refresh_from_db()
        self.assertEqual(offer.status, StaffWorkOfferStatusName.DECLINED.value)
        self.assertIsNone(offer.active_key)
        self.assertEqual(offer.resolved_by_decision_id, request.pk)
        self.assertEqual(task.status, StaffTask.Status.AVAILABLE)
        self.assertIsNone(task.owner_id)
        declined = run.events.get(
            kind=StaffWorkEventName.OFFER_DECLINED.value,
            causal_decision=request,
            payload__category_offer_id=offer.code,
        )
        self.assertEqual(declined.actors, sorted([manager.code, housekeeper.code]))
        self.assertEqual(declined.causal_event_sequence, source_event_sequence)
        self.assertEqual(declined.payload["outcome"], StaffWorkOfferStatusName.DECLINED.value)
        cooldowns = list(StaffWorkOfferCooldown.objects.filter(source_offer=offer).order_by("person__code"))
        expected_until = min(
            run.simulation_time + STAFF_WORK_DEFINITIONS[
                StaffWorkName.GUEST_ROOM_CLEANING].review_interval_seconds,
            task.expires_at,
        )
        self.assertEqual(sorted(cooldown.person_id for cooldown in cooldowns),
                         sorted([manager.pk, housekeeper.pk]))
        self.assertTrue(all(cooldown.deferred_until == expected_until for cooldown in cooldowns))

    def test_expired_category_offer_rolls_back_then_recovers_once_with_bounded_cooldown(self):
        run, manager, housekeeper, task, offer = self._pending_category_offer()
        initial_time = run.simulation_time
        with patch("world.services.WorldEvent.objects.bulk_create", side_effect=IntegrityError("simulated")):
            with self.assertRaises(IntegrityError):
                advance_run(run)

        run.refresh_from_db()
        offer.refresh_from_db()
        self.assertEqual(run.simulation_time, initial_time)
        self.assertEqual(offer.status, StaffWorkOfferStatusName.PENDING.value)
        self.assertFalse(run.events.filter(kind=StaffWorkEventName.CATEGORY_OFFER_EXPIRED.value).exists())
        self.assertFalse(StaffWorkOfferCooldown.objects.filter(source_offer=offer).exists())

        advance_run(run)

        run.refresh_from_db()
        offer.refresh_from_db()
        self.assertEqual(run.simulation_time, offer.expires_at)
        self.assertEqual(offer.status, StaffWorkOfferStatusName.EXPIRED.value)
        self.assertIsNone(offer.active_key)
        expiry = run.events.get(kind=StaffWorkEventName.CATEGORY_OFFER_EXPIRED.value)
        self.assertEqual(expiry.actors, sorted([manager.code, housekeeper.code]))
        cooldowns = list(StaffWorkOfferCooldown.objects.filter(source_offer=offer).order_by("person__code"))
        self.assertEqual([item.person.code for item in cooldowns], sorted([manager.code, housekeeper.code]))
        expected_until = min(
            offer.expires_at + STAFF_WORK_DEFINITIONS[StaffWorkName.GUEST_ROOM_CLEANING].review_interval_seconds,
            task.expires_at,
        )
        self.assertTrue(all(item.deferred_until == expected_until for item in cooldowns))
        self.assertEqual(run.events.filter(kind=StaffWorkEventName.CATEGORY_OFFER_EXPIRED.value).count(), 1)
        self.assertFalse(run.staff_work_offers.filter(
            offered_to=housekeeper, status=StaffWorkOfferStatusName.PENDING.value,
        ).exists())
        current_requests = DecisionRequest.objects.filter(
            boundary__run=run, person__in=[manager, housekeeper], status=DecisionRequest.Status.PENDING,
        )
        for request in current_requests:
            packet = DecisionPacket.model_validate(request.packet)
            self.assertFalse(any(isinstance(item, StaffTaskOfferOption) and item.candidate_task_ids
                                 for item in packet.options))
            self.assertFalse(any(isinstance(item, StaffWorkOption) and item.candidate_task_ids
                                 for item in packet.options))

    def test_category_offer_expiry_tied_with_task_expiry_processes_task_first(self):
        run, _manager, _housekeeper, task, _offer = self._pending_category_offer(
            offer_lifetime=60, task_lifetime=60,
        )
        result = advance_to_next_boundary(_snapshot(run))
        kinds = [item["kind"] for item in result["events"]]
        task_expiry = kinds.index(StaffWorkEventName.EXPIRED.value)
        offer_expiry = kinds.index(StaffWorkEventName.CATEGORY_OFFER_EXPIRED.value)
        self.assertEqual(result["simulation_time"], task.expires_at)
        self.assertLess(task_expiry, offer_expiry)

    def test_unavailable_category_offer_acceptance_closes_offer_and_does_not_repeat_choice(self):
        run, manager, housekeeper, task, offer = self._pending_category_offer()
        boundary = freeze_legacy_decisions(run, person_codes=[housekeeper.code])
        request = boundary.decisions.get(person=housekeeper)
        packet = DecisionPacket.model_validate(request.packet)
        accept = next(item for item in packet.options
                      if isinstance(item, StaffTaskOfferOption) and item.offer_id == offer.code
                      and item.action == StaffTaskOfferActionName.ACCEPT)
        request.answer = {"option_id": accept.id}
        request.status = DecisionRequest.Status.ANSWERED
        request.save(update_fields=["answer", "status"])
        task.status = StaffTask.Status.COMPLETE
        task.save(update_fields=["status"])

        _apply_boundary(boundary.pk)

        offer.refresh_from_db()
        self.assertEqual(offer.status, StaffWorkOfferStatusName.UNAVAILABLE.value)
        self.assertEqual(StaffWorkOfferCooldown.objects.filter(source_offer=offer).count(), 2)
        self.assertFalse(task.activities.exists())
        self.assertEqual(run.events.filter(kind=StaffWorkEventName.CLAIM_CONFLICT.value,
                                           payload__category_offer_id=offer.code).count(), 1)
        self.assertFalse(run.staff_work_offers.filter(
            pk=offer.pk, status=StaffWorkOfferStatusName.PENDING.value,
        ).exists())
        current_request = DecisionRequest.objects.filter(
            boundary__run=run, person=housekeeper, status=DecisionRequest.Status.PENDING,
        ).order_by("-boundary__sequence").first()
        if current_request:
            current_packet = DecisionPacket.model_validate(current_request.packet)
            self.assertFalse(any(isinstance(item, StaffTaskOfferOption) and item.offer_id == offer.code
                                 for item in current_packet.options))

    def test_overlapping_category_acceptances_claim_one_task_and_close_the_loser(self):
        run, manager, housekeeper, task, first_offer = self._pending_category_offer()
        second_housekeeper = Person.objects.create(
            run=run, code="staff-housekeeping-2", name="Second Housekeeper",
            role=Person.Role.STAFF, job_code=housekeeper.job_code,
            staff_schedule_code=housekeeper.staff_schedule_code, supervisor=manager,
            age=housekeeper.age, gender=housekeeper.gender, conditions=housekeeper.conditions,
            location=housekeeper.location, hunger=housekeeper.hunger, thirst=housekeeper.thirst,
            fatigue=housekeeper.fatigue, recreation=housekeeper.recreation,
            perceived_danger=housekeeper.perceived_danger, traits=housekeeper.traits,
            known_location_codes=housekeeper.known_location_codes,
        )
        second_event = WorldEvent.objects.create(
            run=run, sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
            simulation_time=run.simulation_time, kind=StaffWorkEventName.OFFER_CREATED.value,
            actors=sorted([manager.code, second_housekeeper.code]),
            payload={"category_offer_id": "room-work:fixture-2", "task_id": task.code},
        )
        second_offer = StaffWorkOffer.objects.create(
            run=run, code="room-work:fixture-2", template_code=first_offer.template_code,
            offered_by=manager, offered_to=second_housekeeper,
            candidate_task_codes=[task.code], created_at=run.simulation_time,
            expires_at=first_offer.expires_at, status=StaffWorkOfferStatusName.PENDING.value,
            active_key=f"{second_housekeeper.code}:{StaffWorkName.GUEST_ROOM_CLEANING.value}",
            causal_event=second_event,
        )
        boundary = freeze_legacy_decisions(run, person_codes=[housekeeper.code, second_housekeeper.code])
        for person in (housekeeper, second_housekeeper):
            request = boundary.decisions.get(person=person)
            packet = DecisionPacket.model_validate(request.packet)
            accept = next(item for item in packet.options
                          if isinstance(item, StaffTaskOfferOption)
                          and item.action == StaffTaskOfferActionName.ACCEPT)
            request.answer = {"option_id": accept.id}
            request.status = DecisionRequest.Status.ANSWERED
            request.save(update_fields=["answer", "status"])

        _apply_boundary(boundary.pk)

        first_offer.refresh_from_db()
        second_offer.refresh_from_db()
        task.refresh_from_db()
        self.assertEqual(first_offer.status, StaffWorkOfferStatusName.ACCEPTED.value)
        self.assertEqual(second_offer.status, StaffWorkOfferStatusName.UNAVAILABLE.value)
        self.assertEqual(task.owner_id, housekeeper.pk)
        self.assertEqual(task.activities.count(), 1)
        self.assertEqual(StaffTask.objects.filter(pk=task.pk, status=StaffTask.Status.CLAIMED).count(), 1)
        self.assertEqual(run.events.filter(kind=StaffWorkEventName.OFFER_ACCEPTED.value).count(), 1)
        self.assertEqual(run.events.filter(kind=StaffWorkEventName.CLAIM_CONFLICT.value,
                                           payload__category_offer_id=second_offer.code).count(), 1)

    def test_stale_direct_category_claim_applies_conflict_without_immediate_identical_refreeze(self):
        run = create_storm_hotel_run(person_count=20, seed=202612135, provider="scripted")
        self._rewind_fixture_run(run, 13 * 3_600)
        housekeeper = run.people.get(code="staff-housekeeping")
        room = run.locations.filter(code__startswith="room-").order_by("code").first()
        housekeeper.known_location_codes = sorted(set(housekeeper.known_location_codes) | {room.code})
        housekeeper.save(update_fields=["known_location_codes"])
        task = StaffTask.objects.create(
            run=run, code="room-cleaning:stale-direct", template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status=StaffTask.Status.AVAILABLE, target=room,
            available_at=run.simulation_time, expires_at=run.simulation_time + 3_600,
        )
        boundary = freeze_legacy_decisions(run, person_codes=[housekeeper.code])
        request = boundary.decisions.get(person=housekeeper)
        packet = DecisionPacket.model_validate(request.packet)
        choice = next(item for item in packet.options
                      if isinstance(item, StaffWorkOption) and item.candidate_task_ids)
        request.answer = {"option_id": choice.id}
        request.status = DecisionRequest.Status.ANSWERED
        request.save(update_fields=["answer", "status"])
        task.status = StaffTask.Status.COMPLETE
        task.save(update_fields=["status"])

        _apply_boundary(boundary.pk)

        boundary.refresh_from_db()
        self.assertEqual(boundary.status, Boundary.Status.APPLIED)
        self.assertEqual(DecisionRequest.objects.filter(boundary__run=run, person=housekeeper).count(), 1)
        self.assertEqual(run.events.filter(kind=StaffWorkEventName.CLAIM_CONFLICT.value,
                                           payload__outcome="no_eligible_work").count(), 1)
        self.assertFalse(task.activities.exists())

    def test_same_boundary_category_claim_revalidates_shared_frozen_candidates(self):
        run = create_storm_hotel_run(person_count=20, seed=202612136, provider="scripted")
        self._rewind_fixture_run(run, 13 * 3_600)
        first_worker = run.people.get(code="staff-housekeeping")
        manager = first_worker.supervisor
        second_worker = Person.objects.create(
            run=run, code="staff-housekeeping-2", name="Second Housekeeper",
            role=Person.Role.STAFF, job_code=first_worker.job_code,
            staff_schedule_code=first_worker.staff_schedule_code, supervisor=manager,
            age=first_worker.age, gender=first_worker.gender, conditions=first_worker.conditions,
            location=first_worker.location, hunger=first_worker.hunger, thirst=first_worker.thirst,
            fatigue=first_worker.fatigue, recreation=first_worker.recreation,
            perceived_danger=first_worker.perceived_danger, traits=first_worker.traits,
        )
        rooms = list(run.locations.filter(code__startswith="room-").order_by("code")[:2])
        self.assertEqual(len(rooms), 2)
        for worker in (first_worker, second_worker):
            worker.known_location_codes = sorted(set(worker.known_location_codes) | {room.code for room in rooms})
            worker.save(update_fields=["known_location_codes"])
        tasks = [StaffTask.objects.create(
            # Both task-code and insertion order are deliberately opposite
            # target order, so only target-first selection produces the expected
            # first assignment.
            run=run, code=f"room-cleaning:shared-{index}",
            template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status=StaffTask.Status.AVAILABLE, target=room,
            available_at=run.simulation_time, expires_at=run.simulation_time + 3_600,
        ) for index, room in enumerate(reversed(rooms), start=1)]
        expected_tasks = sorted(tasks, key=lambda task: (task.target.code, task.code))

        boundary = freeze_legacy_decisions(run, person_codes=[first_worker.code, second_worker.code])
        requests = [boundary.decisions.get(person=worker) for worker in (first_worker, second_worker)]
        frozen_candidate_sets = []
        for request in requests:
            packet = DecisionPacket.model_validate(request.packet)
            category = next(option for option in packet.options
                            if isinstance(option, StaffWorkOption)
                            and option.task_code == StaffWorkName.GUEST_ROOM_CLEANING
                            and option.action == StaffWorkActionName.ACCEPT
                            and option.task_id is None)
            frozen_candidate_sets.append(category.candidate_task_ids)
            request.answer = {"option_id": category.id}
            request.status = DecisionRequest.Status.ANSWERED
            request.save(update_fields=["answer", "status"])

        self.assertEqual(frozen_candidate_sets[0], frozen_candidate_sets[1])
        self.assertEqual(frozen_candidate_sets[0], sorted(task.code for task in tasks))

        _apply_boundary(boundary.pk)

        for worker, request, expected_task in zip(
                (first_worker, second_worker), requests, expected_tasks):
            expected_task.refresh_from_db()
            self.assertEqual(expected_task.owner_id, worker.pk)
            self.assertEqual(expected_task.status, StaffTask.Status.CLAIMED)
            self.assertEqual(expected_task.causal_decision_id, request.pk)
            activities = list(expected_task.activities.all())
            self.assertEqual(len(activities), 1)
            self.assertEqual(activities[0].person_id, worker.pk)
            self.assertEqual(activities[0].causal_decision_id, request.pk)
            claim_events = list(run.events.filter(
                kind=StaffWorkEventName.ACCEPTED.value, causal_decision=request,
            ))
            self.assertEqual(len(claim_events), 1)
            self.assertEqual(claim_events[0].actors, [worker.code])

        task_owners_by_code = dict(run.staff_tasks.filter(pk__in=[task.pk for task in tasks])
                                   .values_list("code", "owner_id"))
        expected_owners_by_code = {
            task.code: worker.pk
            for worker, task in zip((first_worker, second_worker), expected_tasks)
        }
        activity_count = Activity.objects.filter(staff_task__in=tasks).count()
        accepted_event_count = run.events.filter(kind=StaffWorkEventName.ACCEPTED.value).count()
        self.assertEqual(task_owners_by_code, expected_owners_by_code)
        self.assertEqual(activity_count, 2)
        self.assertEqual(accepted_event_count, 2)
        with self.assertRaisesRegex(DecisionError, "already applied"):
            _apply_boundary(boundary.pk)
        self.assertEqual(dict(run.staff_tasks.filter(pk__in=[task.pk for task in tasks])
                             .values_list("code", "owner_id")), task_owners_by_code)
        self.assertEqual(Activity.objects.filter(staff_task__in=tasks).count(), activity_count)
        self.assertEqual(run.events.filter(kind=StaffWorkEventName.ACCEPTED.value).count(),
                         accepted_event_count)

    def _expired_room_visit(self, *, guest_remains_in_room, partial_response=False,
                            reconstruct_runtime=False):
        run = create_storm_hotel_run(person_count=20, seed=20261239, provider="scripted")
        housekeeper = run.people.get(job_code="housekeeper")
        guests = list(run.people.filter(role=Person.Role.GUEST).order_by("code")[:2 if partial_response else 1])
        guest = guests[0]
        task = _add_room_cleaning_fixture(run)
        other_room = run.locations.exclude(pk=task.target_id).filter(code__startswith="room-").first()
        run.people.filter(role=Person.Role.GUEST).exclude(pk__in=[item.pk for item in guests]).update(
            location=other_room,
        )
        Person.objects.filter(pk__in=[item.pk for item in guests]).update(location=task.target)
        # This fixture is about the housekeeping response deadline, not unrelated
        # need thresholds that can create earlier decision boundaries.
        Person.objects.filter(run=run).update(
            hunger=0, thirst=0, fatigue=0, recreation=0, perceived_danger=0,
        )
        # Keep one independent drive available so a later decision can prove
        # the housekeeper carries their new observation into a real packet.
        Person.objects.filter(pk=housekeeper.pk).update(recreation=0.8)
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
            run=run, sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
            simulation_time=run.simulation_time, kind=RoomVisitEventName.ARRIVED.value,
            actors=[housekeeper.code], location=task.target,
            payload={"activity_id": str(activity.pk), "task_id": task.code},
        )
        visit = create_room_visit_request(
            run=run, requester=housekeeper, task=task, activity=activity,
            requested_at=run.simulation_time, arrival_event=arrival,
        )
        if partial_response:
            response = visit.responses.get(person=guest)
            response.status = RoomVisitResponse.Status.ALLOWED
            response.responded_at = run.simulation_time + 1
            response.save(update_fields=["status", "responded_at"])
        if not guest_remains_in_room:
            guest.location = other_room
            guest.save(update_fields=["location"])
        run.refresh_from_db()
        runtime = create_run_runtime(run) if reconstruct_runtime else None
        advance_run(run, runtime=runtime)
        run.refresh_from_db()
        visit.refresh_from_db()
        task.refresh_from_db()
        activity.refresh_from_db()
        boundary = run.boundaries.order_by("-sequence").first()
        if boundary is None:
            return run, housekeeper, guest, task, activity, visit, None, None, None
        decision = boundary.decisions.get(person=housekeeper)
        packet = DecisionPacket.model_validate(decision.packet)
        return run, housekeeper, guest, task, activity, visit, boundary, decision, packet

    def test_reconstructed_runtime_expires_pending_room_visit_once(self):
        run, housekeeper, guest, task, activity, visit, boundary, _, _ = self._expired_room_visit(
            guest_remains_in_room=True, reconstruct_runtime=True,
        )
        self.assertIsNotNone(boundary, "reconstructed pending room visit must reach its deadline boundary")

        deadline, = run.events.filter(
            kind=RoomVisitEventName.DEADLINE_REACHED.value,
            payload__request_id=visit.code,
        )
        interrupted, = run.events.filter(
            activity_pk=activity.pk, kind=ActivityEventName.INTERRUPTED.value,
        )
        visit.refresh_from_db()
        task.refresh_from_db()
        activity.refresh_from_db()
        self.assertEqual(run.simulation_time, visit.deadline_at)
        self.assertEqual(visit.status, RoomVisitRequest.Status.EXPIRED)
        self.assertIsNone(visit.active_task_id)
        self.assertEqual(task.status, StaffTask.Status.PAUSED)
        self.assertEqual(activity.status, Activity.Status.INTERRUPTED)
        self.assertEqual(deadline.simulation_time, visit.deadline_at)
        self.assertEqual(interrupted.person_id, housekeeper.pk)
        self.assertEqual(interrupted.causal_event_sequence, deadline.sequence)
        self.assertEqual(run.events.filter(
            kind=RoomVisitEventName.DEADLINE_REACHED.value,
            payload__request_id=visit.code,
        ).count(), 1)
        self.assertEqual(run.events.filter(
            activity_pk=activity.pk, kind=ActivityEventName.INTERRUPTED.value,
        ).count(), 1)
        result = Evidence.objects.get(
            event=deadline, owner=housekeeper,
            predicate=EvidencePredicate.ROOM_VISIT_RESULT.value,
        )
        self.assertEqual(result.value, {
            "request_id": visit.code,
            "outcome": RoomVisitExperienceOutcome.PERMISSION_NOT_GRANTED.value,
        })
        self.assertFalse(Evidence.objects.filter(
            event=deadline, owner=guest,
            predicate=EvidencePredicate.ROOM_VISIT_RESULT.value,
        ).exists())

    def test_expired_shared_room_packet_says_permission_was_not_granted_without_revealing_answers(self):
        _, housekeeper, guest, _, _, visit, _, _, packet = self._expired_room_visit(
            guest_remains_in_room=True, partial_response=False,
        )
        access_prompt = packet.room_visit_access[0]

        self.assertFalse(access_prompt.permission_granted)
        packet_json = packet.model_dump_json()
        self.assertNotIn(guest.code, packet_json)
        self.assertNotIn("no_response_received", packet_json)
        self.assertFalse(Evidence.objects.filter(
            owner=guest, predicate=EvidencePredicate.ROOM_VISIT_RESPONSE.value,
        ).exists())
        result = Evidence.objects.get(
            event__kind=RoomVisitEventName.DEADLINE_REACHED.value,
            owner=housekeeper, predicate=EvidencePredicate.ROOM_VISIT_RESULT.value,
        )
        self.assertEqual(result.value, {
            "request_id": visit.code,
            "outcome": RoomVisitExperienceOutcome.PERMISSION_NOT_GRANTED.value,
        })
        self.assertIn(result.event.sequence,
                      {item.source_event_sequence for item in packet.known_evidence})

    def _answer_boundary(self, boundary, task_people=()):
        task_people = set(task_people)
        for request in boundary.decisions.select_related("person").order_by("person_id"):
            packet = DecisionPacket.model_validate(request.packet)
            task_option = next((option for option in packet.options
                                if isinstance(option, StaffWorkOption)
                                and option.action == StaffWorkActionName.ACCEPT), None)
            if request.person.code in task_people:
                self.assertIsNotNone(task_option)
                selected = task_option
            else:
                selected = packet.options[0]
            request.answer = {"option_id": selected.id}
            request.status = DecisionRequest.Status.ANSWERED
            request.save(update_fields=["answer", "status"])

    def test_due_work_is_only_offered_to_eligible_cooks_and_has_a_stable_schedule(self):
        run = create_storm_hotel_run(person_count=12, seed=20261217, provider="scripted")
        boundary = freeze_legacy_decisions(run)
        kitchen_tasks = run.staff_tasks.filter(template_code=StaffWorkName.KITCHEN_PREPARATION.value)
        self.assertEqual(kitchen_tasks.count(), 0)
        packets = {request.person.code: DecisionPacket.model_validate(request.packet)
                   for request in boundary.decisions.select_related("person")}
        self.assertTrue(all(not any(isinstance(option, StaffWorkOption) for option in packet.options)
                            for packet in packets.values()))

    def test_due_cook_work_wakes_during_leisure_and_acceptance_interrupts_without_losing_time(self):
        run = create_storm_hotel_run(person_count=12, seed=202612120, provider="scripted")
        run.people.update(hunger=0, thirst=0, fatigue=0, recreation=0, perceived_danger=0)
        cook = run.people.get(staff_schedule_code="overnight_cook_early")
        lounge = run.locations.get(code="lounge")
        cook.location = lounge
        cook.known_location_codes = list(dict.fromkeys([*cook.known_location_codes, "kitchen", "lounge"]))
        cook.save(update_fields=["location", "known_location_codes"])
        task = add_kitchen_work_fixture(run)
        leisure = Activity.objects.create(
            run=run, person=cook, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.READ.value, status=Activity.Status.WAITING_RESOURCE,
            origin=lounge, target=lounge, route=[], route_index=0, stage=ActivityStageName.SERVICE.value,
            created_sequence=(run.activities.aggregate(value=Max("created_sequence"))["value"] or 0) + 1,
            resource_requested_at=run.simulation_time, started_at=run.simulation_time,
            due_at=run.simulation_time + 1_200, duration_seconds=1_200, remaining_seconds=1_200,
            open_token=cook.code,
        )
        StaffTaskResponse.objects.create(
            task=task, person=cook, deferred_until=run.simulation_time + 60,
        )

        advance_run(run)

        run.refresh_from_db()
        boundary = run.boundaries.order_by("-sequence").first()
        self.assertIsNotNone(boundary)
        decision = boundary.decisions.get(person=cook)
        packet = DecisionPacket.model_validate(decision.packet)
        self.assertEqual(packet.active_activity.activity_id, str(leisure.pk))
        work = next(option for option in packet.options
                    if isinstance(option, StaffWorkOption) and option.task_id == task.code
                    and option.action == StaffWorkActionName.ACCEPT)
        self.assertEqual(work.meal_demand.pending_orders, 1)
        self.assertEqual(work.meal_demand.oldest_wait_seconds, 60)
        self.assertEqual(work.remaining_shift_seconds, 43_140)
        self.assertNotIn(run.people.filter(role=Person.Role.GUEST).first().code,
                         packet.model_dump_json())
        self.assertEqual(work.interrupts_activity.activity_id, str(leisure.pk))
        self.assertEqual(work.interrupts_activity.activity_code, ActivityName.READ)

        decision.answer = {"option_id": work.id}
        decision.status = DecisionRequest.Status.ANSWERED
        decision.save(update_fields=["answer", "status"])
        _apply_boundary(boundary.id)

        leisure.refresh_from_db()
        task.refresh_from_db()
        self.assertEqual(leisure.status, Activity.Status.INTERRUPTED)
        self.assertEqual(leisure.open_token, None)
        self.assertEqual(leisure.resource_requested_at, None)
        self.assertGreater(leisure.remaining_seconds, 0)
        self.assertEqual(task.status, StaffTask.Status.CLAIMED)
        self.assertEqual(task.owner_id, cook.pk)
        self.assertEqual(cook.activities.filter(open_token=cook.code).count(), 1)
        interrupted = run.events.get(kind=ActivityEventName.INTERRUPTED.value,
                                     payload__activity_id=str(leisure.pk))
        self.assertEqual(run.events.filter(
            kind=ActivityEventName.INTERRUPTED.value,
            activity_pk=leisure.pk,
        ).count(), 1)
        self.assertEqual(interrupted.causal_decision_id, decision.pk)
        self.assertEqual(interrupted.payload["reason_code"],
                         ActivityInterruptionReasonName.DECISION_SELECTED_OTHER_ACTIVITY.value)
        self.assertEqual(interrupted.payload["remaining_seconds"], leisure.remaining_seconds)
        replacement = task.activities.get(status=Activity.Status.RUNNING)
        started = run.events.get(kind=ActivityEventName.STARTED.value, activity_pk=replacement.pk)
        self.assertEqual(started.person_id, cook.pk)
        self.assertLess((interrupted.simulation_time, interrupted.sequence),
                        (started.simulation_time, started.sequence))

    def test_duty_allows_brief_water_then_reoffers_work_after_thirst_is_cleared(self):
        run = create_storm_hotel_run(person_count=12, seed=202612122, provider="scripted")
        run.people.update(hunger=0, thirst=0, fatigue=0, recreation=0, perceived_danger=0)
        cook = run.people.get(staff_schedule_code="overnight_cook_early")
        cook.thirst = 0.8
        cook.save(update_fields=["thirst"])
        task = add_kitchen_work_fixture(run)

        first = freeze_legacy_decisions(run, person_codes=[cook.code])
        request = first.decisions.get(person=cook)
        packet = DecisionPacket.model_validate(request.packet)
        water = next(option for option in packet.options
                     if isinstance(option, DecisionOption)
                     and option.activity_code == ActivityName.DRINK_WATER.value)
        self.assertTrue(any(isinstance(option, StaffWorkOption)
                            and option.action == StaffWorkActionName.ACCEPT for option in packet.options))
        self.assertFalse(any(isinstance(option, DecisionOption)
                             and option.activity_code in {ActivityName.READ.value, ActivityName.REST.value}
                             for option in packet.options))
        request.answer = {"option_id": water.id}
        request.status = DecisionRequest.Status.ANSWERED
        request.save(update_fields=["answer", "status"])
        _apply_boundary(first.id)

        response = StaffTaskResponse.objects.get(task=task, person=cook)
        self.assertEqual(response.deferred_until, run.simulation_time + water.estimated_duration_seconds)
        self.assertTrue(run.events.filter(kind=StaffWorkEventName.DEFERRED.value,
                                          causal_decision=request,
                                          payload__deferred_until=response.deferred_until).exists())

        result = advance_run(run)
        run.refresh_from_db()
        self.assertEqual(result["simulation_time"], response.deferred_until)
        second = run.boundaries.order_by("-sequence").first()
        next_packet = DecisionPacket.model_validate(second.decisions.get(person=cook).packet)
        self.assertFalse(any(isinstance(option, DecisionOption)
                             and option.activity_code == ActivityName.DRINK_WATER.value
                             for option in next_packet.options))
        self.assertTrue(any(isinstance(option, StaffWorkOption)
                            and option.task_id == task.code
                            and option.action == StaffWorkActionName.ACCEPT
                            for option in next_packet.options))

    def test_off_shift_cook_can_volunteer_for_due_work_without_losing_reading_option(self):
        run = create_storm_hotel_run(person_count=12, seed=202612121, provider="scripted")
        run.people.update(hunger=0, thirst=0, fatigue=0, recreation=0.8, perceived_danger=0)
        cook = run.people.get(staff_schedule_code="day_cook_early")
        lounge = run.locations.get(code="lounge")
        cook.location = lounge
        cook.known_location_codes = list(dict.fromkeys([*cook.known_location_codes, "kitchen", "lounge"]))
        cook.save(update_fields=["location", "known_location_codes"])
        task = add_kitchen_work_fixture(run)
        leisure = Activity.objects.create(
            run=run, person=cook, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.READ.value, status=Activity.Status.WAITING_RESOURCE,
            origin=lounge, target=lounge, route=[], route_index=0, stage=ActivityStageName.SERVICE.value,
            created_sequence=(run.activities.aggregate(value=Max("created_sequence"))["value"] or 0) + 1,
            resource_requested_at=run.simulation_time, started_at=run.simulation_time,
            due_at=run.simulation_time + 1_200, duration_seconds=1_200, remaining_seconds=1_200,
            open_token=cook.code,
        )
        StaffTaskResponse.objects.create(
            task=task, person=cook, deferred_until=run.simulation_time + 60,
        )

        advance_run(run)

        run.refresh_from_db()
        boundary = run.boundaries.order_by("-sequence").first()
        decision = boundary.decisions.get(person=cook)
        packet = DecisionPacket.model_validate(decision.packet)
        self.assertTrue(any(isinstance(option, DecisionOption)
                            and option.activity_code == ActivityName.READ.value for option in packet.options))
        volunteer = next(option for option in packet.options
                         if isinstance(option, StaffWorkOption)
                         and option.task_id == task.code and option.action == StaffWorkActionName.ACCEPT)
        self.assertEqual(volunteer.commitment, StaffWorkCommitmentName.VOLUNTARY)
        self.assertEqual(volunteer.meal_demand.pending_orders, 1)
        self.assertEqual(volunteer.meal_demand.oldest_wait_seconds, 60)

        decision.answer = {"option_id": volunteer.id}
        decision.status = DecisionRequest.Status.ANSWERED
        decision.save(update_fields=["answer", "status"])
        _apply_boundary(boundary.id)

        leisure.refresh_from_db()
        task.refresh_from_db()
        self.assertEqual(leisure.status, Activity.Status.INTERRUPTED)
        self.assertEqual(task.status, StaffTask.Status.CLAIMED)
        accepted = run.events.get(kind=StaffWorkEventName.ACCEPTED.value)
        self.assertEqual(accepted.payload["commitment"], StaffWorkCommitmentName.VOLUNTARY.value)

    def test_housekeeping_round_creates_one_deterministic_task_per_guest_room(self):
        run = create_run(person_count=20, seed=20261230, provider="scripted")
        rooms = set(Location.objects.filter(run=run, code__startswith="room-").exclude(party_code="")
                    .values_list("code", flat=True))
        self.assertFalse(run.staff_tasks.filter(
            template_code=StaffWorkName.GUEST_ROOM_CLEANING.value).exists())
        used_empty_room = run.events.filter(kind=PersonHistoryEventName.INITIALIZED.value,
                                            person__role=Person.Role.GUEST,
                                            location__party_code__gt="").select_related(
                                                "location").order_by("sequence").first().location
        replacement_room = run.locations.filter(code__startswith="room-").exclude(
            pk=used_empty_room.pk).order_by("code").first()
        Person.objects.filter(run=run, role=Person.Role.GUEST, location=used_empty_room).update(
            location=replacement_room)
        self.assertFalse(Person.objects.filter(run=run, role=Person.Role.GUEST,
                                               location=used_empty_room).exists())
        expected_targets = set(Person.objects.filter(
            run=run, role=Person.Role.GUEST, location__party_code__gt="",
        ).values_list("location__code", flat=True)) | set(run.events.filter(
            kind__in=(PersonHistoryEventName.INITIALIZED.value,
                      PersonHistoryEventName.ARRIVED.value),
            person__role=Person.Role.GUEST, location__party_code__gt="",
        ).values_list("location__code", flat=True))
        run.simulation_time = SECONDS_PER_DAY + 6 * 3_600
        run.history_coverage_through = run.simulation_time
        run.history_coverage_through_sequence = run.events.aggregate(value=Max("sequence"))["value"] or 0
        run.save(update_fields=["simulation_time", "history_coverage_through",
                                "history_coverage_through_sequence"])
        WorldEvent.objects.create(run=run,
                                  sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
                                  simulation_time=run.simulation_time,
                                  kind="housekeeping_demand_generation_due")
        tasks_created, actors = _ensure_housekeeping_work(run)
        tasks = list(run.staff_tasks.filter(template_code=StaffWorkName.GUEST_ROOM_CLEANING.value)
                     .values_list("code", "target__code", "available_at", "expires_at"))

        self.assertEqual(len(tasks_created), len(expected_targets),
                         f"expected={expected_targets}, rooms={rooms}, created="
                         f"{[task.target.code for task in tasks_created]}")
        self.assertTrue(actors)
        self.assertEqual({target for _, target, _, _ in tasks}, expected_targets)
        self.assertEqual(len(tasks), len(expected_targets))
        self.assertEqual({available_at for _, _, available_at, _ in tasks}, {run.simulation_time})
        self.assertTrue(all(code.startswith(f"{StaffWorkName.GUEST_ROOM_CLEANING.value}:room-")
                            for code, _, _, _ in tasks))

        replay = create_run(person_count=20, seed=20261230, provider="scripted")
        self.assertFalse(replay.staff_tasks.filter(
            template_code=StaffWorkName.GUEST_ROOM_CLEANING.value).exists())

    def test_stale_same_tick_history_sequence_fails_closed_only_for_empty_rooms(self):
        run = create_run(person_count=12, seed=202612182, provider="scripted")
        guest = run.people.filter(role=Person.Role.GUEST,
                                  location__party_code__gt="").order_by("code").first()
        occupied_room_ids = set(Person.objects.filter(
            run=run, role=Person.Role.GUEST, location__party_code__gt="",
        ).values_list("location_id", flat=True))
        empty_room = run.locations.filter(code__startswith="room-", party_code="").exclude(
            pk__in=occupied_room_ids,
        ).order_by("code").first()
        self.assertIsNotNone(empty_room)
        empty_room.party_code = "party-stale-history-sequence"
        empty_room.save(update_fields=["party_code"])

        tick = SECONDS_PER_DAY + 6 * 3_600
        stale_sequence = run.events.aggregate(value=Max("sequence"))["value"] or 0
        run.simulation_time = tick
        run.history_coverage_through = tick
        run.history_coverage_through_sequence = stale_sequence
        run.save(update_fields=["simulation_time", "history_coverage_through",
                                "history_coverage_through_sequence"])
        WorldEvent.objects.create(
            run=run, sequence=stale_sequence + 1, simulation_time=tick,
            kind=PersonHistoryEventName.ARRIVED.value, person=guest, location=empty_room,
            actors=[guest.code], payload={"destination_code": empty_room.code},
        )
        WorldEvent.objects.create(
            run=run, sequence=stale_sequence + 2, simulation_time=tick,
            kind="housekeeping_demand_generation_due",
        )

        tasks, _actors = _ensure_housekeeping_work(run)

        self.assertEqual({task.target_id for task in tasks}, occupied_room_ids)
        self.assertNotIn(empty_room.pk, {task.target_id for task in tasks})

    def test_daily_housekeeping_retry_is_idempotent_and_replaces_missed_work(self):
        run = create_run(person_count=12, seed=20261231, provider="scripted")
        tick = SECONDS_PER_DAY + 6 * 3_600

        def emit_tick(at):
            run.simulation_time = at
            run.history_coverage_through = at
            run.history_coverage_through_sequence = run.events.aggregate(value=Max("sequence"))["value"] or 0
            run.save(update_fields=["simulation_time", "history_coverage_through",
                                    "history_coverage_through_sequence"])
            WorldEvent.objects.create(
                run=run, sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
                simulation_time=at, kind="housekeeping_demand_generation_due",
            )

        emit_tick(tick)
        first, _ = _ensure_housekeeping_work(run)
        self.assertTrue(first)
        target_task = first[0]
        self.assertEqual(_ensure_housekeeping_work(run)[0], [])

        target_task.status = StaffTask.Status.EXPIRED
        target_task.expires_at = tick + SECONDS_PER_DAY
        target_task.save(update_fields=["status", "expires_at"])
        emit_tick(tick + SECONDS_PER_DAY)
        replacement, _ = _ensure_housekeeping_work(run)
        current_for_room = list(run.staff_tasks.filter(
            target=target_task.target, template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status__in=(StaffTask.Status.SCHEDULED, StaffTask.Status.AVAILABLE,
                        StaffTask.Status.OFFERED, StaffTask.Status.CLAIMED, StaffTask.Status.PAUSED),
        ))
        self.assertEqual(len(current_for_room), 1)
        self.assertEqual(current_for_room[0].available_at, tick + SECONDS_PER_DAY)
        self.assertTrue(run.events.filter(kind="housekeeping_clean_missed",
                                          payload__task_id=target_task.code).exists())

    def test_housekeeping_replacement_cancels_pending_offer_and_room_visit(self):
        run = create_run(person_count=20, seed=202612311, provider="scripted")
        tick = SECONDS_PER_DAY + 6 * 3_600
        guest_party_codes = run.people.filter(role=Person.Role.GUEST).order_by(
            "party_code").values_list("party_code", flat=True).distinct()
        occupied_rooms = list(run.locations.filter(
            code__startswith="room-", party_code__in=guest_party_codes,
        ).order_by("code")[:2])
        self.assertEqual(len(occupied_rooms), 2)
        guests = [run.people.filter(role=Person.Role.GUEST, party_code=room.party_code).order_by("code").first()
                  for room in occupied_rooms]
        for guest, room in zip(guests, occupied_rooms):
            guest.location = room
            guest.save(update_fields=["location"])

        def emit_tick(at):
            run.simulation_time = at
            run.history_coverage_through = at
            run.history_coverage_through_sequence = run.events.aggregate(value=Max("sequence"))["value"] or 0
            run.save(update_fields=["simulation_time", "history_coverage_through",
                                    "history_coverage_through_sequence"])
            WorldEvent.objects.create(
                run=run, sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
                simulation_time=at, kind="housekeeping_demand_generation_due",
            )

        emit_tick(tick)
        first, _ = _ensure_housekeeping_work(run)
        target_task = next(task for task in first if task.target_id == occupied_rooms[0].pk)
        offered_task = next(task for task in first if task.target_id == occupied_rooms[1].pk)
        housekeeper = run.people.get(job_code=StaffJobName.HOUSEKEEPER.value)
        manager = housekeeper.supervisor
        guest = guests[0]
        review_boundary = freeze_legacy_decisions(run, person_codes=[manager.code])
        review_decision = review_boundary.decisions.get(person=manager)
        offer = StaffWorkOffer.objects.create(
            run=run, code=f"category-offer:{offered_task.code}",
            template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            offered_by=manager, offered_to=housekeeper,
            candidate_task_codes=[offered_task.code], created_at=tick, expires_at=tick + 600,
            status=StaffWorkOfferStatusName.PENDING.value, active_key=f"pending:{offered_task.code}",
        )
        offered_task.status = StaffTask.Status.OFFERED
        offered_task.offered_by = manager
        offered_task.offered_to = housekeeper
        offered_task.offer_expires_at = tick + 600
        offered_task.review_at = tick + 60
        offered_task.review_decision = review_decision
        offered_task.save(update_fields=["status", "offered_by", "offered_to", "offer_expires_at",
                                         "review_at", "review_decision"])
        target_task.status = StaffTask.Status.CLAIMED
        target_task.owner = housekeeper
        target_task.save(update_fields=["status", "owner"])
        activity = Activity.objects.create(
            run=run, person=housekeeper, kind=ActivityKindName.STAFF_WORK.value,
            activity_code=target_task.template_code, status=Activity.Status.WAITING_ACCESS,
            origin=housekeeper.location, target=target_task.target, route=[], route_index=0,
            stage=ActivityStageName.ACCESS_CHECK.value, created_sequence=1,
            started_at=tick, due_at=tick + 600, duration_seconds=600,
            remaining_seconds=600, open_token=housekeeper.code, staff_task=target_task,
        )
        arrival = WorldEvent.objects.create(
            run=run, sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
            simulation_time=tick, kind=RoomVisitEventName.ARRIVED.value,
            actors=[housekeeper.code], location=target_task.target,
            payload={"activity_id": str(activity.pk), "task_id": target_task.code},
        )
        visit = create_room_visit_request(
            run=run, requester=housekeeper, task=target_task, activity=activity,
            requested_at=tick, arrival_event=arrival,
        )
        response = visit.responses.get(person=guest)

        replacement_tick = tick + SECONDS_PER_DAY
        emit_tick(replacement_tick)
        _ensure_housekeeping_work(run)

        target_task.refresh_from_db()
        offered_task.refresh_from_db()
        offer.refresh_from_db()
        visit.refresh_from_db()
        response.refresh_from_db()
        activity.refresh_from_db()
        self.assertEqual(target_task.status, StaffTask.Status.EXPIRED)
        self.assertIsNone(target_task.owner_id)
        self.assertEqual(offered_task.status, StaffTask.Status.EXPIRED)
        self.assertIsNone(offered_task.offered_by_id)
        self.assertIsNone(offered_task.offered_to_id)
        self.assertIsNone(offered_task.offer_expires_at)
        self.assertIsNone(offered_task.review_at)
        self.assertIsNone(offered_task.review_decision_id)
        self.assertEqual(offer.status, StaffWorkOfferStatusName.EXPIRED.value)
        self.assertIsNone(offer.active_key)
        self.assertEqual(visit.status, RoomVisitRequest.Status.CANCELLED)
        self.assertIsNone(visit.active_task_id)
        self.assertEqual(response.status, RoomVisitResponse.Status.IGNORED)
        self.assertEqual(response.responded_at, replacement_tick)
        self.assertEqual(activity.status, Activity.Status.CANCELLED)
        self.assertIsNone(activity.open_token)

        missed = run.events.get(kind="housekeeping_clean_missed",
                                payload__task_id=target_task.code)
        self.assertEqual(missed.actors, [housekeeper.code])
        self.assertEqual(missed.payload, {
            "task_id": target_task.code,
            "replacement_task_id": f"guest_room_cleaning:{target_task.target.code}:{replacement_tick:010d}",
            "reason": "daily_demand_replaced",
        })
        cancelled = run.events.get(activity_pk=activity.pk, kind=ActivityEventName.CANCELLED.value)
        self.assertEqual(cancelled.causal_event_sequence, missed.sequence)
        self.assertEqual(cancelled.payload, {
            "activity_id": str(activity.pk), "reason": "housekeeping_task_replaced",
        })
        replacement = run.staff_tasks.get(
            run=run, target=target_task.target,
            code=f"guest_room_cleaning:{target_task.target.code}:{replacement_tick:010d}",
        )
        available = replacement.causal_event
        self.assertEqual(available.payload, {
            "task_id": replacement.code,
            "task_code": StaffWorkName.GUEST_ROOM_CLEANING.value,
            "available_at": replacement_tick,
        })
        self.assertEqual(available.causal_event_sequence, missed.sequence)
        self.assertLess(missed.sequence, cancelled.sequence)
        self.assertLess(cancelled.sequence, available.sequence)
        self.assertEqual(available.actors, sorted(set(available.actors)))
        housekeeping_codes = set(run.people.filter(
            role=Person.Role.STAFF, job_code=StaffJobName.HOUSEKEEPER.value,
        ).values_list("code", flat=True))
        direct_supervisor_codes = set(run.people.filter(
            code__in=housekeeping_codes, supervisor__isnull=False,
        ).values_list("supervisor__code", flat=True))
        self.assertLessEqual(set(available.actors), housekeeping_codes | direct_supervisor_codes)
        self.assertNotIn(guest.code, available.actors)

    def test_simpy_room_arrival_freezes_only_the_present_guests_before_cleaning(self):
        run = create_storm_hotel_run(person_count=20, seed=20261232, provider="scripted")
        housekeeper = run.people.get(job_code="housekeeper")
        guest = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        task = _add_room_cleaning_fixture(run)
        other_room = run.locations.exclude(pk=task.target_id).filter(code__startswith="room-").first()
        run.people.filter(role=Person.Role.GUEST).exclude(pk=guest.pk).update(location=other_room)
        guest.location = task.target
        guest.save(update_fields=["location"])
        task.status = StaffTask.Status.CLAIMED
        task.owner = housekeeper
        task.save(update_fields=["status", "owner"])
        activity = Activity.objects.create(
            run=run, person=housekeeper, kind=ActivityKindName.STAFF_WORK.value,
            activity_code=task.template_code, status=Activity.Status.RUNNING,
            origin=housekeeper.location, target=task.target,
            route=[{"to": task.target.code, "seconds": 10}], route_index=0,
            stage=ActivityStageName.TRAVEL.value, created_sequence=1,
            started_at=run.simulation_time, due_at=run.simulation_time + 10,
            duration_seconds=600, remaining_seconds=10, open_token=housekeeper.code,
            staff_task=task,
        )
        result = _snapshot(run)
        result["simulation_time"] += 10
        next(person for person in result["people"] if person["id"] == housekeeper.code)["location_id"] = task.target.code
        activity_state = next(item for item in result["activities"] if item["id"] == activity.pk)
        activity_state.update({"status": Activity.Status.WAITING_ACCESS,
                               "stage": ActivityStageName.ACCESS_CHECK.value,
                               "remaining_seconds": activity.duration_seconds})
        result["events"] = [{
            "kind": RoomVisitEventName.ARRIVED.value, "time": result["simulation_time"],
            "person_id": housekeeper.code, "activity_id": activity.pk,
            "task_id": task.code, "location_id": task.target.code,
        }]

        with patch("world.services.advance_to_next_boundary", return_value=result):
            advance_run(run)

        run.refresh_from_db()
        visit = run.room_visit_requests.get()
        boundary = run.boundaries.get(sequence=1)
        self.assertEqual(visit.deadline_at, run.simulation_time + ROOM_VISIT_RESPONSE_WINDOW_SECONDS)
        self.assertEqual(list(boundary.decisions.values_list("person__code", flat=True)), [guest.code])
        packet = DecisionPacket.model_validate(boundary.decisions.get().packet)
        self.assertEqual(packet.room_visit_requests[0].request_id, visit.code)
        self.assertEqual(visit.activity.status, Activity.Status.WAITING_ACCESS)
        self.assertEqual(visit.activity.remaining_seconds, visit.activity.duration_seconds)

    def test_advance_at_closing_time_records_and_releases_late_room_arrival(self):
        run = create_storm_hotel_run(person_count=20, seed=202612341, provider="scripted")
        housekeeper = run.people.get(job_code="housekeeper")
        task = _add_room_cleaning_fixture(run)
        closing = 18 * 3_600
        run.simulation_time = closing - 10
        run.status = Run.Status.RUNNING
        run.save(update_fields=["simulation_time", "status"])
        task.status = StaffTask.Status.CLAIMED
        task.owner = housekeeper
        task.save(update_fields=["status", "owner"])
        activity = Activity.objects.create(
            run=run, person=housekeeper, kind=ActivityKindName.STAFF_WORK.value,
            activity_code=task.template_code, status=Activity.Status.RUNNING,
            origin=housekeeper.location, target=task.target,
            route=[{"to": task.target.code, "seconds": 10}], route_index=0,
            stage=ActivityStageName.TRAVEL.value, created_sequence=1,
            started_at=run.simulation_time, due_at=closing,
            duration_seconds=600, remaining_seconds=10, open_token=housekeeper.code,
            staff_task=task,
        )
        result = _snapshot(run)
        result["simulation_time"] = closing
        next(person for person in result["people"]
             if person["id"] == housekeeper.code)["location_id"] = task.target.code
        activity_state = next(item for item in result["activities"] if item["id"] == activity.pk)
        activity_state.update({"status": Activity.Status.WAITING_ACCESS,
                               "stage": ActivityStageName.ACCESS_CHECK.value,
                               "remaining_seconds": activity.duration_seconds})
        result["events"] = [{
            "kind": RoomVisitEventName.ARRIVED.value, "time": closing,
            "person_id": housekeeper.code, "activity_id": activity.pk,
            "task_id": task.code, "location_id": task.target.code,
        }]

        with patch("world.services.advance_to_next_boundary", return_value=result):
            advance_run(run)

        run.refresh_from_db()
        activity.refresh_from_db()
        task.refresh_from_db()
        skipped_events = run.events.filter(kind=RoomVisitEventName.SKIPPED.value)
        self.assertTrue(skipped_events.exists(), list(run.events.order_by("-sequence")
                                                     .values_list("kind", flat=True)[:8]))
        skipped = skipped_events.get()
        self.assertEqual(run.simulation_time, closing)
        self.assertEqual(activity.status, Activity.Status.CANCELLED)
        self.assertEqual(task.status, StaffTask.Status.AVAILABLE)
        self.assertIsNone(task.owner_id)
        self.assertEqual(skipped.payload["reason"], "cleaning_window_closed")
        self.assertEqual(skipped.simulation_time, closing)
        cancelled, = run.events.filter(activity_pk=activity.pk, kind=ActivityEventName.CANCELLED.value)
        self.assertEqual(cancelled.causal_event_sequence, skipped.sequence)
        self.assertFalse(run.events.filter(kind=RoomVisitEventName.CLEANING_STARTED.value).exists())
        self.assertFalse(RoomVisitRequest.objects.filter(run=run).exists())

    def test_final_room_consent_after_closing_is_preserved_without_cleaning_start(self):
        run = create_storm_hotel_run(person_count=20, seed=202612342, provider="scripted")
        self._rewind_fixture_run(run, 18 * 3_600 - 30)
        housekeeper = run.people.get(job_code="housekeeper")
        guest = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        task = _add_room_cleaning_fixture(run)
        self._rewind_fixture_run(run, 18 * 3_600 - 30)
        other_room = run.locations.exclude(pk=task.target_id).filter(code__startswith="room-").first()
        run.people.filter(role=Person.Role.GUEST).exclude(pk=guest.pk).update(location=other_room)
        guest.location = task.target
        guest.save(update_fields=["location"])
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
            simulation_time=run.simulation_time, kind=RoomVisitEventName.ARRIVED.value,
            actors=[housekeeper.code], location=task.target,
            payload={"activity_id": str(activity.pk), "task_id": task.code},
        )
        visit = create_room_visit_request(
            run=run, requester=housekeeper, task=task, activity=activity,
            requested_at=run.simulation_time, arrival_event=arrival,
        )
        boundary = freeze_legacy_decisions(run, person_codes=[guest.code])
        decision = boundary.decisions.get(person=guest)
        packet = DecisionPacket.model_validate(decision.packet)
        allow = next(option for option in packet.options
                     if isinstance(option, RoomVisitResponseOption)
                     and option.action == RoomVisitResponseActionName.ALLOW)
        decision.answer = {"option_id": allow.id}
        decision.status = DecisionRequest.Status.ANSWERED
        decision.save(update_fields=["answer", "status"])
        run.simulation_time = 18 * 3_600 + 10
        run.save(update_fields=["simulation_time"])

        _apply_boundary(boundary.id)

        visit.refresh_from_db()
        activity.refresh_from_db()
        task.refresh_from_db()
        response = visit.responses.get(person=guest)
        skipped_events = run.events.filter(kind=RoomVisitEventName.SKIPPED.value)
        self.assertTrue(skipped_events.exists(), list(run.events.order_by("-sequence")
                                                     .values_list("kind", flat=True)[:8]))
        skipped = skipped_events.get()
        self.assertEqual(response.status, RoomVisitResponse.Status.ALLOWED)
        self.assertEqual(visit.status, RoomVisitRequest.Status.RESOLVED)
        self.assertIsNone(visit.active_task_id)
        self.assertEqual(activity.status, Activity.Status.CANCELLED)
        self.assertEqual(task.status, StaffTask.Status.AVAILABLE)
        self.assertIsNone(task.owner_id)
        self.assertEqual(skipped.payload["reason"], "cleaning_window_closed")
        self.assertEqual(skipped.simulation_time, run.simulation_time)
        cancellations = run.events.filter(activity_pk=activity.pk, kind=ActivityEventName.CANCELLED.value)
        self.assertEqual(cancellations.count(), 1)
        self.assertEqual(cancellations.get().causal_event_sequence, skipped.sequence)
        self.assertFalse(run.events.filter(kind=RoomVisitEventName.CLEANING_STARTED.value).exists())

    def test_empty_room_at_arrival_starts_timed_cleaning_without_a_visit_request(self):
        run = create_storm_hotel_run(person_count=20, seed=20261243, provider="scripted")
        housekeeper = run.people.get(job_code="housekeeper")
        task = _add_room_cleaning_fixture(run)
        other_room = run.locations.exclude(pk=task.target_id).filter(code__startswith="room-").first()
        run.people.filter(role=Person.Role.GUEST).update(location=other_room)
        task.status = StaffTask.Status.CLAIMED
        task.owner = housekeeper
        task.save(update_fields=["status", "owner"])
        activity = Activity.objects.create(
            run=run, person=housekeeper, kind=ActivityKindName.STAFF_WORK.value,
            activity_code=task.template_code, status=Activity.Status.WAITING_ACCESS,
            origin=housekeeper.location, target=task.target, route=[], route_index=0,
            stage=ActivityStageName.ACCESS_CHECK.value, created_sequence=1,
            started_at=run.simulation_time, due_at=run.simulation_time + 600,
            duration_seconds=600, remaining_seconds=600, open_token=housekeeper.code,
            staff_task=task,
        )
        arrival = WorldEvent.objects.create(
            run=run, sequence=(run.events.order_by("-sequence").first().sequence + 1),
            simulation_time=run.simulation_time, kind=RoomVisitEventName.ARRIVED.value,
            actors=[housekeeper.code], location=task.target,
            payload={"activity_id": str(activity.pk), "task_id": task.code},
        )

        visit = create_room_visit_request(
            run=run, requester=housekeeper, task=task, activity=activity,
            requested_at=run.simulation_time, arrival_event=arrival,
        )

        activity.refresh_from_db()
        self.assertIsNone(visit)
        self.assertFalse(RoomVisitRequest.objects.filter(activity=activity).exists())
        self.assertEqual(activity.status, Activity.Status.RUNNING)
        self.assertEqual(activity.stage, ActivityStageName.SERVICE.value)
        self.assertEqual(activity.remaining_seconds, activity.duration_seconds)
        started = run.events.get(kind=RoomVisitEventName.CLEANING_STARTED.value)
        self.assertEqual(started.payload["outcome"], "room_empty_at_arrival")

    def test_no_answer_wakes_only_housekeeper_for_key_or_leave_and_releases_on_leave(self):
        run = create_storm_hotel_run(person_count=20, seed=20261233, provider="scripted")
        run.people.update(hunger=0, thirst=0, fatigue=0, recreation=0, perceived_danger=0)
        housekeeper = run.people.get(job_code="housekeeper")
        guest = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        task = _add_room_cleaning_fixture(run)
        guest.location = task.target
        guest.save(update_fields=["location"])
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
            run=run, sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
            simulation_time=run.simulation_time, kind=RoomVisitEventName.ARRIVED.value,
            actors=[housekeeper.code], location=task.target,
            payload={"activity_id": str(activity.pk), "task_id": task.code},
        )
        visit = create_room_visit_request(
            run=run, requester=housekeeper, task=task, activity=activity,
            requested_at=run.simulation_time, arrival_event=arrival,
        )
        run.refresh_from_db()
        advance_run(run)
        run.refresh_from_db()
        visit.refresh_from_db()
        task.refresh_from_db()
        activity.refresh_from_db()
        self.assertEqual(run.simulation_time, visit.deadline_at)
        self.assertEqual(visit.status, RoomVisitRequest.Status.EXPIRED)
        self.assertIsNone(visit.active_task_id)
        self.assertEqual(task.status, StaffTask.Status.PAUSED)
        self.assertEqual(activity.status, Activity.Status.INTERRUPTED)
        interrupted, = run.events.filter(
            activity_pk=activity.pk, kind=ActivityEventName.INTERRUPTED.value,
        )
        self.assertEqual(interrupted.person_id, housekeeper.pk)
        self.assertEqual(interrupted.simulation_time, visit.deadline_at)

        boundary = run.boundaries.order_by("-sequence").first()
        self.assertEqual(list(boundary.decisions.values_list("person__code", flat=True)),
                         [housekeeper.code])

        request = boundary.decisions.get(person=housekeeper)
        packet = DecisionPacket.model_validate(request.packet)
        options = [option for option in packet.options if isinstance(option, RoomVisitAccessOption)]
        self.assertEqual({option.action for option in options}, set(RoomVisitAccessActionName))
        self.assertFalse(any(isinstance(option, StaffWorkOption) for option in packet.options))
        request.answer = {"option_id": next(option.id for option in options
                                            if option.action == RoomVisitAccessActionName.LEAVE)}
        request.status = DecisionRequest.Status.ANSWERED
        request.save(update_fields=["answer", "status"])

        _apply_boundary(boundary.id)

        visit.refresh_from_db()
        task.refresh_from_db()
        activity.refresh_from_db()
        self.assertEqual(visit.status, RoomVisitRequest.Status.CANCELLED)
        self.assertEqual(task.status, StaffTask.Status.AVAILABLE)
        self.assertIsNone(task.owner_id)
        self.assertEqual(activity.status, Activity.Status.CANCELLED)
        self.assertTrue(StaffTaskResponse.objects.filter(task=task, person=housekeeper,
                                                         deferred_until__gt=run.simulation_time).exists())
        self.assertTrue(run.events.filter(kind=RoomVisitEventName.SKIPPED.value,
                                          actors=[housekeeper.code]).exists())
        cancelled, = run.events.filter(
            activity_pk=activity.pk, kind=ActivityEventName.CANCELLED.value,
        )
        self.assertEqual(cancelled.person_id, housekeeper.pk)
        self.assertEqual(cancelled.causal_event_sequence,
                         run.events.get(kind=RoomVisitEventName.SKIPPED.value).sequence)

    def test_work_key_entry_records_occupancy_only_in_the_housekeepers_knowledge(self):
        (run, housekeeper, guest, task, activity, visit, boundary, decision,
         packet) = self._expired_room_visit(guest_remains_in_room=True)
        selected = next(option for option in packet.options
                        if isinstance(option, RoomVisitAccessOption)
                        and option.action == RoomVisitAccessActionName.USE_KEY)
        decision.answer = {"option_id": selected.id}
        decision.status = DecisionRequest.Status.ANSWERED
        decision.save(update_fields=["answer", "status"])

        _apply_boundary(boundary.id)

        visit.refresh_from_db()
        task.refresh_from_db()
        activity.refresh_from_db()
        observed = Evidence.objects.get(owner=housekeeper, subject_code=task.target.code,
                                        predicate="occupancy", source="housekeeping_work_key_entry")
        self.assertEqual(observed.value, "occupied")
        self.assertEqual(observed.kind, EvidenceKind.OBSERVED.value)
        self.assertEqual(observed.event.kind, RoomVisitEventName.ACCESS_BLOCKED.value)
        self.assertFalse(Evidence.objects.filter(owner=guest, pk=observed.pk).exists())
        self.assertEqual(visit.status, RoomVisitRequest.Status.CANCELLED)
        self.assertEqual(task.status, StaffTask.Status.AVAILABLE)
        self.assertIsNone(task.owner_id)
        self.assertEqual(activity.status, Activity.Status.CANCELLED)
        cancelled, = run.events.filter(
            activity_pk=activity.pk, kind=ActivityEventName.CANCELLED.value,
        )
        self.assertEqual(cancelled.person_id, housekeeper.pk)
        retry = run.boundaries.order_by("-sequence").first().decisions.get(person=housekeeper)
        retry_packet = DecisionPacket.model_validate(retry.packet)
        self.assertTrue(any(item.subject_id == task.target.code and item.value == "occupied"
                            for item in retry_packet.known_evidence))

    def test_work_key_entry_to_room_now_empty_starts_timed_cleaning(self):
        (run, _housekeeper, _guest, task, activity, visit, boundary, decision,
         packet) = self._expired_room_visit(guest_remains_in_room=False)
        selected = next(option for option in packet.options
                        if isinstance(option, RoomVisitAccessOption)
                        and option.action == RoomVisitAccessActionName.USE_KEY)
        decision.answer = {"option_id": selected.id}
        decision.status = DecisionRequest.Status.ANSWERED
        decision.save(update_fields=["answer", "status"])

        _apply_boundary(boundary.id)

        visit.refresh_from_db()
        task.refresh_from_db()
        activity.refresh_from_db()
        self.assertEqual(visit.status, RoomVisitRequest.Status.RESOLVED)
        self.assertEqual(task.status, StaffTask.Status.CLAIMED)
        self.assertEqual(task.owner, activity.person)
        self.assertEqual(activity.status, Activity.Status.RUNNING)
        self.assertEqual(activity.stage, ActivityStageName.SERVICE.value)
        self.assertGreater(activity.due_at, run.simulation_time)
        resumed, = run.events.filter(
            activity_pk=activity.pk, kind=ActivityEventName.RESUMED.value,
        )
        self.assertEqual(resumed.person_id, activity.person_id)
        self.assertEqual(resumed.payload["from_status"], Activity.Status.INTERRUPTED)
        self.assertEqual(resumed.payload["to_status"], Activity.Status.RUNNING)
        self.assertFalse(Evidence.objects.filter(owner=activity.person, subject_code=task.target.code,
                                                 predicate="occupancy").exists())

    def test_all_room_occupants_allow_then_reconstructed_cleaning_completes_once(self):
        run = create_storm_hotel_run(person_count=20, seed=20261241, provider="scripted")
        run.people.update(hunger=0, thirst=0, fatigue=0, recreation=0, perceived_danger=0)
        housekeeper = run.people.get(job_code="housekeeper")
        task = _add_room_cleaning_fixture(run)
        guest = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        guest.location = task.target
        guest.save(update_fields=["location"])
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
            run=run, sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
            simulation_time=run.simulation_time, kind=RoomVisitEventName.ARRIVED.value,
            actors=[housekeeper.code], location=task.target,
            payload={"activity_id": str(activity.pk), "task_id": task.code},
        )
        visit = create_room_visit_request(
            run=run, requester=housekeeper, task=task, activity=activity,
            requested_at=run.simulation_time, arrival_event=arrival,
        )
        occupants = list(run.people.filter(role=Person.Role.GUEST, location=task.target).order_by("code"))
        boundary = freeze_legacy_decisions(run, person_codes=[person.code for person in occupants])
        for decision in boundary.decisions.all():
            packet = DecisionPacket.model_validate(decision.packet)
            allow = next(option for option in packet.options
                         if isinstance(option, RoomVisitResponseOption)
                         and option.action == RoomVisitResponseActionName.ALLOW)
            decision.answer = {"option_id": allow.id}
            decision.status = DecisionRequest.Status.ANSWERED
            decision.save(update_fields=["answer", "status"])

        _apply_boundary(boundary.id)

        visit.refresh_from_db()
        activity.refresh_from_db()
        self.assertEqual(visit.status, RoomVisitRequest.Status.RESOLVED)
        self.assertEqual(visit.active_task_id, None)
        resumed, = run.events.filter(
            activity_pk=activity.pk, kind=ActivityEventName.RESUMED.value,
        )
        self.assertEqual(resumed.person_id, housekeeper.pk)
        self.assertEqual(activity.status, Activity.Status.RUNNING)
        self.assertEqual(activity.stage, ActivityStageName.SERVICE.value)
        started_at = run.simulation_time

        runtime = create_run_runtime(run)
        result = advance_run(run, runtime=runtime)

        run.refresh_from_db()
        activity.refresh_from_db()
        task.refresh_from_db()
        self.assertEqual(result["simulation_time"], started_at + activity.duration_seconds)
        self.assertEqual(activity.status, Activity.Status.COMPLETE)
        self.assertEqual(activity.completed_at, result["simulation_time"])
        self.assertEqual(task.status, StaffTask.Status.COMPLETE)
        self.assertEqual(task.completed_at, result["simulation_time"])
        self.assertEqual(run.events.filter(kind=RoomVisitEventName.CLEANING_STARTED.value).count(), 1)
        self.assertEqual(run.events.filter(kind=StaffWorkEventName.COMPLETED.value,
                                           actors=[housekeeper.code]).count(), 1)
        history = serialize_person(run, housekeeper.code)["room_visits"]
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["latest_outcome"]["event_kind"],
                         StaffWorkEventName.COMPLETED.value)
        self.assertEqual(history[0]["latest_outcome"]["outcome"],
                         STAFF_WORK_DEFINITIONS[StaffWorkName.GUEST_ROOM_CLEANING].completion_outcome)

    def test_room_visit_response_at_exact_deadline_is_rejected(self):
        run = create_storm_hotel_run(person_count=20, seed=20261244, provider="scripted")
        housekeeper = run.people.get(job_code="housekeeper")
        guest = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        task = _add_room_cleaning_fixture(run)
        other_room = run.locations.exclude(pk=task.target_id).filter(code__startswith="room-").first()
        run.people.filter(role=Person.Role.GUEST).exclude(pk=guest.pk).update(location=other_room)
        guest.location = task.target
        guest.save(update_fields=["location"])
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
            simulation_time=run.simulation_time, kind=RoomVisitEventName.ARRIVED.value,
            actors=[housekeeper.code], location=task.target,
            payload={"activity_id": str(activity.pk), "task_id": task.code},
        )
        visit = create_room_visit_request(
            run=run, requester=housekeeper, task=task, activity=activity,
            requested_at=run.simulation_time, arrival_event=arrival,
        )
        boundary = freeze_legacy_decisions(run, person_codes=[guest.code])
        decision = boundary.decisions.get(person=guest)
        packet = DecisionPacket.model_validate(decision.packet)
        allow = next(option for option in packet.options
                     if isinstance(option, RoomVisitResponseOption)
                     and option.action == RoomVisitResponseActionName.ALLOW)
        decision.answer = {"option_id": allow.id}
        decision.status = DecisionRequest.Status.ANSWERED
        decision.save(update_fields=["answer", "status"])
        run.simulation_time = visit.deadline_at
        run.save(update_fields=["simulation_time"])

        with self.assertRaisesRegex(DecisionError, "no longer awaiting this response"):
            _apply_boundary(boundary.id)

        visit.refresh_from_db()
        self.assertEqual(visit.status, RoomVisitRequest.Status.PENDING)
        self.assertEqual(visit.responses.get(person=guest).status, RoomVisitResponse.Status.PENDING)

    def test_room_visit_boundary_failure_rolls_back_earlier_responses_and_events(self):
        run = create_storm_hotel_run(person_count=20, seed=20261245, provider="scripted")
        housekeeper = run.people.get(job_code="housekeeper")
        guests = list(run.people.filter(role=Person.Role.GUEST).order_by("code")[:2])
        task = _add_room_cleaning_fixture(run)
        other_room = run.locations.exclude(pk=task.target_id).filter(code__startswith="room-").first()
        run.people.filter(role=Person.Role.GUEST).exclude(pk__in=[guest.pk for guest in guests]).update(
            location=other_room,
        )
        Person.objects.filter(pk__in=[guest.pk for guest in guests]).update(location=task.target)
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
            simulation_time=run.simulation_time, kind=RoomVisitEventName.ARRIVED.value,
            actors=[housekeeper.code], location=task.target,
            payload={"activity_id": str(activity.pk), "task_id": task.code},
        )
        visit = create_room_visit_request(
            run=run, requester=housekeeper, task=task, activity=activity,
            requested_at=run.simulation_time, arrival_event=arrival,
        )
        boundary = freeze_legacy_decisions(run, person_codes=[guest.code for guest in guests])
        decisions = list(boundary.decisions.select_related("person").order_by("person_id"))
        for index, decision in enumerate(decisions):
            packet = DecisionPacket.model_validate(decision.packet)
            if index == 0:
                allow = next(option for option in packet.options
                             if isinstance(option, RoomVisitResponseOption)
                             and option.action == RoomVisitResponseActionName.ALLOW)
                decision.answer = {"option_id": allow.id}
            else:
                decision.answer = {"option_id": "not-a-frozen-option"}
            decision.status = DecisionRequest.Status.ANSWERED
            decision.save(update_fields=["answer", "status"])

        with self.assertRaisesRegex(DecisionError, "Stored answer no longer matches frozen options"):
            _apply_boundary(boundary.id)

        visit.refresh_from_db()
        boundary.refresh_from_db()
        responses = {item.person.code: item.status for item in visit.responses.select_related("person")}
        self.assertEqual(responses, {guest.code: RoomVisitResponse.Status.PENDING for guest in guests})
        self.assertEqual(boundary.status, Boundary.Status.FROZEN)
        self.assertFalse(run.events.filter(kind=RoomVisitEventName.RESPONSE_RECORDED.value).exists())
        self.assertEqual(list(boundary.decisions.values_list("status", flat=True)),
                         [DecisionRequest.Status.ANSWERED, DecisionRequest.Status.ANSWERED])

    def test_room_visit_request_interrupts_only_present_guests_and_freezes_private_choices(self):
        run = create_storm_hotel_run(person_count=20, seed=20261231, provider="scripted")
        housekeeper = run.people.get(job_code="housekeeper")
        guests = list(run.people.filter(role=Person.Role.GUEST).order_by("code")[:3])
        task = _add_room_cleaning_fixture(run)
        target = task.target
        other_room = run.locations.exclude(pk=target.pk).filter(code__startswith="room-").first()
        guests[0].location = target
        guests[1].location = target
        guests[2].location = other_room
        Person.objects.bulk_update(guests, ["location"])
        task.status = StaffTask.Status.CLAIMED
        task.owner = housekeeper
        task.save(update_fields=["status", "owner"])
        activity = Activity.objects.create(
            run=run, person=housekeeper, kind=ActivityKindName.STAFF_WORK.value,
            activity_code=task.template_code, status=Activity.Status.WAITING_ACCESS,
            origin=housekeeper.location, target=target, route=[], route_index=0,
            stage=ActivityStageName.ACCESS_CHECK.value, created_sequence=1,
            started_at=run.simulation_time, due_at=run.simulation_time + 600,
            duration_seconds=600, remaining_seconds=600, open_token=housekeeper.code,
            staff_task=task,
        )
        guest_activity = Activity.objects.create(
            run=run, person=guests[0], kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code="read", status=Activity.Status.RUNNING, origin=target, target=target,
            route=[], route_index=0, stage=ActivityStageName.SERVICE.value, created_sequence=2,
            started_at=run.simulation_time, due_at=run.simulation_time + 240,
            duration_seconds=1200, remaining_seconds=240, open_token=guests[0].code,
        )
        other_activity = Activity.objects.create(
            run=run, person=guests[2], kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code="read", status=Activity.Status.RUNNING, origin=other_room, target=other_room,
            route=[], route_index=0, stage=ActivityStageName.SERVICE.value, created_sequence=3,
            started_at=run.simulation_time, due_at=run.simulation_time + 240,
            duration_seconds=1200, remaining_seconds=240, open_token=guests[2].code,
        )

        visit = create_room_visit_request(
            run=run, requester=housekeeper, task=task, activity=activity,
            requested_at=run.simulation_time,
            arrival_event=WorldEvent.objects.create(
                run=run, sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
                simulation_time=run.simulation_time, kind=RoomVisitEventName.ARRIVED.value,
                actors=[housekeeper.code], location=target,
                payload={"activity_id": str(activity.pk), "task_id": task.code},
            ),
        )
        guest_activity.refresh_from_db()
        other_activity.refresh_from_db()
        self.assertEqual(guest_activity.status, Activity.Status.INTERRUPTED)
        self.assertIsNone(guest_activity.open_token)
        self.assertEqual(guest_activity.remaining_seconds, 240)
        self.assertEqual(other_activity.status, Activity.Status.RUNNING)
        self.assertEqual(set(visit.responses.values_list("person__code", flat=True)),
                         {guests[0].code, guests[1].code})
        self.assertEqual(visit.status, RoomVisitRequest.Status.PENDING)
        self.assertEqual(visit.deadline_at, run.simulation_time + ROOM_VISIT_RESPONSE_WINDOW_SECONDS)
        self.assertEqual(visit.causal_event.kind, RoomVisitEventName.REQUESTED.value)
        self.assertEqual(visit.causal_event.causal_decision_id, activity.causal_decision_id)

        request_evidence = list(Evidence.objects.filter(
            event=visit.causal_event, predicate=EvidencePredicate.ROOM_VISIT_REQUEST.value,
        ).select_related("owner"))
        self.assertEqual({item.owner_id for item in request_evidence},
                         {housekeeper.pk, guests[0].pk, guests[1].pk})
        self.assertNotIn(guests[2].pk, {item.owner_id for item in request_evidence})
        self.assertTrue(all(item.value["request_id"] == visit.code for item in request_evidence))

        boundary = freeze_legacy_decisions(run, person_codes=[guest.code for guest in guests])
        requests = {item.person.code: DecisionPacket.model_validate(item.packet)
                    for item in boundary.decisions.select_related("person")}
        frozen_packets = {item.person.code: item.packet
                          for item in boundary.decisions.select_related("person")}
        self.assertEqual(set(requests), {guests[0].code, guests[1].code})
        for packet in requests.values():
            response_options = [option for option in packet.options
                                if isinstance(option, RoomVisitResponseOption)]
            self.assertEqual({option.action for option in response_options},
                             set(RoomVisitResponseActionName))
            self.assertTrue(all(option.request_id == visit.code for option in response_options))
            self.assertNotIn(housekeeper.name, packet.model_dump_json())
            self.assertIn(visit.causal_event.sequence,
                          {item.source_event_sequence for item in packet.known_evidence})
        self.assertNotIn(guests[1].name, requests[guests[0].code].model_dump_json())
        self.assertNotIn(guests[0].name, requests[guests[1].code].model_dump_json())

        selected_actions = {guests[0].code: RoomVisitResponseActionName.IGNORE,
                            guests[1].code: RoomVisitResponseActionName.REFUSE}
        for person_code, packet in requests.items():
            decision = boundary.decisions.get(person__code=person_code)
            selected = next(option for option in packet.options
                            if isinstance(option, RoomVisitResponseOption)
                            and option.action == selected_actions[person_code])
            decision.answer = {"option_id": selected.id}
            decision.status = DecisionRequest.Status.ANSWERED
            decision.save(update_fields=["answer", "status"])
        _apply_boundary(boundary.id)

        responses = {response.person.code: response.status for response in visit.responses.select_related("person")}
        self.assertEqual(responses, {
            guests[0].code: RoomVisitResponse.Status.IGNORED,
            guests[1].code: RoomVisitResponse.Status.REFUSED,
        })
        response_events = list(run.events.filter(
            kind=RoomVisitEventName.RESPONSE_RECORDED.value).order_by("sequence"))
        self.assertEqual({event.actors[0] for event in response_events},
                         {guests[0].code, guests[1].code})
        self.assertEqual({event.payload["room_visit_response"] for event in response_events},
                         {RoomVisitResponseActionName.IGNORE.value, RoomVisitResponseActionName.REFUSE.value})
        for event in response_events:
            evidence = Evidence.objects.get(
                event=event, owner__code=event.actors[0],
                predicate=EvidencePredicate.ROOM_VISIT_RESPONSE.value,
            )
            self.assertEqual(evidence.value["action"], event.payload["room_visit_response"])
            self.assertEqual(evidence.value["request_id"], visit.code)
            self.assertFalse(Evidence.objects.filter(event=event).exclude(
                owner__code=event.actors[0],
            ).exists())
        self.assertEqual({code: boundary.decisions.get(person__code=code).packet
                          for code in frozen_packets}, frozen_packets)
        result = Evidence.objects.get(
            event__kind=RoomVisitEventName.REFUSED.value,
            owner=housekeeper, predicate=EvidencePredicate.ROOM_VISIT_RESULT.value,
        )
        self.assertEqual(result.value, {
            "request_id": visit.code,
            "outcome": RoomVisitExperienceOutcome.PERMISSION_NOT_GRANTED.value,
        })
        self.assertFalse(Evidence.objects.filter(
            event__kind=RoomVisitEventName.REFUSED.value, owner__in=guests,
            predicate=EvidencePredicate.ROOM_VISIT_RESULT.value,
        ).exists())
        visit.refresh_from_db()
        task.refresh_from_db()
        activity.refresh_from_db()
        self.assertEqual(visit.status, RoomVisitRequest.Status.RESOLVED)
        self.assertIsNone(visit.active_task_id)
        self.assertEqual(activity.status, Activity.Status.CANCELLED)
        self.assertEqual(task.status, StaffTask.Status.AVAILABLE)
        self.assertIsNone(task.owner_id)
        self.assertTrue(StaffTaskResponse.objects.filter(task=task, person=housekeeper,
                                                         deferred_until__gt=run.simulation_time).exists())
        refusal = run.events.get(kind=RoomVisitEventName.REFUSED.value)
        self.assertEqual(refusal.payload["outcome"], "access_refused")
        retry_request = run.boundaries.order_by("sequence").last().decisions.get(person=housekeeper)
        retry_packet = DecisionPacket.model_validate(retry_request.packet)
        self.assertIn(refusal.sequence,
                      {item.source_event_sequence for item in retry_packet.known_evidence})

    def test_all_occupants_allowed_is_a_housekeeper_only_aggregate_result(self):
        run = create_storm_hotel_run(person_count=20, seed=20261246, provider="scripted")
        housekeeper = run.people.get(job_code="housekeeper")
        guests = list(run.people.filter(role=Person.Role.GUEST).order_by("code")[:2])
        task = _add_room_cleaning_fixture(run)
        Person.objects.filter(role=Person.Role.GUEST).exclude(
            pk__in=[guest.pk for guest in guests],
        ).update(location=run.locations.exclude(pk=task.target_id).filter(code__startswith="room-").first())
        Person.objects.filter(pk__in=[guest.pk for guest in guests]).update(location=task.target)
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
        visit = create_room_visit_request(
            run=run, requester=housekeeper, task=task, activity=activity,
            requested_at=run.simulation_time,
            arrival_event=WorldEvent.objects.create(
                run=run, sequence=run.events.order_by("-sequence").first().sequence + 1,
                simulation_time=run.simulation_time, kind=RoomVisitEventName.ARRIVED.value,
                actors=[housekeeper.code], location=task.target,
            ),
        )
        boundary = freeze_legacy_decisions(run, person_codes=[guest.code for guest in guests])
        for decision in boundary.decisions.select_related("person"):
            packet = DecisionPacket.model_validate(decision.packet)
            option = next(item for item in packet.options
                          if isinstance(item, RoomVisitResponseOption)
                          and item.action == RoomVisitResponseActionName.ALLOW)
            decision.answer = {"option_id": option.id}
            decision.status = DecisionRequest.Status.ANSWERED
            decision.save(update_fields=["answer", "status"])

        with patch("world.services.Evidence.objects.create", side_effect=IntegrityError("simulated")):
            with self.assertRaises(IntegrityError):
                _apply_boundary(boundary.id)

        boundary.refresh_from_db()
        activity.refresh_from_db()
        self.assertEqual(boundary.status, Boundary.Status.FROZEN)
        self.assertEqual(activity.status, Activity.Status.WAITING_ACCESS)
        self.assertFalse(run.events.filter(kind=RoomVisitEventName.RESPONSE_RECORDED.value).exists())
        self.assertEqual(visit.responses.filter(status=RoomVisitResponse.Status.PENDING).count(), 2)

        _apply_boundary(boundary.id)

        result = Evidence.objects.get(
            event__kind=RoomVisitEventName.CLEANING_STARTED.value,
            owner=housekeeper, predicate=EvidencePredicate.ROOM_VISIT_RESULT.value,
        )
        self.assertEqual(result.value, {
            "request_id": visit.code,
            "outcome": RoomVisitExperienceOutcome.ALL_OCCUPANTS_ALLOWED.value,
        })
        self.assertFalse(Evidence.objects.filter(
            event=result.event, owner__in=guests,
            predicate=EvidencePredicate.ROOM_VISIT_RESULT.value,
        ).exists())

    def test_staff_task_rejects_a_person_from_another_run(self):
        run = create_staff_work_run(person_count=12, seed=20261220, provider="scripted")
        other_run = create_staff_work_run(person_count=12, seed=20261221, provider="scripted")
        task = run.staff_tasks.get(status=StaffTask.Status.AVAILABLE)
        person = other_run.people.get(code="staff-cook-1")

        with self.assertRaisesRegex(DecisionError, "must remain within one run and hotel"):
            _validate_staff_task_scope(run, person, task)

    def test_paused_owner_cannot_claim_another_task_even_from_a_stale_packet(self):
        run = create_storm_hotel_run(person_count=12, seed=20261226, provider="scripted")
        run.simulation_time = 18 * 3_600 - 1
        run.save(update_fields=["simulation_time"])
        add_kitchen_work_fixture(run)
        person = run.people.get(code="staff-cook-1")
        available = run.staff_tasks.get(status=StaffTask.Status.AVAILABLE)
        available.available_at = run.simulation_time
        available.save(update_fields=["available_at"])
        paused = StaffTask.objects.create(
            run=run, code="kitchen-preparation:paused-test", template_code=available.template_code,
            status=StaffTask.Status.PAUSED, target=available.target,
            available_at=run.simulation_time, expires_at=run.simulation_time + 86_400,
            owner=person,
        )
        boundary = freeze_legacy_decisions(run, person_codes=[person.code])
        request = boundary.decisions.get(person=person)
        packet = DecisionPacket.model_validate(request.packet)
        self.assertFalse(any(isinstance(option, StaffWorkOption)
                             and option.action == StaffWorkActionName.ACCEPT
                             for option in packet.options))
        self.assertFalse(any(isinstance(option, StaffWorkOption)
                             and option.action == StaffWorkActionName.RESUME
                             for option in packet.options))
        self.assertTrue(any(isinstance(option, StaffWorkOption)
                            and option.action == StaffWorkActionName.RELEASE
                            for option in packet.options))

        raw_packet = packet.model_dump(mode="json")
        stale_accept = StaffWorkOption(
            id=f"task:{available.code}:accept", kind="task", action=StaffWorkActionName.ACCEPT,
            task_id=available.code, task_code=StaffWorkName.KITCHEN_PREPARATION,
            task_status=StaffTask.Status.AVAILABLE, owner_person_id=None,
            commitment=StaffWorkCommitmentName.SHIFT_DUTY,
            remaining_shift_seconds=packet.person.staff_profile.remaining_shift_seconds,
            reason="Stale frozen task choice", label="Accept the stale task", estimated_duration_seconds=1_800,
        )
        raw_packet["options"].append(stale_accept.model_dump(mode="json"))
        request.packet = raw_packet
        request.answer = {"option_id": stale_accept.id}
        request.status = DecisionRequest.Status.ANSWERED
        request.save(update_fields=["packet", "answer", "status"])

        run.simulation_time = 18 * 3_600
        run.save(update_fields=["simulation_time"])

        _apply_boundary(boundary.pk)

        available.refresh_from_db()
        paused.refresh_from_db()
        self.assertEqual(available.status, StaffTask.Status.AVAILABLE)
        self.assertIsNone(available.owner_id)
        self.assertEqual(paused.status, StaffTask.Status.PAUSED)
        self.assertEqual(paused.owner_id, person.pk)
        self.assertFalse(available.responses.filter(person=person).exists())
        self.assertEqual(run.events.filter(kind=StaffWorkEventName.CLAIM_CONFLICT.value).count(), 1)
        conflict = run.events.get(kind=StaffWorkEventName.CLAIM_CONFLICT.value)
        self.assertEqual(conflict.payload["conflict_reason"],
                         StaffTaskOfferConflictName.RECIPIENT_ALREADY_OWNS_WORK.value)

    def test_frozen_task_acceptance_cannot_claim_work_after_shift_end(self):
        run = create_storm_hotel_run(person_count=12, seed=20261271, provider="scripted")
        run.simulation_time = 18 * 3_600 - 1
        run.save(update_fields=["simulation_time"])
        task = add_kitchen_work_fixture(run)
        person = run.people.get(code="staff-cook-1")
        person.hunger = 0.9
        person.save(update_fields=["hunger"])
        task.available_at = run.simulation_time
        task.save(update_fields=["available_at"])
        boundary = freeze_legacy_decisions(run, person_codes=[person.code])
        request = boundary.decisions.get(person=person)
        packet = request.packet
        packet["staff_work_definitions"][task.template_code] = \
            STAFF_WORK_DEFINITIONS[StaffWorkName(task.template_code)].model_dump(mode="json")
        stale_accept = StaffWorkOption(
            id=f"task:{task.code}:accept", kind="task", action=StaffWorkActionName.ACCEPT,
            task_id=task.code, task_code=StaffWorkName(task.template_code),
            task_status=StaffTask.Status.AVAILABLE, owner_person_id=None,
            commitment=StaffWorkCommitmentName.SHIFT_DUTY,
            remaining_shift_seconds=packet["person"]["staff_profile"]["remaining_shift_seconds"],
            reason="This frozen task choice was valid before the shift ended.",
            label="Accept the task", estimated_duration_seconds=1_800,
        )
        packet["options"].append(stale_accept.model_dump(mode="json"))
        request.packet = packet
        request.answer = {"option_id": stale_accept.id}
        request.status = DecisionRequest.Status.ANSWERED
        request.save(update_fields=["packet", "answer", "status"])
        run.simulation_time = 18 * 3_600
        run.save(update_fields=["simulation_time"])

        _apply_boundary(boundary.pk)

        task.refresh_from_db()
        self.assertEqual(task.status, StaffTask.Status.AVAILABLE)
        self.assertIsNone(task.owner_id)
        self.assertFalse(task.activities.exists())
        conflict = run.events.get(kind=StaffWorkEventName.CLAIM_CONFLICT.value)
        self.assertEqual(conflict.payload["conflict_reason"], StaffTaskOfferConflictName.STAFF_OFF_SHIFT.value)

    def test_deferred_task_response_is_included_in_engine_state_with_its_cause(self):
        run = create_staff_work_run(person_count=12, seed=20261222, provider="scripted")
        task = run.staff_tasks.get(status=StaffTask.Status.AVAILABLE)
        person = run.people.get(code="staff-cook-1")
        decision = person.decisions.first()
        response = task.responses.create(
            person=person, deferred_until=run.simulation_time + 3_600, causal_decision=decision,
        )

        task_state = next(item for item in _snapshot(run)["staff_tasks"] if item["id"] == task.code)

        self.assertEqual(task_state["responses"], [{
            "person_id": person.code, "deferred_until": response.deferred_until,
            "causal_decision_id": decision.pk,
        }])

    def test_paused_task_choice_resumes_the_same_activity_and_work_remaining(self):
        run = create_staff_work_run(person_count=12, seed=20261223, provider="scripted")
        first_boundary = run.boundaries.get(sequence=1)
        self._answer_boundary(first_boundary, {"staff-cook-3"})
        _apply_boundary(first_boundary.pk)
        task = run.staff_tasks.get(status=StaffTask.Status.CLAIMED)
        activity = task.activities.get(status=Activity.Status.RUNNING)
        activity.status = Activity.Status.INTERRUPTED
        activity.remaining_seconds = 1_200
        activity.interrupted_at = run.simulation_time + 600
        activity.open_token = None
        activity.save(update_fields=["status", "remaining_seconds", "interrupted_at", "open_token"])
        task.status = StaffTask.Status.PAUSED
        task.save(update_fields=["status"])

        boundary = freeze_legacy_decisions(run, person_codes=[task.owner.code])
        request = boundary.decisions.get(person=task.owner)
        packet = DecisionPacket.model_validate(request.packet)
        resume = next(option for option in packet.options
                      if isinstance(option, StaffWorkOption)
                      and option.action == StaffWorkActionName.RESUME)
        request.answer = {"option_id": resume.id}
        request.status = DecisionRequest.Status.ANSWERED
        request.save(update_fields=["answer", "status"])

        _apply_boundary(boundary.pk)

        task.refresh_from_db()
        activity.refresh_from_db()
        self.assertEqual(task.status, StaffTask.Status.CLAIMED)
        self.assertEqual(task.owner.code, "staff-cook-3")
        self.assertEqual(task.activities.count(), 1)
        self.assertEqual(activity.status, Activity.Status.RUNNING)
        self.assertEqual(activity.remaining_seconds, 1_200)
        self.assertEqual(activity.open_token, "staff-cook-3")

    def test_paused_task_choice_defers_with_a_generated_review_option(self):
        run = create_staff_work_run(person_count=12, seed=20261224, provider="scripted")
        first_boundary = run.boundaries.get(sequence=1)
        self._answer_boundary(first_boundary, {"staff-cook-3"})
        _apply_boundary(first_boundary.pk)
        task = run.staff_tasks.get(status=StaffTask.Status.CLAIMED)
        owner = task.owner
        activity = task.activities.get(status=Activity.Status.RUNNING)
        activity.status = Activity.Status.INTERRUPTED
        activity.remaining_seconds = 1_200
        activity.interrupted_at = run.simulation_time + 600
        activity.open_token = None
        activity.save(update_fields=["status", "remaining_seconds", "interrupted_at", "open_token"])
        task.status = StaffTask.Status.PAUSED
        task.save(update_fields=["status"])
        owner.hunger = owner.thirst = owner.fatigue = owner.recreation = owner.perceived_danger = 0
        owner.save(update_fields=["hunger", "thirst", "fatigue", "recreation", "perceived_danger"])

        boundary = freeze_legacy_decisions(run, person_codes=[owner.code])
        request = boundary.decisions.get(person=owner)
        packet = DecisionPacket.model_validate(request.packet)
        task_options = [option for option in packet.options if isinstance(option, StaffWorkOption)]
        self.assertEqual({option.action for option in task_options}, {
            StaffWorkActionName.RESUME,
            StaffWorkActionName.RELEASE,
            StaffWorkActionName.DEFER,
        })
        self.assertTrue(all(option.task_id == task.code for option in task_options))
        defer = next(option for option in task_options if option.action == StaffWorkActionName.DEFER)
        request.answer = {"option_id": defer.id}
        request.status = DecisionRequest.Status.ANSWERED
        request.save(update_fields=["answer", "status"])

        _apply_boundary(boundary.pk)

        task.refresh_from_db()
        activity.refresh_from_db()
        self.assertEqual(task.status, StaffTask.Status.PAUSED)
        self.assertEqual(task.owner_id, owner.pk)
        self.assertEqual(task.review_at, run.simulation_time + STAFF_WORK_DEFINITIONS[
            StaffWorkName.KITCHEN_PREPARATION].review_interval_seconds)
        self.assertEqual(task.review_decision_id, request.pk)
        self.assertEqual(activity.status, Activity.Status.INTERRUPTED)
        self.assertEqual(activity.remaining_seconds, 1_200)
        self.assertIsNone(activity.open_token)
        deferred = run.events.get(kind=StaffWorkEventName.DEFERRED.value,
                                  causal_decision=request, payload__task_id=task.code)
        self.assertEqual(deferred.actors, [owner.code])
        self.assertEqual(deferred.payload["task_action"], StaffWorkActionName.DEFER.value)
        self.assertEqual(deferred.payload["task_status"], StaffTask.Status.PAUSED)

    def test_releasing_paused_work_respects_personal_review_times_before_reoffering(self):
        run = create_storm_hotel_run(person_count=12, seed=20261225, provider="scripted")
        add_kitchen_work_fixture(run)
        other_cooks = list(run.people.filter(code__in=["staff-cook-1", "staff-cook-2", "staff-cook-4"])
                           .select_related("location").order_by("code"))
        Activity.objects.bulk_create([
            Activity(run=run, person=person, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
                     activity_code="read", status=Activity.Status.RUNNING,
                     origin=person.location, target=person.location, route=[], route_index=0,
                     stage=ActivityStageName.SERVICE.value, created_sequence=index,
                     started_at=run.simulation_time, due_at=run.simulation_time + 600,
                     duration_seconds=600, remaining_seconds=600, open_token=person.code)
            for index, person in enumerate(other_cooks, start=1)
        ])
        first_boundary = freeze_legacy_decisions(run, person_codes=["staff-cook-3"])
        self._answer_boundary(first_boundary, {"staff-cook-3"})
        _apply_boundary(first_boundary.pk)
        task = run.staff_tasks.get(status=StaffTask.Status.CLAIMED)
        owner = task.owner
        activity = task.activities.get(status=Activity.Status.RUNNING)
        activity.status = Activity.Status.INTERRUPTED
        activity.remaining_seconds = 1_200
        activity.interrupted_at = run.simulation_time + 600
        activity.open_token = None
        activity.save(update_fields=["status", "remaining_seconds", "interrupted_at", "open_token"])
        task.status = StaffTask.Status.PAUSED
        task.save(update_fields=["status"])
        Activity.objects.filter(run=run, person__in=other_cooks).update(
            status=Activity.Status.CANCELLED, open_token=None,
        )

        boundary = freeze_legacy_decisions(run, person_codes=[owner.code])
        request = boundary.decisions.get(person=owner)
        packet = DecisionPacket.model_validate(request.packet)
        release = next(option for option in packet.options
                       if isinstance(option, StaffWorkOption)
                       and option.action == StaffWorkActionName.RELEASE)
        prior_availability_sequence = task.causal_event.sequence
        request.answer = {"option_id": release.id}
        request.status = DecisionRequest.Status.ANSWERED
        request.save(update_fields=["answer", "status"])

        _apply_boundary(boundary.pk)

        task.refresh_from_db()
        self.assertEqual(task.status, StaffTask.Status.AVAILABLE)
        self.assertIsNone(task.owner_id)
        release_event = run.events.get(kind=StaffWorkEventName.RELEASED.value)
        self.assertEqual(task.causal_event_id, release_event.pk)
        self.assertEqual(release_event.causal_event_sequence, prior_availability_sequence)
        self.assertEqual(set(release_event.actors), {"staff-cook-3", "staff-cook-4"})
        self.assertEqual(task.responses.get(person=owner).deferred_until,
                         run.simulation_time + STAFF_WORK_DEFINITIONS[
                             StaffWorkName.KITCHEN_PREPARATION].review_interval_seconds)
        reoffer = run.boundaries.order_by("-sequence").first()
        cook_packets = {item.person.code: DecisionPacket.model_validate(item.packet)
                        for item in reoffer.decisions.select_related("person")}
        if owner.code in cook_packets:
            self.assertFalse(any(isinstance(option, StaffWorkOption)
                                 and option.action == StaffWorkActionName.ACCEPT
                                 for option in cook_packets[owner.code].options))
        for cook in (run.people.get(code="staff-cook-4"),):
            decision = reoffer.decisions.get(person=cook)
            self.assertIn(release_event.sequence, decision.causal_event_sequences)
            self.assertTrue(any(isinstance(option, StaffWorkOption)
                                and option.action == StaffWorkActionName.ACCEPT
                                for option in cook_packets[cook.code].options))

    def test_released_running_meal_keeps_deadline_and_reports_live_owner_during_takeover(self):
        run = create_storm_hotel_run(person_count=12, seed=202612114, provider="scripted")
        task = add_kitchen_work_fixture(run)
        first_boundary = freeze_legacy_decisions(run, person_codes=["staff-cook-3"])
        self._answer_boundary(first_boundary, {"staff-cook-3"})
        _apply_boundary(first_boundary.pk)
        task.refresh_from_db()
        previous_cook = task.owner
        previous_activity = task.activities.get(status=Activity.Status.RUNNING)
        request = run.meal_requests.get()
        old_slot = run.meal_cook_slots.get(cook=previous_cook, slot_number=1)
        original_due_at = run.simulation_time + 600
        preparation = MealPreparation.objects.create(
            run=run, code="handover-paused-meal", sequence=1, request=request,
            active_request=request, task=task,
            slot=old_slot, status=MealPreparation.Status.PREPARING,
            started_at=run.simulation_time, due_at=original_due_at,
            duration_seconds=600, remaining_seconds=600, causal_event=request.causal_event,
        )
        old_slot.current_preparation = preparation
        old_slot.save(update_fields=["current_preparation"])
        with self.assertRaises(IntegrityError), transaction.atomic():
            MealPreparation.objects.create(
                run=run, code="active-meal-with-null-active-pointer", sequence=99,
                request=request, active_request=None, task=task, slot=old_slot,
                status=MealPreparation.Status.PREPARING,
                started_at=run.simulation_time, due_at=original_due_at,
                duration_seconds=600, remaining_seconds=600, causal_event=request.causal_event,
            )
        request.status = MealRequestStatusName.PREPARING.value
        request.save(update_fields=["status"])
        previous_activity.status = Activity.Status.INTERRUPTED
        previous_activity.remaining_seconds = 1_200
        previous_activity.interrupted_at = run.simulation_time + 600
        previous_activity.open_token = None
        previous_activity.save(update_fields=["status", "remaining_seconds", "interrupted_at", "open_token"])
        task.status = StaffTask.Status.PAUSED
        task.save(update_fields=["status"])
        self.assertEqual(task.owner_id, previous_cook.pk)
        self.assertEqual(old_slot.current_preparation_id, preparation.pk)
        self.assertEqual(preparation.due_at, original_due_at)
        self.assertEqual(previous_activity.status, Activity.Status.INTERRUPTED)
        replacement_cook = run.people.get(code="staff-cook-4")
        replacement_cook.location = run.locations.get(code="kitchen")
        replacement_cook.save(update_fields=["location"])

        release_boundary = freeze_legacy_decisions(run, person_codes=[previous_cook.code])
        release_request = release_boundary.decisions.get(person=previous_cook)
        release_packet = DecisionPacket.model_validate(release_request.packet)
        release = next(option for option in release_packet.options
                       if isinstance(option, StaffWorkOption)
                       and option.action == StaffWorkActionName.RELEASE)
        release_request.answer = {"option_id": release.id}
        release_request.status = DecisionRequest.Status.ANSWERED
        release_request.save(update_fields=["answer", "status"])
        _apply_boundary(release_boundary.pk)

        preparation.refresh_from_db()
        old_slot.refresh_from_db()
        self.assertEqual(preparation.status, MealPreparation.Status.PREPARING)
        self.assertEqual(preparation.due_at, original_due_at)
        self.assertIsNone(old_slot.current_preparation_id)

        reuse_guest = request.person
        restaurant = run.locations.get(code="restaurant")
        reuse_guest.location = restaurant
        reuse_guest.save(update_fields=["location"])
        reuse_activity = Activity.objects.create(
            run=run, person=reuse_guest, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.EAT.value, status=Activity.Status.WAITING_RESOURCE,
            origin=restaurant, target=restaurant, route=[], route_index=0,
            stage=ActivityStageName.SERVICE.value, created_sequence=20_000,
            started_at=run.simulation_time, due_at=run.simulation_time + 600,
            duration_seconds=600, remaining_seconds=600,
            service_window_code=MealWindowName.DINNER.value,
        )
        reuse_event = WorldEvent.objects.create(
            run=run, sequence=run.events.aggregate(value=Max("sequence"))["value"] + 1,
            simulation_time=run.simulation_time, kind=MealServiceEventName.ORDER_PLACED.value,
            actors=[reuse_guest.code], location=restaurant,
            payload={"activity_id": str(reuse_activity.pk), "service_window": MealWindowName.DINNER.value},
        )
        reuse_request = MealRequest.objects.create(
            run=run, person=reuse_guest, activity=reuse_activity, service_location=restaurant,
            service_window=MealWindowName.DINNER.value, requested_at=run.simulation_time,
            occurrence_open_at=run.simulation_time + 1,
            occurrence_close_at=run.simulation_time + 2,
            sequence=run.meal_requests.aggregate(value=Max("sequence"))["value"] + 1,
            status=MealRequestStatusName.PENDING.value, causal_event=reuse_event,
        )
        reuse_task = StaffTask.objects.create(
            run=run, code="kitchen_preparation:reuse-released-slot",
            template_code=StaffWorkName.KITCHEN_PREPARATION.value,
            status=StaffTask.Status.CLAIMED, target=run.locations.get(code="kitchen"),
            meal_service_location=restaurant, available_at=run.simulation_time,
            meal_service_window=MealWindowName.DINNER.value,
            meal_window_open_at=run.simulation_time + 1,
            meal_window_close_at=run.simulation_time + 2,
            expires_at=run.simulation_time + 3_600, owner=previous_cook, causal_event=reuse_event,
        )
        self.assertEqual(_assign_meal_preparations(run, reuse_task, reuse_event), 1)
        reused_preparation = MealPreparation.objects.get(request=reuse_request)
        old_slot.refresh_from_db()
        self.assertEqual(old_slot.current_preparation_id, reused_preparation.pk)
        prep_snapshot = {item["id"]: item for item in _snapshot(run)["meal_preparations"]}
        self.assertIsNone(prep_snapshot[preparation.code]["cook_person_id"])
        self.assertIsNone(prep_snapshot[preparation.code]["slot_number"])
        active_meals = {item["code"]: item for item in serialize_run(run)["meal_service"]["active_preparations"]}
        self.assertIsNone(active_meals[preparation.code]["cook_name"])
        self.assertIsNone(active_meals[preparation.code]["slot_number"])
        self.assertEqual(active_meals[reused_preparation.code]["cook_name"], previous_cook.name)

        claim_boundary = run.boundaries.order_by("-sequence").first()
        claim_request = claim_boundary.decisions.get(person=replacement_cook)
        claim_packet = DecisionPacket.model_validate(claim_request.packet)
        self.assertTrue(any(isinstance(option, StaffWorkOption)
                            and option.task_id == task.code
                            and option.action == StaffWorkActionName.ACCEPT
                            for option in claim_packet.options),
                        [option.model_dump(mode="json") for option in claim_packet.options])
        selected_takeover = next(option for option in claim_packet.options
                                 if isinstance(option, StaffWorkOption)
                                 and option.task_id == task.code
                                 and option.action == StaffWorkActionName.ACCEPT)
        self.assertEqual(selected_takeover.commitment, StaffWorkCommitmentName.SHIFT_DUTY)
        task.status = StaffTask.Status.CLAIMED
        task.owner = replacement_cook
        task.save(update_fields=["status", "owner"])
        takeover_event = WorldEvent.objects.create(
            run=run, sequence=run.events.aggregate(value=Max("sequence"))["value"] + 1,
            simulation_time=run.simulation_time,
            kind=MealServiceEventName.PREPARATION_STARTED.value,
            actors=[replacement_cook.code], location=run.locations.get(code="kitchen"),
            payload={"task_id": task.code},
        )
        _apply_meal_preparation_started(run, task, takeover_event)

        preparation.refresh_from_db()
        old_slot.refresh_from_db()
        new_slot = run.meal_cook_slots.get(cook=replacement_cook, slot_number=1)
        task.refresh_from_db()
        self.assertEqual(task.owner_id, replacement_cook.pk)
        self.assertEqual(preparation.status, MealPreparation.Status.PREPARING)
        self.assertEqual(preparation.due_at, original_due_at)
        self.assertEqual(preparation.slot_id, new_slot.pk,
                         [(event.kind, event.payload) for event in run.events.order_by("sequence")
                          if event.kind in (MealServiceEventName.PREPARATION_STARTED.value,
                                            MealServiceEventName.ORDER_ASSIGNED.value,
                                            StaffWorkEventName.RELEASED.value)],
                         )
        self.assertEqual(new_slot.current_preparation_id, preparation.pk)
        prep_snapshot = {item["id"]: item for item in _snapshot(run)["meal_preparations"]}
        self.assertEqual(prep_snapshot[preparation.code]["cook_person_id"], replacement_cook.code)
        api_meals = {item["code"]: item for item in serialize_run(run)["meal_service"]["active_preparations"]}
        self.assertEqual(api_meals[preparation.code]["cook_name"], replacement_cook.name)
        self.assertEqual(api_meals[preparation.code]["slot_number"], new_slot.slot_number)

    def test_run_meal_service_projection_includes_paused_preparation_and_all_status_counts(self):
        run = create_storm_hotel_run(person_count=12, seed=202612209, provider="scripted")
        task = add_kitchen_work_fixture(run)
        request = run.meal_requests.get()
        request.status = MealRequestStatusName.PREPARING.value
        request.save(update_fields=["status"])
        task.status = StaffTask.Status.PAUSED
        task.owner = run.people.get(code="staff-cook-3")
        task.save(update_fields=["status", "owner"])
        slot = run.meal_cook_slots.order_by("id").first()
        preparation = MealPreparation.objects.create(
            run=run,
            code="paused-api-projection-preparation",
            sequence=1,
            request=request,
            active_request=request,
            task=task,
            slot=slot,
            status=MealPreparation.Status.PAUSED,
            started_at=run.simulation_time,
            due_at=run.simulation_time + 900,
            duration_seconds=900,
            remaining_seconds=300,
            causal_event=request.causal_event,
        )

        meal_service = serialize_run(run)["meal_service"]

        self.assertEqual(
            meal_service["orders"],
            {
                status.value: int(status.value == MealRequestStatusName.PREPARING.value)
                for status in MealRequestStatusName
            },
        )
        self.assertEqual(meal_service["unresolved_orders"], 1)
        self.assertEqual(
            meal_service["preparations"],
            {
                status.value: int(status == MealPreparation.Status.PAUSED)
                for status in MealPreparation.Status
            },
        )
        self.assertEqual(meal_service["active_preparations"], [{
            "code": preparation.code,
            "status": MealPreparation.Status.PAUSED,
            "location": request.service_location.name,
            "task_status": StaffTask.Status.PAUSED,
            "cook_name": None,
            "cook_person_id": None,
            "slot_number": None,
            "remaining_seconds": preparation.remaining_seconds,
        }])

    def test_rostered_post_shift_cook_accepts_d1_takeover_without_resetting_deadline(self):
        run = create_storm_hotel_run(person_count=12, seed=202612116, provider="scripted")
        run.simulation_time = 18 * 3_600
        run.save(update_fields=["simulation_time"])
        task = add_kitchen_work_fixture(run)
        request = run.meal_requests.get()
        request.requested_at = 17 * 3_600 + 3_540
        request.occurrence_open_at = 17 * 3_600
        request.occurrence_close_at = 20 * 3_600
        request.status = MealRequestStatusName.PREPARING.value
        request.save(update_fields=["requested_at", "occurrence_open_at",
                                    "occurrence_close_at", "status"])
        task.meal_service_window = MealWindowName.DINNER.value
        task.meal_window_open_at = request.occurrence_open_at
        task.meal_window_close_at = request.occurrence_close_at
        task.available_at = request.requested_at
        task.expires_at = request.occurrence_close_at
        task.save(update_fields=["meal_service_window", "meal_window_open_at",
                                 "meal_window_close_at", "available_at", "expires_at"])

        previous_cook = run.people.get(staff_schedule_code=StaffScheduleName.DAY_COOK_EARLY.value)
        replacement_cook = run.people.get(staff_schedule_code=StaffScheduleName.DAY_COOK_LATE.value)
        replacement_cook.location = run.locations.get(code="kitchen")
        replacement_cook.save(update_fields=["location"])
        old_slot = run.meal_cook_slots.get(cook=previous_cook, slot_number=1)
        original_due_at = run.simulation_time + 600
        preparation = MealPreparation.objects.create(
            run=run, code="post-shift-takeover-preparation", sequence=1,
            request=request, active_request=request, task=task, slot=old_slot,
            status=MealPreparation.Status.PREPARING,
            started_at=request.requested_at, due_at=original_due_at,
            duration_seconds=900, remaining_seconds=600, causal_event=request.causal_event,
        )
        task.status = StaffTask.Status.AVAILABLE
        task.owner = None
        task.save(update_fields=["status", "owner"])
        old_slot.current_preparation = None
        old_slot.save(update_fields=["current_preparation"])

        boundary = freeze_legacy_decisions(run, person_codes=[replacement_cook.code])
        decision = boundary.decisions.get(person=replacement_cook)
        packet = DecisionPacket.model_validate(decision.packet)
        accept = next(option for option in packet.options
                      if isinstance(option, StaffWorkOption)
                      and option.task_id == task.code
                      and option.action == StaffWorkActionName.ACCEPT)
        self.assertEqual(accept.commitment, StaffWorkCommitmentName.SHIFT_DUTY)
        self.assertTrue(accept.rostered_meal_window_duty)
        decision.answer = {"option_id": accept.id}
        decision.status = DecisionRequest.Status.ANSWERED
        decision.save(update_fields=["answer", "status"])

        _apply_boundary(boundary.pk)

        advance_run(run)

        task.refresh_from_db()
        preparation.refresh_from_db()
        replacement_slot = run.meal_cook_slots.get(cook=replacement_cook, slot_number=1)
        self.assertEqual(task.owner_id, replacement_cook.pk)
        self.assertEqual(preparation.due_at, original_due_at)
        self.assertEqual(preparation.slot_id, replacement_slot.pk)
        self.assertEqual(replacement_slot.current_preparation_id, preparation.pk)

    def test_unattended_timer_burn_persists_and_reopens_the_same_order(self):
        run = create_storm_hotel_run(person_count=12, seed=202612117, provider="scripted")
        run.simulation_time = 18 * 3_600
        run.save(update_fields=["simulation_time"])
        task = add_kitchen_work_fixture(run)
        request = run.meal_requests.get()
        original_activity_id = request.activity_id
        request.requested_at = run.simulation_time - 60
        request.occurrence_open_at = 17 * 3_600
        request.occurrence_close_at = 20 * 3_600
        request.status = MealRequestStatusName.PREPARING.value
        request.save(update_fields=["requested_at", "occurrence_open_at",
                                    "occurrence_close_at", "status"])
        task.meal_service_window = MealWindowName.DINNER.value
        task.meal_window_open_at = request.occurrence_open_at
        task.meal_window_close_at = request.occurrence_close_at
        task.save(update_fields=["meal_service_window", "meal_window_open_at",
                                 "meal_window_close_at"])
        cook = run.people.get(staff_schedule_code=StaffScheduleName.DAY_COOK_EARLY.value)
        slot = run.meal_cook_slots.get(cook=cook, slot_number=1)
        preparation = MealPreparation.objects.create(
            run=run, code="unattended-burn-attempt", sequence=1,
            request=request, active_request=request, task=task, slot=slot,
            status=MealPreparation.Status.PREPARING,
            started_at=run.simulation_time - 540, due_at=run.simulation_time + 60,
            duration_seconds=600, remaining_seconds=60, causal_event=request.causal_event,
        )
        scheduled_due_at = preparation.due_at
        task.status = StaffTask.Status.AVAILABLE
        task.owner = None
        task.save(update_fields=["status", "owner"])
        slot.current_preparation = None
        slot.save(update_fields=["current_preparation"])

        advance_run(run)

        request.refresh_from_db()
        preparation.refresh_from_db()
        self.assertEqual(preparation.status, MealPreparation.Status.FAILED)
        self.assertIsNone(preparation.active_request_id)
        self.assertEqual(request.status, MealRequestStatusName.PENDING.value)
        self.assertIsNone(request.ready_at)
        self.assertIsNone(request.served_at)
        self.assertEqual(request.activity_id, original_activity_id)
        slot.refresh_from_db()
        self.assertIsNone(slot.current_preparation_id)
        burn = run.events.get(
            kind=MealServiceEventName.PREPARATION_BURNT.value,
            payload__preparation_id=preparation.code,
        )
        self.assertEqual(burn.payload["request_id"], request.pk)
        self.assertEqual(burn.payload["scheduled_due_at"], scheduled_due_at)
        self.assertIsNone(burn.payload["cook_person_id"])
        self.assertIsNone(burn.payload["slot_number"])
        late_rostered_cook = run.people.get(
            staff_schedule_code=StaffScheduleName.DAY_COOK_LATE.value,
        )
        boundary = freeze_legacy_decisions(run, person_codes=[late_rostered_cook.code])
        self.assertIsNotNone(boundary)
        self.assertEqual(boundary.simulation_time, burn.simulation_time)
        late_decision = boundary.decisions.get(person=late_rostered_cook)
        late_packet = DecisionPacket.model_validate(late_decision.packet)
        retry_option = next(option for option in late_packet.options
                            if isinstance(option, StaffWorkOption)
                            and option.action == StaffWorkActionName.ACCEPT)
        self.assertEqual(retry_option.commitment, StaffWorkCommitmentName.SHIFT_DUTY)
        self.assertTrue(retry_option.rostered_meal_window_duty)
        late_decision.answer = {"option_id": retry_option.id}
        late_decision.status = DecisionRequest.Status.ANSWERED
        late_decision.save(update_fields=["answer", "status"])
        _apply_boundary(boundary.pk)
        advance_run(run)

        attempts = list(MealPreparation.objects.filter(request=request).order_by("sequence"))
        self.assertEqual(attempts[0].status, MealPreparation.Status.FAILED)
        self.assertEqual(len(attempts), 2)
        self.assertEqual(attempts[1].active_request_id, request.pk)
        self.assertEqual(attempts[1].due_at, scheduled_due_at + run.meal_preparation_seconds)
        self.assertEqual(attempts[1].task.owner_id, late_rostered_cook.pk)
        request.refresh_from_db()
        self.assertEqual(request.activity_id, original_activity_id)

    def test_failed_meal_attempt_can_retry_but_null_active_pointer_is_rejected(self):
        run = create_storm_hotel_run(person_count=12, seed=202612115, provider="scripted")
        task = add_kitchen_work_fixture(run)
        cook = run.people.get(code="staff-cook-3")
        task.status = StaffTask.Status.CLAIMED
        task.owner = cook
        task.save(update_fields=["status", "owner"])
        request = run.meal_requests.get()
        self.assertEqual(_assign_meal_preparations(run, task, request.causal_event), 1)
        original = MealPreparation.objects.get(request=request)
        slot = run.meal_cook_slots.get(cook=cook, slot_number=1)

        with self.assertRaises(IntegrityError), transaction.atomic():
            MealPreparation.objects.create(
                run=run, code="null-active-pointer-attempt", sequence=99,
                request=request, active_request=None, task=task, slot=slot,
                status=MealPreparation.Status.PREPARING,
                started_at=run.simulation_time, due_at=run.simulation_time + 1,
                duration_seconds=1, remaining_seconds=1, causal_event=request.causal_event,
            )

        original.status = MealPreparation.Status.FAILED
        original.active_request = None
        original.due_at = run.simulation_time + 1
        original.save(update_fields=["status", "active_request", "due_at"])
        slot.current_preparation = None
        slot.save(update_fields=["current_preparation"])
        request.status = MealRequestStatusName.PENDING.value
        request.save(update_fields=["status"])
        retry = MealPreparation.objects.create(
            run=run, code="meal-preparation-retry", sequence=2,
            request=request, active_request=request, task=task, slot=slot,
            status=MealPreparation.Status.PREPARING,
            started_at=run.simulation_time, due_at=run.simulation_time + 1,
            duration_seconds=1, remaining_seconds=1, causal_event=request.causal_event,
        )
        slot.current_preparation = retry
        slot.save(update_fields=["current_preparation"])

        self.assertEqual(request.preparations.count(), 2)
        self.assertEqual(request.active_preparations.get(), retry)

    def test_simultaneous_acceptance_has_one_owner_and_reopens_the_losing_choice(self):
        run = create_staff_work_run(person_count=12, seed=20261218, provider="scripted")
        boundary = run.boundaries.get(sequence=1)
        self._answer_boundary(boundary, {"staff-cook-3", "staff-cook-4"})

        _apply_boundary(boundary.pk)

        task = StaffTask.objects.get(run=run, status=StaffTask.Status.CLAIMED)
        self.assertEqual(task.owner.code, "staff-cook-3")
        self.assertEqual(task.activities.filter(status=Activity.Status.RUNNING).count(), 1)
        self.assertEqual(run.events.filter(kind=StaffWorkEventName.CLAIM_CONFLICT.value).count(), 1)
        conflict = run.events.get(kind=StaffWorkEventName.CLAIM_CONFLICT.value)
        self.assertEqual(conflict.actors, ["staff-cook-4"])

        latest = run.boundaries.order_by("-sequence").first()
        if latest.sequence > boundary.sequence:
            retry = latest.decisions.get(person__code="staff-cook-4")
            retry_packet = DecisionPacket.model_validate(retry.packet)
            self.assertFalse(any(isinstance(option, StaffWorkOption)
                                and option.action == StaffWorkActionName.ACCEPT
                                for option in retry_packet.options))

    def test_timed_kitchen_work_completes_once_and_records_its_decision_cause(self):
        run = create_staff_work_run(person_count=12, seed=20261219, provider="scripted")
        boundary = run.boundaries.get(sequence=1)
        self._answer_boundary(boundary, {"staff-cook-3"})
        _apply_boundary(boundary.pk)

        task = StaffTask.objects.get(run=run, status=StaffTask.Status.CLAIMED)
        activity = task.activities.get(status=Activity.Status.RUNNING)
        Activity.objects.exclude(pk=activity.pk).update(status=Activity.Status.CANCELLED, open_token=None)
        Person.objects.filter(run=run).update(hunger=0, thirst=0, fatigue=0, recreation=0, perceived_danger=0)

        advance_run(run)

        task.refresh_from_db()
        activity.refresh_from_db()
        completion = WorldEvent.objects.get(run=run, kind=StaffWorkEventName.COMPLETED.value)
        self.assertEqual(task.status, StaffTask.Status.COMPLETE)
        self.assertIsNone(task.owner_id)
        self.assertEqual(activity.status, Activity.Status.COMPLETE)
        self.assertEqual(completion.actors, ["staff-cook-3"])
        self.assertEqual(completion.causal_decision_id, activity.causal_decision_id)
        self.assertEqual(completion.payload["task_id"], task.code)
        self.assertIn("assigned meal orders finished preparation", completion.payload["outcome"])
        self.assertEqual(WorldEvent.objects.filter(run=run, kind=StaffWorkEventName.COMPLETED.value).count(), 1)

    def test_failed_activity_is_persisted_and_reopens_only_its_owner_for_choice(self):
        run = create_run(person_count=12, seed=20261213, provider="scripted")
        resolve_decisions(run)
        person = run.people.get(code="guest-001")
        Activity.objects.filter(run=run).update(status=Activity.Status.CANCELLED, open_token=None)
        Person.objects.filter(run=run).exclude(pk=person.pk).update(
            hunger=0, thirst=0, fatigue=0, recreation=0, perceived_danger=0,
        )
        prior_decision = person.decisions.order_by("id").first()
        target = run.locations.get(code="restaurant")
        target.activities = [code for code in target.activities if code != "eat"]
        target.save(update_fields=["activities"])
        person.location = target
        person.hunger = 0.8
        person.recreation = 0.8
        person.save(update_fields=["location", "hunger", "recreation"])
        activity = Activity.objects.create(
            run=run, person=person, kind="pursue_activity", activity_code="eat",
            status=Activity.Status.RUNNING, origin=person.location, target=target, route=[],
            route_index=0, stage="service", created_sequence=999,
            started_at=run.simulation_time, due_at=run.simulation_time + 600,
            duration_seconds=600, remaining_seconds=600, open_token=person.code,
            causal_decision=prior_decision,
        )
        run.refresh_from_db()
        other_request_counts = {
            other_person.id: other_person.decisions.count()
            for other_person in run.people.exclude(pk=person.pk)
        }
        before = {
            "time": run.simulation_time,
            "revision": run.revision,
            "event_count": run.events.count(),
            "boundary_count": Boundary.objects.filter(run=run).count(),
        }

        with patch("world.services.freeze_decisions", side_effect=RuntimeError("freeze failed")):
            with self.assertRaisesRegex(RuntimeError, "freeze failed"):
                advance_run(run)

        run.refresh_from_db()
        activity.refresh_from_db()
        self.assertEqual(run.simulation_time, before["time"])
        self.assertEqual(run.revision, before["revision"])
        self.assertEqual(run.events.count(), before["event_count"])
        self.assertEqual(Boundary.objects.filter(run=run).count(), before["boundary_count"])
        self.assertEqual(activity.status, Activity.Status.RUNNING)

        result = advance_run(run)

        activity.refresh_from_db()
        failure = WorldEvent.objects.get(run=run, kind="activity_failed")
        self.assertEqual(result["simulation_time"], run.simulation_time)
        self.assertEqual(activity.status, Activity.Status.FAILED)
        self.assertEqual(failure.payload["activity_id"], activity.id)
        self.assertEqual(failure.payload["reason_code"], ActivityFailureReason.OFFERING_UNAVAILABLE.value)
        self.assertEqual(failure.location.code, target.code)
        self.assertEqual(failure.causal_decision_id, prior_decision.id)
        boundary = Boundary.objects.order_by("-sequence").first()
        self.assertEqual(list(boundary.decisions.values_list("person_id", flat=True)), [person.id])
        packet = boundary.decisions.get(person=person).packet
        self.assertNotIn("restaurant", {
            option["target_location_id"] for option in packet["options"]
        })
        for person_id, count in other_request_counts.items():
            self.assertEqual(run.people.get(pk=person_id).decisions.count(), count)

    def test_completed_intention_outcome_keeps_its_decision_causal_link(self):
        run = create_storm_hotel_run(person_count=12, seed=20261212, provider="scripted")
        person = run.people.get(code="guest-001")
        room = run.locations.get(party_code=person.party_code)
        Person.objects.filter(run=run).exclude(pk=person.pk).update(
            hunger=0, thirst=0, fatigue=0, recreation=0, perceived_danger=0,
        )
        person.location = room
        person.hunger = 0
        person.thirst = 0
        person.fatigue = 0
        person.recreation = 0.55
        person.save(update_fields=["location", "hunger", "thirst", "fatigue", "recreation"])
        freeze_legacy_decisions(run, person_codes=[person.code])
        resolve_decisions(run)
        person.location = room
        person.recreation = 0.55
        person.intention = "recreation"
        person.save(update_fields=["location", "recreation", "intention"])
        activity = person.activities.order_by("created_sequence").first()
        activity.activity_code = "read"
        activity.status = Activity.Status.RUNNING
        activity.origin = room
        activity.target = room
        activity.route = []
        activity.route_index = 0
        activity.stage = "service"
        activity.duration_seconds = 1
        activity.remaining_seconds = 1
        activity.due_at = run.simulation_time + 1
        activity.save(update_fields=["activity_code", "status", "origin", "target", "route",
                                     "route_index", "stage", "duration_seconds", "remaining_seconds", "due_at"])
        run.activities.exclude(pk=activity.pk).update(status=Activity.Status.CANCELLED, open_token=None)

        advance_run(run)

        person.refresh_from_db()
        activity.refresh_from_db()
        completion = WorldEvent.objects.get(run=run, kind="intention_completed")
        self.assertIsNone(person.intention or None)
        self.assertEqual(activity.status, Activity.Status.COMPLETE)
        self.assertEqual(completion.payload["intention"], "recreation")
        self.assertEqual(completion.causal_decision_id, activity.causal_decision_id)

    def test_unreachable_known_lounge_does_not_enter_frozen_options(self):
        run = create_storm_hotel_run(person_count=12, seed=20261211, provider="scripted")
        person = run.people.get(code="guest-001")
        room = run.locations.get(party_code=person.party_code)
        person.location = room
        person.recreation = 0.8
        person.save(update_fields=["location", "recreation"])
        Connection.objects.filter(run=run, origin__code="corridor-f1", destination__code="stairs-f1").delete()
        Connection.objects.filter(run=run, origin__code="stairs-f1", destination__code="corridor-f1").delete()
        self.assertIsNone(route_between(_adjacency(run), room.code, "lounge"))

        boundary = freeze_legacy_decisions(run, person_codes=[person.code])

        request = boundary.decisions.get(person=person)
        offered_targets = {option["target_location_id"] for option in request.packet["options"]}
        self.assertIn(None, offered_targets)
        self.assertIn("read", {option["activity_code"] for option in request.packet["options"]})
        self.assertNotIn("lounge", offered_targets)

    def test_boundary_persists_the_selected_intention_code_from_engine_state(self):
        run = create_run(person_count=12, seed=20261210, provider="scripted")
        resolve_decisions(run)
        person = run.people.order_by("id").first()
        person.intention = "recreation"
        person.save(update_fields=["intention"])
        snapshot = _snapshot(run)
        snapshot["simulation_time"] += 30
        snapshot["people"][0]["intention"] = None
        snapshot["events"] = [{"kind": "intention_completed", "time": snapshot["simulation_time"],
                               "person_id": person.code, "intention": "recreation",
                               "pressure": "recreation", "pressure_value": 0.2,
                               "threshold": 0.45}]

        with patch("world.services.advance_to_next_boundary", return_value=snapshot):
            advance_run(run)

        person.refresh_from_db()
        event = WorldEvent.objects.get(run=run, kind="intention_completed")
        self.assertEqual(person.intention, "")
        self.assertEqual(event.payload["intention"], "recreation")

    def test_run_is_marked_complete_when_no_future_work_remains(self):
        run = create_run(person_count=12, seed=20261209, provider="scripted")
        resolve_decisions(run)

        with patch("world.services.advance_to_next_boundary", return_value={"no_future_work": True}):
            result = advance_run(run)

        run.refresh_from_db()
        self.assertTrue(result["no_future_work"])
        self.assertEqual(run.status, run.Status.COMPLETE)

    def test_new_pending_boundary_prevents_no_future_work_completion(self):
        run = create_run(person_count=12, seed=202612091, provider="scripted")
        resolve_decisions(run)

        def discover_boundary_during_advance(_snapshot, **_kwargs):
            previous_sequence = run.boundaries.aggregate(value=Max("sequence"))["value"] or 0
            Boundary.objects.create(
                run=run,
                sequence=previous_sequence + 1,
                simulation_time=run.simulation_time,
                base_revision=run.revision,
            )
            return {"no_future_work": True}

        with patch("world.services.advance_to_next_boundary",
                   side_effect=discover_boundary_during_advance), \
                patch("world.run_runtime_commands.complete_run_command_locked") as complete_command:
            result = advance_run(run, command_id=421)

        run.refresh_from_db()
        boundary = run.boundaries.latest("sequence")
        self.assertTrue(result["no_future_work"])
        self.assertEqual(boundary.status, Boundary.Status.FROZEN)
        self.assertNotEqual(run.status, Run.Status.COMPLETE)
        complete_command.assert_called_once_with(
            run, 421, None, None,
            {"simulation_time": run.simulation_time, "event_count": 0, "no_future_work": True},
        )

    def test_terminal_completion_rolls_back_coallocation_updates_on_failure(self):
        run = create_run(person_count=12, seed=202612092, provider="scripted")
        resolve_decisions(run)
        requester = run.people.filter(role=Person.Role.STAFF).order_by("id").first()
        room = run.locations.order_by("code").first()
        request = StaffRoomCoallocationRequest.objects.create(
            run=run,
            code="terminal-rollback-fixture",
            requester=requester,
            room=room,
            requested_at=run.simulation_time,
            source_event_sequence=run.events.aggregate(value=Max("sequence"))["value"] or 0,
        )
        original_finish = _finish_staff_room_coallocation

        def finish_then_fail(*args, **kwargs):
            original_finish(*args, **kwargs)
            raise RuntimeError("injected terminalization failure")

        with patch("world.services.advance_to_next_boundary", return_value={"no_future_work": True}), \
                patch("world.services._finish_staff_room_coallocation", side_effect=finish_then_fail):
            with self.assertRaisesRegex(RuntimeError, "injected terminalization failure"):
                advance_run(run)

        request.refresh_from_db()
        run.refresh_from_db()
        self.assertEqual(request.status, StaffRoomCoallocationRequest.Status.PENDING)
        self.assertIsNone(request.resolved_at)
        self.assertFalse(StaffRoomCoallocationUpdate.objects.filter(request=request).exists())
        self.assertNotEqual(run.status, Run.Status.COMPLETE)

    def test_same_time_pressure_events_freeze_one_decision_per_eligible_person(self):
        run = create_run(person_count=12, seed=20261209, provider="scripted")
        resolve_decisions(run)
        due_people = list(Person.objects.filter(run=run, role=Person.Role.GUEST).order_by("id")[:2])
        due_codes = [person.code for person in due_people]

        def reach_thresholds_together(snapshot, **_kwargs):
            snapshot["simulation_time"] += 66
            for person in snapshot["people"]:
                if person["id"] in due_codes:
                    person["needs"]["hunger"] = 0.8
            for activity in snapshot["activities"]:
                activity["status"] = Activity.Status.COMPLETE
                activity["remaining_seconds"] = 0
            snapshot["events"] = [{
                "kind": "pressure_threshold_reached",
                "time": snapshot["simulation_time"],
                "person_id": code,
                "pressure": "hunger",
            } for code in due_codes]
            return snapshot

        with patch("world.services.advance_to_next_boundary", side_effect=reach_thresholds_together):
            result = advance_run(run)

        boundary = Boundary.objects.filter(run=run).order_by("-sequence").first()
        decisions = list(boundary.decisions.select_related("person").order_by("person__code"))
        self.assertEqual(result["simulation_time"], 18 * 60 * 60 + 66)
        self.assertEqual({decision.person.code for decision in decisions}, set(due_codes))
        self.assertEqual({decision.boundary.simulation_time for decision in decisions},
                         {result["simulation_time"]})

    def test_state_and_events_roll_back_when_decision_freezing_fails(self):
        run = create_run(person_count=12, seed=20261209, provider="scripted")
        resolve_decisions(run)
        run.refresh_from_db()
        before = {
            "simulation_time": run.simulation_time,
            "revision": run.revision,
            "event_count": WorldEvent.objects.filter(run=run).count(),
            "running_activity_count": Activity.objects.filter(run=run, status=Activity.Status.RUNNING).count(),
        }

        def complete_boundary(snapshot, **_kwargs):
            snapshot["simulation_time"] += 1
            first = snapshot["activities"][0]
            for activity in snapshot["activities"]:
                activity["status"] = Activity.Status.COMPLETE
                activity["remaining_seconds"] = 0
            snapshot["events"] = [{
                "kind": "activity_completed",
                "time": snapshot["simulation_time"],
                "person_id": first["person_id"],
                "activity_id": first["id"],
                "activity_code": first["activity_code"],
                "location_id": first["target_location_id"],
            }]
            return snapshot

        with patch("world.services.advance_to_next_boundary", side_effect=complete_boundary):
            with patch("world.services.freeze_decisions", side_effect=RuntimeError("simulated freeze failure")):
                with self.assertRaisesRegex(RuntimeError, "simulated freeze failure"):
                    advance_run(run)

        run.refresh_from_db()
        self.assertEqual(run.simulation_time, before["simulation_time"])
        self.assertEqual(run.revision, before["revision"])
        self.assertEqual(WorldEvent.objects.filter(run=run).count(), before["event_count"])
        self.assertEqual(
            Activity.objects.filter(run=run, status=Activity.Status.RUNNING).count(),
            before["running_activity_count"],
        )


class DirectSupervisorSleepOfferWakeTests(TestCase):
    def setUp(self):
        self.run = create_storm_hotel_run(person_count=20, seed=2026121702, provider="scripted")
        # The controlled fixture is at 06:30 on the following day: both the
        # head chef and cook are on shift, while the cook's selected 9-hour
        # sleep began off shift the previous evening and crosses shift start.
        self.run.simulation_time = 24 * 3_600 + 6 * 3_600 + 30 * 60
        self.run.status = Run.Status.RUNNING
        self.run.history_contract_version = None
        self.run.history_coverage_from = None
        self.run.history_coverage_through = None
        self.run.history_coverage_through_sequence = None
        self.run.save(update_fields=["simulation_time", "status", "history_contract_version",
                                     "history_coverage_from", "history_coverage_through",
                                     "history_coverage_through_sequence"])
        self.supervisor = self.run.people.get(code="staff-head-chef")
        self.recipient = self.run.people.get(code="staff-cook-1")
        self.other_sleeper = self.run.people.get(code="staff-cook-2")
        self.supervisor.intention = IntentionName.RESPOND_TO_TASK.value
        self.supervisor.save(update_fields=["intention"])
        staff_rooms = [room for room in self.run.locations.filter(
            sleeping_capacity__isnull=False,
        ).order_by("code") if "staff" in (room.access_roles or [])]
        self.rooms = staff_rooms[:2]
        self.assertEqual(len(self.rooms), 2)
        self.recipient_sleep = self._place_asleep(self.recipient, self.rooms[0])
        self.other_sleep = self._place_asleep(self.other_sleeper, self.rooms[1])
        self.task = add_kitchen_work_fixture(self.run)

    def _place_asleep(self, person, room):
        person.location = room
        person.save(update_fields=["location"])
        sequence = self.run.events.order_by("-sequence").values_list("sequence", flat=True).first() or 0
        allocation_event = WorldEvent.objects.create(
            run=self.run, sequence=sequence + 1, simulation_time=self.run.simulation_time,
            kind="staff_room_accepted", actors=[person.code], location=room,
            payload={"room_code": room.code, "outcome": "allocated"},
        )
        StaffRoomAllocation.objects.create(
            run=self.run, person=person, room=room,
            allocated_at=self.run.simulation_time, causal_event=allocation_event,
        )
        activity = Activity.objects.create(
            run=self.run, person=person, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.SLEEP.value, status=Activity.Status.RUNNING,
            origin=room, target=room, route=[], route_index=0, stage=ActivityStageName.SERVICE.value,
            created_sequence=self.run.activities.count() + 1,
            started_at=22 * 3_600, due_at=31 * 3_600,
            duration_seconds=9 * 3_600, remaining_seconds=30 * 60,
            open_token=person.code,
        )
        return activity

    def _answer_direct_offer(self):
        boundary = freeze_decisions(self.run, person_codes=[self.supervisor.code])
        decision = boundary.decisions.get(person=self.supervisor)
        packet = DecisionPacket.model_validate(decision.packet)
        offer = next(option for option in packet.options
                     if isinstance(option, StaffTaskOfferOption)
                     and option.action == StaffTaskOfferActionName.OFFER
                     and option.task_id == self.task.code
                     and option.target_person_id == self.recipient.code)
        decision.answer = {"option_id": offer.id}
        decision.status = DecisionRequest.Status.ANSWERED
        decision.save(update_fields=["answer", "status"])
        return boundary, decision

    def _offer_task_to_sleeping_report(self):
        boundary, decision = self._answer_direct_offer()
        _apply_boundary(boundary.pk)
        return decision

    def _get_fresh_offer_action(self):
        intention_boundary = self.run.boundaries.order_by("-sequence").first()
        intention_request = intention_boundary.decisions.get(person=self.recipient)
        packet = DecisionPacket.model_validate(intention_request.packet)
        self.assertEqual(packet.decision_envelope.phase.value, "intention")
        respond = next(option for option in packet.options
                       if isinstance(option, IntentionChoiceOption)
                       and option.intention_code == IntentionName.RESPOND_TO_TASK)
        intention_request.answer = {"option_id": respond.id}
        intention_request.status = DecisionRequest.Status.ANSWERED
        intention_request.save(update_fields=["answer", "status"])
        _apply_boundary(intention_boundary.pk)

        result = advance_run(self.run)
        self.assertEqual(result.get("decision_phase"), "action")
        self.assertGreaterEqual(result.get("new_decisions", 0), 1)
        action_boundary = self.run.boundaries.order_by("-sequence").first()
        action_request = action_boundary.decisions.get(person=self.recipient)
        action_packet = DecisionPacket.model_validate(action_request.packet)
        self.assertEqual(action_packet.decision_envelope.phase.value, "action")
        # The task-level offer is represented by its task code; recipient and
        # supervisor remain explicit in the option.
        options = [option for option in action_packet.options
                   if isinstance(option, StaffTaskOfferOption)
                   and option.task_id == self.task.code
                   and option.target_person_id == self.recipient.code
                   and option.offered_by_person_id == self.supervisor.code]
        return action_boundary, action_request, options

    def test_supervisor_offer_wakes_only_sleeping_recipient_for_fresh_voluntary_decline(self):
        offer_decision = self._offer_task_to_sleeping_report()
        self.task.refresh_from_db()
        self.recipient_sleep.refresh_from_db()
        self.other_sleep.refresh_from_db()
        offer_event = self.run.events.get(
            kind=StaffWorkEventName.OFFER_CREATED.value, causal_decision=offer_decision,
        )
        wake_events = list(self.run.events.filter(
            kind=ActivityEventName.INTERRUPTED.value, activity_pk=self.recipient_sleep.pk,
        ).order_by("sequence"))
        self.assertEqual(len(wake_events), 1, [
            (event.sequence, event.payload, event.causal_event_sequence)
            for event in wake_events
        ])
        wake_event = wake_events[0]
        self.assertLess(offer_event.sequence, wake_event.sequence)
        self.assertEqual(wake_event.causal_event_sequence, offer_event.sequence)
        self.assertEqual(wake_event.person_id, self.recipient.pk)
        self.assertEqual(wake_event.actors, [self.recipient.code])
        self.assertIsNone(wake_event.causal_decision_id)
        self.assertEqual(wake_event.payload["reason_code"],
                         "direct_supervisor_offer")
        self.assertEqual(wake_event.payload["remaining_seconds"], 30 * 60)
        self.assertEqual(self.recipient_sleep.status, Activity.Status.INTERRUPTED)
        self.assertEqual(self.recipient_sleep.interrupted_at, self.run.simulation_time)
        self.assertEqual(self.recipient_sleep.remaining_seconds, 30 * 60)
        self.assertIsNone(self.recipient_sleep.open_token)
        self.assertEqual(self.other_sleep.status, Activity.Status.RUNNING)
        self.assertFalse(DecisionRequest.objects.filter(
            boundary__run=self.run, person=self.other_sleeper,
        ).exists())
        self.assertFalse(Evidence.objects.filter(event=wake_event).exists())
        self.assertEqual(self.task.status, StaffTask.Status.OFFERED)
        self.assertIsNone(self.task.owner_id)

        recipient_boundary = self.run.boundaries.order_by("-sequence").first()
        recipient_request = recipient_boundary.decisions.get(person=self.recipient)
        self.assertIn(offer_event.sequence, recipient_request.causal_event_sequences)
        self.assertIn(wake_event.sequence, recipient_request.causal_event_sequences)
        packet_text = str(recipient_request.packet)
        self.assertNotIn(self.other_sleeper.code, packet_text)

        action_boundary, action_request, options = self._get_fresh_offer_action()
        self.assertEqual({option.action for option in options},
                         {StaffTaskOfferActionName.ACCEPT, StaffTaskOfferActionName.DECLINE})
        decline = next(option for option in options if option.action == StaffTaskOfferActionName.DECLINE)
        action_request.answer = {"option_id": decline.id}
        action_request.status = DecisionRequest.Status.ANSWERED
        action_request.save(update_fields=["answer", "status"])
        _apply_boundary(action_boundary.pk)

        self.task.refresh_from_db()
        self.assertEqual(self.task.status, StaffTask.Status.AVAILABLE)
        self.assertIsNone(self.task.owner_id)
        self.assertEqual(self.other_sleep.status, Activity.Status.RUNNING)

    def test_supervisor_offer_wakes_sleep_but_acceptance_requires_fresh_action_choice(self):
        self._offer_task_to_sleeping_report()
        self.task.refresh_from_db()
        self.assertEqual(self.task.status, StaffTask.Status.OFFERED)
        self.assertIsNone(self.task.owner_id)
        action_boundary, action_request, options = self._get_fresh_offer_action()
        accept = next(option for option in options if option.action == StaffTaskOfferActionName.ACCEPT)
        self.assertIsNone(self.task.owner_id)
        action_request.answer = {"option_id": accept.id}
        action_request.status = DecisionRequest.Status.ANSWERED
        action_request.save(update_fields=["answer", "status"])
        _apply_boundary(action_boundary.pk)

        self.task.refresh_from_db()
        self.assertEqual(self.task.owner_id, self.recipient.pk)
        self.assertEqual(self.task.status, StaffTask.Status.CLAIMED)
        self.assertEqual(self.other_sleep.status, Activity.Status.RUNNING)

    def test_offer_to_non_sleeping_report_keeps_normal_delivery_without_interruption(self):
        self.recipient_sleep.status = Activity.Status.COMPLETE
        self.recipient_sleep.remaining_seconds = 0
        self.recipient_sleep.open_token = None
        self.recipient_sleep.save(update_fields=["status", "remaining_seconds", "open_token"])
        self._offer_task_to_sleeping_report()

        self.task.refresh_from_db()
        self.assertEqual(self.task.status, StaffTask.Status.OFFERED)
        self.assertIsNone(self.task.owner_id)
        self.assertFalse(self.run.events.filter(
            kind=ActivityEventName.INTERRUPTED.value,
            activity_pk=self.recipient_sleep.pk,
            payload__reason_code="direct_supervisor_offer",
        ).exists())
        latest_boundary = self.run.boundaries.order_by("-sequence").first()
        self.assertTrue(latest_boundary.decisions.filter(person=self.recipient).exists())

    def test_offer_and_wake_writes_roll_back_together_before_successful_retry(self):
        boundary, decision = self._answer_direct_offer()

        def write_wake_then_fail(**kwargs):
            _interrupt_sleep_for_direct_offer(**kwargs)
            raise RuntimeError("injected failure after wake event write")

        with patch("world.services._interrupt_sleep_for_direct_offer",
                   side_effect=write_wake_then_fail):
            with self.assertRaisesRegex(RuntimeError, "after wake event write"):
                _apply_boundary(boundary.pk)

        self.task.refresh_from_db()
        self.recipient_sleep.refresh_from_db()
        self.assertEqual(self.task.status, StaffTask.Status.AVAILABLE)
        self.assertEqual(self.recipient_sleep.status, Activity.Status.RUNNING)
        self.assertFalse(self.run.events.filter(
            kind=StaffWorkEventName.OFFER_CREATED.value, causal_decision=decision,
        ).exists())
        self.assertFalse(self.run.events.filter(
            kind=ActivityEventName.INTERRUPTED.value,
            activity_pk=self.recipient_sleep.pk,
            payload__reason_code="direct_supervisor_offer",
        ).exists())

        _apply_boundary(boundary.pk)
        self.assertEqual(self.run.events.filter(
            kind=StaffWorkEventName.OFFER_CREATED.value, causal_decision=decision,
        ).count(), 1)
        self.assertEqual(self.run.events.filter(
            kind=ActivityEventName.INTERRUPTED.value,
            activity_pk=self.recipient_sleep.pk,
            payload__reason_code="direct_supervisor_offer",
        ).count(), 1)

    def test_category_offer_wakes_only_its_sleeping_recipient(self):
        run = create_storm_hotel_run(person_count=20, seed=2026121703, provider="scripted")
        run.simulation_time = 13 * 3_600
        run.status = Run.Status.RUNNING
        run.history_contract_version = None
        run.history_coverage_from = None
        run.history_coverage_through = None
        run.history_coverage_through_sequence = None
        run.save(update_fields=["simulation_time", "status", "history_contract_version",
                                "history_coverage_from", "history_coverage_through",
                                "history_coverage_through_sequence"])
        manager = run.people.get(code="staff-manager")
        housekeeper = run.people.get(code="staff-housekeeping")
        staff_rooms = [room for room in run.locations.filter(
            sleeping_capacity__isnull=False,
        ).order_by("code") if "staff" in (room.access_roles or [])]
        sleeping_room = staff_rooms[0]
        sleep_activity = Activity.objects.create(
            run=run, person=housekeeper, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.SLEEP.value, status=Activity.Status.RUNNING,
            origin=sleeping_room, target=sleeping_room, route=[], route_index=0,
            stage=ActivityStageName.SERVICE.value, created_sequence=1,
            started_at=22 * 3_600, due_at=31 * 3_600, duration_seconds=9 * 3_600,
            remaining_seconds=18 * 3_600, open_token=housekeeper.code,
        )
        housekeeper.location = sleeping_room
        housekeeper.save(update_fields=["location"])
        allocation_event = WorldEvent.objects.create(
            run=run, sequence=(run.events.order_by("-sequence").values_list(
                "sequence", flat=True).first() or 0) + 1,
            simulation_time=run.simulation_time, kind="staff_room_accepted",
            actors=[housekeeper.code], location=sleeping_room,
            payload={"room_code": sleeping_room.code, "outcome": "allocated"},
        )
        StaffRoomAllocation.objects.create(
            run=run, person=housekeeper, room=sleeping_room,
            allocated_at=run.simulation_time, causal_event=allocation_event,
        )
        rooms = list(run.locations.filter(code__startswith="room-").order_by("code")[:2])
        housekeeper.known_location_codes = sorted(
            set(housekeeper.known_location_codes) | {room.code for room in rooms},
        )
        housekeeper.save(update_fields=["known_location_codes"])
        tasks = [StaffTask.objects.create(
            run=run, code=f"room-cleaning:wake-category-{index}",
            template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status=StaffTask.Status.AVAILABLE, target=room,
            available_at=run.simulation_time, expires_at=run.simulation_time + 3_600,
        ) for index, room in enumerate(rooms, start=1)]

        boundary = freeze_decisions(
            run, person_codes=[manager.code], decision_phase_enabled=False,
        )
        request = boundary.decisions.get(person=manager)
        packet = DecisionPacket.model_validate(request.packet)
        offer = next(option for option in packet.options
                     if isinstance(option, StaffTaskOfferOption)
                     and option.task_id is None
                     and option.task_code == StaffWorkName.GUEST_ROOM_CLEANING
                     and option.action == StaffTaskOfferActionName.OFFER
                     and option.target_person_id == housekeeper.code)
        request.answer = {"option_id": offer.id}
        request.status = DecisionRequest.Status.ANSWERED
        request.save(update_fields=["answer", "status"])
        _apply_boundary(boundary.pk)

        sleep_activity.refresh_from_db()
        self.assertEqual(sleep_activity.status, Activity.Status.INTERRUPTED)
        self.assertEqual(sleep_activity.remaining_seconds, 18 * 3_600)
        source_event = run.events.get(
            kind=StaffWorkEventName.OFFER_CREATED.value, causal_decision=request,
        )
        interrupt = run.events.get(
            kind=ActivityEventName.INTERRUPTED.value, activity_pk=sleep_activity.pk,
            payload__reason_code="direct_supervisor_offer",
        )
        self.assertEqual(interrupt.causal_event_sequence, source_event.sequence)
        self.assertEqual(interrupt.actors, [housekeeper.code])
        self.assertEqual(StaffWorkOffer.objects.get(run=run, offered_to=housekeeper).status,
                         StaffWorkOfferStatusName.PENDING.value)
        self.assertEqual(StaffTask.objects.filter(pk__in=[task.pk for task in tasks],
                                                  owner__isnull=False).count(), 0)


class StaffRoomReleasePersistenceTests(LegacyJointChoiceServiceTests, TestCase):
    def _run_and_grant(self, *, owner_code="staff-cook-3", room_index=0):
        run = create_storm_hotel_run(person_count=12, seed=202612130, provider="scripted")
        owner = run.people.get(code=owner_code)
        lobby = run.locations.get(code="lobby")
        rooms = [room for room in run.locations.filter(sleeping_capacity__isnull=False).order_by("code")
                 if Person.Role.STAFF.value in room.access_roles and room.code != lobby.code]
        room = rooms[room_index]
        owner.location = lobby
        owner.fatigue = 0.2
        owner.save(update_fields=["location", "fatigue"])
        event_sequence = run.events.aggregate(value=Max("sequence"))["value"] + 1
        allocation_event = WorldEvent.objects.create(
            run=run, sequence=event_sequence, simulation_time=run.simulation_time,
            kind="staff_room_accepted", actors=[owner.code], location=lobby,
            payload={"room_code": room.code, "outcome": "allocated"},
        )
        grant = StaffRoomAllocation.objects.create(
            run=run, person=owner, room=room, allocated_at=run.simulation_time,
            causal_event=allocation_event,
        )
        return run, owner, room, grant

    @staticmethod
    def _choose_release(run, owner):
        boundary = freeze_legacy_decisions(run, person_codes=[owner.code])
        request = boundary.decisions.get(person=owner)
        packet = DecisionPacket.model_validate(request.packet)
        option = next(option for option in packet.options
                      if isinstance(option, StaffRoomReleaseOption))
        request.answer = {"option_id": option.id}
        request.status = DecisionRequest.Status.ANSWERED
        request.save(update_fields=["answer", "status"])
        return boundary, request, option

    def test_selected_staff_sleep_duration_is_persisted_exactly(self):
        run, owner, room, _grant = self._run_and_grant(owner_code="staff-cook-1")
        run.simulation_time = 22 * 3_600
        run.status = Run.Status.RUNNING
        run.save(update_fields=["simulation_time", "status"])
        owner.location = room
        owner.fatigue = 0.8
        owner.save(update_fields=["location", "fatigue"])

        boundary = freeze_legacy_decisions(run, person_codes=[owner.code])
        request = boundary.decisions.get(person=owner)
        packet = DecisionPacket.model_validate(request.packet)
        selected = next(option for option in packet.options
                        if isinstance(option, DecisionOption)
                        and option.activity_code == ActivityName.SLEEP.value
                        and option.estimated_duration_seconds == 9 * 3_600)
        request.answer = {"option_id": selected.id}
        request.status = DecisionRequest.Status.ANSWERED
        request.save(update_fields=["answer", "status"])

        _apply_boundary(boundary.pk)

        sleep = Activity.objects.get(run=run, person=owner, activity_code=ActivityName.SLEEP.value,
                                     status=Activity.Status.RUNNING)
        self.assertEqual(sleep.duration_seconds, selected.estimated_duration_seconds)
        self.assertEqual(sleep.due_at, 31 * 3_600)

    def test_advance_run_completes_staff_sleep_after_crossing_shift_start(self):
        run, owner, room, _grant = self._run_and_grant(owner_code="staff-housekeeping")
        # Keep the legacy-packet fixture outside the new wait lead so this
        # test remains focused on a sleeping worker's due task at 07:00.
        run.schedule = resolve_run_schedule({
            "pre_service_meal_wait_lead_seconds": 900,
        }).model_dump(mode="json")
        run.simulation_time = 22 * 3_600
        run.status = Run.Status.RUNNING
        run.history_contract_version = None
        run.history_coverage_from = None
        run.history_coverage_through = None
        run.history_coverage_through_sequence = None
        run.save(update_fields=["schedule", "simulation_time", "status", "history_contract_version",
                                "history_coverage_from", "history_coverage_through",
                                "history_coverage_through_sequence"])
        run.people.update(hunger=0, thirst=0, fatigue=0, recreation=0, perceived_danger=0)
        Person.objects.filter(run=run, role=Person.Role.GUEST).update(
            location=run.locations.get(code="lobby"))
        owner.location = room
        owner.fatigue = 0.8
        owner.save(update_fields=["location", "fatigue"])
        target_room = run.locations.filter(code__startswith="room-").exclude(pk=room.pk).order_by("code").first()
        self.assertIsNotNone(target_room)
        owner.known_location_codes = sorted(set(owner.known_location_codes) | {target_room.code})
        owner.save(update_fields=["known_location_codes"])
        task = StaffTask.objects.create(
            run=run, code="sleep-boundary-cleaning", template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status=StaffTask.Status.SCHEDULED, target=target_room,
            available_at=31 * 3_600, expires_at=32 * 3_600,
            causal_event=run.events.order_by("sequence").first(),
        )
        sleep = Activity.objects.create(
            run=run, person=owner, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.SLEEP.value, status=Activity.Status.RUNNING,
            origin=room, target=room, route=[], route_index=0,
            stage=ActivityStageName.SERVICE.value, created_sequence=901,
            started_at=22 * 3_600, due_at=31 * 3_600,
            duration_seconds=9 * 3_600, remaining_seconds=9 * 3_600, open_token=owner.code,
        )

        for _ in range(20):
            run.refresh_from_db()
            if run.simulation_time >= 30 * 3_600:
                break
            advance_run(run)
            run.refresh_from_db()
            latest_boundary = run.boundaries.order_by("-sequence").first()
            if latest_boundary and latest_boundary.status not in (Boundary.Status.APPLIED,
                                                                  Boundary.Status.STALE):
                resolve_decisions(run)
        run.refresh_from_db()
        sleep.refresh_from_db()

        self.assertEqual(run.simulation_time, 30 * 3_600)
        self.assertFalse(run.events.filter(kind=ActivityEventName.INTERRUPTED.value,
                                           payload__activity_id=str(sleep.pk)).exists())
        self.assertEqual(sleep.status, Activity.Status.RUNNING)

        for _ in range(20):
            run.refresh_from_db()
            if run.simulation_time >= 31 * 3_600:
                break
            advance_run(run)
            run.refresh_from_db()
            latest_boundary = run.boundaries.order_by("-sequence").first()
            if latest_boundary and latest_boundary.status not in (Boundary.Status.APPLIED,
                                                                  Boundary.Status.STALE):
                resolve_decisions(run)
        run.refresh_from_db()
        sleep.refresh_from_db()
        self.assertEqual(run.simulation_time, 31 * 3_600)
        self.assertEqual(sleep.status, Activity.Status.COMPLETE)
        self.assertFalse(run.events.filter(kind=ActivityEventName.INTERRUPTED.value,
                                           payload__activity_id=str(sleep.pk)).exists())
        boundary_after_sleep = run.boundaries.order_by("-sequence").first()
        request = boundary_after_sleep.decisions.filter(person=owner).first()
        self.assertIsNotNone(request, "the completed sleeper must receive a decision with newly due work")
        packet = DecisionPacket.model_validate(request.packet)
        self.assertTrue(any(isinstance(option, StaffWorkOption)
                            and option.task_code == StaffWorkName.GUEST_ROOM_CLEANING
                            and option.action == StaffWorkActionName.ACCEPT
                            and task.code in (option.candidate_task_ids or [])
                            for option in packet.options))

    def test_person_state_loads_only_owners_grant_and_derives_running_sleep(self):
        run, owner, room, grant = self._run_and_grant()
        other = run.people.get(code="staff-cook-4")
        _other_room = [location for location in run.locations.filter(sleeping_capacity__isnull=False)
                       if Person.Role.STAFF.value in location.access_roles
                       and location.code not in {room.code, "lobby"}][0]
        other_event = WorldEvent.objects.create(
            run=run, sequence=run.events.aggregate(value=Max("sequence"))["value"] + 1,
            simulation_time=run.simulation_time, kind="staff_room_accepted",
            actors=[other.code], location=other.location,
            payload={"room_code": _other_room.code, "outcome": "allocated"},
        )
        other_grant = StaffRoomAllocation.objects.create(
            run=run, person=other, room=_other_room, allocated_at=run.simulation_time,
            causal_event=other_event,
        )

        state = _person_state(owner)
        self.assertEqual(state.personal_room_code, room.code)
        self.assertEqual(state.personal_room_allocation_event_sequence, grant.causal_event.sequence)
        self.assertFalse(state.is_asleep)
        self.assertNotEqual(state.personal_room_allocation_event_sequence,
                            other_grant.causal_event.sequence)

        boundary = freeze_legacy_decisions(run, person_codes=[owner.code])
        owner_packet = DecisionPacket.model_validate(boundary.decisions.get(person=owner).packet)
        release_options = [item for item in owner_packet.options
                           if isinstance(item, StaffRoomReleaseOption)]
        self.assertEqual([(item.room_code, item.allocation_event_sequence) for item in release_options],
                         [(room.code, grant.causal_event.sequence)])
        self.assertEqual(owner_packet.person.personal_room_code, room.code)
        self.assertNotEqual(owner_packet.person.personal_room_code, _other_room.code)

        sleep = Activity.objects.create(
            run=run, person=owner, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.SLEEP.value, status=Activity.Status.RUNNING,
            origin=room, target=room, route=[], route_index=0,
            stage=ActivityStageName.SERVICE.value, created_sequence=900,
            started_at=run.simulation_time, due_at=run.simulation_time + 3600,
            duration_seconds=3600, remaining_seconds=3600, open_token=owner.code,
        )
        self.assertTrue(_person_state(owner, activity=sleep).is_asleep)
        sleep.status = Activity.Status.QUEUED
        self.assertFalse(_person_state(owner, activity=sleep).is_asleep)

    def test_release_removes_only_exact_grant_and_records_owner_only_causal_outcome(self):
        run, owner, room, grant = self._run_and_grant()
        other = run.people.get(code="staff-cook-4")
        other_room = [location for location in run.locations.filter(sleeping_capacity__isnull=False)
                      if Person.Role.STAFF.value in location.access_roles
                      and location.code not in {room.code, "lobby"}][0]
        other_event = WorldEvent.objects.create(
            run=run, sequence=run.events.aggregate(value=Max("sequence"))["value"] + 1,
            simulation_time=run.simulation_time, kind="staff_room_accepted",
            actors=[other.code], location=other.location,
            payload={"room_code": other_room.code, "outcome": "allocated"},
        )
        other_grant = StaffRoomAllocation.objects.create(
            run=run, person=other, room=other_room, allocated_at=run.simulation_time,
            causal_event=other_event,
        )
        boundary, request, option = self._choose_release(run, owner)

        _apply_boundary(boundary.pk)

        self.assertFalse(StaffRoomAllocation.objects.filter(pk=grant.pk).exists())
        self.assertTrue(StaffRoomAllocation.objects.filter(pk=other_grant.pk).exists())
        release_events = run.events.filter(kind="staff_room_released")
        self.assertEqual(release_events.count(), 1)
        event = release_events.get()
        self.assertEqual(event.actors, [owner.code])
        self.assertEqual(event.causal_event_sequence, grant.causal_event.sequence)
        self.assertEqual(event.causal_decision_id, request.pk)
        self.assertEqual(event.payload, {"option_id": option.id, "label": option.label,
                                         "prior_intention": None, "reason": option.reason,
                                         "decision_phase": "joint",
                                         "room_code": room.code, "outcome": "room_released"})
        evidence = Evidence.objects.get(event=event, owner=owner,
                                        predicate=EvidencePredicate.STAFF_ACCOMMODATION_OUTCOME.value)
        self.assertEqual(evidence.value, {"outcome": "room_released", "room_code": room.code})
        self.assertEqual(evidence.kind, EvidenceKind.EXPERIENCED.value)
        self.assertFalse(Evidence.objects.filter(event=event, owner=other).exists())
        self.assertEqual(DecisionRequest.objects.filter(boundary__run=run, person=owner).count(), 1)
        self.assertFalse(DecisionRequest.objects.filter(boundary__run=run, person=other).exists())

    def test_stale_generation_rejects_frozen_release(self):
        run, owner, room, grant = self._run_and_grant()
        boundary, _request, _option = self._choose_release(run, owner)
        replacement_event = WorldEvent.objects.create(
            run=run, sequence=run.events.aggregate(value=Max("sequence"))["value"] + 1,
            simulation_time=run.simulation_time, kind="staff_room_accepted",
            actors=[owner.code], location=owner.location,
            payload={"room_code": room.code, "outcome": "allocated"},
        )
        grant.causal_event = replacement_event
        grant.save(update_fields=["causal_event"])

        with self.assertRaises(DecisionError):
            _apply_boundary(boundary.pk)
        self.assertTrue(StaffRoomAllocation.objects.filter(pk=grant.pk).exists())
        self.assertFalse(run.events.filter(kind="staff_room_released").exists())


    def test_cross_run_allocation_cause_rejects_release(self):
        run, owner, _room, grant = self._run_and_grant()
        other_run = create_storm_hotel_run(person_count=12, seed=202612131, provider="scripted")
        grant.causal_event = other_run.events.order_by("sequence").first()
        grant.save(update_fields=["causal_event"])
        boundary, _request, _option = self._choose_release(run, owner)

        with self.assertRaises(DecisionError):
            _apply_boundary(boundary.pk)
        self.assertTrue(StaffRoomAllocation.objects.filter(pk=grant.pk).exists())
        self.assertFalse(run.events.filter(kind="staff_room_released").exists())

    def test_new_running_sleep_rejects_frozen_release_without_waking_owner(self):
        run, owner, room, grant = self._run_and_grant()
        boundary, _request, _option = self._choose_release(run, owner)
        sleep = Activity.objects.create(
            run=run, person=owner, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.SLEEP.value, status=Activity.Status.RUNNING,
            origin=room, target=room, route=[], route_index=0,
            stage=ActivityStageName.SERVICE.value, created_sequence=901,
            started_at=run.simulation_time, due_at=run.simulation_time + 3600,
            duration_seconds=3600, remaining_seconds=3600, open_token=owner.code,
        )
        with self.assertRaises(DecisionError):
            _apply_boundary(boundary.pk)
        self.assertTrue(StaffRoomAllocation.objects.filter(pk=grant.pk).exists())
        self.assertEqual(sleep.status, Activity.Status.RUNNING)

class SharedIntentActionPhaseTests(TestCase):


    def test_production_catalog_registers_activity_execution_and_names_special_adapter_mode(self):
        DOMAIN_CATALOG.validate(require_handlers=True)
        activity_action = DOMAIN_CATALOG.actions["activity:travel_to_water_source"]
        self.assertEqual(activity_action.application_mode, "catalog")
        self.assertTrue(callable(DOMAIN_CATALOG.handlers[activity_action.apply_key]))
        special_action = DOMAIN_CATALOG.actions["notice_read"]
        self.assertEqual(special_action.application_mode, "compatibility")
        self.assertIsNone(special_action.apply_key)

    def test_pressureless_intention_survives_direct_action_that_starts_work(self):
        run = create_storm_hotel_run(person_count=12, seed=202612161, provider="scripted")
        task = add_kitchen_work_fixture(run, code="kitchen_preparation:intention-continuation")
        available = run.events.get(
            kind=StaffWorkEventName.AVAILABLE.value,
            payload__task_id=task.code,
        )
        owner = run.people.get(code=available.actors[0])
        owner.intention = IntentionName.DO_WORK.value
        owner.save(update_fields=["intention"])

        boundary = freeze_decisions(run, person_codes=[owner.code], decision_phase_enabled=True)
        request = boundary.decisions.get(person=owner)
        packet = DecisionPacket.model_validate(request.packet)
        self.assertEqual(packet.decision_envelope.phase.value, "action")
        self.assertEqual(packet.decision_envelope.active_intention, IntentionName.DO_WORK.value)
        accept = next(option for option in packet.options
                      if isinstance(option, StaffWorkOption) and option.task_id == task.code
                      and option.action == StaffWorkActionName.ACCEPT)
        request.answer = {"option_id": accept.id}
        request.status = DecisionRequest.Status.ANSWERED
        request.save(update_fields=["answer", "status"])

        _apply_boundary(boundary.pk)

        owner.refresh_from_db()
        task.refresh_from_db()
        self.assertEqual(task.status, StaffTask.Status.CLAIMED)
        self.assertEqual(task.activities.count(), 1)
        self.assertEqual(owner.intention, IntentionName.DO_WORK.value)
        self.assertFalse(run.events.filter(
            kind="intention_completed", actors__contains=[owner.code],
        ).exists())

    def test_selected_intention_reopens_action_phase_from_persisted_rows_after_reload(self):
        run = create_storm_hotel_run(person_count=12, seed=202612155, provider="scripted")
        person = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        restaurant = run.locations.get(code="restaurant")
        simulation_time = run.simulation_time
        person.location = restaurant
        person.known_location_codes = sorted(set(person.known_location_codes) | {restaurant.code})
        person.hunger = person.thirst = 0.8
        person.fatigue = person.recreation = person.perceived_danger = 0
        person.intention = ""
        person.save(update_fields=["location", "known_location_codes", "hunger", "thirst", "fatigue",
                                   "recreation", "perceived_danger", "intention"])
        unrelated = run.people.exclude(pk=person.pk).order_by("code").first()
        unrelated.intention = IntentionName.GET_WATER.value
        unrelated.save(update_fields=["intention"])

        intent_boundary = freeze_decisions(
            run, person_codes=[person.code], decision_phase_enabled=True,
        )
        intent_request = intent_boundary.decisions.get(person=person)
        intent_packet = DecisionPacket.model_validate(intent_request.packet)
        self.assertEqual(intent_packet.decision_envelope.phase.value, "intention")
        self.assertIsNone(intent_packet.decision_envelope.predecessor_boundary_sequence)
        intent_options = {option.intention_code.value: option for option in intent_packet.options
                          if isinstance(option, IntentionChoiceOption)}
        self.assertEqual(set(intent_options), {"obtain_food", "get_water"})

        class ChooseFoodIntentionProvider:
            name = "scripted"

            def choose(self, packet):
                selected = next(option for option in packet.options
                                if isinstance(option, IntentionChoiceOption)
                                and option.intention_code.value == "obtain_food")
                return ChoiceAnswer(request_id=packet.request_id, option_id=selected.id,
                                    provider=self.name), {"selected_option": selected.id}

        with patch("world.services.provider_for", return_value=ChooseFoodIntentionProvider()):
            self.assertTrue(resolve_decisions(run)["applied"])
        person.refresh_from_db()
        run.refresh_from_db()
        self.assertEqual(person.intention, "obtain_food")
        self.assertEqual(float(person.thirst), 0.8)
        self.assertEqual(run.simulation_time, simulation_time)
        intent_event = WorldEvent.objects.get(causal_decision=intent_request, kind="decision_applied")
        self.assertEqual(intent_event.payload["decision_phase"], "intention")
        self.assertEqual(intent_event.payload["selected_intention"], "obtain_food")

        # A worker restart loses these Python objects; the committed request/event and
        # Person intention must be enough to derive the conditional action phase.
        run = Run.objects.get(pk=run.pk)
        person = Person.objects.get(pk=person.pk)
        result = advance_run(run)
        run.refresh_from_db()
        action_boundary = run.boundaries.order_by("-sequence").first()
        action_request = action_boundary.decisions.get(person=person)
        action_packet = DecisionPacket.model_validate(action_request.packet)
        self.assertEqual(run.simulation_time, simulation_time,
                         "the engine must not advance between conditional decision phases")
        self.assertGreater(action_boundary.sequence, intent_boundary.sequence)
        self.assertEqual(list(action_boundary.decisions.order_by("person_id")
                              .values_list("person__code", flat=True)), [person.code])
        self.assertEqual(action_packet.decision_envelope.phase.value, "action")
        self.assertEqual(action_packet.decision_envelope.active_intention, "obtain_food")
        self.assertEqual(action_packet.decision_envelope.predecessor_boundary_sequence,
                         intent_boundary.sequence)
        self.assertIn(intent_event.sequence, action_request.causal_event_sequences)
        self.assertTrue(action_packet.options)
        self.assertTrue(all(isinstance(option, DecisionOption) and option.activity_code == "eat"
                            for option in action_packet.options))
        self.assertEqual(result["simulation_time"], simulation_time)

        self.assertTrue(resolve_decisions(run)["applied"])
        person.refresh_from_db()
        self.assertEqual(float(person.thirst), 0.8)
        self.assertEqual(person.intention, "obtain_food")
        self.assertTrue(person.activities.filter(
            activity_code="eat", status__in=OPEN_ACTIVITY_STATUSES,
        ).exists())

    def test_intention_phase_rollback_retry_and_post_commit_replay_are_single_application(self):
        run = create_storm_hotel_run(person_count=12, seed=202612158, provider="scripted")
        person = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        restaurant = run.locations.get(code="restaurant")
        person.location = restaurant
        person.known_location_codes = sorted(set(person.known_location_codes) | {restaurant.code})
        person.hunger = 0
        person.thirst = 0.8
        person.fatigue = person.recreation = person.perceived_danger = 0
        person.intention = ""
        person.save(update_fields=["location", "known_location_codes", "hunger", "thirst",
                                   "fatigue", "recreation", "perceived_danger", "intention"])
        boundary = freeze_decisions(run, person_codes=[person.code], decision_phase_enabled=True)
        request = boundary.decisions.get(person=person)
        packet = DecisionPacket.model_validate(request.packet)
        selected = next(option for option in packet.options
                        if isinstance(option, IntentionChoiceOption)
                        and option.intention_code == IntentionName.GET_WATER)
        request.answer = {"option_id": selected.id}
        request.status = DecisionRequest.Status.ANSWERED
        request.save(update_fields=["answer", "status"])
        revision_before = run.revision
        original_create = WorldEvent.objects.create
        event_attempts = []

        def create_then_fail_once(*args, **kwargs):
            event = original_create(*args, **kwargs)
            if kwargs.get("kind") == "decision_applied" and not event_attempts:
                event_attempts.append(event.pk)
                raise RuntimeError("injected rollback after intention persistence")
            return event

        with patch.object(WorldEvent.objects, "create", side_effect=create_then_fail_once):
            with self.assertRaisesRegex(RuntimeError, "injected rollback after intention persistence"):
                _apply_boundary(boundary.pk)
        person.refresh_from_db()
        request.refresh_from_db()
        boundary.refresh_from_db()
        run.refresh_from_db()
        self.assertEqual(person.intention, "")
        self.assertEqual(request.status, DecisionRequest.Status.ANSWERED)
        self.assertEqual(boundary.status, Boundary.Status.FROZEN)
        self.assertEqual(run.revision, revision_before)
        self.assertFalse(run.events.filter(causal_decision=request,
                                           kind="decision_applied").exists())

        self.assertEqual(_apply_boundary(boundary.pk), 0)
        person.refresh_from_db()
        self.assertEqual(person.intention, IntentionName.GET_WATER.value)
        self.assertEqual(run.events.filter(causal_decision=request,
                                           kind="decision_applied").count(), 1)
        with self.assertRaises(DecisionError) as replay:
            _apply_boundary(boundary.pk)
        self.assertEqual(replay.exception.code, "already_applied")
        self.assertEqual(run.events.filter(causal_decision=request,
                                           kind="decision_applied").count(), 1)
        self.assertEqual(Person.objects.get(pk=person.pk).intention, IntentionName.GET_WATER.value)


class KnownWaterSourceCompositionTests(TestCase):
    def _run_with_completed_owner_drink(self, *, owner_is_source=True, multiple_sources=False, run=None):
        run = run or create_storm_hotel_run(person_count=20, seed=202612156, provider="scripted")
        owner = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        source = run.locations.get(party_code=owner.party_code, sleeping_capacity__isnull=False)
        other = run.people.filter(role=Person.Role.GUEST).exclude(pk=owner.pk).order_by("code").first()
        departure = run.locations.get(code="restaurant")
        owner.location = departure
        owner.known_location_codes = sorted(set(owner.known_location_codes) | {departure.code, source.code})
        owner.hunger = owner.fatigue = owner.recreation = owner.perceived_danger = 0
        owner.thirst = 0.8
        owner.intention = IntentionName.GET_WATER.value
        owner.save(update_fields=["location", "known_location_codes", "hunger", "thirst", "fatigue",
                                  "recreation", "perceived_danger", "intention"])
        source_time = run.simulation_time
        sequence = (run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1
        targets = [source]
        if multiple_sources:
            targets.append(run.locations.get(code="lounge"))
        evidences = []
        for index, target in enumerate(targets):
            event_sequence = sequence + index
            activity = Activity.objects.create(
                run=run, person=owner, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
                activity_code=ActivityName.DRINK_WATER.value, status=Activity.Status.COMPLETE,
                origin=target, target=target, route=[], route_index=0,
                stage=ActivityStageName.SERVICE.value, created_sequence=event_sequence,
                started_at=max(0, source_time - 5), due_at=source_time,
                duration_seconds=5, remaining_seconds=0, completed_at=source_time,
            )
            event = WorldEvent.objects.create(
                run=run, sequence=event_sequence, simulation_time=source_time,
                kind=ActivityEventName.COMPLETED.value, actors=[owner.code], location=target,
                payload={"activity_id": str(activity.pk),
                         "activity_code": ActivityName.DRINK_WATER.value},
            )
            evidences.append(Evidence.objects.create(
                run=run, owner=owner if owner_is_source else other,
                subject_kind=EvidenceSubjectKind.EVENT.value, subject_code=str(activity.pk),
                predicate=EvidencePredicate.ACTIVITY_OUTCOME.value,
                value={"activity_code": ActivityName.DRINK_WATER.value,
                       "outcome": ActivityExperienceOutcome.COMPLETED.value,
                       "target_location_code": target.code},
                kind=EvidenceKind.EXPERIENCED.value, source=event.kind,
                learned_at=source_time, effective_at=source_time, event=event,
            ))
        return run, owner, source, departure, evidences[0]

    def test_single_feasible_intention_is_durably_selected_without_inference(self):
        run, owner, _source, _departure, _evidence = self._run_with_completed_owner_drink()
        catalog = copy.deepcopy(DOMAIN_CATALOG)
        run.provider = "system_one"
        run.save(update_fields=["provider"])
        owner.intention = ""
        owner.hunger = owner.fatigue = owner.recreation = owner.perceived_danger = 0
        owner.thirst = 0.8
        owner.save(update_fields=["intention", "hunger", "fatigue", "recreation",
                                  "perceived_danger", "thirst"])

        with patch("world.services.build_options", return_value=[]), \
                patch("world.rules.build_options", return_value=[]):
            boundary = freeze_decisions(
                run, person_codes=[owner.code], decision_phase_enabled=True,
                domain_catalog=catalog,
            )
        request = boundary.decisions.get(person=owner)
        packet = DecisionPacket.model_validate(request.packet)
        intent_options = [item for item in packet.options if isinstance(item, IntentionChoiceOption)]
        self.assertEqual(packet.decision_envelope.phase.value, "intention")
        self.assertEqual([item.intention_code for item in intent_options], [IntentionName.GET_WATER])

        self.assertTrue(resolve_decisions(run, domain_catalog=catalog)["applied"])
        request.refresh_from_db()
        owner.refresh_from_db()
        self.assertEqual(request.provider_evidence["resolution"], "engine_sole_option")
        self.assertEqual(request.provider_evidence["attempts"], [])
        self.assertEqual(owner.intention, IntentionName.GET_WATER.value)
        applied = run.events.get(causal_decision=request, kind="decision_applied")
        self.assertEqual(applied.payload["decision_phase"], "intention")
        self.assertEqual(applied.payload["selected_intention"], IntentionName.GET_WATER.value)
        self.assertFalse(owner.activities.filter(causal_decision=request).exists())

        action_result = advance_run(run, domain_catalog=catalog)
        action_boundary = run.boundaries.order_by("-sequence").first()
        action_request = action_boundary.decisions.get(person=owner)
        action_packet = DecisionPacket.model_validate(action_request.packet)
        self.assertEqual(action_result["decision_phase"], "action")
        self.assertEqual(action_packet.decision_envelope.active_intention,
                         IntentionName.GET_WATER.value)
        self.assertIn(applied.sequence, action_request.causal_event_sequences)

    def test_infeasible_active_intention_is_abandoned_before_reselecting_food(self):
        run, owner, _source, _departure, _evidence = self._run_with_completed_owner_drink()
        restaurant = run.locations.get(code="restaurant")
        owner.location = restaurant
        owner.intention = IntentionName.GET_WATER.value
        owner.hunger = 0.8
        owner.thirst = owner.fatigue = owner.recreation = owner.perceived_danger = 0
        owner.save(update_fields=["location", "intention", "hunger", "thirst", "fatigue",
                                  "recreation", "perceived_danger"])

        boundary = freeze_decisions(run, person_codes=[owner.code], decision_phase_enabled=True)

        owner.refresh_from_db()
        self.assertEqual(owner.intention, "")
        abandoned = run.events.get(kind="intention_abandoned", actors__contains=[owner.code])
        self.assertEqual(abandoned.payload, {
            "intention_code": IntentionName.GET_WATER.value,
            "reason": "no_feasible_action",
        })
        request = boundary.decisions.get(person=owner)
        packet = DecisionPacket.model_validate(request.packet)
        self.assertEqual(packet.decision_envelope.phase.value, "intention")
        choices = [item for item in packet.options if isinstance(item, IntentionChoiceOption)]
        codes = {item.intention_code.value for item in choices}
        self.assertIn("obtain_food", codes)
        self.assertNotIn(IntentionName.GET_WATER.value, codes)

    def test_owner_source_knowledge_travels_then_gets_a_fresh_local_drink_choice(self):
        run, owner, source, _departure, evidence = self._run_with_completed_owner_drink()
        thirst_before = float(owner.thirst)
        boundary = freeze_decisions(
            run, person_codes=[owner.code], decision_phase_enabled=True,
        )
        request = boundary.decisions.get(person=owner)
        packet = DecisionPacket.model_validate(request.packet)
        travel = next(option for option in packet.options
                      if isinstance(option, DecisionOption) and option.kind == "travel_to_water")
        travel_boundary_sequence = boundary.sequence
        self.assertEqual(packet.decision_envelope.phase.value, "action")
        self.assertEqual(travel.target_location_id, source.code)
        self.assertEqual(travel.intention_code, IntentionName.GET_WATER)
        self.assertEqual(travel.water_source_evidence_id, evidence.pk)
        self.assertEqual(travel.water_source_event_sequence, evidence.event.sequence)

        class ChooseTravelProvider:
            name = "scripted"

            def choose(self, packet):
                option = next(item for item in packet.options
                              if isinstance(item, DecisionOption) and item.kind == "travel_to_water")
                return ChoiceAnswer(request_id=packet.request_id, option_id=option.id,
                                    provider=self.name), {"selected_option": option.id}

        activity_handler = DOMAIN_CATALOG.handlers["activity_action_handler"]
        applied_action_ids = []

        def record_registered_application(payload, context):
            applied_action_ids.append(payload.id)
            return activity_handler(payload, context)

        with patch.dict(DOMAIN_CATALOG.handlers,
                        {"activity_action_handler": record_registered_application}), \
                patch("world.services.provider_for", return_value=ChooseTravelProvider()):
            self.assertTrue(resolve_decisions(run)["applied"])
        self.assertEqual(applied_action_ids, [travel.id])
        owner.refresh_from_db()
        travel_activity = owner.activities.get(activity_code=ActivityName.TRAVEL_TO_WATER_SOURCE.value)
        self.assertGreaterEqual(float(owner.thirst), thirst_before)
        self.assertEqual(travel_activity.target_id, source.pk)
        self.assertEqual(travel_activity.stage, ActivityStageName.TRAVEL.value)
        self.assertEqual(travel_activity.duration_seconds, travel.estimated_duration_seconds)

        # Rehydrate the committed intermediate travel state as if the worker had
        # restarted before its next advancement/arrival reconciliation.
        run = Run.objects.get(pk=run.pk)
        owner = Person.objects.get(pk=owner.pk)
        travel_activity = Activity.objects.get(pk=travel_activity.pk)

        class ChooseFirstOptionProvider:
            name = "scripted"

            def choose(self, packet):
                option = packet.options[0]
                return ChoiceAnswer(request_id=packet.request_id, option_id=option.id,
                                    provider=self.name), {"selected_option": option.id}

        advance_result = None
        for _ in range(len(travel.water_route) + 5):
            advance_result = advance_run(run)
            owner.refresh_from_db()
            travel_activity.refresh_from_db()
            if owner.location_id == source.pk and travel_activity.status == Activity.Status.COMPLETE:
                break
            pending = Boundary.objects.filter(run=run).order_by("-sequence").first()
            if pending and pending.status not in (Boundary.Status.APPLIED, Boundary.Status.STALE):
                self.assertFalse(pending.decisions.filter(person=owner).exists())
                with patch("world.services.provider_for", return_value=ChooseFirstOptionProvider()):
                    self.assertTrue(resolve_decisions(run)["applied"])
        owner.refresh_from_db()
        self.assertEqual(owner.location_id, source.pk)
        self.assertGreaterEqual(float(owner.thirst), thirst_before)
        self.assertGreater(advance_result["new_decisions"], 0)
        arrival_boundary = Boundary.objects.filter(run=run).order_by("-sequence").first()
        arrival_request = arrival_boundary.decisions.get(person=owner)
        arrival_packet = DecisionPacket.model_validate(arrival_request.packet)
        self.assertEqual(arrival_packet.decision_envelope.phase.value, "action")
        self.assertEqual(arrival_packet.decision_envelope.active_intention, IntentionName.GET_WATER.value)
        self.assertEqual(arrival_packet.decision_envelope.predecessor_boundary_sequence,
                         travel_boundary_sequence)
        local_drink = next(option for option in arrival_packet.options
                           if isinstance(option, DecisionOption)
                           and option.activity_code == ActivityName.DRINK_WATER.value)
        self.assertIsNone(local_drink.target_location_id)
        self.assertFalse(owner.activities.filter(
            activity_code=ActivityName.DRINK_WATER.value,
            status__in=OPEN_ACTIVITY_STATUSES,
        ).exists())

        class ChooseLocalDrinkProvider:
            name = "scripted"

            def choose(self, packet):
                selected = next(option for option in packet.options
                                if isinstance(option, DecisionOption)
                                and option.activity_code == ActivityName.DRINK_WATER.value)
                return ChoiceAnswer(request_id=packet.request_id, option_id=selected.id,
                                    provider=self.name), {"selected_option": selected.id}

        before_drink = float(owner.thirst)
        with patch("world.services.provider_for", return_value=ChooseLocalDrinkProvider()):
            self.assertTrue(resolve_decisions(run)["applied"])
        owner.refresh_from_db()
        drink = owner.activities.get(
            activity_code=ActivityName.DRINK_WATER.value, status=Activity.Status.RUNNING,
        )
        self.assertEqual(drink.target_id, source.pk)
        self.assertEqual(drink.duration_seconds, 5)
        self.assertEqual(float(owner.thirst), before_drink,
                         "choosing a local drink must not apply the completion effect early")
        self.assertEqual(owner.intention, IntentionName.GET_WATER.value)

        advance_run(run)
        owner.refresh_from_db()
        drink.refresh_from_db()
        self.assertEqual(drink.status, Activity.Status.COMPLETE)
        self.assertLess(float(owner.thirst), before_drink)
        self.assertEqual(owner.intention, "")

    def test_injected_registered_provider_freezes_and_applies_with_empty_legacy_options(self):
        run, owner, source, _departure, _evidence = self._run_with_completed_owner_drink()
        catalog = copy.deepcopy(DOMAIN_CATALOG)
        provider_calls = []
        provider = catalog.handlers["water_source_travel_options"]

        def observed_provider(context, offerings):
            provider_calls.append((context.run_id, context.owner_id))
            return provider(context, offerings)

        catalog.handlers["water_source_travel_options"] = observed_provider
        owner.intention = IntentionName.GET_WATER.value
        owner.save(update_fields=["intention"])

        service_builder_calls = []

        def empty_service_builder(*args, **kwargs):
            service_builder_calls.append(True)
            return []

        with patch("world.services.build_options", side_effect=empty_service_builder), \
                patch("world.rules.build_options", return_value=[]):
            boundary = freeze_decisions(
                run, person_codes=[owner.code], decision_phase_enabled=True,
                domain_catalog=catalog,
            )
        self.assertEqual(service_builder_calls, [True])
        self.assertIsNotNone(boundary, "registered candidates must reach the production freeze path")
        request = boundary.decisions.get(person=owner)
        packet = DecisionPacket.model_validate(request.packet)
        travel = next(option for option in packet.options
                      if isinstance(option, DecisionOption) and option.kind == "travel_to_water")
        self.assertEqual(packet.decision_envelope.phase.value, "action")
        self.assertEqual(packet.decision_envelope.active_intention, IntentionName.GET_WATER.value)
        self.assertEqual(travel.target_location_id, source.code)
        self.assertEqual(provider_calls, [(str(run.pk), owner.code)])

        class ChooseTravelProvider:
            name = "scripted"

            def choose(self, packet):
                selected = next(item for item in packet.options
                                if isinstance(item, DecisionOption)
                                and item.kind == "travel_to_water")
                return ChoiceAnswer(request_id=packet.request_id, option_id=selected.id,
                                    provider=self.name), {"selected_option": selected.id}

        with patch("world.services.provider_for", return_value=ChooseTravelProvider()):
            result = resolve_decisions(run, domain_catalog=catalog)
        self.assertTrue(result["applied"])
        owner.refresh_from_db()
        self.assertTrue(owner.activities.filter(
            activity_code=ActivityName.TRAVEL_TO_WATER_SOURCE.value,
            target=source, status=Activity.Status.RUNNING,
        ).exists())

    def test_phase_action_rollback_retry_and_post_commit_replay_are_single_application(self):
        run, owner, source, _departure, _evidence = self._run_with_completed_owner_drink()
        boundary = freeze_decisions(run, person_codes=[owner.code], decision_phase_enabled=True)
        request = boundary.decisions.get(person=owner)
        packet = DecisionPacket.model_validate(request.packet)
        travel = next(option for option in packet.options
                      if isinstance(option, DecisionOption) and option.kind == "travel_to_water")
        request.answer = {"option_id": travel.id}
        request.status = DecisionRequest.Status.ANSWERED
        request.save(update_fields=["answer", "status"])
        revision_before = run.revision
        original_apply = DomainCatalog.apply
        applied_attempts = []

        def apply_then_fail_once(catalog, action_code, payload, context):
            result = original_apply(catalog, action_code, payload, context)
            applied_attempts.append(payload.id)
            if len(applied_attempts) == 1:
                raise RuntimeError("injected rollback after catalog action writes")
            return result

        with patch.object(DomainCatalog, "apply", apply_then_fail_once):
            with self.assertRaisesRegex(RuntimeError, "injected rollback"):
                _apply_boundary(boundary.pk)
        request.refresh_from_db()
        boundary.refresh_from_db()
        run.refresh_from_db()
        owner.refresh_from_db()
        self.assertEqual(request.status, DecisionRequest.Status.ANSWERED)
        self.assertEqual(boundary.status, Boundary.Status.FROZEN)
        self.assertEqual(run.revision, revision_before)
        self.assertEqual(owner.activities.filter(
            activity_code=ActivityName.TRAVEL_TO_WATER_SOURCE.value,
        ).count(), 0)
        self.assertFalse(run.events.filter(causal_decision=request,
                                           kind="decision_applied").exists())

        self.assertEqual(_apply_boundary(boundary.pk), 1)
        request.refresh_from_db()
        boundary.refresh_from_db()
        run.refresh_from_db()
        self.assertEqual(request.status, DecisionRequest.Status.APPLIED)
        self.assertEqual(boundary.status, Boundary.Status.APPLIED)
        self.assertEqual(run.activities.filter(
            person=owner, activity_code=ActivityName.TRAVEL_TO_WATER_SOURCE.value,
            target=source,
        ).count(), 1)
        self.assertEqual(run.events.filter(causal_decision=request,
                                           kind="decision_applied").count(), 1)
        with self.assertRaises(DecisionError) as replay:
            _apply_boundary(boundary.pk)
        self.assertEqual(replay.exception.code, "already_applied")
        self.assertEqual(run.activities.filter(
            person=owner, activity_code=ActivityName.TRAVEL_TO_WATER_SOURCE.value,
            target=source,
        ).count(), 1)

    def test_frozen_water_route_change_is_rejected_before_activity_or_effect(self):
        run, owner, _source, _departure, _evidence = self._run_with_completed_owner_drink()
        boundary = freeze_decisions(run, person_codes=[owner.code], decision_phase_enabled=True)
        request = boundary.decisions.get(person=owner)
        packet = DecisionPacket.model_validate(request.packet)
        travel = next(option for option in packet.options
                      if isinstance(option, DecisionOption) and option.kind == "travel_to_water")
        first_leg = travel.water_route[0]
        edge = Connection.objects.get(
            run=run, origin__code=first_leg.origin_location_id,
            destination__code=first_leg.destination_location_id,
        )
        edge.travel_seconds += 1
        edge.save(update_fields=["travel_seconds"])
        request.answer = {"option_id": travel.id}
        request.status = DecisionRequest.Status.ANSWERED
        request.save(update_fields=["answer", "status"])
        thirst_before = owner.thirst
        event_count_before = run.events.count()

        with self.assertRaises(DecisionError) as stale:
            _apply_boundary(boundary.pk)

        self.assertEqual(stale.exception.code, "stale_water_route")
        owner.refresh_from_db()
        self.assertEqual(float(owner.thirst), float(thirst_before))
        self.assertEqual(owner.activities.filter(
            activity_code=ActivityName.TRAVEL_TO_WATER_SOURCE.value,
        ).count(), 0)
        self.assertEqual(run.events.count(), event_count_before)

    def test_frozen_water_offering_removal_is_rejected_before_activity_or_effect(self):
        run, owner, source, _departure, _evidence = self._run_with_completed_owner_drink()
        boundary = freeze_decisions(run, person_codes=[owner.code], decision_phase_enabled=True)
        request = boundary.decisions.get(person=owner)
        packet = DecisionPacket.model_validate(request.packet)
        travel = next(option for option in packet.options
                      if isinstance(option, DecisionOption) and option.kind == "travel_to_water")
        source.activities = [code for code in source.activities if code != ActivityName.DRINK_WATER.value]
        source.save(update_fields=["activities"])
        request.answer = {"option_id": travel.id}
        request.status = DecisionRequest.Status.ANSWERED
        request.save(update_fields=["answer", "status"])
        thirst_before = owner.thirst
        event_count_before = run.events.count()

        with self.assertRaises(DecisionError) as stale:
            _apply_boundary(boundary.pk)

        self.assertEqual(stale.exception.code, "stale_water_source")
        owner.refresh_from_db()
        self.assertEqual(float(owner.thirst), float(thirst_before))
        self.assertFalse(owner.activities.filter(
            activity_code=ActivityName.TRAVEL_TO_WATER_SOURCE.value,
        ).exists())
        self.assertEqual(run.events.count(), event_count_before)

    def test_frozen_water_access_change_is_rejected_before_activity_or_effect(self):
        run, owner, source, _departure, _evidence = self._run_with_completed_owner_drink()
        boundary = freeze_decisions(run, person_codes=[owner.code], decision_phase_enabled=True)
        request = boundary.decisions.get(person=owner)
        packet = DecisionPacket.model_validate(request.packet)
        travel = next(option for option in packet.options
                      if isinstance(option, DecisionOption) and option.kind == "travel_to_water")
        source.access_roles = [role for role in source.access_roles if role != owner.role]
        source.save(update_fields=["access_roles"])
        request.answer = {"option_id": travel.id}
        request.status = DecisionRequest.Status.ANSWERED
        request.save(update_fields=["answer", "status"])
        thirst_before = owner.thirst
        event_count_before = run.events.count()

        with self.assertRaises(DecisionError) as stale:
            _apply_boundary(boundary.pk)

        self.assertEqual(stale.exception.code, "stale_water_source")
        owner.refresh_from_db()
        self.assertEqual(float(owner.thirst), float(thirst_before))
        self.assertFalse(owner.activities.filter(
            activity_code=ActivityName.TRAVEL_TO_WATER_SOURCE.value,
        ).exists())
        self.assertEqual(run.events.count(), event_count_before)

    def test_ratio_run_water_source_comes_from_that_runs_persisted_topology(self):
        roster = [StaffRosterEntry(
            code=item.code, job_code=item.job_code,
            schedule_code=item.schedule_code, supervisor_code=item.supervisor_code,
        ) for item in staff_roster_for_scenario(STORM_HOTEL_SCENARIO)]
        ratio_run = create_storm_hotel_run(
            person_count=None, seed=202612157, provider="scripted",
            scenario=RATIO_STAFFED_HOTEL_SCENARIO, staff_roster=roster,
        )
        run, owner, source, _departure, _evidence = self._run_with_completed_owner_drink(
            run=ratio_run,
        )
        boundary = freeze_decisions(run, person_codes=[owner.code], decision_phase_enabled=True)
        packet = DecisionPacket.model_validate(boundary.decisions.get(person=owner).packet)
        travel = next(option for option in packet.options
                      if isinstance(option, DecisionOption) and option.kind == "travel_to_water")
        self.assertEqual(travel.target_location_id, source.code)
        self.assertEqual(travel.water_route[-1].destination_location_id, source.code)

    def test_active_intention_without_feasible_actions_is_abandoned(self):
        run, owner, _source, _departure, _evidence = self._run_with_completed_owner_drink()
        owner.intention = IntentionName.GET_WATER.value
        owner.thirst = owner.hunger = owner.fatigue = owner.recreation = owner.perceived_danger = 0
        owner.save(update_fields=["intention", "thirst", "hunger", "fatigue", "recreation",
                                  "perceived_danger"])
        revision = run.revision

        boundary = freeze_decisions(run, person_codes=[owner.code], decision_phase_enabled=True)

        owner.refresh_from_db()
        run.refresh_from_db()
        self.assertIsNone(boundary)
        self.assertEqual(owner.intention, "")
        self.assertGreater(run.revision, revision)
        abandoned = run.events.get(kind="intention_abandoned",
                                   actors__contains=[owner.code])
        self.assertEqual(abandoned.payload, {
            "intention_code": IntentionName.GET_WATER.value,
            "reason": "no_feasible_action",
        })

    def test_foreign_completed_drink_evidence_does_not_create_a_water_action(self):
        run, owner, _source, _departure, _evidence = self._run_with_completed_owner_drink(
            owner_is_source=False,
        )
        boundary = freeze_decisions(
            run, person_codes=[owner.code], decision_phase_enabled=True,
        )
        self.assertIsNotNone(boundary)
        owner.refresh_from_db()
        request = boundary.decisions.get(person=owner)
        packet = DecisionPacket.model_validate(request.packet)
        self.assertFalse(any(
            isinstance(option, DecisionOption) and option.kind == "travel_to_water"
            for option in packet.options
        ))
        self.assertFalse(any(
            isinstance(option, IntentionChoiceOption)
            and option.intention_code == IntentionName.GET_WATER
            for option in packet.options
        ))
        self.assertFalse(owner.activities.filter(
            activity_code=ActivityName.TRAVEL_TO_WATER_SOURCE.value,
        ).exists())

    def test_multiple_known_sources_still_create_one_water_intention_candidate(self):
        run, owner, source, _departure, _evidence = self._run_with_completed_owner_drink(
            multiple_sources=True,
        )
        owner.intention = ""
        owner.hunger = 0.8
        owner.recreation = 0.8
        owner.save(update_fields=["intention", "hunger", "recreation"])
        boundary = freeze_decisions(
            run, person_codes=[owner.code], decision_phase_enabled=True,
        )
        self.assertIsNotNone(boundary)
        packet = DecisionPacket.model_validate(boundary.decisions.get(person=owner).packet)
        water_intentions = [option for option in packet.options
                            if isinstance(option, IntentionChoiceOption)
                            and option.intention_code == IntentionName.GET_WATER]
        self.assertEqual(len(water_intentions), 1)
        water_travel_ids = [option_id for option_id in water_intentions[0].feasible_action_ids
                            if option_id.startswith("travel-to-water:")]
        self.assertEqual(len(water_travel_ids), 2)


class RestaurantPassageReplayTests(TestCase):
    def test_rebuild_replay_suppresses_only_already_persisted_crossing_attempts(self):
        run = Run.objects.create()
        persisted_key = "activity-1:0:lobby:restaurant"
        fresh_key = "activity-2:0:lobby:restaurant"
        WorldEvent.objects.create(
            run=run, sequence=1, simulation_time=64_800,
            kind=NoticeEventName.PASSAGE_ATTEMPTED.value,
            payload={"attempt_key": persisted_key},
        )
        result = {"events": [
            {"kind": NoticeEventName.PASSAGE_ATTEMPTED.value, "attempt_key": persisted_key},
            {"kind": NoticeEventName.PASSAGE_ATTEMPTED.value, "attempt_key": fresh_key},
        ]}

        _suppress_persisted_restaurant_passage_replays(run, result)

        self.assertTrue(result["events"][0]["_skip_persist"])
        self.assertNotIn("_skip_persist", result["events"][1])


class RunRuntimeRevisionReconciliationTests(TestCase):
    def test_revision_only_decision_derivation_invalidates_warm_runtime(self):
        run = create_run(person_count=12, seed=202612171, provider="scripted")
        resolve_decisions(run)
        runtime = create_run_runtime(run)

        def freeze_with_revision_only_update(current_run, **kwargs):
            authoritative_run = Run.objects.get(pk=current_run.pk)
            authoritative_run.revision += 2
            authoritative_run.save(update_fields=["revision"])
            return None

        with patch("world.services._selected_intentions_requiring_action", return_value={}):
            with patch("world.services.freeze_decisions",
                       side_effect=freeze_with_revision_only_update):
                result = advance_run(run, runtime=runtime)

        self.assertFalse(result.get("no_future_work", False))
        persisted_revision = Run.objects.get(pk=run.pk).revision
        self.assertNotEqual(runtime.revision, persisted_revision)
        self.assertTrue(runtime.invalidated)

import asyncio
from datetime import timedelta
from unittest.mock import Mock, patch

from django.db.models import Max
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from world.codex import (ActivityEventName, ActivityFailureReason, ActivityKindName, ActivityName,
                         ActivityStageName, ChoiceAnswer, MealBatchStatusName, MealRequestStatusName, MealWindowName,
                         DecisionOption, DecisionPacket, PressureDeferralOption, StaffDutyStateName,
                         StaffJobName, StaffScheduleName,
                         RoomVisitAccessActionName, RoomVisitAccessOption, RoomVisitEventName,
                         RoomVisitResponseActionName, RoomVisitResponseOption,
                         StaffWorkActionName, StaffWorkName, StaffTaskOfferConflictName,
                         StaffScheduleEventName, StaffWorkEventName, StaffWorkOption,
                         StaffWorkStatusName,
                         STAFF_WORK_DEFINITIONS)
from world.decision import DecisionError, ScriptedProvider, SystemOneWithJevFallback
from world.engine import advance_to_next_boundary
from world.knowledge import (ActivityExperienceOutcome, EvidenceKind, EvidencePredicate,
                             RoomVisitExperienceOutcome)
from world.models import (Activity, Boundary, Connection, DecisionRequest, Evidence, Location, MealBatch,
                          MealRequest, Person, RoomVisitRequest, RoomVisitResponse, Run, StaffTask,
                          StaffTaskResponse, WorldEvent)
from world.provider_catalog import ProviderAttemptOutcome
from world.services import (_apply_boundary, _snapshot, advance_run, create_run,
                             create_room_visit_request, freeze_decisions, resolve_decisions,
                             DECISION_CLAIM_LEASE,
                             route_between, serialize_person, _adjacency,
                             _record_activity_experiences, _resolve_one, _validate_staff_task_scope)
from world.scenario import create_storm_hotel_run
from world.scenario_contract import LIVE_START, ROOM_VISIT_RESPONSE_WINDOW_SECONDS, SECONDS_PER_DAY


class MealServicePersistenceTests(TestCase):
    def setUp(self):
        self.run = create_storm_hotel_run(person_count=12, seed=202612110, provider="scripted")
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

    def test_selected_meal_keeps_its_window_on_the_travelling_activity(self):
        run = create_storm_hotel_run(person_count=12, seed=202612111, provider="scripted")
        person = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        person.hunger = 0.9
        person.thirst = person.fatigue = person.recreation = person.perceived_danger = 0
        person.known_location_codes = list(dict.fromkeys([*person.known_location_codes, "restaurant"]))
        person.save(update_fields=["hunger", "thirst", "fatigue", "recreation", "perceived_danger",
                                   "known_location_codes"])
        boundary = freeze_decisions(run, person_codes=[person.code])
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
            (MealRequestStatusName.PREPARING.value, None, None),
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

    def test_one_production_batch_owns_one_cook_task(self):
        task = self.run.staff_tasks.filter(template_code=StaffWorkName.KITCHEN_PREPARATION.value).first()
        if task is None:
            self.fail("scenario should define cook preparation work")
        MealBatch.objects.create(
            run=self.run, code="dinner-batch-001", service_location=self.location,
            sequence=1, status=MealBatchStatusName.AVAILABLE.value, created_at=self.run.simulation_time,
            task=task, causal_event=self.event,
        )

        with self.assertRaises(IntegrityError), transaction.atomic():
            MealBatch.objects.create(
                run=self.run, code="dinner-batch-002", service_location=self.location,
                sequence=2, status=MealBatchStatusName.AVAILABLE.value, created_at=self.run.simulation_time,
                task=task, causal_event=self.event,
            )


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


class BoundaryRecoveryTests(TestCase):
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
        boundary = freeze_decisions(run, person_codes=[person.code])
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
        task = run.staff_tasks.filter(template_code=StaffWorkName.KITCHEN_PREPARATION.value).first()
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
        task = run.staff_tasks.filter(template_code=StaffWorkName.KITCHEN_PREPARATION.value).first()
        task.status = StaffTask.Status.CLAIMED
        task.owner = staff
        task.save(update_fields=["status", "owner"])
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
        location = run.locations.get(code="restaurant")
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
        )
        holder = Activity.objects.create(
            run=run, person=holder_person, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code="eat", status=Activity.Status.RUNNING, origin=location,
            target=location, route=[], route_index=0, stage=ActivityStageName.SERVICE.value,
            created_sequence=901, resource_requested_at=holder_requested_at,
            started_at=run.simulation_time - 24, due_at=run.simulation_time + 4,
            duration_seconds=10, remaining_seconds=4, open_token=holder_person.code,
        )

        snapshot = _snapshot(run)
        snapshot_activities = {item["id"]: item for item in snapshot["activities"]}
        self.assertEqual(snapshot_activities[waiter.pk]["resource_requested_at"], waiter_requested_at)
        self.assertEqual(snapshot_activities[holder.pk]["resource_requested_at"], holder_requested_at)

        engine_results = []

        def capture_boundary(snapshot):
            result = advance_to_next_boundary(snapshot)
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


class PersonalActivityExperienceTests(TestCase):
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

        def advance_with_interruption(state):
            state["interruptions"] = [{
                "time": state["simulation_time"] + 5,
                "sequence": 1,
                "person_id": owner.code,
                "reason": "private_interrupt_reason",
            }]
            return advance(state)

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
        task = run.staff_tasks.filter(
            template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
        ).order_by("code").first()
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
        housekeeper_activity = Activity.objects.create(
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


class StaffWorkOpportunityTests(TestCase):
    def _expired_room_visit(self, *, guest_remains_in_room, partial_response=False):
        run = create_storm_hotel_run(person_count=20, seed=20261239, provider="scripted")
        housekeeper = run.people.get(job_code="housekeeper")
        guests = list(run.people.filter(role=Person.Role.GUEST).order_by("code")[:2 if partial_response else 1])
        guest = guests[0]
        task = run.staff_tasks.filter(template_code=StaffWorkName.GUEST_ROOM_CLEANING.value).order_by("code").first()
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
        advance_run(run)
        run.refresh_from_db()
        visit.refresh_from_db()
        task.refresh_from_db()
        activity.refresh_from_db()
        boundary = run.boundaries.order_by("-sequence").first()
        decision = boundary.decisions.get(person=housekeeper)
        packet = DecisionPacket.model_validate(decision.packet)
        return run, housekeeper, guest, task, activity, visit, boundary, decision, packet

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
        run = create_run(person_count=12, seed=20261217, provider="scripted")
        boundary = run.boundaries.get(sequence=1)
        kitchen_tasks = run.staff_tasks.filter(template_code=StaffWorkName.KITCHEN_PREPARATION.value)
        initial_task = kitchen_tasks.get(status=StaffTask.Status.AVAILABLE)
        future_tasks = list(kitchen_tasks.filter(status=StaffTask.Status.SCHEDULED).order_by("available_at"))

        self.assertEqual(kitchen_tasks.count(), 7)
        self.assertEqual(initial_task.available_at, run.simulation_time)
        self.assertTrue(future_tasks)
        packets = {request.person.code: DecisionPacket.model_validate(request.packet)
                   for request in boundary.decisions.select_related("person")}
        cook_packet = packets["staff-cook-3"]
        self.assertNotIn("staff-cook-4", cook_packet.model_dump_json())
        self.assertTrue(any(isinstance(option, StaffWorkOption)
                            and option.action == StaffWorkActionName.ACCEPT
                            for option in cook_packet.options))
        for code, typed in packets.items():
            if code.startswith("staff-") and not code.startswith("staff-cook-"):
                self.assertFalse(any(isinstance(option, StaffWorkOption) for option in typed.options))

        replay = create_run(person_count=12, seed=20261217, provider="scripted")
        self.assertEqual(list(kitchen_tasks.values_list("code", "available_at", "expires_at")),
                         list(replay.staff_tasks.filter(template_code=StaffWorkName.KITCHEN_PREPARATION.value)
                              .values_list("code", "available_at", "expires_at")))

    def test_housekeeping_round_creates_one_deterministic_task_per_guest_room(self):
        run = create_run(person_count=20, seed=20261230, provider="scripted")
        rooms = set(Location.objects.filter(run=run, code__startswith="room-")
                    .values_list("code", flat=True))
        tasks = list(run.staff_tasks.filter(template_code=StaffWorkName.GUEST_ROOM_CLEANING.value)
                     .values_list("code", "target__code", "available_at", "expires_at"))

        self.assertEqual({target for _, target, _, _ in tasks}, rooms)
        self.assertEqual(len(tasks), len(rooms))
        self.assertEqual({available_at for _, _, available_at, _ in tasks}, {LIVE_START + 15 * 60 * 60})
        self.assertTrue(all(code.startswith(f"{StaffWorkName.GUEST_ROOM_CLEANING.value}:room-")
                            for code, _, _, _ in tasks))

        replay = create_run(person_count=20, seed=20261230, provider="scripted")
        self.assertEqual(tasks, list(replay.staff_tasks.filter(
            template_code=StaffWorkName.GUEST_ROOM_CLEANING.value)
                                     .values_list("code", "target__code", "available_at", "expires_at")))

    def test_simpy_room_arrival_freezes_only_the_present_guests_before_cleaning(self):
        run = create_storm_hotel_run(person_count=20, seed=20261232, provider="scripted")
        housekeeper = run.people.get(job_code="housekeeper")
        guest = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        task = run.staff_tasks.filter(template_code=StaffWorkName.GUEST_ROOM_CLEANING.value).order_by("code").first()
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

    def test_empty_room_at_arrival_starts_timed_cleaning_without_a_visit_request(self):
        run = create_storm_hotel_run(person_count=20, seed=20261243, provider="scripted")
        housekeeper = run.people.get(job_code="housekeeper")
        task = run.staff_tasks.filter(
            template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
        ).order_by("code").first()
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
        task = run.staff_tasks.filter(template_code=StaffWorkName.GUEST_ROOM_CLEANING.value).order_by("code").first()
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
        self.assertFalse(Evidence.objects.filter(owner=activity.person, subject_code=task.target.code,
                                                 predicate="occupancy").exists())

    def test_all_room_occupants_allow_then_cleaning_completes_once(self):
        run = create_storm_hotel_run(person_count=20, seed=20261241, provider="scripted")
        run.people.update(hunger=0, thirst=0, fatigue=0, recreation=0, perceived_danger=0)
        housekeeper = run.people.get(job_code="housekeeper")
        guest = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        task = run.staff_tasks.filter(
            template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
        ).order_by("code").first()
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
        boundary = freeze_decisions(run, person_codes=[guest.code])
        decision = boundary.decisions.get(person=guest)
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
        self.assertEqual(activity.status, Activity.Status.RUNNING)
        self.assertEqual(activity.stage, ActivityStageName.SERVICE.value)
        started_at = run.simulation_time

        result = advance_run(run)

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
        task = run.staff_tasks.filter(
            template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
        ).order_by("code").first()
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
        boundary = freeze_decisions(run, person_codes=[guest.code])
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
        task = run.staff_tasks.filter(
            template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
        ).order_by("code").first()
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
        boundary = freeze_decisions(run, person_codes=[guest.code for guest in guests])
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
        task = run.staff_tasks.filter(template_code=StaffWorkName.GUEST_ROOM_CLEANING.value).order_by("code").first()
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

        boundary = freeze_decisions(run, person_codes=[guest.code for guest in guests])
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
        task = run.staff_tasks.filter(
            template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
        ).order_by("code").first()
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
        boundary = freeze_decisions(run, person_codes=[guest.code for guest in guests])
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
        run = create_run(person_count=12, seed=20261220, provider="scripted")
        other_run = create_run(person_count=12, seed=20261221, provider="scripted")
        task = run.staff_tasks.get(status=StaffTask.Status.AVAILABLE)
        person = other_run.people.get(code="staff-cook-1")

        with self.assertRaisesRegex(DecisionError, "must remain within one run and hotel"):
            _validate_staff_task_scope(run, person, task)

    def test_paused_owner_cannot_claim_another_task_even_from_a_stale_packet(self):
        run = create_storm_hotel_run(person_count=12, seed=20261226, provider="scripted")
        run.simulation_time = 18 * 3_600 - 1
        run.save(update_fields=["simulation_time"])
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
        boundary = freeze_decisions(run, person_codes=[person.code])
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
        person = run.people.get(code="staff-cook-1")
        person.hunger = 0.9
        person.save(update_fields=["hunger"])
        task = run.staff_tasks.get(status=StaffTask.Status.AVAILABLE)
        task.available_at = run.simulation_time
        task.save(update_fields=["available_at"])
        boundary = freeze_decisions(run, person_codes=[person.code])
        request = boundary.decisions.get(person=person)
        packet = request.packet
        packet["staff_work_definitions"][task.template_code] = \
            STAFF_WORK_DEFINITIONS[StaffWorkName(task.template_code)].model_dump(mode="json")
        stale_accept = StaffWorkOption(
            id=f"task:{task.code}:accept", kind="task", action=StaffWorkActionName.ACCEPT,
            task_id=task.code, task_code=StaffWorkName(task.template_code),
            task_status=StaffTask.Status.AVAILABLE, owner_person_id=None,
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
        run = create_run(person_count=12, seed=20261222, provider="scripted")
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
        run = create_run(person_count=12, seed=20261223, provider="scripted")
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

        boundary = freeze_decisions(run, person_codes=[task.owner.code])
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

    def test_releasing_paused_work_respects_personal_review_times_before_reoffering(self):
        run = create_storm_hotel_run(person_count=12, seed=20261225, provider="scripted")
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
        first_boundary = freeze_decisions(run, person_codes=["staff-cook-3"])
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

        boundary = freeze_decisions(run, person_codes=[owner.code])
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
                         run.simulation_time + 3_600)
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

    def test_simultaneous_acceptance_has_one_owner_and_reopens_the_losing_choice(self):
        run = create_run(person_count=12, seed=20261218, provider="scripted")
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
        run = create_run(person_count=12, seed=20261219, provider="scripted")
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
        self.assertIn("does not create meal inventory", completion.payload["outcome"])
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
        freeze_decisions(run, person_codes=[person.code])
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

        boundary = freeze_decisions(run, person_codes=[person.code])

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

    def test_same_time_pressure_events_freeze_one_decision_per_eligible_person(self):
        run = create_run(person_count=12, seed=20261209, provider="scripted")
        resolve_decisions(run)
        due_people = list(Person.objects.filter(run=run, role=Person.Role.GUEST).order_by("id")[:2])
        due_codes = [person.code for person in due_people]

        def reach_thresholds_together(snapshot):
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

        def complete_boundary(snapshot):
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

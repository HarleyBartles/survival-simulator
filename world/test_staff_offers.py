import json
from unittest.mock import patch

import httpx
from asgiref.sync import async_to_sync
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from world.codex import (PREVIOUS_CONTRACT_VERSION, STAFF_WORK_DEFINITIONS, ActivityEventName,
                         ActivityKindName, ActivityName,
                         DecisionEventName,
                         ActivityStageName, DecisionPacket, MealRequestStatusName, MealServiceEventName,
                         MealWindowName, StaffTaskOfferActionName,
                         StaffTaskOfferConflictName,
                         StaffTaskOfferExpiryOutcomeName, StaffWorkActionName, StaffWorkEventName,
                         StaffWorkCommitmentName, StaffWorkName)
from world.decision import MAX_JEV_REQUEST_BYTES, DecisionError, JevProvider
from world.models import Activity, Boundary, DecisionRequest, MealPreparation, MealRequest, Person, StaffTask, WorldEvent
from world.scenario import create_storm_hotel_run
from world.services import _apply_boundary, _ensure_meal_work, advance_run
from world.test_staff_fixtures import (add_kitchen_work_fixture,
                                       LegacyJointChoiceServiceTests,
                                       freeze_legacy_decisions as freeze_decisions)


def _set_fixture_time(run, simulation_time):
    """Keep backdated pre-start fixtures from claiming covered history."""
    update_fields = ["simulation_time"]
    if (run.history_contract_version is not None
            and run.history_coverage_from is not None
            and simulation_time < run.history_coverage_from):
        run.history_contract_version = None
        run.history_coverage_from = None
        run.history_coverage_through = None
        run.history_coverage_through_sequence = None
        update_fields.extend([
            "history_contract_version", "history_coverage_from",
            "history_coverage_through", "history_coverage_through_sequence",
        ])
    run.simulation_time = simulation_time
    run.save(update_fields=update_fields)


def httpx_transport(handler):
    def send(request):
        status, payload = handler(str(request.url), json.loads(request.content), request.headers, 30)
        return httpx.Response(status, json=payload) if payload is not None else httpx.Response(status)

    return httpx.MockTransport(send)


class StaffTaskOfferConstraintTests(TestCase):
    def setUp(self):
        self.run = create_storm_hotel_run(person_count=12, seed=20261210, provider="scripted")
        self.task = add_kitchen_work_fixture(self.run)
        self.supervisor = self.run.people.get(code="staff-head-chef")
        self.recipient = self.run.people.get(code="staff-cook-1")

    def test_complete_offer_reservation_is_persistable_without_changing_ownership(self):
        self.task.status = StaffTask.Status.OFFERED
        self.task.offered_by = self.supervisor
        self.task.offered_to = self.recipient
        self.task.offer_expires_at = self.run.simulation_time + 900
        self.task.save(update_fields=["status", "offered_by", "offered_to", "offer_expires_at"])

        self.task.refresh_from_db()
        self.assertEqual(self.task.status, StaffTask.Status.OFFERED)
        self.assertIsNone(self.task.owner_id)
        self.assertEqual(self.task.offered_by_id, self.supervisor.pk)
        self.assertEqual(self.task.offered_to_id, self.recipient.pk)
        self.assertEqual(self.task.offer_expires_at, self.run.simulation_time + 900)

    def test_database_rejects_an_offer_without_its_recipient_and_expiry(self):
        self.task.status = StaffTask.Status.OFFERED
        self.task.offered_by = self.supervisor

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self.task.save(update_fields=["status", "offered_by"])

    def test_database_rejects_offer_fields_on_an_available_task(self):
        self.task.offered_by = self.supervisor

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self.task.save(update_fields=["offered_by"])


class StaffTaskOfferPacketTests(LegacyJointChoiceServiceTests, TestCase):
    def setUp(self):
        super().setUp()
        self.run = create_storm_hotel_run(person_count=20, seed=20261211, provider="scripted")
        _set_fixture_time(self.run, 17 * 3_600)
        add_kitchen_work_fixture(self.run)
        self.run.staff_tasks.filter(status=StaffTask.Status.AVAILABLE).update(
            available_at=self.run.simulation_time,
        )
        Person.objects.filter(run=self.run).update(
            hunger=0, thirst=0, fatigue=0, recreation=0, perceived_danger=0,
        )

    def test_head_chef_packet_has_due_task_and_direct_report_identity_only(self):
        boundary = freeze_decisions(self.run, person_codes=["staff-head-chef"])
        packet = boundary.decisions.get(person__code="staff-head-chef").packet

        self.assertEqual(packet["direct_reports"], [
            {"id": f"staff-cook-{index}", "name": self.run.people.get(code=f"staff-cook-{index}").name,
             "job_code": "cook"}
            for index in range(1, 3)
        ])
        offers = [option for option in packet["options"] if option["kind"] == "staff_task_offer"]
        self.assertEqual(len(offers), 2)
        self.assertEqual({option["target_person_id"] for option in offers},
                         {f"staff-cook-{index}" for index in range(1, 3)})
        self.assertEqual(packet["person"]["staff_profile"]["schedule_code"], "day_head_chef")
        self.assertEqual(packet["person"]["staff_profile"]["duty_state"], "on_shift")
        self.assertEqual(packet["person"]["staff_profile"]["remaining_shift_seconds"], 3_600)
        self.assertEqual(set(packet["direct_reports"][0]), {"id", "name", "job_code"})
        self.assertNotIn("location", packet["direct_reports"][0])
        self.assertNotIn("needs", packet["direct_reports"][0])
        self.assertNotIn("conditions", packet["direct_reports"][0])

    def test_supervisor_offer_duration_does_not_expose_report_route_length(self):
        runs = [create_storm_hotel_run(person_count=20, seed=20261276, provider="scripted")
                for _ in range(2)]
        packets = []
        for index, run in enumerate(runs):
            _set_fixture_time(run, 17 * 3_600)
            add_kitchen_work_fixture(run)
            run.staff_tasks.filter(status=StaffTask.Status.AVAILABLE).update(
                available_at=run.simulation_time,
            )
            Person.objects.filter(run=run).update(
                hunger=0, thirst=0, fatigue=0, recreation=0, perceived_danger=0,
            )
            if index == 1:
                cook = run.people.get(code="staff-cook-1")
                cook.location = run.locations.get(code="staff-room")
                cook.save(update_fields=["location"])
            boundary = freeze_decisions(run, person_codes=["staff-head-chef"])
            packets.append(boundary.decisions.get(person__code="staff-head-chef").packet)

        offers = [[option for option in packet["options"]
                   if option["kind"] == "staff_task_offer"
                   and option["target_person_id"] == "staff-cook-1"] for packet in packets]

        self.assertEqual(len(offers[0]), 1)
        self.assertEqual(len(offers[1]), 1)
        self.assertEqual(offers[0][0]["estimated_duration_seconds"],
                         offers[1][0]["estimated_duration_seconds"])

    def test_manager_with_no_due_task_keeps_personal_choices_without_task_offers(self):
        manager = self.run.people.get(code="staff-manager")
        manager.recreation = 0.9
        manager.save(update_fields=["recreation"])

        boundary = freeze_decisions(self.run, person_codes=[manager.code])
        packet = boundary.decisions.get(person=manager).packet

        self.assertTrue(any(option["kind"] in {"eat", "go_to_activity"} for option in packet["options"]))
        self.assertFalse(any(option["kind"] == "staff_task_offer" for option in packet["options"]))
        self.assertEqual(packet["direct_reports"], [])

    def test_manager_packet_only_names_reports_eligible_for_offered_room_tasks(self):
        run = create_storm_hotel_run(person_count=100, seed=20261219, provider="scripted")
        _set_fixture_time(run, 17 * 3_600)
        manager = run.people.get(code="staff-manager")
        manager.hunger = 0.9
        manager.save(update_fields=["hunger"])
        room_tasks = list(run.staff_tasks.filter(
            template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
        ).order_by("code"))
        for index, room in enumerate(run.locations.filter(party_code__gt="").order_by("code")[:2], start=1):
            room_tasks.append(StaffTask.objects.create(
                run=run, code=f"fixture:room-offer:{index}",
                template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
                status=StaffTask.Status.AVAILABLE, target=room,
                available_at=run.simulation_time, expires_at=run.simulation_time + 3_600,
            ))
        self.assertGreater(len(room_tasks), 1)
        for task in room_tasks:
            task.status = StaffTask.Status.AVAILABLE
            task.available_at = run.simulation_time
            task.save(update_fields=["status", "available_at"])

        boundary = freeze_decisions(run, person_codes=[manager.code])
        packet = boundary.decisions.get(person=manager).packet
        offers = [option for option in packet["options"] if option["kind"] == "staff_task_offer"]

        housekeeper = run.people.get(job_code="housekeeper")
        self.assertEqual({report["id"] for report in packet["direct_reports"]}, {housekeeper.code})
        self.assertEqual({option["target_person_id"] for option in offers}, {housekeeper.code})
        self.assertEqual(len(offers), 1)
        self.assertIsNone(offers[0]["task_id"])
        self.assertEqual(offers[0]["candidate_task_ids"],
                         sorted(task.code for task in room_tasks))
        self.assertIsNone(offers[0]["target_location_id"])
        self.assertIsNone(offers[0]["target_location_name"])

        typed = DecisionPacket.model_validate(packet)
        captured = []

        def transport(endpoint, body, headers, timeout):
            captured.append(body)
            criteria = body["questions"][typed.request_id]["criteria"]
            option_ids = list(criteria)
            choice = option_ids[0]
            return 200, {"model": "jev-prototype", "usage": {}, "answers": {
                typed.request_id: {"type": "choice", "choice": choice,
                                  "probabilities": {option_id: float(option_id == choice)
                                                    for option_id in option_ids}}
            }}

        async_to_sync(JevProvider(
            route="typesafe", api_key="test-key", transport=httpx_transport(transport),
        ).choose)(typed)

        criteria = captured[0]["questions"][typed.request_id]["criteria"]
        offer_criteria = {option["id"]: criteria[option["id"]] for option in offers}
        criterion = offer_criteria[offers[0]["id"]]
        self.assertIn("room-cleaning tasks", criterion)
        self.assertIn(housekeeper.name, criterion)
        self.assertNotIn(room_tasks[0].code, criterion)
        self.assertNotIn(room_tasks[0].target.name, criterion)
        request_bytes = len(json.dumps(captured[0], separators=(",", ":"),
                                       ensure_ascii=False).encode("utf-8"))
        self.assertLessEqual(request_bytes, MAX_JEV_REQUEST_BYTES)

    def test_scheduled_housekeeping_work_wakes_manager_and_housekeeper_together(self):
        Person.objects.filter(run=self.run).update(
            hunger=0, thirst=0, fatigue=0, recreation=0, perceived_danger=0,
        )
        task = StaffTask.objects.create(
            run=self.run, code="fixture:scheduled-housekeeping",
            template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status=StaffTask.Status.SCHEDULED,
            target=self.run.locations.filter(party_code__gt="").order_by("code").first(),
            available_at=self.run.simulation_time + 60,
            expires_at=self.run.simulation_time + 86_460,
        )

        result = advance_run(self.run)

        self.assertEqual(result["simulation_time"], self.run.simulation_time + 60)
        boundary = self.run.boundaries.order_by("sequence").last()
        decisions = {item.person.code: item for item in boundary.decisions.select_related("person")}
        manager = self.run.people.get(code="staff-manager")
        housekeeper = self.run.people.get(job_code="housekeeper")
        self.assertEqual(set(decisions), {manager.code, housekeeper.code})
        availability = self.run.events.get(
            kind=StaffWorkEventName.AVAILABLE.value,
            payload__task_id=task.code,
        )
        self.assertIn(manager.code, availability.actors)
        self.assertIn(housekeeper.code, availability.actors)
        manager_options = decisions[manager.code].packet["options"]
        self.assertTrue(any(option["kind"] == "staff_task_offer"
                            and task.code in option.get("candidate_task_ids", [])
                            for option in manager_options))
        housekeeper_options = [option for option in decisions[housekeeper.code].packet["options"]
                               if option.get("kind") == "task"
                               and option.get("task_code") == StaffWorkName.GUEST_ROOM_CLEANING.value]
        self.assertEqual(len(housekeeper_options), 1)
        self.assertIsNone(housekeeper_options[0]["task_id"])
        self.assertEqual(housekeeper_options[0]["candidate_task_ids"], [task.code])

    def test_non_supervisor_gets_ordinary_task_choice_without_roster_context(self):
        cook = self.run.people.get(code="staff-cook-1")

        boundary = freeze_decisions(self.run, person_codes=[cook.code])
        packet = boundary.decisions.get(person=cook).packet

        self.assertEqual(packet["direct_reports"], [])
        self.assertFalse(any(option["kind"] == "staff_task_offer" for option in packet["options"]))
        self.assertTrue(any(option.get("kind") == "task" for option in packet["options"]))

    def test_busy_recipient_is_not_interrupted_for_an_offer_and_sees_it_when_idle(self):
        task = self.run.staff_tasks.get(code="kitchen_preparation:001")
        chef = self.run.people.get(code="staff-head-chef")
        cook = self.run.people.get(code="staff-cook-1")
        task.status = StaffTask.Status.OFFERED
        task.offered_by = chef
        task.offered_to = cook
        task.offer_expires_at = self.run.simulation_time + 3_600
        task.save(update_fields=["status", "offered_by", "offered_to", "offer_expires_at"])
        activity = Activity.objects.create(
            run=self.run, person=cook, kind="pursue_activity", activity_code="drink_water",
            status=Activity.Status.RUNNING, origin=cook.location, target=cook.location,
            route=[], route_index=0, stage="service", created_sequence=1,
            started_at=self.run.simulation_time, due_at=self.run.simulation_time + 300,
            duration_seconds=300, remaining_seconds=300, open_token=cook.code,
        )

        self.assertIsNone(freeze_decisions(self.run, person_codes=[cook.code]))
        self.assertFalse(Boundary.objects.filter(run=self.run).exists())

        result = advance_run(self.run)
        self.assertEqual(result["simulation_time"], self.run.simulation_time + 300)
        activity.refresh_from_db()
        self.assertEqual(activity.status, Activity.Status.COMPLETE)
        boundary = self.run.boundaries.order_by("-sequence").first()
        options = boundary.decisions.get(person=cook).packet["options"]
        offer_actions = {option["action"] for option in options if option["kind"] == "staff_task_offer"}

        self.assertEqual(offer_actions, {StaffTaskOfferActionName.ACCEPT.value,
                                         StaffTaskOfferActionName.DECLINE.value})
        self.assertTrue(all(option["target_person_id"] == cook.code for option in options
                            if option["kind"] == "staff_task_offer"))
        self.assertFalse(any(option.get("kind") == "task" and option["task_id"] == task.code
                             for option in options))

    def _answer(self, decision, option):
        decision.answer = {"option_id": option["id"]}
        decision.status = DecisionRequest.Status.ANSWERED
        decision.save(update_fields=["answer", "status"])

    def test_new_worker_accepting_carried_cleaning_obligation_starts_full_new_attempt(self):
        _set_fixture_time(self.run, 10 * 3_600)
        room = self.run.locations.filter(party_code__gt="").order_by("code").first()
        previous_worker = self.run.people.get(job_code="housekeeper")
        manager = self.run.people.get(code="staff-manager")
        next_worker = Person.objects.create(
            run=self.run, code="fixture:next-housekeeper", name="Next Housekeeper",
            role=Person.Role.STAFF, job_code="housekeeper", staff_schedule_code="day_housekeeper",
            supervisor=manager, age=36, gender="female", location=room,
            known_location_codes=[room.code],
        )
        service_seconds = self.run.guest_room_cleaning_seconds
        task = StaffTask.objects.create(
            run=self.run, code="fixture:carried-cleaning-obligation",
            template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status=StaffTask.Status.AVAILABLE, target=room,
            available_at=self.run.simulation_time, expires_at=self.run.simulation_time + 3_600,
        )
        old_activity = Activity.objects.create(
            id=987_654_321,
            run=self.run, person=previous_worker, kind=ActivityKindName.STAFF_WORK.value,
            activity_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status=Activity.Status.INTERRUPTED, origin=room, target=room,
            route=[], route_index=0, stage=ActivityStageName.SERVICE.value,
            created_sequence=900, started_at=self.run.simulation_time - 600,
            due_at=self.run.simulation_time + 137, duration_seconds=600,
            remaining_seconds=137, open_token=None, interrupted_at=self.run.simulation_time - 60,
            staff_task=task,
        )
        last_event_sequence = self.run.events.order_by("-sequence").values_list("sequence", flat=True).first()
        interruption_event = WorldEvent.objects.create(
            run=self.run, person=previous_worker, activity_pk=old_activity.pk,
            sequence=last_event_sequence + 1, simulation_time=self.run.simulation_time - 60,
            kind=ActivityEventName.INTERRUPTED.value, actors=[previous_worker.code], location=room,
            payload={"activity_id": str(old_activity.pk), "activity_code": old_activity.activity_code,
                     "remaining_seconds": old_activity.remaining_seconds},
        )
        carry_event = WorldEvent.objects.create(
            run=self.run, sequence=last_event_sequence + 2, simulation_time=self.run.simulation_time,
            kind=StaffWorkEventName.AVAILABLE.value, location=room,
            causal_event_sequence=interruption_event.sequence,
            payload={"task_id": task.code, "activity_id": str(old_activity.pk),
                     "reason": "unfinished_paused_attempt_carried_forward",
                     "outcome": "unfinished_obligation_retained"},
        )
        task.causal_event = carry_event
        task.save(update_fields=["causal_event"])

        boundary = freeze_decisions(self.run, person_codes=[next_worker.code])
        decision = boundary.decisions.get(person=next_worker)
        packet = decision.packet
        serialized_packet = json.dumps(packet, sort_keys=True)
        self.assertNotIn(previous_worker.code, serialized_packet)
        self.assertNotIn(str(old_activity.pk), serialized_packet)
        cleaning_option = next(
            option for option in packet["options"]
            if option.get("kind") == "task"
            and option.get("task_code") == StaffWorkName.GUEST_ROOM_CLEANING.value
            and task.code in option.get("candidate_task_ids", [])
        )
        self._answer(decision, cleaning_option)

        _apply_boundary(boundary.pk)

        task.refresh_from_db()
        old_activity.refresh_from_db()
        new_activity = task.activities.exclude(pk=old_activity.pk).get()
        self.assertEqual(task.status, StaffTask.Status.CLAIMED)
        self.assertEqual(task.owner_id, next_worker.pk)
        self.assertEqual(old_activity.status, Activity.Status.INTERRUPTED)
        self.assertEqual(old_activity.person_id, previous_worker.pk)
        self.assertEqual(old_activity.remaining_seconds, 137)
        self.assertEqual(old_activity.stage, ActivityStageName.SERVICE.value)
        self.assertEqual(new_activity.person_id, next_worker.pk)
        self.assertEqual(new_activity.status, Activity.Status.RUNNING)
        self.assertEqual(new_activity.duration_seconds, service_seconds)
        self.assertEqual(new_activity.remaining_seconds, service_seconds)

    def test_supervisor_accepted_meal_task_leaves_single_order_pending_for_selected_cook(self):
        run = create_storm_hotel_run(person_count=20, seed=20261212, provider="scripted")
        _set_fixture_time(run, 17 * 3_600)
        guest = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        restaurant = run.locations.get(code="restaurant")
        guest.location = restaurant
        guest.save(update_fields=["location"])
        activity = Activity.objects.create(
            run=run, person=guest, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.EAT.value, status=Activity.Status.WAITING_RESOURCE,
            origin=restaurant, target=restaurant, route=[], route_index=0,
            stage=ActivityStageName.SERVICE.value, created_sequence=900,
            started_at=run.simulation_time, due_at=run.simulation_time + 600,
            duration_seconds=600, remaining_seconds=600,
            service_window_code=MealWindowName.DINNER.value,
        )
        source_event = WorldEvent.objects.create(
            run=run, sequence=run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=run.simulation_time, kind=MealServiceEventName.ORDER_PLACED.value,
            actors=[guest.code], location=restaurant,
            payload={"activity_id": str(activity.pk), "service_window": MealWindowName.DINNER.value},
        )
        request = MealRequest.objects.create(
            run=run, person=guest, activity=activity, service_location=restaurant,
            service_window=MealWindowName.DINNER.value, requested_at=run.simulation_time,
            sequence=1, status=MealRequestStatusName.PENDING.value, causal_event=source_event,
        )
        self.assertIn("staff-cook-1", _ensure_meal_work(run))
        self.assertFalse(MealPreparation.objects.filter(request=request).exists())
        task = run.staff_tasks.get(template_code=StaffWorkName.KITCHEN_PREPARATION.value)
        chef = run.people.get(code="staff-head-chef")

        offer_boundary = freeze_decisions(run, person_codes=[chef.code])
        chef_decision = offer_boundary.decisions.get(person=chef)
        offer = next(option for option in chef_decision.packet["options"]
                     if option["kind"] == "staff_task_offer"
                     and option["action"] == StaffTaskOfferActionName.OFFER.value
                     and option["task_id"] == task.code
                     and option["target_person_id"] == "staff-cook-1")
        self._answer(chef_decision, offer)
        _apply_boundary(offer_boundary.pk)

        accepted_boundary = run.boundaries.order_by("-sequence").first()
        cook_decision = accepted_boundary.decisions.get(person__code="staff-cook-1")
        accept = next(option for option in cook_decision.packet["options"]
                      if option["kind"] == "staff_task_offer"
                      and option["action"] == StaffTaskOfferActionName.ACCEPT.value
                      and option["task_id"] == task.code)
        self._answer(cook_decision, accept)
        _apply_boundary(accepted_boundary.pk)

        request.refresh_from_db()
        task.refresh_from_db()
        self.assertEqual(task.owner.code, "staff-cook-1")
        self.assertEqual(task.meal_service_location_id, restaurant.pk)
        request.refresh_from_db()
        self.assertEqual(request.status, MealRequestStatusName.PENDING.value)
        self.assertFalse(MealPreparation.objects.filter(request=request).exists())
        accepted_event = run.events.get(kind=StaffWorkEventName.OFFER_ACCEPTED.value)
        self.assertEqual(task.causal_event_id, accepted_event.pk)

    def test_offered_meal_task_without_remaining_demand_expires_and_releases_offer(self):
        run = create_storm_hotel_run(person_count=20, seed=202612121, provider="scripted")
        _set_fixture_time(run, 17 * 3_600)
        guest = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        restaurant = run.locations.get(code="restaurant")
        guest.location = restaurant
        guest.save(update_fields=["location"])
        activity = Activity.objects.create(
            run=run, person=guest, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.EAT.value, status=Activity.Status.WAITING_RESOURCE,
            origin=restaurant, target=restaurant, route=[], route_index=0,
            stage=ActivityStageName.SERVICE.value, created_sequence=900,
            started_at=run.simulation_time, due_at=run.simulation_time + 600,
            duration_seconds=600, remaining_seconds=600,
            service_window_code=MealWindowName.DINNER.value,
        )
        source_event = WorldEvent.objects.create(
            run=run, sequence=run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=run.simulation_time, kind=MealServiceEventName.ORDER_PLACED.value,
            actors=[guest.code], location=restaurant,
            payload={"activity_id": str(activity.pk), "service_window": MealWindowName.DINNER.value},
        )
        request = MealRequest.objects.create(
            run=run, person=guest, activity=activity, service_location=restaurant,
            service_window=MealWindowName.DINNER.value, requested_at=run.simulation_time,
            sequence=1, status=MealRequestStatusName.PENDING.value, causal_event=source_event,
        )
        self.assertIn("staff-cook-1", _ensure_meal_work(run))
        task = run.staff_tasks.get(meal_service_location=restaurant)
        chef = run.people.get(code="staff-head-chef")
        cook = run.people.get(code="staff-cook-1")

        offer_boundary = freeze_decisions(run, person_codes=[chef.code])
        chef_decision = offer_boundary.decisions.get(person=chef)
        offer = next(option for option in chef_decision.packet["options"]
                     if option["kind"] == "staff_task_offer"
                     and option["action"] == StaffTaskOfferActionName.OFFER.value
                     and option["task_id"] == task.code
                     and option["target_person_id"] == cook.code)
        self._answer(chef_decision, offer)
        _apply_boundary(offer_boundary.pk)

        request.status = MealRequestStatusName.CANCELLED.value
        request.save(update_fields=["status"])
        accepted_boundary = run.boundaries.order_by("-sequence").first()
        cook_decision = accepted_boundary.decisions.get(person=cook)
        accept = next(option for option in cook_decision.packet["options"]
                      if option["kind"] == "staff_task_offer"
                      and option["action"] == StaffTaskOfferActionName.ACCEPT.value
                      and option["task_id"] == task.code)
        self._answer(cook_decision, accept)

        _apply_boundary(accepted_boundary.pk)

        task.refresh_from_db()
        accepted_boundary.refresh_from_db()
        self.assertEqual(task.status, StaffTask.Status.EXPIRED)
        self.assertIsNone(task.owner_id)
        self.assertIsNone(task.offered_by_id)
        self.assertIsNone(task.offered_to_id)
        self.assertIsNone(task.offer_expires_at)
        self.assertFalse(task.activities.exists())
        self.assertFalse(MealPreparation.objects.filter(request=request).exists())
        self.assertEqual(accepted_boundary.status, Boundary.Status.APPLIED)
        conflict = run.events.get(kind=StaffWorkEventName.CLAIM_CONFLICT.value,
                                  causal_decision=cook_decision)
        self.assertEqual(conflict.payload["conflict_reason"],
                         StaffTaskOfferConflictName.TASK_UNAVAILABLE.value)

    def test_supervisor_offer_reserves_task_without_claim_and_notifies_idle_recipient(self):
        chef = self.run.people.get(code="staff-head-chef")
        task = self.run.staff_tasks.get(code="kitchen_preparation:001")
        boundary = freeze_decisions(self.run, person_codes=[chef.code])
        decision = boundary.decisions.get(person=chef)
        offer = next(option for option in decision.packet["options"]
                     if option["kind"] == "staff_task_offer"
                     and option["action"] == "offer"
                     and option["target_person_id"] == "staff-cook-1")
        self._answer(decision, offer)

        _apply_boundary(boundary.pk)

        task.refresh_from_db()
        self.assertEqual(task.status, StaffTask.Status.OFFERED)
        self.assertIsNone(task.owner_id)
        self.assertEqual(task.offered_by_id, chef.pk)
        self.assertEqual(task.offered_to.code, "staff-cook-1")
        created_event = self.run.events.get(kind=StaffWorkEventName.OFFER_CREATED.value)
        self.assertEqual(created_event.actors, sorted([chef.code, "staff-cook-1"]))
        self.assertEqual(created_event.causal_decision_id, decision.pk)
        self.assertEqual(task.causal_event_id, created_event.pk)
        recipient_boundary = self.run.boundaries.order_by("sequence").last()
        self.assertNotEqual(recipient_boundary.pk, boundary.pk)
        recipient_request = recipient_boundary.decisions.get(person__code="staff-cook-1")
        self.assertTrue(any(option["kind"] == "staff_task_offer" for option in recipient_request.packet["options"]))

    def test_recipient_acceptance_claims_offer_and_starts_existing_timed_activity(self):
        chef = self.run.people.get(code="staff-head-chef")
        task = self.run.staff_tasks.get(code="kitchen_preparation:001")
        created_event = WorldEvent.objects.create(
            run=self.run, sequence=self.run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=self.run.simulation_time, kind=StaffWorkEventName.OFFER_CREATED.value,
            actors=[chef.code, "staff-cook-1"], location=task.target,
            payload={"task_id": task.code, "target_person_id": "staff-cook-1"},
        )
        task.status = StaffTask.Status.OFFERED
        task.offered_by = chef
        task.offered_to = self.run.people.get(code="staff-cook-1")
        task.offer_expires_at = self.run.simulation_time + 900
        task.causal_event = created_event
        task.save(update_fields=["status", "offered_by", "offered_to", "offer_expires_at", "causal_event"])
        boundary = freeze_decisions(self.run, person_codes=[task.offered_to.code])
        decision = boundary.decisions.get(person=task.offered_to)
        acceptance = next(option for option in decision.packet["options"]
                          if option["kind"] == "staff_task_offer"
                          and option["action"] == StaffTaskOfferActionName.ACCEPT.value)
        self.assertEqual(acceptance["commitment"], StaffWorkCommitmentName.SHIFT_DUTY.value)
        self._answer(decision, acceptance)

        _apply_boundary(boundary.pk)

        task.refresh_from_db()
        activity = task.activities.get(status=Activity.Status.RUNNING)
        accepted_event = self.run.events.get(kind=StaffWorkEventName.OFFER_ACCEPTED.value)
        self.assertEqual(task.status, StaffTask.Status.CLAIMED)
        self.assertEqual(task.owner_id, decision.person_id)
        self.assertIsNone(task.offered_by_id)
        self.assertIsNone(task.offered_to_id)
        self.assertIsNone(task.offer_expires_at)
        self.assertEqual(activity.due_at, self.run.simulation_time + activity.remaining_seconds)
        self.assertEqual(accepted_event.causal_event_sequence, created_event.sequence)
        self.assertEqual(accepted_event.causal_decision_id, decision.pk)
        with self.assertRaisesRegex(DecisionError, "already applied"):
            _apply_boundary(boundary.pk)
        self.assertEqual(task.activities.count(), 1)
        self.assertEqual(self.run.events.filter(kind=StaffWorkEventName.OFFER_ACCEPTED.value).count(), 1)

    def test_off_shift_recipient_can_voluntarily_accept_an_allowed_offer(self):
        cook = self.run.people.get(code="staff-cook-1")
        chef = self.run.people.get(code="staff-head-chef")
        task = self.run.staff_tasks.get(code="kitchen_preparation:001")
        self.run.simulation_time = 18 * 3_600
        self.run.save(update_fields=["simulation_time"])
        cook.location = task.target
        cook.known_location_codes = sorted(set(cook.known_location_codes) | {task.target.code})
        cook.save(update_fields=["location", "known_location_codes"])
        offer_event = WorldEvent.objects.create(
            run=self.run, sequence=self.run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=self.run.simulation_time, kind=StaffWorkEventName.OFFER_CREATED.value,
            actors=[chef.code, cook.code], location=task.target,
            payload={"task_id": task.code, "target_person_id": cook.code},
        )
        task.status = StaffTask.Status.OFFERED
        task.offered_by = chef
        task.offered_to = cook
        task.offer_expires_at = self.run.simulation_time + 900
        task.causal_event = offer_event
        task.save(update_fields=["status", "offered_by", "offered_to", "offer_expires_at", "causal_event"])

        boundary = freeze_decisions(self.run, person_codes=[cook.code])
        decision = boundary.decisions.get(person=cook)
        acceptance = next(option for option in decision.packet["options"]
                          if option["kind"] == "staff_task_offer"
                          and option["action"] == StaffTaskOfferActionName.ACCEPT.value)
        self.assertEqual(acceptance["commitment"], StaffWorkCommitmentName.VOLUNTARY.value)
        self.assertIn("does not count toward scheduled coverage", acceptance["reason"])
        self._answer(decision, acceptance)

        _apply_boundary(boundary.pk)

        task.refresh_from_db()
        self.assertEqual(task.status, StaffTask.Status.CLAIMED)
        self.assertEqual(task.owner_id, cook.pk)
        self.assertTrue(task.activities.filter(status=Activity.Status.RUNNING).exists())
        self.assertTrue(self.run.events.filter(
            kind=StaffWorkEventName.OFFER_ACCEPTED.value,
            causal_decision=decision,
        ).exists())
        self.assertFalse(self.run.events.filter(
            kind=StaffWorkEventName.CLAIM_CONFLICT.value,
            causal_decision=decision,
        ).exists())
        accepted_event = self.run.events.get(
            kind=StaffWorkEventName.OFFER_ACCEPTED.value,
            causal_decision=decision,
        )
        self.assertEqual(accepted_event.payload["commitment"], StaffWorkCommitmentName.VOLUNTARY.value)

    def test_pre_commitment_contract_off_shift_acceptance_uses_legacy_shape(self):
        cook = self.run.people.get(code="staff-cook-1")
        chef = self.run.people.get(code="staff-head-chef")
        task = self.run.staff_tasks.get(code="kitchen_preparation:001")
        self.run.simulation_time = 18 * 3_600
        self.run.save(update_fields=["simulation_time"])
        offer_event = WorldEvent.objects.create(
            run=self.run, sequence=self.run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=self.run.simulation_time, kind=StaffWorkEventName.OFFER_CREATED.value,
            actors=[chef.code, cook.code], location=task.target,
            payload={"task_id": task.code, "target_person_id": cook.code},
        )
        task.status = StaffTask.Status.OFFERED
        task.offered_by = chef
        task.offered_to = cook
        task.offer_expires_at = self.run.simulation_time + 900
        task.causal_event = offer_event
        task.save(update_fields=["status", "offered_by", "offered_to", "offer_expires_at", "causal_event"])
        boundary = freeze_decisions(self.run, person_codes=[cook.code])
        decision = boundary.decisions.get(person=cook)
        packet = json.loads(json.dumps(decision.packet))
        packet["contract_version"] = PREVIOUS_CONTRACT_VERSION - 1
        packet["terms"].pop("staff_task_offer_commitment")
        for option in packet["options"]:
            if option["kind"] == "staff_task_offer":
                option.pop("commitment", None)

        parsed = DecisionPacket.model_validate(packet)

        acceptance = next(option for option in parsed.options
                          if option.kind == "staff_task_offer"
                          and option.action == StaffTaskOfferActionName.ACCEPT)
        self.assertIsNone(acceptance.commitment)
        self.assertEqual(packet["person"]["staff_profile"]["duty_state"], "off_shift")
        decision.packet = packet
        decision.save(update_fields=["packet"])
        self._answer(decision, next(option for option in decision.packet["options"]
                                    if option["kind"] == "staff_task_offer"
                                    and option["action"] == StaffTaskOfferActionName.ACCEPT.value))

        _apply_boundary(boundary.pk)

        task.refresh_from_db()
        self.assertEqual(task.status, StaffTask.Status.CLAIMED)
        self.assertEqual(task.owner_id, cook.pk)
        self.assertTrue(self.run.events.filter(
            kind=StaffWorkEventName.OFFER_ACCEPTED.value,
            causal_decision=decision,
        ).exists())

    def test_repeated_packet_is_logged_but_not_suppressed(self):
        cook = self.run.people.get(code="staff-cook-1")
        chef = self.run.people.get(code="staff-head-chef")
        task = self.run.staff_tasks.get(code="kitchen_preparation:001")
        offer_event = WorldEvent.objects.create(
            run=self.run, sequence=self.run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=self.run.simulation_time, kind=StaffWorkEventName.OFFER_CREATED.value,
            actors=[chef.code, cook.code], location=task.target,
            payload={"task_id": task.code, "target_person_id": cook.code},
        )
        task.status = StaffTask.Status.OFFERED
        task.offered_by = chef
        task.offered_to = cook
        task.offer_expires_at = self.run.simulation_time + 900
        task.causal_event = offer_event
        task.save(update_fields=["status", "offered_by", "offered_to", "offer_expires_at", "causal_event"])
        boundary = freeze_decisions(self.run, person_codes=[cook.code])
        decision = boundary.decisions.get(person=cook)
        acceptance = next(option for option in decision.packet["options"]
                          if option["kind"] == "staff_task_offer"
                          and option["action"] == StaffTaskOfferActionName.ACCEPT.value)
        decision.answer = {"option_id": acceptance["id"]}
        decision.status = DecisionRequest.Status.APPLIED
        decision.save(update_fields=["answer", "status"])
        boundary.status = Boundary.Status.APPLIED
        boundary.save(update_fields=["status"])
        WorldEvent.objects.create(
            run=self.run, sequence=self.run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=self.run.simulation_time,
            kind=DecisionEventName.APPLIED.value,
            actors=[chef.code, cook.code], location=task.target,
            causal_event_sequence=offer_event.sequence, causal_decision=decision,
            payload={"option_id": acceptance["id"]},
        )

        with patch("world.services.logger.warning") as warning:
            repeated = freeze_decisions(self.run, person_codes=[cook.code])

        self.assertIsNotNone(repeated)
        warning.assert_called_once()
        self.assertIn("provider-visible packet content is unchanged", warning.call_args.args[0])

        repeated_decision = repeated.decisions.get(person=cook)
        repeated_decision.status = DecisionRequest.Status.APPLIED
        repeated_decision.answer = {"option_id": acceptance["id"]}
        repeated_decision.save(update_fields=["status", "answer"])
        repeated.status = Boundary.Status.APPLIED
        repeated.save(update_fields=["status"])
        cook.recreation = 0.9
        cook.save(update_fields=["recreation"])
        with patch("world.services.logger.warning") as warning:
            changed = freeze_decisions(self.run, person_codes=[cook.code])

        self.assertIsNotNone(changed)
        warning.assert_not_called()
        changed_decision = changed.decisions.get(person=cook)
        self.assertNotEqual(repeated_decision.packet, changed_decision.packet)

    def test_offer_acceptance_frozen_before_shift_end_conflicts_after_shift_ends(self):
        _set_fixture_time(self.run, 18 * 3_600 - 1)
        chef = self.run.people.get(code="staff-head-chef")
        cook = self.run.people.get(code="staff-cook-1")
        task = self.run.staff_tasks.get(code="kitchen_preparation:001")
        event = WorldEvent.objects.create(
            run=self.run, sequence=self.run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=self.run.simulation_time, kind=StaffWorkEventName.OFFER_CREATED.value,
            actors=[chef.code, cook.code], location=task.target,
            payload={"task_id": task.code, "target_person_id": cook.code},
        )
        task.status = StaffTask.Status.OFFERED
        task.offered_by = chef
        task.offered_to = cook
        task.offer_expires_at = 18 * 3_600 + 900
        task.causal_event = event
        task.save(update_fields=["status", "offered_by", "offered_to", "offer_expires_at", "causal_event"])
        boundary = freeze_decisions(self.run, person_codes=[cook.code])
        decision = boundary.decisions.get(person=cook)
        frozen_packet = decision.packet
        decline = next(option for option in frozen_packet["options"]
                       if option["kind"] == "staff_task_offer"
                       and option["action"] == StaffTaskOfferActionName.DECLINE.value)
        accept = {**decline, "id": decline["id"].replace(":decline", ":accept"),
                  "action": StaffTaskOfferActionName.ACCEPT.value,
                  "commitment": StaffWorkCommitmentName.SHIFT_DUTY.value,
                  "label": "Accept the task"}
        frozen_packet["options"].append(accept)
        decision.packet = frozen_packet
        decision.save(update_fields=["packet"])
        self._answer(decision, accept)
        _set_fixture_time(self.run, 18 * 3_600)

        _apply_boundary(boundary.pk)

        task.refresh_from_db()
        self.assertEqual(task.status, StaffTask.Status.OFFERED)
        self.assertIsNone(task.owner_id)
        conflict = self.run.events.get(kind=StaffWorkEventName.CLAIM_CONFLICT.value)
        self.assertEqual(conflict.payload["conflict_reason"],
                         StaffTaskOfferConflictName.STAFF_OFF_SHIFT.value)

    def test_recipient_decline_releases_task_and_cools_down_both_participants(self):
        chef = self.run.people.get(code="staff-head-chef")
        cook = self.run.people.get(code="staff-cook-1")
        task = self.run.staff_tasks.get(code="kitchen_preparation:001")
        created_event = WorldEvent.objects.create(
            run=self.run, sequence=self.run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=self.run.simulation_time, kind=StaffWorkEventName.OFFER_CREATED.value,
            actors=[chef.code, cook.code], location=task.target,
            payload={"task_id": task.code, "target_person_id": cook.code},
        )
        task.status = StaffTask.Status.OFFERED
        task.offered_by = chef
        task.offered_to = cook
        task.offer_expires_at = self.run.simulation_time + 900
        task.causal_event = created_event
        task.save(update_fields=["status", "offered_by", "offered_to", "offer_expires_at", "causal_event"])
        boundary = freeze_decisions(self.run, person_codes=[cook.code])
        decision = boundary.decisions.get(person=cook)
        rejection = next(option for option in decision.packet["options"]
                         if option["kind"] == "staff_task_offer"
                         and option["action"] == StaffTaskOfferActionName.DECLINE.value)
        self._answer(decision, rejection)

        _apply_boundary(boundary.pk)

        task.refresh_from_db()
        decline_event = self.run.events.get(kind=StaffWorkEventName.OFFER_DECLINED.value)
        self.assertEqual(task.status, StaffTask.Status.AVAILABLE)
        self.assertIsNone(task.owner_id)
        self.assertIsNone(task.offered_by_id)
        self.assertIsNone(task.offered_to_id)
        self.assertIsNone(task.offer_expires_at)
        for participant in (chef, cook):
            response = task.responses.get(person=participant)
            self.assertGreater(response.deferred_until, self.run.simulation_time)
            self.assertEqual(response.causal_decision_id, decision.pk)
        self.assertEqual(decline_event.causal_event_sequence, created_event.sequence)
        self.assertEqual(decline_event.causal_decision_id, decision.pk)
        reopened_event = self.run.events.get(
            kind=StaffWorkEventName.AVAILABLE.value,
            causal_event_sequence=decline_event.sequence,
        )
        self.assertEqual(set(reopened_event.actors),
                         {"staff-cook-2"})
        next_boundary = self.run.boundaries.order_by("-sequence").first()
        for code in reopened_event.actors:
            request = next_boundary.decisions.get(person__code=code)
            self.assertIn(reopened_event.sequence, request.causal_event_sequences)
            self.assertNotIn(decline_event.sequence, request.causal_event_sequences)
        worker_detail = self.client.get(reverse(
            "people:detail", args=[self.run.pk, "staff-cook-2"],
        )).json()
        worker_events = worker_detail["events"]
        self.assertTrue(any(item["sequence"] == reopened_event.sequence for item in worker_events))
        self.assertFalse(any(item["kind"] in {
            StaffWorkEventName.OFFER_CREATED.value, StaffWorkEventName.OFFER_DECLINED.value,
        } for item in worker_events))

    def test_same_boundary_claim_and_offer_cannot_both_take_one_task(self):
        chef = self.run.people.get(code="staff-head-chef")
        cook = self.run.people.get(code="staff-cook-1")
        task = self.run.staff_tasks.get(code="kitchen_preparation:001")
        boundary = freeze_decisions(self.run, person_codes=[chef.code, cook.code])
        chef_decision = boundary.decisions.get(person=chef)
        cook_decision = boundary.decisions.get(person=cook)
        offer = next(option for option in chef_decision.packet["options"]
                     if option["kind"] == "staff_task_offer"
                     and option["target_person_id"] == cook.code)
        claim = next(option for option in cook_decision.packet["options"]
                     if option.get("kind") == "task"
                     and option["action"] == StaffWorkActionName.ACCEPT.value
                     and option["task_id"] == task.code)
        self._answer(chef_decision, offer)
        self._answer(cook_decision, claim)

        _apply_boundary(boundary.pk)

        task.refresh_from_db()
        self.assertIn(task.status, (StaffTask.Status.OFFERED, StaffTask.Status.CLAIMED))
        self.assertFalse(task.status == StaffTask.Status.CLAIMED and task.offered_to_id is not None)
        self.assertEqual(self.run.events.filter(kind=StaffWorkEventName.CLAIM_CONFLICT.value).count(), 1)

    def test_supervisor_cannot_offer_a_task_to_another_supervisors_report(self):
        manager = self.run.people.get(code="staff-manager")
        cook = self.run.people.get(code="staff-cook-1")
        task = self.run.staff_tasks.get(code="kitchen_preparation:001")
        manager.hunger = 0
        manager.thirst = 0
        manager.fatigue = 0
        manager.recreation = 0.9
        manager.pressure_deferrals = {}
        restaurant = self.run.locations.get(code="restaurant")
        manager.location = restaurant
        manager.known_location_codes = sorted(set(manager.known_location_codes + [restaurant.code]))
        manager.save(update_fields=["hunger", "thirst", "fatigue", "recreation", "pressure_deferrals",
                                    "location", "known_location_codes"])
        boundary = freeze_decisions(self.run, person_codes=[manager.code])
        decision = boundary.decisions.get(person=manager)
        packet = decision.packet
        packet["staff_work_definitions"][StaffWorkName.KITCHEN_PREPARATION.value] = \
            STAFF_WORK_DEFINITIONS[StaffWorkName.KITCHEN_PREPARATION].model_dump(mode="json")
        packet["direct_reports"].append({"id": cook.code, "name": cook.name, "job_code": cook.job_code})
        packet["options"].append({
            "id": f"task-offer:{task.code}:offer:{cook.code}", "kind": "staff_task_offer", "action": "offer",
            "task_id": task.code, "task_code": StaffWorkName.KITCHEN_PREPARATION.value,
            "task_status": StaffTask.Status.AVAILABLE, "owner_person_id": None,
            "target_person_id": cook.code, "target_location_id": task.target.code,
            "target_location_name": task.target.name,
            "reason": "This forged roster lists the head chef's report.",
            "label": "Offer kitchen preparation", "estimated_duration_seconds": 1800,
        })
        decision.packet = packet
        decision.save(update_fields=["packet"])
        self._answer(decision, packet["options"][-1])

        _apply_boundary(boundary.pk)

        task.refresh_from_db()
        self.assertEqual(task.status, StaffTask.Status.AVAILABLE)
        conflict = self.run.events.get(kind=StaffWorkEventName.CLAIM_CONFLICT.value)
        self.assertEqual(conflict.payload["conflict_reason"],
                         StaffTaskOfferConflictName.RECIPIENT_NOT_DIRECT_REPORT.value)

    def test_expiry_commits_task_release_event_cooldown_and_new_worker_choices_atomically(self):
        chef = self.run.people.get(code="staff-head-chef")
        cook = self.run.people.get(code="staff-cook-1")
        offer_boundary = freeze_decisions(self.run, person_codes=[chef.code])
        offer_decision = offer_boundary.decisions.get(person=chef)
        offer_boundary.status = Boundary.Status.APPLIED
        offer_boundary.save(update_fields=["status"])
        task = self.run.staff_tasks.get(code="kitchen_preparation:001")
        task.expires_at = self.run.simulation_time + 3_600
        task.status = StaffTask.Status.OFFERED
        task.offered_by = chef
        task.offered_to = cook
        task.offer_expires_at = self.run.simulation_time + 30
        created_event = WorldEvent.objects.create(
            run=self.run, sequence=self.run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=self.run.simulation_time, kind=StaffWorkEventName.OFFER_CREATED.value,
            actors=sorted([chef.code, cook.code]), location=task.target,
            causal_decision=offer_decision,
            payload={"task_id": task.code, "target_person_id": cook.code},
        )
        task.causal_event = created_event
        task.save(update_fields=["expires_at", "status", "offered_by", "offered_to",
                                 "offer_expires_at", "causal_event"])

        result = advance_run(self.run)

        task.refresh_from_db()
        expiry_event = self.run.events.get(kind=StaffWorkEventName.OFFER_EXPIRED.value)
        self.assertEqual(result["simulation_time"], self.run.simulation_time + 30)
        self.assertEqual(task.status, StaffTask.Status.AVAILABLE)
        self.assertIsNone(task.offered_by_id)
        self.assertIsNone(task.offered_to_id)
        self.assertIsNone(task.offer_expires_at)
        self.assertEqual(expiry_event.causal_event_sequence, created_event.sequence)
        self.assertEqual(expiry_event.payload["outcome"],
                         StaffTaskOfferExpiryOutcomeName.RETURNED_TO_AVAILABLE.value)
        self.assertEqual(expiry_event.causal_decision_id, offer_decision.pk)
        self.assertEqual({person.code for person in (chef, cook)
                          if task.responses.filter(person=person).exists()}, {chef.code, cook.code})
        self.assertTrue(all(response.causal_decision_id == offer_decision.pk
                            for response in task.responses.filter(person__in=(chef, cook))))
        reopened_event = self.run.events.get(
            kind=StaffWorkEventName.AVAILABLE.value,
            causal_event_sequence=expiry_event.sequence,
        )
        self.assertEqual(set(reopened_event.actors),
                         {"staff-cook-2"})
        self.assertEqual(reopened_event.causal_decision_id, offer_decision.pk)
        self.assertEqual(task.causal_event_id, reopened_event.pk)
        next_boundary = self.run.boundaries.order_by("-sequence").first()
        decision_people = set(next_boundary.decisions.values_list("person__code", flat=True))
        self.assertIn("staff-cook-2", decision_people)
        self.assertTrue({chef.code, cook.code}.isdisjoint(decision_people))
        for code in reopened_event.actors:
            request = next_boundary.decisions.get(person__code=code)
            self.assertIn(reopened_event.sequence, request.causal_event_sequences)

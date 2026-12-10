from django.db import IntegrityError, transaction
from django.test import TestCase

from world.codex import (STAFF_WORK_DEFINITIONS, StaffTaskOfferActionName,
                         StaffTaskOfferConflictName,
                         StaffTaskOfferExpiryOutcomeName, StaffWorkActionName, StaffWorkEventName,
                         StaffWorkName)
from world.decision import DecisionError
from world.models import Activity, Boundary, DecisionRequest, Person, StaffTask, WorldEvent
from world.scenario import create_storm_hotel_run
from world.services import _apply_boundary, advance_run, freeze_decisions


class StaffTaskOfferConstraintTests(TestCase):
    def setUp(self):
        self.run = create_storm_hotel_run(person_count=12, seed=20261210, provider="scripted")
        self.task = self.run.staff_tasks.get(status=StaffTask.Status.AVAILABLE)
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


class StaffTaskOfferPacketTests(TestCase):
    def setUp(self):
        self.run = create_storm_hotel_run(person_count=20, seed=20261211, provider="scripted")
        Person.objects.filter(run=self.run).update(
            hunger=0, thirst=0, fatigue=0, recreation=0, perceived_danger=0,
        )

    def test_head_chef_packet_has_due_task_and_direct_report_identity_only(self):
        boundary = freeze_decisions(self.run, person_codes=["staff-head-chef"])
        packet = boundary.decisions.get(person__code="staff-head-chef").packet

        self.assertEqual(packet["direct_reports"], [
            {"id": f"staff-cook-{index}", "name": self.run.people.get(code=f"staff-cook-{index}").name,
             "job_code": "cook"}
            for index in range(1, 5)
        ])
        offers = [option for option in packet["options"] if option["kind"] == "staff_task_offer"]
        self.assertEqual(len(offers), 4)
        self.assertEqual({option["target_person_id"] for option in offers},
                         {f"staff-cook-{index}" for index in range(1, 5)})
        self.assertEqual(set(packet["direct_reports"][0]), {"id", "name", "job_code"})
        self.assertNotIn("location", packet["direct_reports"][0])
        self.assertNotIn("needs", packet["direct_reports"][0])
        self.assertNotIn("conditions", packet["direct_reports"][0])

    def test_manager_with_no_due_task_keeps_personal_choices_without_task_offers(self):
        manager = self.run.people.get(code="staff-manager")
        manager.hunger = 0.9
        manager.save(update_fields=["hunger"])

        boundary = freeze_decisions(self.run, person_codes=[manager.code])
        packet = boundary.decisions.get(person=manager).packet

        self.assertTrue(any(option["kind"] in {"eat", "go_to_activity"} for option in packet["options"]))
        self.assertFalse(any(option["kind"] == "staff_task_offer" for option in packet["options"]))
        self.assertEqual({report["id"] for report in packet["direct_reports"]},
                         set(self.run.people.filter(supervisor=manager).values_list("code", flat=True)))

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
        manager.hunger = 0.9
        manager.save(update_fields=["hunger"])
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
            "target_person_id": cook.code, "reason": "This forged roster lists the head chef's report.",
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
            payload={"task_id": task.code, "target_person_id": cook.code},
        )
        task.causal_event = created_event
        task.save(update_fields=["expires_at", "status", "offered_by", "offered_to",
                                 "offer_expires_at", "causal_event"])

        result = advance_run(self.run)

        task.refresh_from_db()
        expiry_event = self.run.events.get(kind=StaffWorkEventName.OFFER_EXPIRED.value)
        self.assertEqual(result["simulation_time"], 64_830)
        self.assertEqual(task.status, StaffTask.Status.AVAILABLE)
        self.assertIsNone(task.offered_by_id)
        self.assertIsNone(task.offered_to_id)
        self.assertIsNone(task.offer_expires_at)
        self.assertEqual(task.causal_event_id, expiry_event.pk)
        self.assertEqual(expiry_event.causal_event_sequence, created_event.sequence)
        self.assertEqual(expiry_event.payload["outcome"],
                         StaffTaskOfferExpiryOutcomeName.RETURNED_TO_AVAILABLE.value)
        self.assertEqual({person.code for person in (chef, cook)
                          if task.responses.filter(person=person).exists()}, {chef.code, cook.code})
        next_boundary = self.run.boundaries.order_by("-sequence").first()
        decision_people = set(next_boundary.decisions.values_list("person__code", flat=True))
        self.assertTrue({"staff-cook-2", "staff-cook-3", "staff-cook-4"}.issubset(decision_people))
        self.assertTrue({chef.code, cook.code}.isdisjoint(decision_people))

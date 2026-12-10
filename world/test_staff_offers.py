from django.db import IntegrityError, transaction
from django.test import TestCase

from world.codex import StaffTaskOfferActionName
from world.models import Activity, Boundary, Person, StaffTask
from world.scenario import create_storm_hotel_run
from world.services import freeze_decisions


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
            run=self.run, person=cook, kind="pursue_activity", activity_code="rest",
            status=Activity.Status.RUNNING, origin=cook.location, target=cook.location,
            route=[], route_index=0, stage="service", created_sequence=1,
            started_at=self.run.simulation_time, due_at=self.run.simulation_time + 300,
            duration_seconds=300, remaining_seconds=300, open_token=cook.code,
        )

        self.assertIsNone(freeze_decisions(self.run, person_codes=[cook.code]))
        self.assertFalse(Boundary.objects.filter(run=self.run).exists())

        activity.status = Activity.Status.COMPLETE
        activity.open_token = None
        activity.save(update_fields=["status", "open_token"])
        boundary = freeze_decisions(self.run, person_codes=[cook.code])
        options = boundary.decisions.get(person=cook).packet["options"]
        offer_actions = {option["action"] for option in options if option["kind"] == "staff_task_offer"}

        self.assertEqual(offer_actions, {StaffTaskOfferActionName.ACCEPT.value,
                                         StaffTaskOfferActionName.DECLINE.value})
        self.assertTrue(all(option["target_person_id"] == cook.code for option in options
                            if option["kind"] == "staff_task_offer"))
        self.assertFalse(any(option.get("kind") == "task" and option["task_id"] == task.code
                             for option in options))

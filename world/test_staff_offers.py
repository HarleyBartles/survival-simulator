from django.db import IntegrityError, transaction
from django.test import TestCase

from world.models import StaffTask
from world.scenario import create_storm_hotel_run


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

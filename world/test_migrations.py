from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase


class CheckInCommitmentMigrationTests(TransactionTestCase):
    """Existing active reception service must stay scheduled after the field is added."""

    migrate_from = ("world", "0110_v3_timed_meal_eating")
    migrate_to = ("world", "0111_v3guestcheckin_service_commitment")

    def test_existing_servicing_and_paused_checkins_backfill_to_shift_duty(self):
        executor = MigrationExecutor(connection)
        executor.migrate([self.migrate_from])
        try:
            old_apps = executor.loader.project_state([self.migrate_from]).apps
            Run = old_apps.get_model("world", "Run")
            Location = old_apps.get_model("world", "Location")
            Person = old_apps.get_model("world", "Person")
            CheckIn = old_apps.get_model("world", "V3GuestCheckIn")

            run = Run.objects.create(scenario="first_hotel", execution_version="v3")
            lobby = Location.objects.create(
                run=run, code="lobby", name="Lobby", x=0, y=0, party_code="",
            )
            room = Location.objects.create(
                run=run, code="room", name="Room", x=1, y=0, party_code="",
            )
            manager = Person.objects.create(
                run=run, location=lobby, code="manager", name="Manager",
                role="staff", age=40, gender="unspecified", intention="",
                job_code="hotel_manager", staff_schedule_code="day_manager",
            )
            receptionist = Person.objects.create(
                run=run, location=lobby, supervisor=manager,
                code="receptionist", name="Receptionist",
                role="staff", age=30, gender="unspecified", intention="",
                job_code="receptionist", staff_schedule_code="day_receptionist",
            )
            servicing_guest = Person.objects.create(
                run=run, location=lobby, code="servicing-guest", name="Guest One",
                role="guest", age=30, gender="unspecified", intention="",
            )
            paused_guest = Person.objects.create(
                run=run, location=lobby, code="paused-guest", name="Guest Two",
                role="guest", age=30, gender="unspecified", intention="",
            )
            servicing = CheckIn.objects.create(
                run=run, guest=servicing_guest, receptionist=receptionist,
                reserved_room=room, request_order=1, requested_at=1,
                patience_deadline=1000, status="servicing", service_started_at=10,
                service_due_at=310,
            )
            paused = CheckIn.objects.create(
                run=run, guest=paused_guest, reserved_room=room,
                request_order=2, requested_at=2, patience_deadline=1000,
                status="paused", service_started_at=20, remaining_service_seconds=240,
            )
            executor = MigrationExecutor(connection)
            executor.migrate([self.migrate_to])
            migrated_apps = executor.loader.project_state([self.migrate_to]).apps
            MigratedCheckIn = migrated_apps.get_model("world", "V3GuestCheckIn")
            commitments = dict(MigratedCheckIn.objects.filter(
                pk__in=(servicing.pk, paused.pk),
            ).values_list("pk", "service_commitment"))
            self.assertEqual(commitments, {
                servicing.pk: "shift_duty",
                paused.pk: "shift_duty",
            })
        finally:
            executor = MigrationExecutor(connection)
            executor.migrate(executor.loader.graph.leaf_nodes())

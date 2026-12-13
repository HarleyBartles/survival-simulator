from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase


class StaffRoomOfferExpiryMigrationTests(TransactionTestCase):
    migrate_from = ("world", "0048_per_run_schedule_and_observation_end")
    migrate_to = ("world", "0049_staff_room_offer_expiry")
    reset_sequences = True

    def setUp(self):
        executor = MigrationExecutor(connection)
        executor.migrate([self.migrate_from])
        old_apps = executor.loader.project_state([self.migrate_from]).apps
        Run = old_apps.get_model("world", "Run")
        Location = old_apps.get_model("world", "Location")
        Person = old_apps.get_model("world", "Person")
        WorldEvent = old_apps.get_model("world", "WorldEvent")
        ReceptionInquiryNeed = old_apps.get_model("world", "ReceptionInquiryNeed")
        ReceptionServiceRequest = old_apps.get_model("world", "ReceptionServiceRequest")
        StaffRoomOffer = old_apps.get_model("world", "StaffRoomOffer")

        run = Run.objects.create(simulation_time=5_000, seed=906)
        room = Location.objects.create(
            run=run, code="staff-room-1", name="Staff Room", x=0, y=0, sleeping_capacity=1,
        )
        for index, status, responded_at in (
            (1, "pending", None),
            (2, "accepted", 1_200),
            (3, "declined", 1_000),
            (4, "unavailable", 900),
        ):
            owner = Person.objects.create(
                run=run, code=f"staff-{index}", name=f"Staff {index}",
                role="staff", job_code="hotel_manager", staff_schedule_code="day_manager",
                age=30, gender="female", location=room,
            )
            trigger = WorldEvent.objects.create(
                run=run, sequence=index * 2 - 1, simulation_time=100,
                kind="staff_accommodation_policy_provided", actors=[owner.code],
                payload={"service": "staff_accommodation"},
            )
            inquiry = ReceptionInquiryNeed.objects.create(
                run=run, requester=owner, code=f"inquiry-{index}",
                question_code="staff_accommodation", trigger_event=trigger, created_at=100,
            )
            delivered = WorldEvent.objects.create(
                run=run, sequence=index * 2, simulation_time=100,
                kind="reception_response_delivered", actors=[owner.code],
                causal_event_sequence=trigger.sequence,
                payload={"request_id": f"request-{index}", "response": {"result": "room_offered"}},
            )
            request = ReceptionServiceRequest.objects.create(
                run=run, inquiry=inquiry, code=f"request-{index}", sequence=index,
                queued_at=50, deadline_at=200, status="delivered",
                service_started_at=90, response_delivered_at=100, closed_at=100,
                response={"result": "room_offered"}, causal_event=trigger, response_event=delivered,
            )
            inquiry.status = "answered"
            inquiry.answered_at = 100
            inquiry.resolved_by_request = request
            inquiry.save(update_fields=["status", "answered_at", "resolved_by_request"])
            StaffRoomOffer.objects.create(
                run=run, code=f"room-offer-{index}", request=request, owner=owner, room=room,
                offered_at=100, status=status, responded_at=responded_at, causal_event=delivered,
            )

        self.run_id = run.pk
        self.expected_world_events = WorldEvent.objects.filter(run=run).count()
        executor = MigrationExecutor(connection)
        executor.migrate([self.migrate_to])
        self.apps = executor.loader.project_state([self.migrate_to]).apps

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())
        super().tearDown()

    def test_backfill_preserves_pending_window_terminal_outcomes_and_run_time(self):
        Run = self.apps.get_model("world", "Run")
        StaffRoomOffer = self.apps.get_model("world", "StaffRoomOffer")
        WorldEvent = self.apps.get_model("world", "WorldEvent")
        StaffRoomAllocation = self.apps.get_model("world", "StaffRoomAllocation")

        run = Run.objects.get(pk=self.run_id)
        offers = {offer.code: offer for offer in StaffRoomOffer.objects.filter(run=run)}

        self.assertEqual(run.staff_room_offer_response_seconds, 900)
        self.assertEqual(run.simulation_time, 5_000)
        self.assertEqual(offers["room-offer-1"].expires_at, 5_900)
        self.assertEqual(offers["room-offer-1"].status, "pending")
        self.assertIsNone(offers["room-offer-1"].responded_at)
        self.assertEqual(offers["room-offer-2"].expires_at, 1_201)
        self.assertEqual(offers["room-offer-2"].status, "accepted")
        self.assertEqual(offers["room-offer-2"].responded_at, 1_200)
        self.assertEqual(offers["room-offer-3"].expires_at, 1_001)
        self.assertEqual(offers["room-offer-3"].status, "declined")
        self.assertEqual(offers["room-offer-3"].responded_at, 1_000)
        self.assertEqual(offers["room-offer-4"].expires_at, 1_000)
        self.assertEqual(offers["room-offer-4"].status, "unavailable")
        self.assertEqual(offers["room-offer-4"].responded_at, 900)
        self.assertEqual(WorldEvent.objects.filter(run=run).count(), self.expected_world_events)
        self.assertFalse(StaffRoomAllocation.objects.filter(run=run).exists())
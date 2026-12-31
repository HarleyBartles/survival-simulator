from decimal import Decimal

from django.test import TransactionTestCase

from world.decision import DecisionError
from world.models import (
    Evidence, RunCommand, Person, V3ChoiceRequest, V3HousekeepingEntryResponse,
    V3HousekeepingVisit, V3RecreationEpisode, V3WaterJourney,
)
from world.knowledge.contracts import EvidencePredicate
from world.run_runtime_commands import submit_run_command
from world.run_runtime_worker import RunRuntimeWorker
from world.v3.choices import apply_guest_choice, freeze_guest_choice, next_choice_available
from world.v3.hotel import HotelSettings, HotelStart
from world.v3.persistence import create_run, seed_guest_reading_place_knowledge
from world.v3.events import append_event


class GuestReadingChoiceTests(TransactionTestCase):
    def _run(self, *, seed=8401, guest_count=1, start_time=36_000):
        run = create_run(
            HotelStart("first_hotel", start_time, guest_count, 4, 1),
            HotelSettings(seed=seed), scenario_definition_version="13",
        )
        run.v3_housekeeping_obligations.update(
            status="completed", completed_at=run.simulation_time,
        )
        guest = run.v3_guest_room_assignments.select_related("person").order_by(
            "person__code",
        ).first().person
        guest.hunger = 0
        guest.fatigue = 0
        guest.thirst = 0
        guest.recreation = Decimal("0.450")
        guest.save(update_fields=["hunger", "fatigue", "thirst", "recreation"])
        return run, guest

    def test_due_guest_can_choose_only_known_room_lobby_or_lounge_reading(self):
        run, guest = self._run()

        choice = freeze_guest_choice(run.pk, guest.pk)

        reading = [item for item in choice.packet["options"]
                   if item["kind"] == "recreation_reading"]
        self.assertEqual(
            {item["target_location_id"] for item in reading},
            {"room-001", "lobby", "lounge"},
        )
        self.assertTrue(all(item["activity_code"] == "read" for item in reading))
        self.assertNotIn("restaurant", {item["target_location_id"] for item in reading})
        self.assertEqual(
            set(choice.packet["person"]["known_location_codes"]),
            {guest.location.code, "restaurant", "lobby", "lounge"},
        )
        evidence = choice.packet["known_evidence"]
        reading_facts = [item for item in evidence
                         if item["predicate"] == EvidencePredicate.READING_PLACE_OFFERED.value]
        self.assertEqual({item["subject_id"] for item in reading_facts}, {"lobby", "lounge"})
        self.assertTrue(all(item["source_event_sequence"] is not None
                            for item in reading_facts))
        self.assertTrue(any(item["predicate"] == EvidencePredicate.PERSONAL_ROOM_ASSIGNMENT.value
                            and item["subject_id"] == "room-001" for item in evidence))

    def test_active_reading_does_not_advertise_or_dispatch_pressure_choice(self):
        run, guest = self._run()
        choice = freeze_guest_choice(run.pk, guest.pk)
        option = next(item for item in choice.packet["options"]
                      if item["id"] == "reading:room-001")
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": option["id"]}}
        choice.save(update_fields=["status", "answer"])
        apply_guest_choice(choice.pk)

        guest.refresh_from_db()
        guest.thirst = Decimal("1.000")
        guest.save(update_fields=["thirst"])

        from world.v3.worker import resolve_guest_one

        self.assertFalse(next_choice_available(run))
        self.assertIsNone(resolve_guest_one(
            run, runtime=None, owner_id=None, fencing_generation=None, command_id=1,
        ))
        episode = V3RecreationEpisode.objects.get(run=run, person=guest)
        self.assertEqual(episode.status, V3RecreationEpisode.Status.READING)

    def test_travelling_reading_with_housekeeping_pending_does_not_block_advance(self):
        from world.codex import StaffJobName
        from world.v3.worker import resolve_guest_one

        run, guest = self._run()
        room = guest.v3_room_assignment.room
        guest.location = room
        guest.save(update_fields=["location"])
        choice = freeze_guest_choice(run.pk, guest.pk)
        option = next(item for item in choice.packet["options"]
                      if item["id"] == "reading:lounge")
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": option["id"]}}
        choice.save(update_fields=["status", "answer"])
        _, _, applied = apply_guest_choice(choice.pk)
        episode = V3RecreationEpisode.objects.get(pk=applied["recreation_episode_id"])
        self.assertEqual(episode.status, V3RecreationEpisode.Status.TRAVELLING)
        expected_arrival_due_at = episode.arrival_due_at

        housekeeper = run.people.get(job_code=StaffJobName.HOUSEKEEPER.value)
        housekeeper.location = room
        housekeeper.save(update_fields=["location"])
        visit = V3HousekeepingVisit.objects.create(
            run=run, obligation=run.v3_housekeeping_obligations.get(room=room),
            housekeeper=housekeeper, route=[room.code], started_at=run.simulation_time,
            arrived_at=run.simulation_time,
            entry_response_deadline_at=run.simulation_time + 600,
            status=V3HousekeepingVisit.Status.ENTRY_PERMISSION_PENDING,
        )
        V3HousekeepingEntryResponse.objects.create(visit=visit, occupant=guest)

        self.assertFalse(next_choice_available(run))
        self.assertIsNone(resolve_guest_one(
            run, runtime=None, owner_id=None, fencing_generation=None, command_id=1,
        ))

        command, _ = submit_run_command(
            run.pk, idempotency_key="guest-reading-travel-housekeeping-overlap",
            kind=RunCommand.Kind.ADVANCE,
        )
        worker = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        try:
            self.assertTrue(worker.run_once())
        finally:
            worker.close()

        run.refresh_from_db()
        episode.refresh_from_db()
        command.refresh_from_db()
        self.assertEqual(command.status, RunCommand.Status.COMPLETE)
        self.assertEqual(run.simulation_time, expected_arrival_due_at)
        self.assertEqual(episode.status, V3RecreationEpisode.Status.READING)
        self.assertEqual(episode.activity_started_at, expected_arrival_due_at)

    def test_housekeeping_response_does_not_offer_or_start_water_during_reading(self):
        from world.codex import DecisionPacket, StaffJobName
        from world.v3.choices import _water_options, validate_water_choice

        run, guest = self._run()
        guest.thirst = Decimal("1.000")
        guest.save(update_fields=["thirst"])
        water_options, _, _ = _water_options(run, guest)
        self.assertTrue(water_options)
        water_option = water_options[0]
        guest.thirst = Decimal("0")
        guest.save(update_fields=["thirst"])
        choice = freeze_guest_choice(run.pk, guest.pk)
        packet = DecisionPacket.model_validate(choice.packet)
        reading_option = next(option for option in packet.options
                              if option.id == "reading:room-001")
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": reading_option.id}}
        choice.save(update_fields=["status", "answer"])
        apply_guest_choice(choice.pk)
        guest.refresh_from_db()
        guest.thirst = Decimal("1.000")
        guest.save(update_fields=["thirst"])

        room = guest.v3_room_assignment.room
        housekeeper = run.people.get(job_code=StaffJobName.HOUSEKEEPER.value)
        housekeeper.location = room
        housekeeper.save(update_fields=["location"])
        visit = V3HousekeepingVisit.objects.create(
            run=run, obligation=run.v3_housekeeping_obligations.get(room=room),
            housekeeper=housekeeper, route=[room.code], started_at=run.simulation_time,
            arrived_at=run.simulation_time,
            entry_response_deadline_at=run.simulation_time + 300,
            status=V3HousekeepingVisit.Status.ENTRY_PERMISSION_PENDING,
        )
        V3HousekeepingEntryResponse.objects.create(visit=visit, occupant=guest)
        append_event(
            run, "v3.housekeeping.work_key_used", at=run.simulation_time,
            person_id=housekeeper.pk, actors=(housekeeper.code,), location_id=room.pk,
            payload={"visit_id": visit.pk},
        )

        response = freeze_guest_choice(run.pk, guest.pk)

        self.assertEqual(
            {option["kind"] for option in response.packet["options"]},
            {"housekeeping_cleaning_response"},
        )
        with self.assertRaises(DecisionError) as raised:
            validate_water_choice(run, guest, water_option)
        self.assertEqual(raised.exception.code, "water_choice_unavailable")

        stop_option = next(option for option in response.packet["options"]
                           if option["id"] == f"housekeeping-stop:{visit.pk}")
        response.status = V3ChoiceRequest.Status.ANSWERED
        response.answer = {"answer": {"option_id": stop_option["id"]}}
        response.save(update_fields=["status", "answer"])
        apply_guest_choice(response.pk)

        episode = V3RecreationEpisode.objects.get(run=run, person=guest)
        self.assertEqual(episode.status, V3RecreationEpisode.Status.INTERRUPTED)
        validate_water_choice(run, guest, water_option)

    def test_restaurant_never_becomes_a_reading_destination(self):
        for start_time in (36_000, 70_000):
            with self.subTest(meal_service_open=start_time == 70_000):
                run, guest = self._run(start_time=start_time)
                restaurant = run.locations.get(code="restaurant")
                restaurant.activities.append("read")
                restaurant.save(update_fields=["activities"])

                choice = freeze_guest_choice(run.pk, guest.pk)

                destinations = {item["target_location_id"] for item in choice.packet["options"]
                                if item["kind"] == "recreation_reading"}
                self.assertEqual(destinations, {"room-001", "lobby", "lounge"})

    def test_definition_twelve_keeps_its_previous_location_offerings(self):
        run = create_run(
            HotelStart("first_hotel", 36_000, 1, 4, 1),
            HotelSettings(seed=8402), scenario_definition_version="12",
        )

        self.assertFalse(run.locations.filter(code="lounge").exists())
        self.assertNotIn("read", run.locations.get(code="lobby").activities)
        self.assertNotIn("read", run.locations.get(code="room-001").activities)
        self.assertFalse(run.evidence.filter(
            predicate=EvidencePredicate.READING_PLACE_OFFERED.value,
        ).exists())

    def test_arrival_sourced_reading_knowledge_is_owner_scoped_and_idempotent(self):
        from world.v3.events import append_event

        run = create_run(
            HotelStart("first_hotel", 36_000, 4, 4, 1),
            HotelSettings(seed=8403), scenario_definition_version="13",
        )
        guest = Person.objects.create(
            run=run, code="guest-arriving", name="Arriving guest",
            role=Person.Role.GUEST, age=31, gender="unspecified",
            location=run.locations.get(code="lobby"),
        )
        arrival = append_event(
            run, "v3.guest.arrived", at=run.simulation_time,
            person_id=guest.pk, actors=(guest.code,),
            location_id=guest.location_id, payload={"arrival_id": 1},
        )

        seed_guest_reading_place_knowledge(run, guest, source_event=arrival)
        seed_guest_reading_place_knowledge(run, guest, source_event=arrival)

        facts = Evidence.objects.filter(
            run=run, owner=guest,
            predicate=EvidencePredicate.READING_PLACE_OFFERED.value,
        )
        self.assertEqual(set(facts.values_list("subject_code", flat=True)), {"lobby", "lounge"})
        self.assertEqual(facts.count(), 2)
        self.assertTrue(all(fact.event_id == arrival.pk for fact in facts))
        self.assertEqual(Evidence.objects.filter(
            run=run, owner__code__in=("guest-003", "guest-004"),
            predicate=EvidencePredicate.READING_PLACE_OFFERED.value,
        ).count(), 4)

    def test_stale_reading_option_revalidates_access_before_start(self):
        run, guest = self._run()
        choice = freeze_guest_choice(run.pk, guest.pk)
        option = next(item for item in choice.packet["options"]
                      if item["id"] == "reading:lounge")
        lounge = run.locations.get(code="lounge")
        lounge.access_roles = ["staff"]
        lounge.save(update_fields=["access_roles"])
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": option["id"]}}
        choice.save(update_fields=["status", "answer"])

        with self.assertRaises(DecisionError) as raised:
            apply_guest_choice(choice.pk)

        self.assertEqual(raised.exception.code, "recreation_unavailable")
        self.assertFalse(V3RecreationEpisode.objects.filter(run=run).exists())

    def test_tampered_reading_option_cannot_enter_restaurant_or_another_room(self):
        for target in ("restaurant", "room-004"):
            with self.subTest(target=target):
                run, guest = self._run(guest_count=4, seed=8404 + len(target))
                choice = freeze_guest_choice(run.pk, guest.pk)
                option = next(item for item in choice.packet["options"]
                              if item["id"] == "reading:lounge")
                option["target_location_id"] = target
                choice.status = V3ChoiceRequest.Status.ANSWERED
                choice.answer = {"answer": {"option_id": option["id"]}}
                choice.save(update_fields=["status", "answer", "packet"])

                with self.assertRaises(DecisionError) as raised:
                    apply_guest_choice(choice.pk)

                self.assertEqual(raised.exception.code, "recreation_unavailable")
                self.assertFalse(V3RecreationEpisode.objects.filter(run=run).exists())

    def test_reading_is_not_offered_after_owner_loses_public_place_knowledge(self):
        run, guest = self._run()
        Evidence.objects.filter(
            run=run, owner=guest, subject_code="lounge",
            predicate=EvidencePredicate.READING_PLACE_OFFERED.value,
        ).delete()

        choice = freeze_guest_choice(run.pk, guest.pk)

        targets = {item["target_location_id"] for item in choice.packet["options"]
                   if item["kind"] == "recreation_reading"}
        self.assertEqual(targets, {"room-001", "lobby"})
        self.assertNotIn("lounge", choice.packet["person"]["known_location_codes"])

    def test_saved_reading_route_is_rejected_after_its_edge_is_locked(self):
        run, guest = self._run()
        choice = freeze_guest_choice(run.pk, guest.pk)
        option = next(item for item in choice.packet["options"]
                      if item["id"] == "reading:lounge")
        lounge = run.locations.get(code="lounge")
        edge = run.connections.get(origin=guest.location, destination=lounge)
        edge.is_locked = True
        edge.save(update_fields=["is_locked"])
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": option["id"]}}
        choice.save(update_fields=["status", "answer"])

        with self.assertRaises(DecisionError) as raised:
            apply_guest_choice(choice.pk)

        self.assertEqual(raised.exception.code, "recreation_route_changed")

    def test_reading_cannot_start_during_another_personal_journey(self):
        run, guest = self._run()
        choice = freeze_guest_choice(run.pk, guest.pk)
        option = next(item for item in choice.packet["options"]
                      if item["id"] == "reading:lounge")
        V3WaterJourney.objects.create(
            run=run, person=guest, active_person=guest,
            source_location=run.locations.get(code="lobby"), choice_request=choice,
            status=V3WaterJourney.Status.TRAVELLING,
            route=[guest.location.code, "lobby"], started_at=run.simulation_time,
            arrival_due_at=run.simulation_time + 60,
        )
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": option["id"]}}
        choice.save(update_fields=["status", "answer"])

        with self.assertRaises(DecisionError) as raised:
            apply_guest_choice(choice.pk)

        self.assertEqual(raised.exception.code, "recreation_conflict")
        self.assertFalse(V3RecreationEpisode.objects.filter(run=run).exists())

    def test_lounge_reading_travel_and_activity_deadlines_survive_worker_replacement(self):
        run, guest = self._run()
        witness = Person.objects.create(
            run=run, code="guest-witness", name="Guest Witness", role=Person.Role.GUEST,
            age=32, gender="unspecified", location=run.locations.get(code="lounge"),
        )
        choice = freeze_guest_choice(run.pk, guest.pk)
        option = next(item for item in choice.packet["options"]
                      if item["id"] == "reading:lounge")
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": option["id"]}}
        choice.save(update_fields=["status", "answer"])

        _, _, applied = apply_guest_choice(choice.pk)
        episode = V3RecreationEpisode.objects.get(pk=applied["recreation_episode_id"])
        self.assertEqual(episode.status, V3RecreationEpisode.Status.TRAVELLING)
        self.assertEqual(episode.activity_code, "read")
        arrival_due_at = episode.arrival_due_at

        arrival_command, _ = submit_run_command(
            run.pk, idempotency_key="guest-reading-lounge-arrival",
            kind=RunCommand.Kind.ADVANCE,
        )
        first_worker = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        try:
            self.assertTrue(first_worker.run_once())
        finally:
            first_worker.close()
        episode.refresh_from_db()
        guest.refresh_from_db()
        arrival_command.refresh_from_db()
        self.assertEqual(arrival_command.status, "complete")
        self.assertEqual(episode.status, V3RecreationEpisode.Status.READING)
        self.assertEqual(episode.activity_started_at, arrival_due_at)
        self.assertEqual(episode.activity_due_at, arrival_due_at + 1200)
        self.assertEqual(guest.location_id, run.locations.get(code="lounge").pk)
        observation = Evidence.objects.get(
            run=run, owner=witness, predicate=EvidencePredicate.ACTIVITY_OBSERVED.value,
            event__kind="v3.guest.recreation_started",
        )
        self.assertEqual(observation.value["participants"], [guest.code])
        self.assertEqual(observation.value["activity_code"], "read")
        self.assertFalse(run.events.filter(kind="v3.guest.conversation_started").exists())

        finish_command, _ = submit_run_command(
            run.pk, idempotency_key="guest-reading-lounge-completion",
            kind=RunCommand.Kind.ADVANCE,
        )
        replacement = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        try:
            self.assertTrue(replacement.run_once())
        finally:
            replacement.close()
        episode.refresh_from_db()
        guest.refresh_from_db()
        finish_command.refresh_from_db()
        self.assertEqual(finish_command.status, "complete")
        self.assertEqual(episode.status, V3RecreationEpisode.Status.COMPLETE)
        self.assertEqual(episode.completed_at, arrival_due_at + 1200)
        self.assertEqual(guest.recreation, Decimal("0.266000000000"))
        self.assertEqual(run.events.filter(
            kind="v3.guest.recreation_completed", payload__episode_id=episode.pk,
        ).count(), 1)
        from world.history.event_history import public_run_events
        from world.history.person_history import _person_event_scope
        private_recreation_kinds = {
            "v3.guest.recreation_pressure_reached",
            "v3.guest.recreation_travel_started",
            "v3.guest.recreation_started",
            "v3.guest.recreation_completed",
            "v3.guest.recreation_interrupted",
            "v3.guest.activity_observed",
        }
        self.assertFalse(public_run_events(run).filter(
            kind__in=private_recreation_kinds,
        ).exists())
        guest_events = _person_event_scope(
            run_id=run.pk, person_code=guest.code, person_id=guest.pk,
        )
        self.assertEqual(set(guest_events.filter(
            kind__in=private_recreation_kinds,
        ).values_list("kind", flat=True)), {
            "v3.guest.recreation_travel_started",
            "v3.guest.recreation_started",
            "v3.guest.recreation_completed",
        })
        witness_events = _person_event_scope(
            run_id=run.pk, person_code=witness.code, person_id=witness.pk,
        )
        self.assertEqual(witness_events.filter(
            kind="v3.guest.activity_observed",
        ).count(), 2)
        guest.recreation = Decimal("0.450")
        guest.save(update_fields=["recreation"])
        later_choice = freeze_guest_choice(run.pk, guest.pk)
        from world.v3.presentation import _recent_history
        recent = _recent_history(later_choice)
        self.assertIn(
            "You read in the Lounge and felt some recreation relief.",
            {item.outcome for item in recent},
        )

    def test_housekeeping_response_interrupts_assigned_room_reading_without_relief(self):
        from world.codex import StaffJobName

        run, guest = self._run()
        choice = freeze_guest_choice(run.pk, guest.pk)
        option = next(item for item in choice.packet["options"]
                      if item["id"] == "reading:room-001")
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": option["id"]}}
        choice.save(update_fields=["status", "answer"])
        _, _, applied = apply_guest_choice(choice.pk)
        episode = V3RecreationEpisode.objects.get(pk=applied["recreation_episode_id"])
        self.assertEqual(episode.status, V3RecreationEpisode.Status.READING)

        room = guest.v3_room_assignment.room
        housekeeper = run.people.get(job_code=StaffJobName.HOUSEKEEPER.value)
        housekeeper.location = room
        housekeeper.save(update_fields=["location"])
        visit = V3HousekeepingVisit.objects.create(
            run=run, obligation=run.v3_housekeeping_obligations.get(room=room),
            housekeeper=housekeeper, route=[room.code], started_at=run.simulation_time,
            arrived_at=run.simulation_time, entry_response_deadline_at=run.simulation_time + 300,
            status=V3HousekeepingVisit.Status.ENTRY_PERMISSION_PENDING,
        )
        V3HousekeepingEntryResponse.objects.create(visit=visit, occupant=guest)
        append_event(
            run, "v3.housekeeping.work_key_used", at=run.simulation_time,
            person_id=housekeeper.pk, actors=(housekeeper.code,), location_id=room.pk,
            payload={"visit_id": visit.pk},
        )
        from world.v3.worker import _guest_choice_due

        self.assertTrue(next_choice_available(run))
        self.assertTrue(_guest_choice_due(guest, run))
        response = freeze_guest_choice(run.pk, guest.pk)
        stop = next(item for item in response.packet["options"]
                    if item["id"] == f"housekeeping-stop:{visit.pk}")
        response.status = V3ChoiceRequest.Status.ANSWERED
        response.answer = {"answer": {"option_id": stop["id"]}}
        response.save(update_fields=["status", "answer"])

        apply_guest_choice(response.pk)

        episode.refresh_from_db()
        guest.refresh_from_db()
        self.assertEqual(episode.status, V3RecreationEpisode.Status.INTERRUPTED)
        self.assertEqual(guest.recreation, Decimal("0.450"))
        from world.history.event_history import public_run_events
        from world.history.person_history import _person_event_scope
        self.assertFalse(public_run_events(run).filter(
            kind="v3.guest.recreation_interrupted",
        ).exists())
        self.assertTrue(_person_event_scope(
            run_id=run.pk, person_code=guest.code, person_id=guest.pk,
        ).filter(kind="v3.guest.recreation_interrupted").exists())

    def test_assigned_room_reading_is_not_offered_during_housekeeping_visit(self):
        from world.codex import StaffJobName

        run, guest = self._run()
        room = guest.v3_room_assignment.room
        housekeeper = run.people.get(job_code=StaffJobName.HOUSEKEEPER.value)
        housekeeper.location = room
        housekeeper.save(update_fields=["location"])
        visit = V3HousekeepingVisit.objects.create(
            run=run, obligation=run.v3_housekeeping_obligations.get(room=room),
            housekeeper=housekeeper, route=[room.code], started_at=run.simulation_time,
            arrived_at=run.simulation_time, entry_response_deadline_at=run.simulation_time + 300,
            status=V3HousekeepingVisit.Status.ENTRY_PERMISSION_PENDING,
        )
        V3HousekeepingEntryResponse.objects.create(visit=visit, occupant=guest)

        choice = freeze_guest_choice(run.pk, guest.pk)

        reading = {item["id"] for item in choice.packet["options"]
                   if item["kind"] == "recreation_reading"}
        self.assertNotIn("reading:room-001", reading)

    def test_frozen_assigned_room_reading_is_rejected_if_housekeeping_arrives(self):
        from world.codex import StaffJobName

        run, guest = self._run()
        choice = freeze_guest_choice(run.pk, guest.pk)
        option = next(item for item in choice.packet["options"]
                      if item["id"] == "reading:room-001")
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": option["id"]}}
        choice.save(update_fields=["status", "answer"])

        room = guest.v3_room_assignment.room
        housekeeper = run.people.get(job_code=StaffJobName.HOUSEKEEPER.value)
        housekeeper.location = room
        housekeeper.save(update_fields=["location"])
        visit = V3HousekeepingVisit.objects.create(
            run=run, obligation=run.v3_housekeeping_obligations.get(room=room),
            housekeeper=housekeeper, route=[room.code], started_at=run.simulation_time,
            arrived_at=run.simulation_time, entry_response_deadline_at=run.simulation_time + 300,
            status=V3HousekeepingVisit.Status.ENTRY_PERMISSION_PENDING,
        )
        V3HousekeepingEntryResponse.objects.create(visit=visit, occupant=guest)

        with self.assertRaises(DecisionError) as raised:
            apply_guest_choice(choice.pk)

        self.assertEqual(raised.exception.code, "recreation_conflict")
        self.assertFalse(V3RecreationEpisode.objects.filter(run=run, person=guest).exists())

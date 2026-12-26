from unittest.mock import patch

from django.test import TestCase

from world.codex import DecisionPacket
from world.knowledge import EvidenceKind, EvidencePredicate, EvidenceSubjectKind
from world.models import (
    Evidence,
    Person,
    V3GuestCheckIn,
    V3GuestRoomAssignment,
    V3ScheduledGuestArrival,
    WorldEvent,
)
from world.people.projections import serialize_person
from world.v3.hotel import HotelSettings, HotelStart
from world.v3.persistence import create_run
from world.v3.choices import freeze_arriving_guest_choice


class V3CheckInAwarenessTests(TestCase):
    def setUp(self):
        self.run = create_run(
            HotelStart("first_hotel", 50_400, 4, 4, 1),
            HotelSettings(seed=910_004),
            scenario_definition_version="8",
        )
        self.when = self.run.simulation_time
        self.lobby = self.run.locations.get(code="lobby")
        self.participant = self.run.people.get(code="guest-003")
        self.observer = self.run.people.get(code="guest-004")
        for person in (self.participant, self.observer):
            V3GuestRoomAssignment.objects.filter(person=person).delete()
            person.location = self.lobby
            person.save(update_fields=["location"])
        self.receptionist = self.run.people.get(code="receptionist-002")
        self.checkin = V3GuestCheckIn.objects.create(
            run=self.run,
            guest=self.participant,
            request_order=1,
            requested_at=self.when,
            patience_deadline=self.when + 900,
        )

    def _make_observer_arrival(self, person):
        V3ScheduledGuestArrival.objects.create(
            run=self.run,
            person=person,
            guest_code=person.code,
            arrival_order=100 + person.pk,
            due_at=self.when,
            arrived_at=self.when,
            status=V3ScheduledGuestArrival.Status.ARRIVED,
            next_checkin_prompt_at=self.when,
            profile={},
        )

    def _start_service(self):
        from world.v3.checkin import accept_checkin

        return accept_checkin(
            self.run,
            self.receptionist,
            self.checkin,
            self.when,
            commitment=V3GuestCheckIn.ServiceCommitment.VOLUNTARY,
        )

    def test_co_present_guest_gets_owner_evidence_history_and_later_reception_packet(self):
        traveller = Person.objects.create(
            run=self.run,
            code="guest-travelling-from-lobby",
            name="Guest in transit",
            role=Person.Role.GUEST,
            age=30,
            gender="unspecified",
            location=self.lobby,
        )
        V3GuestCheckIn.objects.create(
            run=self.run,
            guest=traveller,
            request_order=2,
            requested_at=self.when - 300,
            patience_deadline=self.when + 600,
            status=V3GuestCheckIn.Status.TRAVELLING,
            reserved_room=self.run.locations.get(code="room-002"),
            service_started_at=self.when - 300,
            remaining_service_seconds=0,
            travel_due_at=self.when + 60,
        )
        self._make_observer_arrival(self.observer)
        service = self._start_service()
        source = WorldEvent.objects.get(
            run=self.run,
            kind="v3.guest.checkin_service_started",
            person=self.participant,
        )
        from world.v3.awareness import record_checkin_service_observations

        record_checkin_service_observations(self.run, source)

        fact = Evidence.objects.get(
            run=self.run,
            owner=self.observer,
            predicate=EvidencePredicate.CHECKIN_SERVICE_OBSERVED.value,
            event=source,
        )
        self.assertEqual(fact.kind, EvidenceKind.OBSERVED.value)
        self.assertEqual(fact.subject_kind, EvidenceSubjectKind.EVENT.value)
        self.assertEqual(fact.learned_at, self.when)
        self.assertEqual(fact.effective_at, self.when)
        self.assertEqual(Evidence.objects.filter(
            run=self.run,
            owner=self.observer,
            predicate=EvidencePredicate.CHECKIN_SERVICE_OBSERVED.value,
            event=source,
        ).count(), 1)
        self.assertEqual(WorldEvent.objects.filter(
            run=self.run,
            person=self.observer,
            kind="v3.guest.checkin_service_observed",
        ).count(), 1)
        self.assertEqual(WorldEvent.objects.filter(
            run=self.run,
            kind="v3.guest.checkin_service_observation_batch_completed",
            payload__source_event_sequence=source.sequence,
        ).count(), 1)
        future_source = WorldEvent.objects.create(
            run=self.run,
            sequence=WorldEvent.objects.filter(run=self.run).order_by(
                "-sequence",
            ).values_list("sequence", flat=True).first() + 1,
            simulation_time=self.when + 1,
            kind="v3.guest.checkin_service_started",
            actors=[self.receptionist.code, self.participant.code],
            location=self.lobby,
        )
        Evidence.objects.create(
            run=self.run,
            owner=self.observer,
            subject_kind=EvidenceSubjectKind.EVENT.value,
            subject_code=f"world-event:{future_source.sequence}",
            predicate=EvidencePredicate.CHECKIN_SERVICE_OBSERVED.value,
            value={"event_kind": future_source.kind,
                   "participants": future_source.actors,
                   "location_code": "lobby"},
            kind=EvidenceKind.OBSERVED.value,
            source="v3.guest.checkin_service_started",
            learned_at=self.when + 1,
            effective_at=self.when + 1,
            event=future_source,
        )
        malformed_sources = (
            (EvidenceSubjectKind.WORLD.value, "world-event:"),
            (EvidenceSubjectKind.EVENT.value, "wrong-event:"),
        )
        for offset, (subject_kind, subject_prefix) in enumerate(malformed_sources, start=1):
            malformed_source = WorldEvent.objects.create(
                run=self.run,
                sequence=future_source.sequence + offset,
                simulation_time=self.when,
                kind="v3.guest.checkin_service_started",
                actors=[self.receptionist.code, self.participant.code],
                location=self.lobby,
            )
            subject_code = (f"world-event:{malformed_source.sequence}"
                            if subject_kind == EvidenceSubjectKind.WORLD.value
                            else f"{subject_prefix}{malformed_source.sequence}")
            Evidence.objects.create(
                run=self.run,
                owner=self.observer,
                subject_kind=subject_kind,
                subject_code=subject_code,
                predicate=EvidencePredicate.CHECKIN_SERVICE_OBSERVED.value,
                value={"event_kind": malformed_source.kind,
                       "participants": malformed_source.actors,
                       "location_code": "lobby"},
                kind=EvidenceKind.OBSERVED.value,
                source="v3.guest.checkin_service_started",
                learned_at=self.when,
                effective_at=self.when,
                event=malformed_source,
            )
        self.assertEqual(fact.value, {
            "event_kind": "v3.guest.checkin_service_started",
            "participants": [self.receptionist.code, self.participant.code],
            "location_code": "lobby",
        })
        self.assertNotIn("room_code", fact.value)
        self.assertNotIn("checkin_id", fact.value)
        self.assertFalse(Evidence.objects.filter(
            run=self.run,
            owner__in=(self.participant, self.receptionist, traveller),
            predicate=EvidencePredicate.CHECKIN_SERVICE_OBSERVED.value,
        ).exists())

        choice = freeze_arriving_guest_choice(self.run.pk, self.observer.pk)
        packet = DecisionPacket.model_validate(choice.packet)
        packet_facts = [item for item in packet.known_evidence
                        if item.predicate == EvidencePredicate.CHECKIN_SERVICE_OBSERVED.value]
        self.assertEqual(len(packet_facts), 1)
        self.assertEqual(packet_facts[0].source_event_sequence, source.sequence)
        self.assertEqual(packet_facts[0].value, fact.value)

        observer_detail = serialize_person(self.run, self.observer.code)
        self.assertTrue(any(
            item["predicate"] == EvidencePredicate.CHECKIN_SERVICE_OBSERVED.value
            and item["source_event_sequence"] == source.sequence
            for item in observer_detail["known_evidence"]
        ))
        self.assertFalse(any(
            item["source_event_sequence"] == future_source.sequence
            for item in observer_detail["known_evidence"]
        ))
        private_history = [event for event in observer_detail["events"]
                           if event["kind"] == "v3.guest.checkin_service_observed"]
        self.assertEqual(len(private_history), 1)
        self.assertEqual(private_history[0]["payload"]["source_event_sequence"], source.sequence)
        self.assertEqual(private_history[0]["payload"]["location_code"], "lobby")

        participant_detail = serialize_person(self.run, self.participant.code)
        self.assertFalse(any(
            item["predicate"] == EvidencePredicate.CHECKIN_SERVICE_OBSERVED.value
            for item in participant_detail["known_evidence"]
        ))
        self.assertFalse(any(
            event["kind"] == "v3.guest.checkin_service_observed"
            for event in participant_detail["events"]
        ))
        private_owner_ids = set(WorldEvent.objects.filter(
            run=self.run,
            kind="v3.guest.checkin_service_observed",
        ).values_list("person_id", flat=True))
        self.assertIn(self.observer.pk, private_owner_ids)
        self.assertNotIn(self.participant.pk, private_owner_ids)
        self.assertNotIn(self.receptionist.pk, private_owner_ids)
        self.assertNotIn(self.run.people.get(code="staff-head-chef").pk, private_owner_ids)
        from world.history.event_history import public_run_events
        self.assertFalse(public_run_events(self.run).filter(
            kind__in=("v3.guest.checkin_service_observed",
                      "v3.guest.checkin_service_observation_batch_completed"),
        ).exists())
        self.assertEqual(service.status, V3GuestCheckIn.Status.SERVICING)

    def test_empty_observer_set_is_not_recomputed_for_later_arrival(self):
        from world.v3.awareness import record_checkin_service_observations

        Person.objects.filter(run=self.run).exclude(
            pk__in=(self.participant.pk, self.receptionist.pk),
        ).update(location=self.run.locations.get(code="restaurant"))
        self._start_service()
        source = WorldEvent.objects.get(
            run=self.run,
            kind="v3.guest.checkin_service_started",
            person=self.participant,
        )
        self.assertFalse(Evidence.objects.filter(
            run=self.run,
            predicate=EvidencePredicate.CHECKIN_SERVICE_OBSERVED.value,
        ).exists())
        self.assertEqual(WorldEvent.objects.filter(
            run=self.run,
            kind="v3.guest.checkin_service_observation_batch_completed",
            payload__source_event_sequence=source.sequence,
        ).count(), 1)

        late_guest = Person.objects.create(
            run=self.run,
            code="guest-late-observer",
            name="Later guest",
            role=Person.Role.GUEST,
            age=30,
            gender="unspecified",
            location=self.lobby,
        )
        record_checkin_service_observations(self.run, source)

        self.assertFalse(Evidence.objects.filter(
            run=self.run,
            owner=late_guest,
            predicate=EvidencePredicate.CHECKIN_SERVICE_OBSERVED.value,
        ).exists())
        self.assertEqual(WorldEvent.objects.filter(
            run=self.run,
            kind="v3.guest.checkin_service_observed",
        ).count(), 0)

    def test_failure_after_first_observer_rolls_back_service_and_observations(self):
        from world.v3 import awareness

        original_append = awareness.append_event
        calls = 0

        def fail_after_first_owner_event(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise RuntimeError("injected observation write failure")
            return original_append(*args, **kwargs)

        with patch("world.v3.awareness.append_event", side_effect=fail_after_first_owner_event):
            with self.assertRaisesRegex(RuntimeError, "injected observation write failure"):
                self._start_service()

        self.checkin.refresh_from_db()
        self.assertEqual(self.checkin.status, V3GuestCheckIn.Status.WAITING)
        self.assertFalse(WorldEvent.objects.filter(
            run=self.run,
            kind="v3.guest.checkin_service_started",
            person=self.participant,
        ).exists())
        self.assertFalse(Evidence.objects.filter(
            run=self.run,
            predicate=EvidencePredicate.CHECKIN_SERVICE_OBSERVED.value,
        ).exists())
        self.assertFalse(WorldEvent.objects.filter(
            run=self.run,
            kind="v3.guest.checkin_service_observed",
        ).exists())

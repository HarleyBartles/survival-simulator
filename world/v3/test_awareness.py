from unittest.mock import patch

from django.test import TestCase

from world.codex import ActivityKindName, ActivityStageName, DecisionPacket
from world.knowledge import EvidenceKind, EvidencePredicate, EvidenceSubjectKind
from world.models import (
    Activity,
    Evidence,
    Person,
    V3GuestCheckIn,
    V3GuestRoomAssignment,
    V3ScheduledGuestArrival,
    WorldEvent,
    RunCommand,
)
from world.run_runtime_commands import (
    acquire_run_lease,
    claim_next_run_command,
    release_run_lease,
    submit_run_command,
)
from world.people.projections import serialize_person
from world.v3.hotel import HotelSettings, HotelStart
from world.v3.persistence import create_run, runtime_from_sql_snapshot, commit_preparation_boundary
from world.v3.choices import freeze_arriving_guest_choice
from uuid import uuid4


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

    def test_unspecified_gender_survives_packet_and_provider_but_is_omitted_from_narration(self):
        from world.decision import build_decision_body
        from world.v3.narrator_contract import narrator_input, narrator_payload

        self._make_observer_arrival(self.observer)
        choice = freeze_arriving_guest_choice(self.run.pk, self.observer.pk)
        packet = DecisionPacket.model_validate(choice.packet)

        self.assertEqual(packet.person.gender, "unspecified")
        provider_body, _ = build_decision_body(packet, "test-model")
        self.assertEqual(provider_body["state"]["person"]["gender"], "unspecified")
        narrative = narrator_input(packet)
        self.assertIsNone(narrative.person.gender)
        self.assertNotIn("gender", narrator_payload(narrative)["person"])

    def test_known_gender_is_unchanged_in_provider_and_narrator(self):
        from world.decision import build_decision_body
        from world.v3.narrator_contract import narrator_input, narrator_payload

        self._make_observer_arrival(self.observer)
        self.observer.gender = "nonbinary"
        self.observer.save(update_fields=["gender"])
        choice = freeze_arriving_guest_choice(self.run.pk, self.observer.pk)
        packet = DecisionPacket.model_validate(choice.packet)

        self.assertEqual(packet.person.gender, "nonbinary")
        provider_body, _ = build_decision_body(packet, "test-model")
        self.assertEqual(provider_body["state"]["person"]["gender"], "nonbinary")
        narrative = narrator_input(packet)
        self.assertEqual(narrative.person.gender, "nonbinary")
        self.assertEqual(narrator_payload(narrative)["person"]["gender"], "nonbinary")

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


class V3ScheduledArrivalAwarenessTests(TestCase):
    def test_seeded_attention_draw_is_stable_for_run_event_person_and_purpose(self):
        from world.v3.awareness import _guest_arrival_draw

        self.assertEqual(_guest_arrival_draw(910_006, 1, "guest-004"), 4_065)
        self.assertEqual(_guest_arrival_draw(910_006, 1, "staff-manager"), 133)
        self.assertEqual(_guest_arrival_draw(910_006, 1, "guest-004"),
                         _guest_arrival_draw(910_006, 1, "guest-004"))

    def _run_with_one_lobby_observer(self, seed):
        run = create_run(
            HotelStart("first_hotel", 50_400, 4, 4, 1),
            HotelSettings(seed=seed),
            scenario_definition_version="9",
        )
        observer = run.people.get(code="guest-004")
        V3GuestRoomAssignment.objects.filter(person=observer).delete()
        lobby = run.locations.get(code="lobby")
        restaurant = run.locations.get(code="restaurant")
        run.people.exclude(pk=observer.pk).update(location=restaurant)
        observer.location = lobby
        observer.save(update_fields=["location"])
        arrival = run.v3_scheduled_guest_arrivals.get(guest_code="guest-001")
        arrival.due_at = run.simulation_time + 1
        arrival.save(update_fields=["due_at"])
        return run, observer, arrival

    def _create_arrival_event(self, run, sequence_offset=1):
        last_sequence = (WorldEvent.objects.filter(run=run).order_by("-sequence")
                         .values_list("sequence", flat=True).first() or 0)
        return WorldEvent.objects.create(
            run=run, sequence=last_sequence + sequence_offset,
            simulation_time=run.simulation_time,
            kind="v3.guest.arrived", actors=["guest-arrival-source"],
            location=run.locations.get(code="lobby"), payload={},
        )

    def _advance_one_arrival(self, run, arrival, *, owner_id=None, generation=None,
                             command_id=None):
        owner_id = owner_id or uuid4()
        generation = generation or acquire_run_lease(run.pk, owner_id)
        if command_id is None:
            command, _ = submit_run_command(
                run.pk, idempotency_key=f"arrival-awareness-{run.pk}",
                kind=RunCommand.Kind.ADVANCE,
            )
            command_id = command.pk
            self.assertEqual(claim_next_run_command(run.pk, owner_id, generation).pk,
                             command_id)
        runtime = runtime_from_sql_snapshot(
            run.pk, owner_id=owner_id, fencing_generation=generation,
        )
        runtime.advance_to(arrival.due_at)
        result = commit_preparation_boundary(
            run.pk, runtime, arrival.due_at, owner_id=owner_id,
            fencing_generation=generation, command_id=command_id,
        )
        return owner_id, generation, command_id, result

    def test_boundary_persists_owner_evidence_into_later_reception_choice_and_history(self):
        run, observer, arrival = self._run_with_one_lobby_observer(910_005)
        run.v3_configuration = {
            **run.v3_configuration,
            "effective_settings": {
                **run.v3_configuration["effective_settings"],
                "guest_arrival_attention": {
                    "salience_basis_points": 10_000,
                    "engaged_attention_basis_points": 5_000,
                },
            },
        }
        run.save(update_fields=["scenario_manifest", "bootstrap_ruleset", "v3_configuration"])
        owner_id = uuid4()
        generation = acquire_run_lease(run.pk, owner_id)
        try:
            with patch("world.v3.awareness._guest_arrival_draw", return_value=0):
                _, _, _, result = self._advance_one_arrival(
                    run, arrival, owner_id=owner_id, generation=generation,
                )
        finally:
            release_run_lease(run.pk, owner_id, generation)

        source = WorldEvent.objects.get(run=run, kind="v3.guest.arrived", actors=["guest-001"])
        fact = Evidence.objects.filter(
            run=run, owner=observer, predicate="guest_arrival_observed", event=source,
        ).first()
        self.assertIsNotNone(fact)
        self.assertEqual(result["simulation_time"], arrival.due_at)
        self.assertEqual(source.payload["noticed_observer_codes"], [observer.code])
        self.assertEqual(fact.value, {"person_code": "guest-001", "location_code": "lobby"})
        self.assertEqual(fact.kind, EvidenceKind.OBSERVED.value)
        self.assertEqual(fact.learned_at, source.simulation_time)
        self.assertEqual(fact.effective_at, source.simulation_time)
        self.assertNotIn("age", fact.value)
        self.assertNotIn("needs", fact.value)
        self.assertNotIn("room_code", fact.value)

        V3ScheduledGuestArrival.objects.create(
            run=run, person=observer, guest_code=observer.code,
            arrival_order=100, due_at=run.simulation_time,
            arrived_at=run.simulation_time,
            next_checkin_prompt_at=run.simulation_time,
            profile={}, status=V3ScheduledGuestArrival.Status.ARRIVED,
        )
        choice = freeze_arriving_guest_choice(run.pk, observer.pk)
        packet = DecisionPacket.model_validate(choice.packet)
        packet_facts = [item for item in packet.known_evidence
                        if item.predicate == EvidencePredicate.GUEST_ARRIVAL_OBSERVED.value]
        self.assertEqual(len(packet_facts), 1)
        self.assertEqual(packet_facts[0].source_event_sequence, source.sequence)
        self.assertEqual(packet_facts[0].value, fact.value)

        observer_detail = serialize_person(run, observer.code)
        self.assertTrue(any(
            event["kind"] == "v3.guest.arrival_observed"
            and event["payload"]["source_event_sequence"] == source.sequence
            for event in observer_detail["events"]
        ))
        other_detail = serialize_person(run, "guest-003")
        self.assertFalse(any(
            item["predicate"] == EvidencePredicate.GUEST_ARRIVAL_OBSERVED.value
            for item in other_detail["known_evidence"]
        ))
        self.assertFalse(any(
            event["kind"] == "v3.guest.arrival_observed"
            for event in other_detail["events"]
        ))

        from world.history.event_history import public_event_payloads, public_run_events

        public = public_event_payloads(public_run_events(run))
        self.assertFalse(any(event["kind"] in {
            "v3.guest.arrival_observed",
            "v3.guest.arrival_observation_batch_completed",
        } for event in public))
        public_source = next(event for event in public if event["kind"] == "v3.guest.arrived")
        self.assertNotIn("noticed_observer_codes", public_source["payload"])

        from world.v3.awareness import record_guest_arrival_observations

        with patch("world.v3.awareness._guest_arrival_draw", return_value=0):
            record_guest_arrival_observations(run, source, ())
        self.assertEqual(Evidence.objects.filter(
            run=run, predicate=EvidencePredicate.GUEST_ARRIVAL_OBSERVED.value,
            event=source,
        ).count(), 1)
        self.assertEqual(WorldEvent.objects.filter(
            run=run, kind="v3.guest.arrival_observed", causal_event_sequence=source.sequence,
        ).count(), 1)
        self.assertEqual(WorldEvent.objects.filter(
            run=run, kind="v3.guest.arrival_observation_batch_completed",
            payload__source_event_sequence=source.sequence,
        ).count(), 1)

    def test_attention_thresholds_and_seeded_selection_are_stable(self):
        first, first_observer, _ = self._run_with_one_lobby_observer(910_006)
        second, second_observer, _ = self._run_with_one_lobby_observer(910_006)
        first_source = self._create_arrival_event(first)
        from world.v3.awareness import record_guest_arrival_observations

        # With two eligible people, ordinary and engaged thresholds are 4,000
        # and 2,000. The draw must be strictly below the threshold.
        engaged = first.people.get(code="staff-manager")
        with patch("world.v3.awareness._guest_arrival_draw", side_effect=lambda seed, seq, code: {
            first_observer.code: 4_000,
            engaged.code: 2_000,
        }[code]):
            record_guest_arrival_observations(
                first, first_source,
                ((first_observer.pk, first_observer.code, False),
                 (engaged.pk, engaged.code, True)),
            )
        first_source.refresh_from_db()
        self.assertEqual(first_source.payload["noticed_observer_codes"], [])

        # The empty batch is durable across replay, even if a replacement
        # worker supplies a different candidate snapshot.
        with patch("world.v3.awareness._guest_arrival_draw", return_value=0):
            record_guest_arrival_observations(first, first_source, ())
        first_source.refresh_from_db()
        self.assertEqual(first_source.payload["noticed_observer_codes"], [])

        # The same Run seed, source sequence and observer codes reproduce the
        # same owners on an independently created equivalent Run.
        selected_source = self._create_arrival_event(first, sequence_offset=2)
        same_sequence_source = self._create_arrival_event(second, sequence_offset=3)
        same_sequence_source.sequence = selected_source.sequence
        same_sequence_source.save(update_fields=["sequence"])
        second_engaged = second.people.get(code="staff-manager")
        with patch("world.v3.awareness._guest_arrival_draw", side_effect=lambda seed, seq, code: {
            first_observer.code: 3_999,
            engaged.code: 1_999,
        }[code]):
            record_guest_arrival_observations(
                first, selected_source,
                ((first_observer.pk, first_observer.code, False),
                 (engaged.pk, engaged.code, True)),
            )
        selected_source.refresh_from_db()
        with patch("world.v3.awareness._guest_arrival_draw", side_effect=lambda seed, seq, code: {
            second_observer.code: 3_999,
            second_engaged.code: 1_999,
        }[code]):
            record_guest_arrival_observations(
                second, same_sequence_source,
                ((second_observer.pk, second_observer.code, False),
                 (second_engaged.pk, second_engaged.code, True)),
            )
        same_sequence_source.refresh_from_db()
        self.assertEqual(selected_source.sequence, same_sequence_source.sequence)
        self.assertEqual(selected_source.payload["noticed_observer_codes"], [
            first_observer.code, engaged.code,
        ])
        self.assertEqual(selected_source.payload["noticed_observer_codes"],
                         same_sequence_source.payload["noticed_observer_codes"])

    def test_same_boundary_arrivals_share_pre_boundary_observers_and_exclude_traveller(self):
        run, observer, first_arrival = self._run_with_one_lobby_observer(910_008)
        second_arrival = run.v3_scheduled_guest_arrivals.get(guest_code="guest-002")
        second_arrival.due_at = first_arrival.due_at
        second_arrival.save(update_fields=["due_at"])

        traveller = run.people.get(code="guest-003")
        traveller.location = run.locations.get(code="lobby")
        traveller.save(update_fields=["location"])
        V3GuestCheckIn.objects.create(
            run=run, guest=traveller, request_order=100,
            requested_at=run.simulation_time, patience_deadline=first_arrival.due_at + 900,
            status=V3GuestCheckIn.Status.TRAVELLING,
            reserved_room=run.locations.get(code="room-003"),
            service_started_at=run.simulation_time,
            remaining_service_seconds=0,
            travel_due_at=first_arrival.due_at + 60,
        )

        run.v3_configuration = {
            **run.v3_configuration,
            "effective_settings": {
                **run.v3_configuration["effective_settings"],
                "guest_arrival_attention": {
                    "salience_basis_points": 10_000,
                    "engaged_attention_basis_points": 5_000,
                },
            },
        }
        run.save(update_fields=["v3_configuration"])
        owner_id = uuid4()
        generation = acquire_run_lease(run.pk, owner_id)
        try:
            with patch("world.v3.awareness._guest_arrival_draw", return_value=0):
                self._advance_one_arrival(
                    run, first_arrival, owner_id=owner_id, generation=generation,
                )
        finally:
            release_run_lease(run.pk, owner_id, generation)

        sources = list(WorldEvent.objects.filter(
            run=run, kind="v3.guest.arrived",
        ).order_by("sequence"))
        self.assertEqual({source.actors[0] for source in sources}, {"guest-001", "guest-002"})
        self.assertEqual(len(sources), 2)
        for source in sources:
            self.assertEqual(source.payload["noticed_observer_codes"], [observer.code])
            self.assertFalse(Evidence.objects.filter(
                run=run, owner=traveller, predicate=EvidencePredicate.GUEST_ARRIVAL_OBSERVED.value,
                event=source,
            ).exists())
        self.assertEqual(Evidence.objects.filter(
            run=run, predicate=EvidencePredicate.GUEST_ARRIVAL_OBSERVED.value,
        ).count(), 2)
        self.assertFalse(Evidence.objects.filter(
            run=run, owner__code__in=("guest-001", "guest-002"),
            predicate=EvidencePredicate.GUEST_ARRIVAL_OBSERVED.value,
        ).exists())

    def test_snapshot_marks_active_activity_and_checkin_service_participants_as_engaged(self):
        run, observer, _ = self._run_with_one_lobby_observer(910_009)
        lobby = run.locations.get(code="lobby")
        run.people.exclude(pk=observer.pk).update(location=run.locations.get(code="restaurant"))

        activity_person = run.people.get(code="cook-001")
        activity_person.location = lobby
        activity_person.save(update_fields=["location"])
        last_sequence = run.events.order_by("-sequence").values_list("sequence", flat=True).first()
        Activity.objects.create(
            run=run, person=activity_person,
            kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code="arrival-awareness-active",
            status=Activity.Status.RUNNING,
            origin=lobby, target=lobby, route=[], stage=ActivityStageName.SERVICE.value,
            created_sequence=last_sequence + 1,
            started_at=run.simulation_time, due_at=run.simulation_time + 300,
        )

        guest = run.people.get(code="guest-003")
        receptionist = run.people.filter(
            role=Person.Role.STAFF, job_code="receptionist",
        ).first()
        guest.location = lobby
        receptionist.location = lobby
        guest.save(update_fields=["location"])
        receptionist.save(update_fields=["location"])
        V3GuestCheckIn.objects.create(
            run=run, guest=guest, receptionist=receptionist,
            request_order=100, requested_at=run.simulation_time,
            patience_deadline=run.simulation_time + 900,
            status=V3GuestCheckIn.Status.SERVICING,
            reserved_room=run.locations.get(code="room-003"),
            service_started_at=run.simulation_time,
            service_due_at=run.simulation_time + 300,
        )

        from world.v3.awareness import snapshot_guest_arrival_observers

        snapshot = snapshot_guest_arrival_observers(run)
        self.assertEqual({code for _, code, _ in snapshot}, {
            observer.code, activity_person.code, guest.code, receptionist.code,
        })
        self.assertEqual(
            {code for _, code, engaged in snapshot if engaged},
            {activity_person.code, guest.code, receptionist.code},
        )

    def test_boundary_failure_rolls_back_arrival_and_worker_replay_completes_once(self):
        run, observer, arrival = self._run_with_one_lobby_observer(910_007)
        initial_revision = run.revision
        owner_id = uuid4()
        generation = acquire_run_lease(run.pk, owner_id)
        command, _ = submit_run_command(
            run.pk, idempotency_key=f"arrival-awareness-recovery-{run.pk}",
            kind=RunCommand.Kind.ADVANCE,
        )
        self.assertEqual(claim_next_run_command(run.pk, owner_id, generation).pk, command.pk)
        original_append = __import__("world.v3.awareness", fromlist=["append_event"]).append_event

        def fail_after_owner_history(*args, **kwargs):
            result = original_append(*args, **kwargs)
            if args[1] == "v3.guest.arrival_observed":
                raise RuntimeError("injected arrival observation write failure")
            return result

        try:
            runtime = runtime_from_sql_snapshot(
                run.pk, owner_id=owner_id, fencing_generation=generation,
            )
            runtime.advance_to(arrival.due_at)
            with (patch("world.v3.awareness.append_event", side_effect=fail_after_owner_history),
                  patch("world.v3.awareness._guest_arrival_draw", return_value=0)):
                with self.assertRaisesRegex(RuntimeError, "injected arrival observation write failure"):
                    commit_preparation_boundary(
                        run.pk, runtime, arrival.due_at, owner_id=owner_id,
                        fencing_generation=generation, command_id=command.pk,
                    )
            self.assertFalse(WorldEvent.objects.filter(
                run=run, kind="v3.guest.arrived", actors=["guest-001"],
            ).exists())
            self.assertFalse(Evidence.objects.filter(
                run=run, predicate=EvidencePredicate.GUEST_ARRIVAL_OBSERVED.value,
            ).exists())
            self.assertFalse(WorldEvent.objects.filter(
                run=run, kind__in=("v3.guest.arrival_observed",
                                   "v3.guest.arrival_observation_batch_completed"),
            ).exists())
            arrival.refresh_from_db()
            run.refresh_from_db()
            self.assertEqual(arrival.status, V3ScheduledGuestArrival.Status.PENDING)
            self.assertEqual(run.simulation_time, 50_400)
            self.assertEqual(run.revision, initial_revision)
        finally:
            release_run_lease(run.pk, owner_id, generation)

        replacement_owner = uuid4()
        replacement_generation = acquire_run_lease(run.pk, replacement_owner)
        try:
            reclaimed = claim_next_run_command(run.pk, replacement_owner, replacement_generation)
            self.assertEqual(reclaimed.pk, command.pk)
            with patch("world.v3.awareness._guest_arrival_draw", return_value=0):
                self._advance_one_arrival(
                    run, arrival, owner_id=replacement_owner,
                    generation=replacement_generation, command_id=command.pk,
                )
        finally:
            release_run_lease(run.pk, replacement_owner, replacement_generation)
        source = WorldEvent.objects.get(run=run, kind="v3.guest.arrived", actors=["guest-001"])
        self.assertTrue(Evidence.objects.filter(
            run=run, owner=observer, event=source,
            predicate=EvidencePredicate.GUEST_ARRIVAL_OBSERVED.value,
        ).exists())
        self.assertEqual(WorldEvent.objects.filter(
            run=run, kind="v3.guest.arrival_observed", causal_event_sequence=source.sequence,
        ).count(), 1)
        self.assertEqual(WorldEvent.objects.filter(
            run=run, kind="v3.guest.arrival_observation_batch_completed",
            payload__source_event_sequence=source.sequence,
        ).count(), 1)

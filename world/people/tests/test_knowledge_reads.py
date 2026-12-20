from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from world.codex import NoticeEventName
from world.models import Evidence, Person, WorldEvent
from world.scenario import create_storm_hotel_run
from world.people.knowledge_reads import _notice_interpretations_for_people
from world.services import freeze_decisions


class NoticeInterpretationProjectionTests(TestCase):
    def setUp(self):
        self.run = create_storm_hotel_run(person_count=20, seed=2300, provider="scripted")
        self.guests = list(self.run.people.filter(role=Person.Role.GUEST).order_by("id"))
        self.reception = self.run.locations.get(code="reception")
        self.board = WorldEvent.objects.create(
            run=self.run, sequence=self.run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=self.run.simulation_time, kind=NoticeEventName.POSTED.value,
            actors=["staff-manager"], location=self.reception,
            payload={"board_id": "reception-information-board", "audience": "guests",
                     "text": "Breakfast service is unavailable."},
        )
        self.next_sequence = self.board.sequence + 1

    def _read_with_evidence(self, person, *, sequence, learned_at, source="notice_read_interpretation",
                            text="Breakfast service is unavailable.", understood="Breakfast is unavailable.",
                            uncertainty=0.2, board_id="reception-information-board",
                            notice_sequence=None, kind=NoticeEventName.READ.value, actors=None,
                            reader_code=None, failure=None, event_run=None):
        payload = {"board_id": board_id,
                   "reader_code": reader_code if reader_code is not None else person.code,
                   "notice_event_sequence": (self.board.sequence if notice_sequence is None
                                             else notice_sequence)}
        if failure is not None:
            payload["failure"] = failure
        event = WorldEvent.objects.create(
            run=event_run or self.run, sequence=sequence, simulation_time=learned_at,
            kind=kind, actors=actors if actors is not None else [person.code], location=self.reception,
            payload=payload,
        )
        evidence = Evidence.objects.create(
            run=self.run, owner=person, subject_kind="event",
            subject_code=f"notice:{self.board.sequence if notice_sequence is None else notice_sequence}",
            predicate="notice_interpretation",
            value={"text": text, "best_understanding": understood, "uncertainty": uncertainty},
            kind="observed", source=source, learned_at=learned_at, effective_at=learned_at, event=event,
        )
        return event, evidence

    def test_invalid_newer_candidates_do_not_crowd_out_owner_beliefs_and_queries_batch_owners(self):
        selected = self.guests[:8]
        sequence = self.next_sequence
        for person in selected:
            self._read_with_evidence(person, sequence=sequence,
                                     learned_at=self.run.simulation_time + 1)
            sequence += 1
        for ordinal in range(30):
            for person in selected:
                self._read_with_evidence(
                    person, sequence=sequence, learned_at=self.run.simulation_time + 100 + ordinal,
                    source="untrusted_source",
                )
                sequence += 1

        with CaptureQueriesContext(connection) as two_owner_queries:
            two_owner = _notice_interpretations_for_people(
                self.run, selected[:2], self.run.simulation_time + 1_000,
            )
        with CaptureQueriesContext(connection) as eight_owner_queries:
            eight_owner = _notice_interpretations_for_people(
                self.run, selected, self.run.simulation_time + 1_000,
            )
        self.assertLessEqual(len(eight_owner_queries), len(two_owner_queries) + 2)

        for people, projection in ((selected[:2], two_owner), (selected, eight_owner)):
            for person in people:
                with self.subTest(person=person.code):
                    self.assertEqual(len(projection[person.code].beliefs), 1)
                    self.assertEqual(projection[person.code].beliefs[0].notice_event_sequence,
                                     self.board.sequence)
                    self.assertFalse(projection[person.code].has_older_interpretations)
        self.assertEqual(eight_owner[selected[0].code], two_owner[selected[0].code])

    def test_projection_caps_valid_beliefs_and_excludes_other_owners_and_staff(self):
        owner, other = self.guests[:2]
        sequence = self.next_sequence
        for ordinal in range(31):
            self._read_with_evidence(
                owner, sequence=sequence, learned_at=self.run.simulation_time + ordinal + 1,
            )
            sequence += 1
        projection = _notice_interpretations_for_people(
            self.run, [owner, other, self.run.people.get(code="staff-manager")],
            self.run.simulation_time + 100,
        )

        beliefs = projection[owner.code].beliefs
        self.assertEqual(len(beliefs), 30)
        self.assertEqual([belief.read_event_sequence for belief in beliefs],
                         sorted((belief.read_event_sequence for belief in beliefs), reverse=True))
        self.assertTrue(projection[owner.code].has_older_interpretations)
        self.assertEqual(projection[other.code].beliefs, [])
        self.assertFalse(projection[other.code].has_older_interpretations)
        self.assertEqual(projection["staff-manager"].beliefs, [])
        self.assertFalse(projection["staff-manager"].has_older_interpretations)

    def test_wrong_reader_source_failed_read_and_malformed_uncertainty_are_excluded(self):
        owner, other = self.guests[:2]
        sequence = self.next_sequence
        invalid = [
            {"actors": [other.code]},
            {"reader_code": other.code},
            {"source": "provider_diagnostics"},
            {"failure": "interpretation_failed"},
            {"uncertainty": True},
            {"board_id": "other-board"},
            {"notice_sequence": sequence + 100},
        ]
        for changes in invalid:
            self._read_with_evidence(owner, sequence=sequence, learned_at=self.run.simulation_time + 10,
                                     **changes)
            sequence += 1
        self._read_with_evidence(owner, sequence=sequence,
                                 learned_at=self.run.simulation_time + 1, source="notice_read_interpretation")

        projection = _notice_interpretations_for_people(
            self.run, [owner], self.run.simulation_time + 100,
        )[owner.code]
        self.assertEqual([belief.read_event_sequence for belief in projection.beliefs], [sequence])

    def test_read_text_must_match_the_source_post(self):
        owner = self.guests[0]
        self._read_with_evidence(owner, sequence=self.next_sequence,
                                 learned_at=self.run.simulation_time + 1)
        self.board.payload = {**self.board.payload, "text": "A different notice was posted."}
        self.board.save(update_fields=["payload"])

        projection = _notice_interpretations_for_people(
            self.run, [owner], self.run.simulation_time + 10,
        )[owner.code]

        self.assertEqual(projection.beliefs, [])

    def test_staff_freeze_receives_empty_notice_projection(self):
        run = create_storm_hotel_run(person_count=12, seed=2302, provider="scripted")
        staff = run.people.get(code="staff-manager")

        boundary = freeze_decisions(run, person_codes=[staff.code])

        packet = boundary.decisions.get(person=staff).packet
        self.assertEqual(packet["notice_interpretations"], {
            "beliefs": [], "has_older_interpretations": False,
        })

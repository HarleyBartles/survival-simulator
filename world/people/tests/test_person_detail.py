import json

from django.db.models.deletion import RestrictedError
from django.test import TestCase
from django.urls import reverse

from world.models import (Evidence, Person,
                          Run, WorldEvent)
from world.knowledge import EvidenceKind
from world.services import (_current_evidence_for_people, _knowledge_for_people,
                            create_run as _create_run,
                            record_corrective_evidence)


def create_run(*args, **kwargs):
    """Use legacy Runs for direct-service fixtures in this API test module.

    HTTP-created Runs and provider-attempt tests cover the version-1 contract.
    These fixtures predate runtime ownership and exercise unrelated API/service
    behavior through direct calls.
    """
    run = _create_run(*args, **kwargs)
    Run.objects.filter(pk=run.pk).update(provider_attempt_contract_version=None)
    run.provider_attempt_contract_version = None
    return run

class PersonDetailApiTests(TestCase):
    def test_person_detail_exposes_disputed_current_claim_with_both_sources(self):
        created = self.client.post(reverse("runs:list"),
                                   data=json.dumps({"provider": "scripted", "person_count": 12, "seed": 22}),
                                   content_type="application/json")
        self.assertEqual(created.status_code, 201)
        run = Run.objects.get(pk=created.json()["id"])
        person = run.people.get(code="staff-manager")
        for value, source in (("closed", "weather_service"), ("open", "guest_rumor")):
            Evidence.objects.create(
                run=run, owner=person, subject_kind="world", subject_code="road", predicate="status",
                value=value, kind=EvidenceKind.REPORTED.value, source=source,
                learned_at=run.simulation_time, effective_at=run.simulation_time,
            )

        detail = self.client.get(reverse("people:detail", args=[run.pk, person.code])).json()
        claim = next(item for item in detail["known_understanding"] if item["subject_id"] == "road")

        self.assertEqual(claim["status"], "disputed")
        self.assertIsNone(claim["value"])
        self.assertEqual({item["value"] for item in claim["evidence"]}, {"closed", "open"})
        self.assertEqual({item["source"] for item in claim["evidence"]}, {"weather_service", "guest_rumor"})

    def test_correction_changes_current_view_without_mutating_frozen_packet_or_evidence(self):
        run = create_run(person_count=12, seed=21, provider="scripted")
        owner = Person.objects.get(run=run, code="staff-manager")
        decision = owner.decisions.order_by("id").first()
        frozen_packet = decision.packet
        source_event = run.events.order_by("sequence").first()
        corrected = Evidence.objects.create(
            run=run, owner=owner, subject_kind="world", subject_code="road", predicate="status",
            value="open", kind=EvidenceKind.REPORTED.value, source="incorrect_report",
            event=source_event, learned_at=run.simulation_time, effective_at=run.simulation_time - 600,
        )
        event = WorldEvent.objects.create(
            run=run, sequence=run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=run.simulation_time, kind="road_status_correction",
            actors=[owner.code], payload={"corrects_source": corrected.source},
        )
        replacement = record_corrective_evidence(
            run=run, owner=owner, event=event, corrects=corrected, value="closed",
            kind=EvidenceKind.REPORTED.value, source="official_correction",
            learned_at=run.simulation_time, effective_at=run.simulation_time - 1_200,
        )

        detail = self.client.get(reverse("people:detail", args=[run.pk, owner.code])).json()
        claim = next(item for item in detail["known_understanding"] if item["subject_id"] == "road")
        decision.refresh_from_db()

        self.assertEqual((claim["status"], claim["value"], claim["effective_at"]),
                         ("corrected", "closed", run.simulation_time - 1_200))
        self.assertEqual(replacement.corrects_id, corrected.pk)
        self.assertEqual(corrected.value, "open")
        self.assertEqual(decision.packet, frozen_packet)
        self.assertEqual(detail["known_evidence"][-1]["corrects_event_sequence"], source_event.sequence)

    def test_correction_cannot_cross_owner_or_run_boundaries(self):
        first = create_run(person_count=12, seed=18, provider="scripted")
        second = create_run(person_count=12, seed=17, provider="scripted")
        owner = first.people.get(code="staff-manager")
        other_person = first.people.get(code="guest-001")
        second_owner = second.people.get(code="staff-manager")
        original = Evidence.objects.create(
            run=first, owner=other_person, subject_kind="world", subject_code="road", predicate="status",
            value="open", kind=EvidenceKind.REPORTED.value, source="wrong-owner",
            learned_at=first.simulation_time, effective_at=first.simulation_time,
        )
        owner_event = first.events.get(kind="simulation_started")
        other_run_evidence = Evidence.objects.create(
            run=second, owner=second_owner, subject_kind="world", subject_code="road", predicate="status",
            value="open", kind=EvidenceKind.REPORTED.value, source="other-run",
            learned_at=second.simulation_time, effective_at=second.simulation_time,
        )

        with self.assertRaisesRegex(ValueError, "one person's knowledge"):
            record_corrective_evidence(
                run=first, owner=owner, event=owner_event, corrects=original, value="closed",
                kind=EvidenceKind.REPORTED.value, source="invalid-owner-correction",
                learned_at=owner_event.simulation_time, effective_at=owner_event.simulation_time,
            )
        with self.assertRaisesRegex(ValueError, "one run"):
            record_corrective_evidence(
                run=first, owner=owner, event=owner_event, corrects=other_run_evidence, value="closed",
                kind=EvidenceKind.REPORTED.value, source="invalid-run-correction",
                learned_at=owner_event.simulation_time, effective_at=owner_event.simulation_time,
            )

    def test_correction_link_restricts_individual_source_deletion(self):
        run = create_run(person_count=12, seed=24, provider="scripted")
        owner = run.people.get(code="staff-manager")
        source_event = run.events.order_by("sequence").first()
        original = Evidence.objects.create(
            run=run, owner=owner, subject_kind="world", subject_code="road", predicate="status",
            value="open", kind=EvidenceKind.REPORTED.value, source="incorrect-report",
            event=source_event, learned_at=run.simulation_time, effective_at=run.simulation_time,
        )
        correction_event = WorldEvent.objects.create(
            run=run, sequence=run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=run.simulation_time, kind="road_status_correction",
            actors=[owner.code], payload={},
        )
        correction = record_corrective_evidence(
            run=run, owner=owner, event=correction_event, corrects=original, value="closed",
            kind=EvidenceKind.REPORTED.value, source="official-correction",
            learned_at=run.simulation_time, effective_at=run.simulation_time,
        )
        self.assertEqual(correction.corrects_id, original.pk)

        with self.assertRaises(RestrictedError):
            original.delete()

    def test_current_claim_batch_is_one_owner_scoped_as_of_query(self):
        run = create_run(person_count=12, seed=20, provider="scripted")
        expected_people = {"staff-manager", "staff-reception", "staff-reception-2"}
        people = list(run.people.filter(code__in=expected_people).order_by("id"))
        self.assertEqual({person.code for person in people}, expected_people)
        self.assertEqual(len(people), 3)

        with self.assertNumQueries(1):
            claims = _current_evidence_for_people(run, people, run.simulation_time)

        self.assertEqual(set(claims), {person.code for person in people})
        for person in people:
            self.assertTrue(claims[person.code])
            self.assertTrue(all(item.owner_id == person.code and item.learned_at <= run.simulation_time
                                for item in claims[person.code]))

    def test_person_detail_excludes_evidence_learned_after_simulation_time(self):
        created = self.client.post(reverse("runs:list"),
                                   data=json.dumps({"provider": "scripted", "person_count": 12, "seed": 23}),
                                   content_type="application/json")
        self.assertEqual(created.status_code, 201)
        run = Run.objects.get(pk=created.json()["id"])
        person = run.people.order_by("id").first()
        Evidence.objects.create(run=run, owner=person, subject_kind="world", subject_code="road",
                                predicate="status", value="closed", kind=EvidenceKind.REPORTED.value,
                                source="boundary_report", learned_at=run.simulation_time,
                                effective_at=run.simulation_time)
        Evidence.objects.create(run=run, owner=person, subject_kind="world", subject_code="road",
                                predicate="status", value="open", kind=EvidenceKind.REPORTED.value,
                                source="future_report", learned_at=run.simulation_time + 1,
                                effective_at=run.simulation_time)

        detail = self.client.get(reverse("people:detail", args=[run.pk, person.code])).json()
        evidence = [item for item in detail.get("known_evidence", [])
                    if item["source"] in {"boundary_report", "future_report"}]

        self.assertEqual([item["source"] for item in evidence], ["boundary_report"])
        self.assertEqual(evidence[0]["learned_at"], run.simulation_time)
        self.assertEqual(evidence[0]["effective_at"], run.simulation_time)

    def test_candidate_evidence_batch_is_owner_scoped_time_bounded_and_capped(self):
        created = self.client.post(reverse("runs:list"),
                                   data=json.dumps({"provider": "scripted", "person_count": 12, "seed": 24}),
                                   content_type="application/json")
        self.assertEqual(created.status_code, 201)
        run = Run.objects.get(pk=created.json()["id"])
        people = list(run.people.order_by("id")[:2])
        as_of = run.simulation_time + 100
        for person in people:
            Evidence.objects.create(
                run=run, owner=person, subject_kind="world", subject_code="road", predicate="status",
                value="closed", kind=EvidenceKind.REPORTED.value, source=f"road-{person.code}",
                learned_at=as_of - 40, effective_at=as_of - 40,
            )
            for ordinal in range(31):
                Evidence.objects.create(
                    run=run, owner=person, subject_kind="event", subject_code=f"event-{ordinal}",
                    predicate="occurred", value={"ordinal": ordinal}, kind=EvidenceKind.EXPERIENCED.value,
                    source=f"source-{person.code}-{ordinal:02}",
                    learned_at=as_of - 31 + ordinal, effective_at=as_of - 31 + ordinal,
                )
            Evidence.objects.create(
                run=run, owner=person, subject_kind="world", subject_code="road", predicate="status",
                value="open", kind=EvidenceKind.REPORTED.value, source=f"future-{person.code}",
                learned_at=as_of + 1, effective_at=as_of,
            )

        with self.assertNumQueries(1):
            evidence_by_person = _knowledge_for_people(run, people, as_of)

        self.assertEqual(set(evidence_by_person), {person.code for person in people})
        current_by_person = _current_evidence_for_people(run, people, as_of)
        self.assertEqual(set(current_by_person), {person.code for person in people})
        for person in people:
            with self.subTest(person=person.code):
                records = evidence_by_person[person.code]
                self.assertEqual(len(records), 30)
                self.assertTrue(all(item.owner_id == person.code for item in records))
                self.assertEqual(records[0].source, f"source-{person.code}-01")
                self.assertEqual(records[-1].source, f"source-{person.code}-30")
                self.assertIn(f"road-{person.code}",
                              {item.source for item in current_by_person[person.code]})

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from world.codex import ActivityKindName, ActivityStageName, MealServiceEventName
from world.models import Activity, Boundary, DecisionRequest, Evidence, WorldEvent
from world.scenario import create_storm_hotel_run


class PersonHistoryApiTests(TestCase):
    def setUp(self):
        self.run = create_storm_hotel_run(person_count=12, seed=2026121301, provider="scripted")
        self.person = self.run.people.get(code="guest-001")
        self.other_person = self.run.people.exclude(pk=self.person.pk).first()
        self.location = self.person.location

    def detail_url(self, run=None, person=None):
        return reverse("people:detail", args=[run or self.run.pk, person or self.person.code])

    def history_url(self, stream, run=None, person=None):
        return reverse("history:person-history", args=[run or self.run.pk, person or self.person.code, stream])

    def add_decisions(self, count):
        first_sequence = (self.run.boundaries.order_by("-sequence").values_list("sequence", flat=True).first() or 0) + 1
        for offset in range(count):
            sequence = first_sequence + offset
            boundary = Boundary.objects.create(
                run=self.run,
                sequence=sequence,
                simulation_time=self.run.simulation_time + sequence,
                status=Boundary.Status.APPLIED,
                base_revision=self.run.revision,
            )
            DecisionRequest.objects.create(
                boundary=boundary,
                person=self.person,
                status=DecisionRequest.Status.APPLIED,
                packet={"options": [{"id": f"option-{offset}", "label": f"Choice {offset}"}]},
                reasons=["test history"],
                answer={"option_id": f"option-{offset}"},
                provider_evidence={"attempts": [{"provider": "scripted", "outcome": "answered"}]},
            )

    def add_activities(self, count):
        first_sequence = (self.run.events.order_by("-sequence").values_list("sequence", flat=True).first() or 0) + 1
        for offset in range(count):
            Activity.objects.create(
                run=self.run,
                person=self.person,
                kind=ActivityKindName.PERSONAL_ACTIVITY.value,
                activity_code=f"test-{offset}",
                status=Activity.Status.COMPLETE,
                origin=self.location,
                target=self.location,
                route=[],
                stage=ActivityStageName.SERVICE.value,
                created_sequence=first_sequence + offset,
                started_at=self.run.simulation_time + offset,
                due_at=self.run.simulation_time + offset + 1,
                completed_at=self.run.simulation_time + offset + 1,
            )

    def add_actor_events(self, count):
        first_sequence = (self.run.events.order_by("-sequence").values_list("sequence", flat=True).first() or 0) + 1
        for offset in range(count):
            WorldEvent.objects.create(
                run=self.run,
                sequence=first_sequence + offset,
                simulation_time=self.run.simulation_time + offset,
                kind="test_person_event",
                actors=[self.person.code, self.other_person.code],
                location=self.location,
                payload={"private_detail": "not for history response", "recipient_id": self.other_person.code},
            )

    def test_bounded_person_detail_keeps_only_latest_window_and_default_remains_full(self):
        old_decision_count = self.person.decisions.count()
        old_activity_count = self.person.activities.count()
        old_event_count = self.run.events.filter(actors__contains=[self.person.code]).count()
        self.add_decisions(55)
        self.add_activities(55)
        self.add_actor_events(55)

        legacy = self.client.get(self.detail_url()).json()
        bounded_response = self.client.get(self.detail_url() + "?history=bounded")
        self.assertEqual(bounded_response.status_code, 200)
        bounded = bounded_response.json()

        self.assertEqual(len(legacy["decision_history"]), old_decision_count + 55)
        self.assertEqual(len(legacy["activities"]), old_activity_count + 55)
        self.assertEqual(len(legacy["events"]), old_event_count + 55)
        self.assertEqual(len(bounded["decision_history"]), 50)
        self.assertEqual(len(bounded["activities"]), 50)
        self.assertEqual(len(bounded["events"]), 50)
        self.assertEqual(bounded["decision_history"][-1]["answer"]["option_id"], "option-54")
        self.assertEqual(bounded["history_has_older"], {
            "decision_history": True,
            "activities": True,
            "events": True,
        })
        self.assertEqual(legacy["events"][-1]["payload"]["private_detail"],
                         "not for history response")
        self.assertNotIn("payload", bounded["events"][-1])

    def test_decision_pages_are_exclusive_and_do_not_expose_packets(self):
        self.add_decisions(7)
        with CaptureQueriesContext(connection) as queries:
            first = self.client.get(self.history_url("decisions"), {"limit": 3})
        self.assertEqual(first.status_code, 200)
        decision_queries = [query["sql"].upper() for query in queries
                            if "WORLD_DECISIONREQUEST" in query["sql"].upper()]
        self.assertEqual(len(decision_queries), 1)
        self.assertIn("LIMIT 4", decision_queries[0])
        self.assertNotIn("COUNT(", decision_queries[0])
        self.assertEqual([item["answer"]["option_id"] for item in first.json()["records"]],
                         ["option-4", "option-5", "option-6"])
        self.assertTrue(first.json()["has_older"])
        cursor = first.json()["next_cursor"]
        second = self.client.get(self.history_url("decisions"), {"limit": 3, "before_id": cursor})
        self.assertEqual([item["answer"]["option_id"] for item in second.json()["records"]],
                         ["option-1", "option-2", "option-3"])
        self.assertTrue(second.json()["has_older"])
        self.assertNotIn("packet", second.json()["records"][0])
        third = self.client.get(self.history_url("decisions"), {"limit": 3,
                                 "before_id": second.json()["next_cursor"]})
        self.assertEqual([item["answer"]["option_id"] for item in third.json()["records"]],
                         ["option-0"])
        self.assertFalse(third.json()["has_older"])
        all_ids = [item["id"] for page in (first, second, third) for item in page.json()["records"]]
        self.assertEqual(len(all_ids), len(set(all_ids)))

    def test_activity_pages_use_created_sequence_and_id_tie_break(self):
        self.add_activities(5)
        tied_sequence = self.run.events.order_by("-sequence").first().sequence + 100
        activities = list(self.person.activities.order_by("-pk")[:2])
        activities[0].created_sequence = tied_sequence
        activities[0].save(update_fields=["created_sequence"])
        activities[1].created_sequence = tied_sequence
        activities[1].save(update_fields=["created_sequence"])

        with CaptureQueriesContext(connection) as queries:
            first = self.client.get(self.history_url("activities"), {"limit": 2})
        self.assertEqual(first.status_code, 200)
        activity_queries = [query["sql"].upper() for query in queries
                            if "WORLD_ACTIVITY" in query["sql"].upper()]
        self.assertEqual(len(activity_queries), 1)
        self.assertIn("LIMIT 3", activity_queries[0])
        self.assertNotIn("COUNT(", activity_queries[0])
        self.assertEqual([item["activity_code"] for item in first.json()["records"]],
                         ["test-3", "test-4"])
        self.assertTrue(first.json()["has_older"])
        cursor = first.json()["next_cursor"]
        second = self.client.get(self.history_url("activities"), {
            "limit": 3,
            "before_created_sequence": cursor["created_sequence"],
            "before_id": cursor["id"],
        })
        first_ids = {item["id"] for item in first.json()["records"]}
        second_ids = {item["id"] for item in second.json()["records"]}
        self.assertFalse(first_ids & second_ids)
        self.assertEqual(len(second.json()["records"]), 3)

    def test_actor_event_pages_are_person_scoped_payload_free_and_sql_limited(self):
        self.add_actor_events(7)
        WorldEvent.objects.create(
            run=self.run,
            sequence=self.run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=self.run.simulation_time + 100,
            kind=MealServiceEventName.SEAT_QUEUE_JOINED.value,
            actors=[self.person.code],
            location=self.location,
            payload={"people_ahead": [self.other_person.code], "private_detail": "secret"},
        )

        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(self.history_url("events"), {"limit": 2})
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(len(payload["records"]), 2)
        self.assertTrue(payload["has_older"])
        self.assertNotIn("payload", payload["records"][-1])
        serialized = str(payload)
        self.assertNotIn("people_ahead", serialized)
        self.assertNotIn("private_detail", serialized)
        event_queries = [query["sql"].upper() for query in queries
                         if "WORLD_WORLDEVENT" in query["sql"].upper()]
        self.assertEqual(len(event_queries), 1)
        self.assertIn("LIMIT 3", event_queries[0])
        self.assertNotIn("COUNT(", event_queries[0])
        self.assertNotIn("PAYLOAD", event_queries[0].split(" FROM ")[0])
        first_sequences = [item["sequence"] for item in payload["records"]]
        second = self.client.get(self.history_url("events"), {
            "limit": 2, "before_sequence": payload["next_cursor"],
        })
        self.assertEqual(second.status_code, 200)
        second_sequences = [item["sequence"] for item in second.json()["records"]]
        self.assertEqual(len(set(first_sequences + second_sequences)), len(first_sequences) + len(second_sequences))
        self.assertLess(max(second_sequences), min(first_sequences))

        with CaptureQueriesContext(connection) as detail_queries:
            bounded_detail = self.client.get(self.detail_url() + "?history=bounded")
        self.assertEqual(bounded_detail.status_code, 200)
        bounded_event_queries = [query["sql"].upper() for query in detail_queries
                                 if "WORLD_WORLDEVENT" in query["sql"].upper()
                                 and "ACTORS" in query["sql"].upper()
                                 and "LIMIT 51" in query["sql"].upper()]
        self.assertEqual(len(bounded_event_queries), 1)
        self.assertTrue(all("PAYLOAD" not in sql.split(" FROM ")[0]
                            for sql in bounded_event_queries))

    def test_foreign_person_event_and_invalid_requests_do_not_leak_history(self):
        self.add_actor_events(2)
        other_run = create_storm_hotel_run(person_count=12, seed=2026121302, provider="scripted")
        foreign_person = other_run.people.get(code=self.person.code)
        WorldEvent.objects.create(
            run=other_run,
            sequence=other_run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=10,
            kind="foreign_run_event",
            actors=[foreign_person.code],
            payload={"private_detail": "foreign"},
        )
        own = self.client.get(self.history_url("events"), {"limit": 20})
        self.assertEqual(own.status_code, 200)
        self.assertNotIn("foreign_run_event", str(own.json()))
        self.assertNotIn("foreign", str(own.json()))
        Evidence.objects.create(
            run=self.run,
            owner=self.other_person,
            subject_kind="world",
            subject_code="private-subject",
            predicate="status",
            value="foreign-owner-value",
            kind="reported",
            source="private-source",
            learned_at=self.run.simulation_time,
            effective_at=self.run.simulation_time,
        )
        foreign_boundary = Boundary.objects.create(
            run=other_run,
            sequence=(other_run.boundaries.order_by("-sequence")
                     .values_list("sequence", flat=True).first() or 0) + 1,
            simulation_time=other_run.simulation_time + 1000,
            status=Boundary.Status.APPLIED,
            base_revision=other_run.revision,
        )
        DecisionRequest.objects.create(
            boundary=foreign_boundary,
            person=self.person,
            status=DecisionRequest.Status.APPLIED,
            packet={"options": [{"id": "cross-run-boundary-choice", "label": "Foreign"}]},
            answer={"option_id": "cross-run-boundary-choice"},
        )
        Activity.objects.create(
            run=other_run,
            person=self.person,
            kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code="cross-run-person-activity",
            status=Activity.Status.COMPLETE,
            origin=self.location,
            target=self.location,
            route=[],
            stage=ActivityStageName.SERVICE.value,
            created_sequence=1,
            started_at=other_run.simulation_time,
            due_at=other_run.simulation_time + 1,
            completed_at=other_run.simulation_time + 1,
        )
        bounded_detail = self.client.get(self.detail_url() + "?history=bounded")
        self.assertNotIn("foreign-owner-value", str(bounded_detail.json()))
        self.assertNotIn("private-subject", str(bounded_detail.json()))
        self.assertNotIn("cross-run-boundary-choice", str(bounded_detail.json()))
        self.assertNotIn("cross-run-person-activity", str(bounded_detail.json()))

        Activity.objects.create(
            run=self.run,
            person=self.other_person,
            kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code="foreign-owner-activity",
            status=Activity.Status.COMPLETE,
            origin=self.location,
            target=self.location,
            route=[],
            stage=ActivityStageName.SERVICE.value,
            created_sequence=(self.run.events.order_by("-sequence").first().sequence + 1),
            started_at=self.run.simulation_time,
            due_at=self.run.simulation_time + 1,
            completed_at=self.run.simulation_time + 1,
        )
        own_activities = self.client.get(self.history_url("activities"), {"limit": 100})
        self.assertEqual(own_activities.status_code, 200)
        self.assertNotIn("foreign-owner-activity", str(own_activities.json()))

        foreign_boundary = Boundary.objects.create(
            run=self.run,
            sequence=((self.run.boundaries.order_by("-sequence")
                       .values_list("sequence", flat=True).first() or 0) + 1),
            simulation_time=self.run.simulation_time + 1000,
            status=Boundary.Status.APPLIED,
            base_revision=self.run.revision,
        )
        DecisionRequest.objects.create(
            boundary=foreign_boundary,
            person=self.other_person,
            status=DecisionRequest.Status.APPLIED,
            packet={"private_packet": "foreign owner"},
            answer={"option_id": "other-person-secret"},
        )
        owner_decisions = self.client.get(self.history_url("decisions"), {"limit": 100})
        self.assertEqual(owner_decisions.status_code, 200)
        self.assertNotIn("other-person-secret", str(owner_decisions.json()))

        for stream, params in (("unknown", {}), ("events", {"limit": "101"}),
                               ("events", {"before_sequence": "0"})):
            with self.subTest(stream=stream, params=params):
                self.assertEqual(self.client.get(self.history_url(stream), params).status_code, 400)
        self.assertEqual(self.client.get(self.history_url("events", run=999999)).status_code, 404)
        self.assertEqual(self.client.get(self.history_url("events", person="missing")).status_code, 404)

    def test_default_detail_contract_is_unchanged_and_bounded_mode_is_explicit(self):
        default = self.client.get(self.detail_url())
        bounded = self.client.get(self.detail_url() + "?history=bounded")
        self.assertEqual(default.status_code, 200)
        self.assertEqual(bounded.status_code, 200)
        self.assertNotIn("history_has_older", default.json())
        self.assertIn("history_has_older", bounded.json())
        self.assertEqual(self.client.get(self.detail_url() + "?history=unknown").status_code, 400)

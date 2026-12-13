from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from world.codex import MealServiceEventName
from world.models import Run, WorldEvent
from world.services import serialize_run


class RunEventHistoryApiTests(TestCase):
    def setUp(self):
        self.run = Run.objects.create(seed=101)
        self.other_run = Run.objects.create(seed=202)
        for sequence in range(1, 7):
            WorldEvent.objects.create(
                run=self.run,
                sequence=sequence,
                simulation_time=sequence * 60,
                kind="test_event",
                actors=[f"person-{sequence}"],
                payload={"sequence": sequence},
            )
        WorldEvent.objects.create(
            run=self.other_run,
            sequence=3,
            simulation_time=180,
            kind="other_run_event",
        )

    def get_page(self, **params):
        return self.client.get(reverse("run-event-history", args=[self.run.pk]), params)

    def test_default_page_returns_latest_events_ascending(self):
        response = self.get_page()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["limit"], 50)
        self.assertEqual([event["sequence"] for event in response.json()["events"]],
                         [1, 2, 3, 4, 5, 6])
        self.assertFalse(response.json()["has_older"])

    def test_cursor_pages_are_exclusive_ordered_and_scoped_to_one_run(self):
        first = self.get_page(limit=2)
        self.assertEqual(first.status_code, 200)
        self.assertEqual([event["sequence"] for event in first.json()["events"]], [5, 6])
        self.assertTrue(first.json()["has_older"])
        self.assertEqual(first.json()["next_before_sequence"], 5)

        second = self.get_page(limit=2, before_sequence=first.json()["next_before_sequence"])
        self.assertEqual([event["sequence"] for event in second.json()["events"]], [3, 4])
        self.assertTrue(second.json()["has_older"])
        third = self.get_page(limit=2, before_sequence=second.json()["next_before_sequence"])
        self.assertEqual([event["sequence"] for event in third.json()["events"]], [1, 2])
        self.assertFalse(third.json()["has_older"])
        self.assertIsNone(third.json()["next_before_sequence"])

        combined = ([event["sequence"] for page in (first, second, third)
                     for event in page.json()["events"]])
        self.assertEqual(combined, [5, 6, 3, 4, 1, 2])
        all_events = [event for page in (first, second, third) for event in page.json()["events"]]
        self.assertEqual({event["kind"] for event in all_events}, {"test_event"})
        self.assertEqual(len({event["sequence"] for event in all_events}), 6)

    def test_page_query_is_limited_in_sql_without_a_count_query(self):
        with CaptureQueriesContext(connection) as queries:
            response = self.get_page(limit=2)

        self.assertEqual(response.status_code, 200)
        event_queries = [query["sql"].upper() for query in queries
                         if "WORLD_WORLDEVENT" in query["sql"].upper()]
        self.assertEqual(len(event_queries), 1)
        self.assertIn("LIMIT 3", event_queries[0])
        self.assertNotIn("COUNT(", event_queries[0])

    def test_event_projection_matches_run_detail_and_redacts_seat_queue_payload(self):
        WorldEvent.objects.create(
            run=self.run,
            sequence=7,
            simulation_time=420,
            kind=MealServiceEventName.SEAT_QUEUE_JOINED.value,
            actors=["person-7"],
            payload={"people_ahead": ["person-1"], "reason_code": "table_full"},
        )
        response = self.get_page(limit=1)
        self.assertEqual(response.status_code, 200)
        event = response.json()["events"][0]
        detail_event = serialize_run(self.run)["events"][-1]
        self.assertEqual(event, detail_event)
        self.assertNotIn("people_ahead", event["payload"])

    def test_invalid_parameters_and_missing_run_return_api_errors(self):
        for params in ({"limit": "0"}, {"limit": "101"}, {"limit": "nope"},
                       {"before_sequence": "0"}, {"before_sequence": "4.5"}):
            with self.subTest(params=params):
                self.assertEqual(self.get_page(**params).status_code, 400)
        missing = self.client.get(reverse("run-event-history", args=[999999]))
        self.assertEqual(missing.status_code, 404)

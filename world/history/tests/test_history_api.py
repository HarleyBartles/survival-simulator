from types import SimpleNamespace

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from world.codex import ActivityEventName, MealServiceEventName, PersonHistoryEventName
from world.models import Location, Person, PhysicalExposureCandidate, Run, WorldEvent
from world.history.views import reduce_person_state_events
from world.runs.projections import serialize_run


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
        return self.client.get(reverse("history:run-event-history", args=[self.run.pk]), params)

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

    def test_event_history_does_not_expose_private_physical_candidate_recipient(self):
        location = Location.objects.create(
            run=self.run, code="candidate-room", name="Candidate room", x=0, y=0,
        )
        actor = Person.objects.create(
            run=self.run, code="arrival-actor", name="Arrival actor", role=Person.Role.GUEST,
            age=30, gender="unspecified", location=location,
        )
        recipient = Person.objects.create(
            run=self.run, code="private-recipient", name="Private recipient",
            role=Person.Role.GUEST, age=30, gender="unspecified", location=location,
        )
        source = WorldEvent.objects.create(
            run=self.run, person=actor, sequence=7, simulation_time=420,
            kind=PersonHistoryEventName.ARRIVED.value, actors=[actor.code], location=location,
        )
        PhysicalExposureCandidate.objects.create(
            run=self.run, source_event=source, recipient=recipient, location=location,
            candidate_at=source.simulation_time,
        )

        response = self.get_page(limit=1)

        self.assertEqual(response.status_code, 200)
        event = response.json()["events"][0]
        self.assertEqual(event["sequence"], source.sequence)
        self.assertEqual(event["actors"], [actor.code])
        self.assertNotIn(recipient.code, response.content.decode())
        self.assertNotIn("physical_exposure_candidates", event)

    def test_housekeeping_person_events_are_scoped_and_exit_reason_is_redacted(self):
        location = Location.objects.create(
            run=self.run, code="response-room", name="Response room", x=0, y=0,
            map_geometry={"x": 0, "y": 0, "width": 80, "height": 55},
        )
        occupant = Person.objects.create(
            run=self.run, code="occupant-1", name="Occupant", role=Person.Role.GUEST,
            age=30, gender="unspecified", location=location,
        )
        other_occupant = Person.objects.create(
            run=self.run, code="occupant-2", name="Other occupant", role=Person.Role.GUEST,
            age=30, gender="unspecified", location=location,
        )
        private_kinds = (
            "v3.housekeeping.access_prompt_delivered",
            "v3.housekeeping.access_responded",
            "v3.housekeeping.key_entry_observed",
            "v3.housekeeping.entry_permission_responded",
            "v3.housekeeping.cleaning_started_observed",
        )
        person_private_kinds = private_kinds + (
            "v3.intention.selected",
            "v3.intention.completed",
        )
        private_events = [WorldEvent.objects.create(
            run=self.run, person=occupant, sequence=7 + index, simulation_time=420,
            kind=kind, actors=[occupant.code, other_occupant.code],
            payload={"response": "ask_to_leave", "private_marker": kind},
        ) for index, kind in enumerate(private_kinds)]
        exit_event = WorldEvent.objects.create(
            run=self.run, person=other_occupant, sequence=12, simulation_time=421,
            kind="v3.housekeeping.permission_exit_requested",
            actors=[other_occupant.code],
            payload={"visit_id": 5, "reason": "guest_asked_housekeeper_to_leave",
                     "choice_request_id": 9},
        )
        previous_public = self.run.events.get(sequence=6)
        previous_public.actors = [other_occupant.code]
        previous_public.save(update_fields=["actors"])
        intention_selected = WorldEvent.objects.create(
            run=self.run, person=occupant, sequence=13, simulation_time=422,
            kind="v3.intention.selected", actors=[occupant.code],
            payload={"intention_code": "handle_room_visit",
                     "feasible_action_ids": ["housekeeping-allow:5", "housekeeping-stop:5"]},
        )
        intention_completed = WorldEvent.objects.create(
            run=self.run, person=occupant, sequence=14, simulation_time=422,
            kind="v3.intention.completed", actors=[occupant.code],
            payload={"intention_code": "handle_room_visit", "reason": "room_visit_handled"},
        )
        following_event = WorldEvent.objects.create(
            run=self.run, person=other_occupant, sequence=15, simulation_time=423,
            kind="v3.housekeeping.public_followup", actors=[other_occupant.code],
            causal_event_sequence=exit_event.sequence,
        )

        global_feed = self.get_page(limit=100)
        owner_feed = self.client.get(reverse("history:person-history", args=[
            self.run.pk, occupant.code, "events",
        ]), {"limit": 100})
        other_feed = self.client.get(reverse("history:person-history", args=[
            self.run.pk, other_occupant.code, "events",
        ]), {"limit": 100})
        other_detail = self.client.get(reverse("people:detail", args=[
            self.run.pk, other_occupant.code,
        ]))
        detail = serialize_run(self.run)

        self.assertEqual(global_feed.status_code, 200)
        self.assertFalse(set(person_private_kinds) & {
            event["kind"] for event in global_feed.json()["events"]
        })
        self.assertNotIn("ask_to_leave", global_feed.content.decode())
        self.assertNotIn(occupant.code, global_feed.content.decode())
        self.assertFalse(set(person_private_kinds) & {event["kind"] for event in detail["events"]})
        public_exit = next(event for event in global_feed.json()["events"]
                           if event["kind"] == "v3.housekeeping.exit_requested")
        self.assertEqual(public_exit["sequence"], 7)
        self.assertNotIn("reason", public_exit["payload"])
        self.assertNotIn("choice_request_id", public_exit["payload"])
        public_followup = next(event for event in global_feed.json()["events"]
                               if event["kind"] == following_event.kind)
        self.assertEqual(public_followup["sequence"], 8)
        self.assertEqual(public_followup["causal_event_sequence"], 7)
        private_exit_history = next(
            event for event in other_detail.json()["events"]
            if event["kind"] == exit_event.kind
        )
        self.assertEqual(private_exit_history["sequence"], 2)
        self.assertNotIn("reason", private_exit_history["payload"])
        self.assertNotIn("choice_request_id", private_exit_history["payload"])
        self.assertEqual(detail["counts"]["events"], self.run.events.exclude(
            kind__in=person_private_kinds,
        ).count())
        owner_records = owner_feed.json()["records"]
        owner_sequences = [event["sequence"] for event in owner_records]
        self.assertEqual(owner_sequences, [1, 2, 3, 4, 5, 6, 7])
        self.assertEqual({event["kind"] for event in owner_records[-2:]}, {
            intention_selected.kind, intention_completed.kind,
        })
        self.assertFalse(set(person_private_kinds) & {
            event["kind"] for event in other_feed.json()["records"]
        })
        self.assertEqual([event["sequence"] for event in other_feed.json()["records"]], [1, 2, 3])
        other_followup = other_feed.json()["records"][-1]
        self.assertEqual(other_followup["kind"], following_event.kind)
        self.assertEqual(other_followup["causal_event_sequence"], 2)

        public_page = self.get_page(limit=1)
        self.assertEqual(public_page.json()["events"][0]["sequence"], 8)
        self.assertEqual(public_page.json()["next_before_sequence"], 8)
        next_public_page = self.get_page(limit=1, before_sequence=8)
        self.assertEqual(next_public_page.json()["events"][0]["sequence"], 7)

        owner_page = self.client.get(reverse("history:person-history", args=[
            self.run.pk, occupant.code, "events",
        ]), {"limit": 2})
        self.assertEqual([event["sequence"] for event in owner_page.json()["records"]], [6, 7])
        self.assertEqual(owner_page.json()["next_cursor"], 6)
        next_owner_page = self.client.get(reverse("history:person-history", args=[
            self.run.pk, occupant.code, "events",
        ]), {"limit": 2, "before_sequence": 6})
        self.assertEqual([event["sequence"] for event in next_owner_page.json()["records"]], [4, 5])

    def test_staff_work_offer_events_are_visible_only_in_recipient_history(self):
        location = Location.objects.create(
            run=self.run, code="staff-work-privacy", name="Staffroom", x=0, y=0,
            map_geometry={"x": 0, "y": 0, "width": 80, "height": 55},
        )
        recipient = Person.objects.create(
            run=self.run, code="cook-privacy", name="Private Person",
            role=Person.Role.GUEST, age=30, gender="unspecified", location=location,
        )
        other_person = Person.objects.create(
            run=self.run, code="other-person", name="Other Person",
            role=Person.Role.GUEST, age=30, gender="unspecified", location=location,
        )
        offer_event = WorldEvent.objects.create(
            run=self.run, person=recipient, sequence=7, simulation_time=420,
            kind="v3.staff_work.offer_created", actors=[recipient.code],
            payload={"task_id": "order-guest-012", "commitment_basis": "voluntary",
                     "private_marker": "off_duty_offer"},
        )
        response_event = WorldEvent.objects.create(
            run=self.run, person=recipient, sequence=8, simulation_time=480,
            kind="v3.staff_work.offer_response", actors=[recipient.code],
            causal_event_sequence=offer_event.sequence,
            payload={"task_id": "order-guest-012", "response": "decline",
                     "private_marker": "declined_offer"},
        )

        public_feed = self.get_page(limit=100)
        run_detail = serialize_run(self.run)
        recipient_feed = self.client.get(reverse("history:person-history", args=[
            self.run.pk, recipient.code, "events",
        ]), {"limit": 100})
        other_feed = self.client.get(reverse("history:person-history", args=[
            self.run.pk, other_person.code, "events",
        ]), {"limit": 100})

        self.assertEqual(public_feed.status_code, 200)
        self.assertFalse({offer_event.kind, response_event.kind} & {
            event["kind"] for event in public_feed.json()["events"]
        })
        self.assertFalse({offer_event.kind, response_event.kind} & {
            event["kind"] for event in run_detail["events"]
        })
        self.assertNotIn("off_duty_offer", public_feed.content.decode())
        self.assertNotIn("declined_offer", public_feed.content.decode())
        recipient_events = recipient_feed.json()["records"]
        self.assertEqual({offer_event.kind, response_event.kind} & {
            event["kind"] for event in recipient_events
        }, {offer_event.kind, response_event.kind})
        self.assertFalse({offer_event.kind, response_event.kind} & {
            event["kind"] for event in other_feed.json()["records"]
        })

    def test_invalid_parameters_and_missing_run_return_api_errors(self):
        for params in ({"limit": "0"}, {"limit": "101"}, {"limit": "nope"},
                       {"before_sequence": "0"}, {"before_sequence": "4.5"}):
            with self.subTest(params=params):
                self.assertEqual(self.get_page(**params).status_code, 400)
        missing = self.client.get(reverse("history:run-event-history", args=[999999]))
        self.assertEqual(missing.status_code, 404)


class PersonStateAtApiTests(TestCase):
    def setUp(self):
        self.run = Run.objects.create(
            seed=303, simulation_time=300, history_contract_version=1,
            history_coverage_from=100, history_coverage_through=300,
            history_coverage_through_sequence=6,
        )
        self.home = Location.objects.create(run=self.run, code="home", name="Home", x=0, y=0)
        self.kitchen = Location.objects.create(run=self.run, code="kitchen", name="Kitchen", x=1, y=0)
        self.person = Person.objects.create(
            run=self.run, code="guest-001", name="Guest", role=Person.Role.GUEST,
            age=30, gender="female", location=self.kitchen,
        )
        self.baseline = self.add_event(
            1, 100, PersonHistoryEventName.INITIALIZED.value, self.home,
            {"activity_state": "none", "provider_prompt": "must not be projected"},
        )
        self.departure = self.add_event(
            2, 200, PersonHistoryEventName.DEPARTED.value, self.home,
            {"activity_id": 17, "from_location_code": "home",
             "to_location_code": "kitchen", "route_index": 0}, activity_pk=17,
        )
        self.arrival = self.add_event(
            3, 250, PersonHistoryEventName.ARRIVED.value, self.kitchen,
            {"activity_id": 17}, activity_pk=17,
        )
        self.started = self.add_event(
            4, 250, ActivityEventName.STARTED.value, self.kitchen,
            {"activity_id": 17, "activity_code": "eat", "activity_kind": "personal_activity",
             "to_status": "running", "to_stage": "service", "to_wait_reason": ""},
            activity_pk=17,
        )
        self.waiting = self.add_event(
            5, 275, ActivityEventName.STATE_CHANGED.value, self.kitchen,
            {"activity_id": 17, "activity_code": "eat", "activity_kind": "personal_activity",
             "from_status": "running", "to_status": "waiting_resource",
             "from_stage": "service", "to_stage": "service",
             "from_wait_reason": "", "to_wait_reason": "seating"},
            activity_pk=17,
        )
        self.terminal = self.add_event(
            6, 300, ActivityEventName.COMPLETED.value, self.kitchen,
            {"activity_id": 17, "activity_code": "eat"}, activity_pk=17,
        )

    def add_event(self, sequence, time_at, kind, location, payload, activity_pk=None):
        return WorldEvent.objects.create(
            run=self.run, person=self.person, activity_pk=activity_pk,
            sequence=sequence, simulation_time=time_at, kind=kind,
            actors=[self.person.code], location=location, payload=payload,
        )

    def get_state(self, **params):
        return self.client.get(reverse("history:person-state-at", args=[self.run.pk, self.person.code]), params)

    def test_reducer_retains_one_paused_activity_while_another_activity_runs(self):
        def event(kind, sequence, activity_pk=None, payload=None, location=None):
            return SimpleNamespace(
                kind=kind, sequence=sequence, person_id=self.person.pk,
                activity_pk=activity_pk, payload=payload or {}, location=location,
            )

        events = [
            event(PersonHistoryEventName.INITIALIZED.value, 1, payload={"activity_state": "none"},
                  location=self.home),
            event(ActivityEventName.STARTED.value, 2, 17, {
                "activity_code": "work_a", "activity_kind": "staff_work",
                "to_status": "running", "to_stage": "service",
            }),
            event(ActivityEventName.INTERRUPTED.value, 3, 17),
            event(ActivityEventName.STARTED.value, 4, 18, {
                "activity_code": "work_b", "activity_kind": "staff_work",
                "to_status": "running", "to_stage": "service",
            }),
            event(ActivityEventName.COMPLETED.value, 5, 18),
            event(ActivityEventName.RESUMED.value, 6, 17, {
                "activity_code": "work_a", "activity_kind": "staff_work",
                "from_status": "interrupted", "to_status": "running",
                "from_stage": "service", "to_stage": "service",
            }),
        ]

        _, activity, error = reduce_person_state_events(events)

        self.assertIsNone(error)
        self.assertEqual(activity, {"state": "active", "value": {
            "id": 17, "kind": "staff_work", "code": "work_a", "status": "running",
            "stage": "service", "wait_reason": "",
        }})

    def test_as_of_projection_obeys_same_time_sequence_and_uses_only_typed_events(self):
        before_activity = self.get_state(at=250, through_sequence=3)
        self.assertEqual(before_activity.status_code, 200)
        self.assertEqual(before_activity.json()["location"],
                         {"state": "at_location", "value": "kitchen"})
        self.assertEqual(before_activity.json()["activity"], {"state": "none", "value": None})

        after_activity = self.get_state(at=250, through_sequence=4)
        self.assertEqual(after_activity.status_code, 200)
        self.assertEqual(after_activity.json()["activity"]["value"]["id"], 17)
        self.assertEqual(after_activity.json()["activity"]["value"]["status"], "running")

        later = self.get_state(at=275)
        self.assertEqual(later.status_code, 200)
        self.assertEqual(later.json()["activity"]["value"]["status"], "waiting_resource")
        self.assertEqual(later.json()["activity"]["value"]["wait_reason"], "seating")
        self.assertNotIn("provider_prompt", str(later.json()))
        terminal = self.get_state(at=300)
        self.assertEqual(terminal.json()["activity"], {"state": "none", "value": None})

        in_transit = self.get_state(at=210)
        self.assertEqual(in_transit.json()["location"],
                         {"state": "in_transit", "value": {"from": "home", "to": "kitchen"}})

    def test_wrong_arrival_destination_fails_closed_instead_of_rewriting_route_history(self):
        self.arrival.location = self.home
        self.arrival.save(update_fields=["location"])

        response = self.get_state(at=250, through_sequence=3)

        self.assertFalse(response.json()["known"])
        self.assertEqual(response.json()["reason"], "invalid_arrival")
        self.assertEqual(response.json()["location"], {"state": "unknown", "value": None})

    def test_legacy_or_missing_baseline_fails_closed_despite_current_person_location(self):
        self.run.history_contract_version = None
        self.run.history_coverage_from = None
        self.run.history_coverage_through = None
        self.run.history_coverage_through_sequence = None
        self.run.save(update_fields=["history_contract_version", "history_coverage_from",
                                     "history_coverage_through", "history_coverage_through_sequence"])
        self.assertEqual(self.get_state(at=250).json()["location"],
                         {"state": "unknown", "value": None})

        self.run.history_contract_version = 1
        self.run.history_coverage_from = 100
        self.run.history_coverage_through = 300
        self.run.history_coverage_through_sequence = 0
        self.run.save(update_fields=["history_contract_version", "history_coverage_from",
                                     "history_coverage_through", "history_coverage_through_sequence"])
        WorldEvent.objects.filter(pk=self.baseline.pk).delete()
        missing_baseline = self.get_state(at=250)
        self.assertFalse(missing_baseline.json()["known"])
        self.assertEqual(missing_baseline.json()["reason"], "missing_baseline")

    def test_invalid_cross_time_cursor_is_rejected_and_uncovered_time_is_unknown(self):
        self.assertEqual(self.get_state(at=250, through_sequence=2).status_code, 400)
        outside = self.get_state(at=99)
        self.assertEqual(outside.status_code, 200)
        self.assertFalse(outside.json()["known"])
        self.assertEqual(outside.json()["reason"], "outside_declared_coverage")

    def test_cursor_after_declared_coverage_is_unknown(self):
        self.add_event(
            7, 300, ActivityEventName.COMPLETED.value, self.kitchen,
            {"activity_id": 17, "activity_code": "eat"}, activity_pk=17,
        )

        response = self.get_state(at=300, through_sequence=7)

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["known"])
        self.assertEqual(response.json()["reason"], "cursor_beyond_declared_coverage")

    def test_public_cursor_maps_across_filtered_legacy_event_without_exposing_raw_gap(self):
        self.terminal.sequence = 7
        self.terminal.save(update_fields=["sequence"])
        self.waiting.sequence = 6
        self.waiting.save(update_fields=["sequence"])
        self.add_event(
            5, 260, "v3.housekeeping.access_responded", self.kitchen,
            {"response": "allow"},
        )
        self.run.history_coverage_through_sequence = 7
        self.run.save(update_fields=["history_coverage_through_sequence"])

        response = self.get_state(at=300, through_sequence=6)

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["known"])
        self.assertEqual(response.json()["activity"], {"state": "none", "value": None})
        self.assertEqual(response.json()["coverage"]["through_sequence"], 6)

    def test_missing_run_and_run_scoped_person_preserve_not_found_response(self):
        missing_run = self.client.get(
            reverse("history:person-state-at", args=[999999, self.person.code]), {"at": 250},
        )
        missing_person = self.client.get(
            reverse("history:person-state-at", args=[self.run.pk, "missing-person"]), {"at": 250},
        )

        self.assertEqual(missing_run.status_code, 404)
        self.assertEqual(missing_run.json(), {"error": "not_found"})
        self.assertEqual(missing_person.status_code, 404)
        self.assertEqual(missing_person.json(), {"error": "not_found"})

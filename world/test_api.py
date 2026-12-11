import json
from datetime import timedelta
from unittest.mock import patch

from django.db.models.deletion import RestrictedError
from django.test import TestCase
from django.utils import timezone
from django.urls import reverse

from world.codex import (ActivityKindName, ActivityName, ActivityStageName, CONTRACT_ID, CONTRACT_VERSION,
                         ActivityWaitReasonName, MealRequestStatusName, MealServiceEventName, MealWindowName,
                         MealSeatWaitOption, RoomVisitEventName, StaffWorkEventName, StaffWorkName)
from world.map_layout import SELECTED_MARKER_RADIUS, grid_capacity, marker_grid_for
from world.models import (Activity, Boundary, DecisionRequest, Evidence, MealRequest, Person,
                          RoomVisitRequest, RoomVisitResponse, Run,
                          StaffTask, WorldEvent)
from world.knowledge import EvidenceKind, EvidencePredicate
from world.services import (_apply_boundary, _current_evidence_for_people, _knowledge_for_people,
                            create_room_visit_request, create_run, freeze_decisions, record_corrective_evidence,
                            route_between, DECISION_CLAIM_LEASE)
from world.scenario import create_storm_hotel_run
from world.test_staff_fixtures import add_kitchen_work_fixture
from world.scenario_contract import ROOM_VISIT_RESPONSE_WINDOW_SECONDS
from world.room_inventory import make_room_inventory


MINIMUM_MARKER_CLEARANCE = 2


class HotelRunApiTests(TestCase):
    def test_meal_seat_observation_is_projected_only_for_its_owner(self):
        run = create_run(person_count=20, seed=202612440, provider="scripted")
        person = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        other_guest = run.people.filter(role=Person.Role.GUEST).exclude(pk=person.pk).order_by("code").first()
        restaurant = run.locations.get(code="restaurant")
        person.location = restaurant
        person.save(update_fields=["location"])
        requested_at = run.simulation_time - 100
        activity = Activity.objects.create(
            run=run, person=person, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.EAT.value, status=Activity.Status.WAITING_RESOURCE,
            origin=restaurant, target=restaurant, route=[], route_index=0,
            stage=ActivityStageName.SERVICE.value, created_sequence=999,
            started_at=requested_at, due_at=run.simulation_time + 600,
            duration_seconds=600, remaining_seconds=600,
            service_window_code=MealWindowName.DINNER.value,
            wait_reason=ActivityWaitReasonName.SEATING.value,
            resource_requested_at=requested_at,
        )
        event = WorldEvent.objects.create(
            run=run, sequence=run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=requested_at, kind=MealServiceEventName.SEAT_QUEUE_JOINED.value,
            actors=[person.code], location=restaurant,
            payload={"activity_id": activity.pk, "people_ahead": 2, "requested_at": requested_at},
        )

        owner_detail = self.client.get(reverse("person-detail", args=[run.pk, person.code])).json()
        other_detail = self.client.get(reverse("person-detail", args=[run.pk, other_guest.code])).json()
        run_detail = self.client.get(reverse("run-detail", args=[run.pk])).json()

        self.assertEqual(owner_detail["meal_seat_wait"]["activity_id"], str(activity.pk))
        self.assertEqual(owner_detail["meal_seat_wait"]["people_ahead"], 2)
        self.assertEqual(owner_detail["meal_seat_wait"]["requested_at"], requested_at)
        self.assertEqual(owner_detail["meal_seat_wait"]["source_event_sequence"], event.sequence)
        self.assertIsNone(other_detail["meal_seat_wait"])
        public_event = next(item for item in run_detail["events"] if item["sequence"] == event.sequence)
        self.assertNotIn("people_ahead", public_event["payload"])

    def test_continue_wait_choice_count_stays_out_of_run_events_but_in_owner_detail(self):
        run = create_storm_hotel_run(person_count=20, seed=202612445, provider="scripted")
        person = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        restaurant = run.locations.get(code="restaurant")
        person.location = restaurant
        person.save(update_fields=["location"])
        requested_at = run.simulation_time
        activity = Activity.objects.create(
            run=run, person=person, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.EAT.value, status=Activity.Status.WAITING_RESOURCE,
            origin=restaurant, target=restaurant, route=[], route_index=0,
            stage=ActivityStageName.SERVICE.value, created_sequence=999,
            started_at=requested_at, due_at=requested_at + 600,
            duration_seconds=600, remaining_seconds=600,
            service_window_code=MealWindowName.DINNER.value,
            wait_reason=ActivityWaitReasonName.SEATING.value,
            resource_requested_at=requested_at, open_token=person.code,
        )
        WorldEvent.objects.create(
            run=run, sequence=run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=requested_at, kind=MealServiceEventName.SEAT_QUEUE_JOINED.value,
            actors=[person.code], location=restaurant,
            payload={"activity_id": activity.pk, "people_ahead": 2, "requested_at": requested_at},
        )
        boundary = freeze_decisions(
            run, person_codes=[person.code], allow_open_activity_person_codes=[person.code],
            meal_seat_observations={str(activity.pk): {"people_ahead": 2}},
        )
        decision = boundary.decisions.get(person=person)
        option = next(item for item in decision.packet["options"]
                      if item["kind"] == "meal_seat_wait")
        decision.answer = {"option_id": option["id"]}
        decision.status = DecisionRequest.Status.ANSWERED
        decision.save(update_fields=["answer", "status"])

        _apply_boundary(boundary.pk)

        applied = WorldEvent.objects.get(run=run, kind="decision_applied", causal_decision=decision)
        run_detail = self.client.get(reverse("run-detail", args=[run.pk])).json()
        owner_detail = self.client.get(reverse("person-detail", args=[run.pk, person.code])).json()
        public_event = next(item for item in run_detail["events"] if item["sequence"] == applied.sequence)

        self.assertEqual(owner_detail["meal_seat_wait"]["people_ahead"], 2)
        self.assertEqual(public_event["payload"]["meal_seat_wait_action"], "continue_waiting")
        self.assertNotIn("people_ahead", public_event["payload"])
        self.assertNotIn("wait_deadline_at", public_event["payload"])
        self.assertNotIn("reason", public_event["payload"])
        self.assertNotIn("ahead", str(public_event["payload"]).lower())

    def test_run_and_person_meal_projections_show_seats_orders_and_private_history(self):
        run = create_run(person_count=20, seed=20261243, provider="scripted")
        person = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        other_guest = run.people.filter(role=Person.Role.GUEST).exclude(pk=person.pk).order_by("code").first()
        restaurant = run.locations.get(code="restaurant")
        person.location = restaurant
        person.save(update_fields=["location"])
        activity = Activity.objects.create(
            run=run, person=person, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.EAT.value, status=Activity.Status.WAITING_RESOURCE,
            origin=person.location, target=restaurant, route=[], route_index=0,
            stage=ActivityStageName.SERVICE.value, created_sequence=999,
            started_at=run.simulation_time, due_at=run.simulation_time + 600,
            duration_seconds=600, remaining_seconds=600, service_window_code=MealWindowName.DINNER.value,
            wait_reason=ActivityWaitReasonName.MEAL_PREPARATION.value,
        )
        event = WorldEvent.objects.create(
            run=run,
            sequence=run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=run.simulation_time,
            kind=MealServiceEventName.ORDER_PLACED.value,
            actors=[person.code],
            location=restaurant,
            payload={"activity_id": str(activity.pk), "seat_claimed_at": run.simulation_time},
        )
        MealRequest.objects.create(
            run=run, person=person, activity=activity, service_location=restaurant,
            service_window=MealWindowName.DINNER.value, requested_at=run.simulation_time,
            sequence=1, status=MealRequestStatusName.PENDING.value, causal_event=event,
        )

        run_detail = self.client.get(reverse("run-detail", args=[run.pk])).json()
        person_detail = self.client.get(reverse("person-detail", args=[run.pk, person.code])).json()
        other_detail = self.client.get(reverse("person-detail", args=[run.pk, other_guest.code])).json()

        self.assertEqual(run_detail["meal_service"]["orders"][MealRequestStatusName.PENDING.value], 1)
        restaurant_seats = next(item for item in run_detail["meal_service"]["seats"]
                                if item["location_code"] == restaurant.code)
        self.assertEqual(restaurant_seats["in_use"], 1)
        self.assertEqual(restaurant_seats["capacity"], restaurant.capacities[ActivityName.EAT.value])
        self.assertEqual(restaurant_seats["occupants"], 1)
        run_person = next(item for item in run_detail["people"] if item["id"] == person.code)
        self.assertEqual(run_person["activity"]["wait_reason"],
                         ActivityWaitReasonName.MEAL_PREPARATION.value)
        self.assertEqual(len(person_detail["meal_history"]), 1)
        self.assertEqual(person_detail["meal_history"][0]["status"], MealRequestStatusName.PENDING.value)
        self.assertEqual(person_detail["meal_history"][0]["causal_event_sequence"], event.sequence)
        self.assertEqual(other_detail["meal_history"], [])

    def test_run_detail_explains_fresh_and_expired_decision_claims(self):
        run = create_run(person_count=12, seed=20261233, provider="scripted")
        boundary = run.boundaries.get(status=Boundary.Status.FROZEN)
        fresh, stale, pending = list(boundary.decisions.order_by("id")[:3])
        now = timezone.now()
        fresh.claimed_at = now - timedelta(seconds=30)
        fresh.status = DecisionRequest.Status.CLAIMED
        fresh.claim_token = "fresh-token"
        fresh.save(update_fields=["claimed_at", "status", "claim_token"])
        stale.claimed_at = now - DECISION_CLAIM_LEASE - timedelta(seconds=3)
        stale.status = DecisionRequest.Status.CLAIMED
        stale.claim_token = "stale-token"
        stale.save(update_fields=["claimed_at", "status", "claim_token"])

        detail = self.client.get(reverse("run-detail", args=[run.pk])).json()
        decisions = {item["id"]: item for item in detail["pending_decisions"]}
        self.assertEqual(decisions[fresh.pk]["claimed_at"], fresh.claimed_at.isoformat())
        self.assertGreaterEqual(decisions[fresh.pk]["claim_age_seconds"], 30)
        self.assertFalse(decisions[fresh.pk]["claim_is_stale"])
        self.assertGreater(decisions[stale.pk]["claim_age_seconds"], DECISION_CLAIM_LEASE.total_seconds())
        self.assertTrue(decisions[stale.pk]["claim_is_stale"])
        self.assertIsNone(decisions[pending.pk]["claimed_at"])
        self.assertIsNone(decisions[pending.pk]["claim_age_seconds"])
        self.assertFalse(decisions[pending.pk]["claim_is_stale"])

    def test_room_visit_projection_exposes_only_each_participants_own_response(self):
        run = create_storm_hotel_run(person_count=20, seed=20261242, provider="scripted")
        housekeeper = run.people.get(job_code="housekeeper")
        guests = list(run.people.filter(role=Person.Role.GUEST).order_by("code"))
        task = run.staff_tasks.filter(
            template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
        ).order_by("code").first()
        other_room = run.locations.exclude(pk=task.target_id).filter(code__startswith="room-").first()
        for guest in guests[2:]:
            guest.location = other_room
        guests[0].location = task.target
        guests[1].location = task.target
        Person.objects.bulk_update(guests, ["location"])
        task.status = StaffTask.Status.CLAIMED
        task.owner = housekeeper
        task.save(update_fields=["status", "owner"])
        activity = Activity.objects.create(
            run=run, person=housekeeper, kind=ActivityKindName.STAFF_WORK.value,
            activity_code=task.template_code, status=Activity.Status.WAITING_ACCESS,
            origin=housekeeper.location, target=task.target, route=[], route_index=0,
            stage=ActivityStageName.ACCESS_CHECK.value, created_sequence=1,
            started_at=run.simulation_time, due_at=run.simulation_time + ROOM_VISIT_RESPONSE_WINDOW_SECONDS,
            duration_seconds=600, remaining_seconds=600, open_token=housekeeper.code,
            staff_task=task,
        )
        arrival = WorldEvent.objects.create(
            run=run, sequence=run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=run.simulation_time,
            kind=RoomVisitEventName.ARRIVED.value, actors=[housekeeper.code], location=task.target,
            payload={"activity_id": str(activity.pk), "task_id": task.code},
        )
        visit = create_room_visit_request(
            run=run, requester=housekeeper, task=task, activity=activity,
            requested_at=run.simulation_time, arrival_event=arrival,
        )
        allowed = visit.responses.get(person=guests[0])
        allowed.status = RoomVisitResponse.Status.ALLOWED
        allowed.responded_at = run.simulation_time
        allowed.save(update_fields=["status", "responded_at"])

        run_detail = self.client.get(reverse("run-detail", args=[run.pk])).json()
        people = {person["id"]: person for person in run_detail["people"]}
        visitor_view = people[housekeeper.code]["room_visit"]
        first_guest_view = people[guests[0].code]["room_visit"]
        second_guest_view = people[guests[1].code]["room_visit"]

        self.assertEqual(visitor_view["role"], "requester")
        self.assertEqual(visitor_view["status"], RoomVisitRequest.Status.PENDING)
        self.assertNotIn("responses", visitor_view)
        self.assertNotIn(guests[0].name, str(visitor_view))
        self.assertEqual(first_guest_view["role"], "occupant")
        self.assertEqual(first_guest_view["response"], RoomVisitResponse.Status.ALLOWED)
        self.assertNotIn(guests[1].name, str(first_guest_view))
        self.assertEqual(second_guest_view["response"], RoomVisitResponse.Status.PENDING)
        self.assertNotIn(guests[0].name, str(second_guest_view))
        self.assertIsNone(people[guests[2].code]["room_visit"])

        first_person_detail = self.client.get(
            reverse("person-detail", args=[run.pk, guests[0].code]),
        ).json()
        self.assertEqual(len(first_person_detail["room_visits"]), 1)
        self.assertEqual(first_person_detail["room_visits"][0]["response"],
                         RoomVisitResponse.Status.ALLOWED)
        self.assertNotIn(guests[1].name, str(first_person_detail["room_visits"]))
        request_facts = [item for item in first_person_detail["known_evidence"]
                         if item["predicate"] == EvidencePredicate.ROOM_VISIT_REQUEST.value]
        self.assertEqual(len(request_facts), 1)
        self.assertEqual(request_facts[0]["subject_kind"], "event")
        self.assertEqual(request_facts[0]["subject_id"], visit.code)
        self.assertEqual(request_facts[0]["source_event_sequence"], visit.causal_event.sequence)
        bystander_detail = self.client.get(
            reverse("person-detail", args=[run.pk, guests[2].code]),
        ).json()
        self.assertFalse(any(item["predicate"] == EvidencePredicate.ROOM_VISIT_REQUEST.value
                             and item["subject_id"] == visit.code
                             for item in bystander_detail["known_evidence"]))

    @patch("world.middleware.pending_migrations", return_value=["world.0024_example"])
    def test_api_reports_pending_schema_migrations_before_serving_run_data(self, _pending_migrations):
        response = self.client.get(reverse("run-list"))

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["error"], "schema_migrations_pending")
        self.assertIn("python manage.py migrate", response.json()["message"])

    def test_run_projection_shows_work_schedule_and_only_owners_task_in_person_detail(self):
        run = create_run(person_count=12, seed=20261224, provider="scripted")
        task = add_kitchen_work_fixture(run)
        cook = run.people.get(code="staff-cook-1")
        task.owner = cook
        task.status = StaffTask.Status.CLAIMED
        task.save(update_fields=["owner", "status"])

        detail = self.client.get(reverse("run-detail", args=[run.pk])).json()
        people = {person["id"]: person for person in detail["people"]}

        self.assertEqual(detail["staff_tasks"][0]["id"], task.code)
        self.assertEqual(detail["staff_tasks"][0]["owner_id"], cook.code)
        self.assertEqual(people[cook.code]["staff_task"]["id"], task.code)
        self.assertIsNone(people["staff-cook-2"]["staff_task"])

    def test_operator_schedule_projection_tracks_shift_boundaries_without_leaking_rota_to_guest_packet(self):
        run = create_storm_hotel_run(person_count=12, seed=20261244, provider="scripted")
        day_receptionist = run.people.get(code="staff-reception")
        night_receptionist = run.people.get(code="staff-reception-2")
        guest = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        room = run.locations.get(party_code=guest.party_code)
        guest.location = room
        guest.fatigue = 0.9
        guest.save(update_fields=["location", "fatigue"])
        guest_decision = freeze_decisions(run, person_codes=[guest.code]).decisions.get(person=guest)
        self.assertIsNotNone(guest_decision)
        guest_packet = guest_decision.packet
        self.assertIsNone(guest_packet["person"]["staff_profile"])
        self.assertNotIn("staff_schedule", guest_packet)

        expected = (
            (21_599, "off_shift", "day", False, 36_000),
            (21_600, "on_shift", "day", False, 36_000),
            (64_799, "on_shift", "day", False, 122_400),
            (64_800, "off_shift", "day", False, 122_400),
        )
        for simulation_time, duty_state, shift_code, break_available, next_break_start in expected:
            run.simulation_time = simulation_time
            run.save(update_fields=["simulation_time"])
            projected = self.client.get(reverse("run-detail", args=[run.pk])).json()
            person = next(item for item in projected["people"] if item["id"] == day_receptionist.code)
            schedule = person["staff_schedule"]
            self.assertEqual(schedule["duty_state"], duty_state, f"at {simulation_time}")
            self.assertEqual(schedule["shift_code"], shift_code)
            self.assertEqual(schedule["break_available"], break_available)
            self.assertEqual(schedule["next_break_start"], next_break_start)
            self.assertEqual(schedule["next_break_end"], next_break_start + 3_600)

        run.simulation_time = 10 * 3_600
        run.save(update_fields=["simulation_time"])
        break_detail = self.client.get(reverse("person-detail", args=[run.pk, day_receptionist.code])).json()
        self.assertTrue(break_detail["staff_schedule"]["break_available"])
        self.assertEqual(break_detail["staff_schedule"]["next_break_start"], 10 * 3_600)
        self.assertEqual(break_detail["staff_schedule"]["next_break_end"], 11 * 3_600)

        for simulation_time, duty_state, remaining in (
            (21_599, "on_shift", 1), (21_600, "off_shift", 0),
            (64_799, "off_shift", 0), (64_800, "on_shift", 43_200),
        ):
            run.simulation_time = simulation_time
            run.save(update_fields=["simulation_time"])
            night = self.client.get(
                reverse("person-detail", args=[run.pk, night_receptionist.code]),
            ).json()["staff_schedule"]
            self.assertEqual(night["duty_state"], duty_state, f"at {simulation_time}")
            self.assertEqual(night["shift_code"], "overnight")
            self.assertEqual(night["remaining_shift_seconds"], remaining)
            if simulation_time == 21_599:
                self.assertEqual(night["next_break_start"], 86_400)
                self.assertEqual(night["next_break_end"], 90_000)

    def test_staff_offer_projection_is_visible_to_operators_and_only_its_recipient(self):
        run = create_storm_hotel_run(person_count=20, seed=20261243, provider="scripted")
        task = add_kitchen_work_fixture(run)
        freeze_decisions(run, person_codes=["staff-head-chef"])
        head_chef = run.people.get(job_code="head_chef")
        recipient = run.people.filter(job_code="cook", supervisor=head_chef).order_by("code").first()
        other_cook = run.people.filter(job_code="cook").exclude(pk=recipient.pk).first()
        expiry = run.simulation_time + 600
        due_event = WorldEvent.objects.create(
            run=run, sequence=run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=run.simulation_time, kind=StaffWorkEventName.AVAILABLE.value,
            actors=[recipient.code], location=task.target, payload={"task_id": task.code},
        )
        task.causal_event = due_event
        task.save(update_fields=["causal_event"])
        offer_decision = run.boundaries.order_by("sequence").first().decisions.get(person=head_chef)
        event = WorldEvent.objects.create(
            run=run, sequence=due_event.sequence + 1,
            simulation_time=run.simulation_time,
            kind=StaffWorkEventName.OFFER_CREATED.value, actors=[head_chef.code, recipient.code],
            location=task.target, causal_event_sequence=due_event.sequence,
            causal_decision=offer_decision,
            payload={"task_id": task.code, "offered_to": recipient.code},
        )
        task.status = StaffTask.Status.OFFERED
        task.offered_by = head_chef
        task.offered_to = recipient
        task.offer_expires_at = expiry
        task.causal_event = event
        task.save(update_fields=["status", "offered_by", "offered_to", "offer_expires_at", "causal_event"])

        run_detail = self.client.get(reverse("run-detail", args=[run.pk])).json()
        projected_people = {person["id"]: person for person in run_detail["people"]}
        offer = next(item for item in run_detail["staff_tasks"] if item["id"] == task.code)

        self.assertEqual(offer["status"], StaffTask.Status.OFFERED)
        self.assertEqual(offer["offered_by_id"], head_chef.code)
        self.assertEqual(offer["offered_by_name"], head_chef.name)
        self.assertEqual(offer["offered_to_id"], recipient.code)
        self.assertEqual(offer["offered_to_name"], recipient.name)
        self.assertEqual(offer["offer_expires_at"], expiry)
        self.assertEqual(projected_people[recipient.code]["staff_task_offers"][0]["id"], task.code)
        self.assertEqual(projected_people[other_cook.code]["staff_task_offers"], [])

        recipient_detail = self.client.get(
            reverse("person-detail", args=[run.pk, recipient.code]),
        ).json()
        other_detail = self.client.get(
            reverse("person-detail", args=[run.pk, other_cook.code]),
        ).json()
        self.assertEqual(recipient_detail["staff_task_offers"][0]["id"], task.code)
        offer_events = [item for item in recipient_detail["events"]
                        if item["kind"] == StaffWorkEventName.OFFER_CREATED.value]
        self.assertEqual(len(offer_events), 1)
        self.assertTrue(offer_events[0]["is_staff_task_offer_event"])
        self.assertEqual(offer_events[0]["causal_event_sequence"], event.causal_event_sequence)
        self.assertEqual(event.causal_decision_id, offer_decision.pk)
        self.assertEqual(offer_events[0]["causal_decision_id"], offer_decision.pk)
        self.assertFalse(any(item["kind"] in {
            StaffWorkEventName.OFFER_CREATED.value,
            StaffWorkEventName.OFFER_ACCEPTED.value,
            StaffWorkEventName.OFFER_DECLINED.value,
            StaffWorkEventName.OFFER_EXPIRED.value,
        } for item in other_detail["events"]))
        self.assertFalse(any(item["is_staff_task_offer_event"] for item in other_detail["events"]))
        self.assertEqual(other_detail["staff_task_offers"], [])

    def test_create_run_rejects_population_that_cannot_include_one_guest(self):
        response = self.client.post(
            reverse("run-list"),
            data=json.dumps({"provider": "scripted", "person_count": 11, "seed": 22}),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("between 12 and 100", response.json()["message"])
        self.assertEqual(Run.objects.count(), 0)

    def test_frozen_packets_summarize_only_the_decision_owners_road_knowledge(self):
        run = create_run(person_count=12, seed=19, provider="scripted")
        decisions = {item.person.code: item.packet for item in
                     run.boundaries.order_by("sequence").first().decisions.select_related("person")}

        manager_claims = decisions["staff-manager"]["known_understanding"]
        guest_claims = decisions["guest-001"]["known_understanding"]
        self.assertEqual([(claim["subject_id"], claim["status"], claim["value"])
                          for claim in manager_claims], [("road", "consistent", "closed")])
        self.assertEqual(guest_claims, [])
        manager_profile = decisions["staff-manager"]["person"]["staff_profile"]
        self.assertEqual(manager_profile["job_code"], "hotel_manager")
        self.assertIsNone(manager_profile["reports_to"])
        self.assertNotIn("direct_reports", manager_profile)
        manager_profile = decisions["staff-manager"]["person"]["staff_profile"]
        self.assertEqual(manager_profile["job_code"], "hotel_manager")
        self.assertIsNone(manager_profile["reports_to"])
        self.assertNotIn("direct_reports", manager_profile)

    def test_person_detail_exposes_disputed_current_claim_with_both_sources(self):
        created = self.client.post(reverse("run-list"),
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

        detail = self.client.get(reverse("person-detail", args=[run.pk, person.code])).json()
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

        detail = self.client.get(reverse("person-detail", args=[run.pk, owner.code])).json()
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
        created = self.client.post(reverse("run-list"),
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

        detail = self.client.get(reverse("person-detail", args=[run.pk, person.code])).json()
        evidence = [item for item in detail.get("known_evidence", [])
                    if item["source"] in {"boundary_report", "future_report"}]

        self.assertEqual([item["source"] for item in evidence], ["boundary_report"])
        self.assertEqual(evidence[0]["learned_at"], run.simulation_time)
        self.assertEqual(evidence[0]["effective_at"], run.simulation_time)

    def test_candidate_evidence_batch_is_owner_scoped_time_bounded_and_capped(self):
        created = self.client.post(reverse("run-list"),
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

    def test_codex_endpoint_explains_profile_scales_and_activity_effects(self):
        response = self.client.get(reverse("codex"))

        self.assertEqual(response.status_code, 200)
        codex = response.json()
        self.assertEqual(codex["contract_id"], CONTRACT_ID)
        self.assertEqual(codex["contract_version"], CONTRACT_VERSION)
        self.assertIn("No current fatigue pressure", codex["pressures"]["fatigue"]["zero"])
        self.assertIn("Highest defined fatigue urgency", codex["pressures"]["fatigue"]["one"])
        self.assertIn("informs choice only", codex["traits"]["composure"]["mechanical_effect"])
        self.assertIn("Least able", codex["traits"]["composure"]["zero"])
        self.assertIn("Most able", codex["traits"]["composure"]["one"])
        self.assertIn("signed change", codex["terms"]["activity_effect"])
        self.assertIn("clamped to 0 through 1", codex["terms"]["activity_effect"])
        self.assertIn("privacy", codex["terms"])
        self.assertIn("0 means no privacy", codex["terms"]["privacy"])
        self.assertIn("1 means full privacy", codex["terms"]["privacy"])
        self.assertIn("0 means no social opportunity", codex["terms"]["social_opportunity"])
        self.assertEqual(codex["pressure_deferral_policy"]["first_review_seconds"], 900)
        self.assertEqual(codex["pressure_deferral_policy"]["maximum_review_seconds"], 14_400)
        self.assertIn("scheduled review", codex["terms"]["pressure_deferral"])
        self.assertIn("1 means the highest modeled opportunity", codex["terms"]["social_opportunity"])
        self.assertIn("source-attributed", codex["terms"]["evidence"])
        self.assertIn("Observed, reported, experienced, or generated", codex["terms"]["evidence_kind"])
        self.assertEqual(codex["activities"]["rest"]["duration_seconds"], 1200)
        self.assertEqual(codex["intentions"]["recreation"]["label"], "Find recreation")
        self.assertEqual(codex["settings"]["private"]["privacy"], 0.95)

    def test_100_person_floor_plan_fits_people_and_connects_spaces_at_doors(self):
        created = self.client.post(
            reverse("run-list"),
            data=json.dumps({"provider": "scripted", "person_count": 100, "seed": 20261209}),
            content_type="application/json",
        )

        self.assertEqual(created.status_code, 201)
        run_id = created.json()["id"]
        run = self.client.get(reverse("run-detail", args=[run_id])).json()
        locations = {item["id"]: item for item in run["locations"]}
        for item in locations.values():
            box = item["map_geometry"]
            self.assertGreaterEqual(grid_capacity(box), item["occupant_capacity"], item["id"])
        occupancy = {}
        for person in run["people"]:
            occupancy[person["location_id"]] = occupancy.get(person["location_id"], 0) + 1
        self.assertTrue(all(count <= locations[code]["occupant_capacity"]
                            for code, count in occupancy.items()))
        guest_parties = {person["party_code"] for person in run["people"]
                         if person["role"] == Person.Role.GUEST}
        bedrooms = [item for item in run["locations"] if item["sleeping_capacity"] is not None]
        guest_floors = sorted({item["floor"] for item in bedrooms})
        self.assertEqual(guest_floors, list(range(1, len(guest_floors) + 1)))
        self.assertEqual(len(guest_floors), len(guest_parties) // 20 + 1)
        self.assertTrue(all(sum(item["floor"] == floor for item in bedrooms) == 20
                            for floor in guest_floors))
        assigned_rooms = [item for item in bedrooms if item["party_code"]]
        self.assertCountEqual([item["party_code"] for item in assigned_rooms], guest_parties)
        self.assertTrue(all(item["sleeping_capacity"] == 3 for item in bedrooms))
        housekeeping_targets = {item["target_id"] for item in run["staff_tasks"]
                                if item["template_code"] == "guest_room_cleaning"}
        assigned_room_codes = {item["id"] for item in assigned_rooms}
        self.assertEqual(housekeeping_targets, assigned_room_codes)
        for location in locations.values():
            box = location["map_geometry"]
            grid = location["marker_grid"]
            self.assertLessEqual(location["occupant_capacity"], grid_capacity(box), location["id"])
            self.assertEqual(len(grid["slots"]), occupancy.get(location["id"], 0), location["id"])
            for slot in grid["slots"]:
                self.assertGreaterEqual(slot["x"] - SELECTED_MARKER_RADIUS, box["x"], location["id"])
                self.assertLessEqual(slot["x"] + SELECTED_MARKER_RADIUS,
                                     box["x"] + box["width"], location["id"])
                self.assertGreaterEqual(slot["y"] - SELECTED_MARKER_RADIUS, box["y"], location["id"])
                self.assertLessEqual(slot["y"] + SELECTED_MARKER_RADIUS,
                                     box["y"] + box["height"], location["id"])
            minimum_spacing_squared = (2 * SELECTED_MARKER_RADIUS + MINIMUM_MARKER_CLEARANCE) ** 2
            for first_index, first in enumerate(grid["slots"]):
                for second in grid["slots"][first_index + 1:]:
                    distance_squared = (first["x"] - second["x"]) ** 2 + (first["y"] - second["y"]) ** 2
                    self.assertGreaterEqual(distance_squared, minimum_spacing_squared, location["id"])
            capacity_grid = marker_grid_for(box, location["occupant_capacity"])
            self.assertEqual(capacity_grid["display_count"], location["occupant_capacity"], location["id"])
            capacity_slots = capacity_grid["slots"]
            for slot in capacity_slots:
                self.assertGreaterEqual(slot["x"] - SELECTED_MARKER_RADIUS, box["x"], location["id"])
                self.assertLessEqual(slot["x"] + SELECTED_MARKER_RADIUS,
                                     box["x"] + box["width"], location["id"])
                self.assertGreaterEqual(slot["y"] - SELECTED_MARKER_RADIUS, box["y"], location["id"])
                self.assertLessEqual(slot["y"] + SELECTED_MARKER_RADIUS,
                                     box["y"] + box["height"], location["id"])
            for first_index, first in enumerate(capacity_slots):
                for second in capacity_slots[first_index + 1:]:
                    distance_squared = (first["x"] - second["x"]) ** 2 + (first["y"] - second["y"]) ** 2
                    self.assertGreaterEqual(distance_squared, minimum_spacing_squared, location["id"])
        kitchen = locations["kitchen"]
        self.assertEqual(kitchen["access_roles"], ["staff"])
        self.assertLess(locations["lounge"]["x"], locations["restaurant"]["x"])
        for origin, destination in (("restaurant", "kitchen"), ("kitchen", "staff-room"),
                                    ("staff-room", "reception"), ("reception", "lobby")):
            edge = next(item for item in run["connections"]
                        if item["origin"] == origin and item["destination"] == destination)
            self.assertIsNotNone(edge["door"], f"{origin} to {destination} must meet at a door")
        self.assertTrue(any(edge["origin"] == "staff-room" and edge["destination"] == "kitchen"
                            for edge in run["connections"]))
        graph = {}
        for edge in run["connections"]:
            graph.setdefault(edge["origin"], []).append((edge["destination"], edge["travel_seconds"]))
        self.assertEqual(route_between(graph, "staff-room", "kitchen"),
                         [{"to": "kitchen", "seconds": 30}])
        room_by_party = {item["party_code"]: item["id"] for item in assigned_rooms}
        for person in run["people"]:
            if person["role"] == Person.Role.GUEST:
                self.assertIsNotNone(route_between(graph, person["location_id"],
                                                   room_by_party[person["party_code"]]))
        for floor in guest_floors:
            rooms = [item for item in run["locations"]
                     if item["floor"] == floor and item["sleeping_capacity"] is not None]
            self.assertEqual(len(rooms), 20)
            corridor = locations[f"corridor-f{floor}"]["map_geometry"]
            self.assertEqual(corridor["x"] + corridor["width"],
                             max(room["map_geometry"]["x"] + room["map_geometry"]["width"]
                                 for room in rooms))
            rows = {}
            for room in rooms:
                rows.setdefault(room["map_geometry"]["y"], []).append(room["map_geometry"])
            for row in rows.values():
                row.sort(key=lambda box: box["x"])
                for left, right in zip(row, row[1:]):
                    self.assertEqual(left["x"] + left["width"], right["x"])

        stairs = [item for item in run["locations"] if item["id"].startswith("stairs-f")]
        self.assertEqual(len({tuple(sorted(item["map_geometry"].items())) for item in stairs}), 1)

        for edge in run["connections"]:
            from_space = locations[edge["origin"]]
            to_space = locations[edge["destination"]]
            if from_space["floor"] == to_space["floor"]:
                first = from_space["map_geometry"]
                second = to_space["map_geometry"]
                door = edge["door"]
                if door["axis"] == "vertical":
                    shared_x = [first["x"] + first["width"]] if first["x"] + first["width"] == second["x"] else []
                    if second["x"] + second["width"] == first["x"]:
                        shared_x.append(first["x"])
                    self.assertTrue(shared_x)
                    self.assertIn(door["x"], shared_x)
                    self.assertLessEqual(max(first["y"], second["y"]), door["y"])
                    self.assertLessEqual(door["y"], min(first["y"] + first["height"],
                                                         second["y"] + second["height"]))
                else:
                    shared_y = [first["y"] + first["height"]] if first["y"] + first["height"] == second["y"] else []
                    if second["y"] + second["height"] == first["y"]:
                        shared_y.append(first["y"])
                    self.assertTrue(shared_y)
                    self.assertIn(door["y"], shared_y)
                    self.assertLessEqual(max(first["x"], second["x"]), door["x"])
                    self.assertLessEqual(door["x"], min(first["x"] + first["width"],
                                                         second["x"] + second["width"]))
            else:
                self.assertTrue(edge["origin"].startswith("stairs-f"))
                self.assertTrue(edge["destination"].startswith("stairs-f"))
                self.assertEqual(from_space["map_geometry"], to_space["map_geometry"])
        self.assertGreaterEqual(grid_capacity(locations["corridor-f0"]["map_geometry"]), 100)

        ground_floor = [item for item in locations.values() if item["floor"] == 0]
        for index, first in enumerate(ground_floor):
            first_box = first["map_geometry"]
            for second in ground_floor[index + 1:]:
                second_box = second["map_geometry"]
                overlap_x = min(first_box["x"] + first_box["width"],
                                second_box["x"] + second_box["width"]) - max(first_box["x"], second_box["x"])
                overlap_y = min(first_box["y"] + first_box["height"],
                                second_box["y"] + second_box["height"]) - max(first_box["y"], second_box["y"])
                self.assertFalse(overlap_x > 0 and overlap_y > 0,
                                 f"{first['id']} overlaps {second['id']}")

    def test_synthetic_inventory_reaches_floor_ten_without_a_larger_run(self):
        party_codes = [f"party-{index:03}" for index in range(1, 182)]

        inventory = make_room_inventory(party_codes=party_codes, rooms_per_floor=20, seed=20261210)

        floor_ten = [item for item in inventory if item[0] == 10]
        self.assertEqual(len(floor_ten), 20)
        self.assertEqual({item[0] for item in inventory}, set(range(1, 11)))
        vacancies_by_floor = [sum(item[2] is None for item in inventory if item[0] == floor)
                              for floor in range(1, 11)]
        self.assertEqual(sum(vacancies_by_floor), 19)
        self.assertLessEqual(max(vacancies_by_floor) - min(vacancies_by_floor), 1)

    def test_run_detail_exposes_the_saved_travel_route_without_moving_the_person(self):
        run = create_run(person_count=12, seed=20261209, provider="scripted")
        person = run.people.order_by("id").first()
        target = run.locations.get(code="restaurant")
        graph = {}
        for origin, destination, seconds in run.connections.values_list(
                "origin__code", "destination__code", "travel_seconds"):
            graph.setdefault(origin, []).append((destination, seconds))
        route = route_between(graph, person.location.code, target.code)
        self.assertTrue(route)
        Activity.objects.create(
            run=run, person=person, kind="pursue_activity", activity_code="eat",
            status=Activity.Status.RUNNING, origin=person.location, target=target, route=route,
            route_index=0, stage="travel", created_sequence=1, started_at=run.simulation_time,
            due_at=run.simulation_time + route[0]["seconds"], duration_seconds=1200,
            remaining_seconds=route[0]["seconds"], open_token=person.code,
        )

        detail = self.client.get(reverse("run-detail", args=[run.id])).json()
        projected = next(item for item in detail["people"] if item["id"] == person.code)
        self.assertEqual(projected["location_id"], person.location.code)
        self.assertEqual(projected["activity"]["origin_id"], person.location.code)
        self.assertEqual(projected["activity"]["target_id"], target.code)
        self.assertEqual(projected["activity"]["route"], route)
        self.assertEqual(projected["activity"]["current_leg"], route[0])
        self.assertIsNone(next(item for item in detail["people"] if item["id"] != person.code)["activity"])

    def test_new_run_starts_at_six_pm_with_frozen_person_specific_choices(self):
        created = self.client.post(
            reverse("run-list"),
            data=json.dumps({"provider": "scripted", "seed": 61308}),
            content_type="application/json",
        )

        self.assertEqual(created.status_code, 201)
        run_id = created.json()["id"]
        detail = self.client.get(reverse("run-detail", args=[run_id])).json()

        self.assertEqual(detail["simulation_time"], 18 * 60 * 60)
        self.assertEqual(detail["clock"], "18:00:00")
        self.assertTrue(detail["pending_decisions"])
        self.assertTrue(all(request["packet"]["options"] for request in detail["pending_decisions"]))
        self.assertEqual(len({request["packet"]["person"]["id"] for request in detail["pending_decisions"]}),
                         len(detail["pending_decisions"]))
        guest_packet = next(request["packet"] for request in detail["pending_decisions"]
                            if request["packet"]["person"]["role"] == "guest")
        self.assertIn("lounge", guest_packet["person"]["known_location_codes"])
        self.assertTrue(any(code.startswith("room-")
                            for code in guest_packet["person"]["known_location_codes"]))
        self.assertNotIn("staff-room", guest_packet["person"]["known_location_codes"])
        self.assertNotIn("reachable_location_codes", guest_packet["person"])
        self.assertNotIn("staff-room", {
            option.get("target_location_id") for option in guest_packet["options"]
        })
        staff_packet = next(request["packet"] for request in detail["pending_decisions"]
                            if request["packet"]["person"]["role"] == "staff")
        self.assertIn("lounge", staff_packet["person"]["known_location_codes"])
        self.assertIn("staff-room", staff_packet["person"]["known_location_codes"])

    def test_scripted_answers_apply_once_and_advance_with_simpy_time(self):
        created = self.client.post(
            reverse("run-list"), data=json.dumps({"provider": "scripted"}), content_type="application/json")
        run_id = created.json()["id"]

        resolved = self.client.post(reverse("run-resolve", args=[run_id]),
                                    data=json.dumps({}),
                                    content_type="application/json")
        self.assertEqual(resolved.status_code, 200)
        self.assertGreater(resolved.json()["activities_started"], 0)
        detail = self.client.get(reverse("run-detail", args=[run_id])).json()
        self.assertTrue(any(person["intention_label"] for person in detail["people"]))
        codex = self.client.get(reverse("codex")).json()
        self.assertTrue(all(person["intention"] is None or person["intention"] in codex["intentions"]
                            for person in detail["people"]))
        decision_event = next(event for event in detail["events"] if event["kind"] == "decision_applied")
        self.assertIn("prior_intention", decision_event["payload"])
        self.assertIn(decision_event["payload"]["intention"], codex["intentions"])
        self.assertIn(decision_event["payload"]["activity_code"], codex["activities"])

        repeated = self.client.post(reverse("run-resolve", args=[run_id]),
                                    data=json.dumps({}),
                                    content_type="application/json")
        self.assertEqual(repeated.status_code, 409)

        advanced = self.client.post(reverse("run-advance", args=[run_id]), content_type="application/json")
        self.assertEqual(advanced.status_code, 200)
        self.assertGreater(advanced.json()["simulation_time"], 18 * 60 * 60)
        self.assertGreaterEqual(advanced.json()["event_count"], 1)

    def test_identical_person_codes_in_separate_runs_can_hold_open_activities(self):
        def create_and_resolve():
            created = self.client.post(
                reverse("run-list"),
                data=json.dumps({"provider": "scripted", "person_count": 12, "seed": 20261209}),
                content_type="application/json",
            )
            self.assertEqual(created.status_code, 201)
            run_id = created.json()["id"]
            resolved = self.client.post(
                reverse("run-resolve", args=[run_id]),
                data=json.dumps({}),
                content_type="application/json",
            )
            return resolved

        first = create_and_resolve()
        second = create_and_resolve()

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)

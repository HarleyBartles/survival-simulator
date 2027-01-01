from django.test import TestCase
from unittest.mock import patch

from world.decision import DecisionError
from uuid import uuid4

from world.models import (
    Evidence, Person, Run, RunCommand, V3ChoiceRequest, V3RecreationEpisode,
    V3RestaurantOrder,
    WorldEvent,
)
from world.v3.hotel import HotelSettings, HotelStart
from world.v3.persistence import create_run


class V3RestaurantLifecycleTests(TestCase):
    def make_run(self, *, start_time=7 * 3_600, tables=1, seed=98123):
        return create_run(
            HotelStart("first_hotel", start_time, 4, 4, 1),
            HotelSettings(seed=seed, restaurant_tables=tables, meal_eating_seconds=600),
            scenario_definition_version="23",
        )

    def start_guest_meal(self, run, guest):
        from world.v3.restaurant import arrive_from_travel, begin_restaurant_journey

        choice = V3ChoiceRequest.objects.create(
            run=run, person=guest, source_revision=run.revision,
            packet={"simulation_time": run.simulation_time},
            answer={"answer": {"option_id": "meal:standard"}},
            status=V3ChoiceRequest.Status.APPLIED,
        )
        order = begin_restaurant_journey(
            run.pk, guest.pk, run.simulation_time, patience_seconds=600,
            meal_choice="standard", choice_request_id=choice.pk,
        )
        seated_at = order.arrival_due_at
        run.simulation_time = seated_at
        run.revision += 1
        run.save(update_fields=["simulation_time", "revision"])
        return arrive_from_travel(order.pk, seated_at)

    def answer(self, choice, option_id):
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": option_id}}
        choice.save(update_fields=["status", "answer"])

    def test_new_definition_persists_first_seated_reconsideration_deadline(self):
        run = create_run(
            HotelStart("first_hotel", 7 * 3_600, 1, 4, 1),
            HotelSettings(seed=98123),
            scenario_definition_version="23",
        )
        guest = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        choice = V3ChoiceRequest.objects.create(
            run=run, person=guest, source_revision=run.revision,
            packet={"simulation_time": run.simulation_time},
            answer={"answer": {"option_id": "meal:standard"}},
            status=V3ChoiceRequest.Status.APPLIED,
        )

        from world.v3.restaurant import arrive_from_travel, begin_restaurant_journey

        order = begin_restaurant_journey(
            run.pk, guest.pk, run.simulation_time, patience_seconds=600,
            meal_choice="standard", choice_request_id=choice.pk,
        )
        seated_at = order.arrival_due_at
        run.simulation_time = seated_at
        run.save(update_fields=["simulation_time"])
        order = arrive_from_travel(order.pk, seated_at)

        self.assertEqual(order.status, V3RestaurantOrder.Status.SEATED)
        self.assertEqual(order.seated_at, seated_at)
        self.assertEqual(order.seated_wait_review_at, seated_at + 900)

    def test_run_detail_projects_only_active_seated_wait_timing(self):
        from django.urls import reverse

        run = self.make_run()
        guest = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        order = self.start_guest_meal(run, guest)

        response = self.client.get(reverse("runs:detail", args=[run.pk]))

        self.assertEqual(response.status_code, 200, response.json())
        reviews = response.json()["meal_service"]["seated_wait_reviews"]
        self.assertEqual(reviews, [{
            "code": f"v3-order-{order.pk}", "person_name": guest.name,
            "elapsed_seconds": 0, "review_in_seconds": 900,
        }])

    def test_seated_wait_review_is_exact_owner_choice_and_continuing_resets_it(self):
        from world.v3.choices import apply_guest_choice, freeze_seated_meal_wait_choice

        run = self.make_run()
        guest = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        order = self.start_guest_meal(run, guest)
        first_review = order.seated_wait_review_at
        run.simulation_time = first_review - 1
        run.revision += 1
        run.save(update_fields=["simulation_time", "revision"])
        with self.assertRaisesMessage(DecisionError, "no due seated meal review"):
            freeze_seated_meal_wait_choice(run.pk, order.pk)

        run.simulation_time = first_review
        run.revision += 1
        run.save(update_fields=["simulation_time", "revision"])
        choice = freeze_seated_meal_wait_choice(run.pk, order.pk)
        packet = choice.packet
        from world.codex import DecisionPacket
        typed_packet = DecisionPacket.model_validate(packet)
        from world.v3.narrator_contract import narrator_input
        narrator_packet = narrator_input(typed_packet)
        self.assertEqual(packet["seated_meal_wait"]["elapsed_wait_seconds"], 900)
        self.assertIsNone(typed_packet.meal_slot_capacity)
        self.assertIsNone(typed_packet.meal_preparation_seconds)
        self.assertEqual(len(narrator_packet.options), 2)
        self.assertTrue(all("meal has not arrived yet" in option.reason.lower()
                            and "15 minutes" in option.reason.lower()
                            and "patience" in option.reason.lower()
                            for option in narrator_packet.options))
        self.assertTrue(all(
            not any("cook" in key or "kitchen" in key
                    for key in option.details)
            for option in narrator_packet.options
        ))
        self.assertEqual(
            packet["seated_meal_wait"]["patience"],
            packet["person"]["traits"]["patience"],
        )
        self.assertEqual(
            {item["action"] for item in packet["options"]},
            {"continue_waiting", "leave_without_eating"},
        )
        self.assertTrue(all(
            "your meal has not arrived yet" in item["reason"].lower()
            for item in packet["options"]
        ))
        self.assertIsNone(packet.get("meal_slot_capacity"))
        self.assertIsNone(packet.get("meal_preparation_seconds"))
        self.assertNotIn("active_preparations", packet)
        self.assertFalse(any(
            "cook" in key or "kitchen" in key or "preparation_due_at" in key
            for key in packet
        ))
        self.answer(choice, f"seated-meal:continue:{order.pk}")
        apply_guest_choice(choice.pk)

        order.refresh_from_db()
        self.assertEqual(order.seated_wait_review_at, first_review + 900)
        self.assertEqual(order.seated_wait_choice_request_id, choice.pk)
        self.assertEqual(order.status, V3RestaurantOrder.Status.SEATED)

        second_review = order.seated_wait_review_at
        run.refresh_from_db()
        run.simulation_time = second_review
        run.revision += 1
        run.save(update_fields=["simulation_time", "revision"])
        second_choice = freeze_seated_meal_wait_choice(run.pk, order.pk)
        self.assertEqual(
            second_choice.packet["seated_meal_wait"]["elapsed_wait_seconds"],
            second_review - order.seated_at,
        )
        self.answer(second_choice, f"seated-meal:continue:{order.pk}")
        apply_guest_choice(second_choice.pk)

        order.refresh_from_db()
        self.assertEqual(order.seated_wait_review_at, second_review + 900)
        self.assertEqual(order.seated_wait_choice_request_id, second_choice.pk)

    def test_leaving_unfinished_meal_releases_table_and_preserves_fifo(self):
        from world.v3.choices import apply_guest_choice, freeze_seated_meal_wait_choice
        from world.codex import StaffScheduleName
        from world.v3.restaurant import arrive, start_preparation

        run = self.make_run(tables=1)
        first_guest, next_guest = list(
            run.people.filter(role=Person.Role.GUEST).order_by("code")[:2]
        )
        restaurant = run.locations.get(code="restaurant")
        Person.objects.filter(pk__in=(first_guest.pk, next_guest.pk)).update(location=restaurant)
        first = arrive(run.pk, first_guest.pk, run.simulation_time, 3_600)
        queued = arrive(run.pk, next_guest.pk, run.simulation_time, 3_600)
        self.assertEqual(first.status, V3RestaurantOrder.Status.SEATED)
        self.assertEqual(queued.status, V3RestaurantOrder.Status.WAITING)
        cook = run.people.filter(job_code="cook").order_by("code").first()
        cook.staff_schedule_code = StaffScheduleName.DAY_COOK_EARLY.value
        cook.location = run.locations.get(code="kitchen")
        cook.save(update_fields=["staff_schedule_code", "location"])
        start_preparation(first.pk, cook.pk, run.simulation_time, 1_800)
        starting_hunger = first_guest.hunger

        run.simulation_time = first.seated_wait_review_at
        run.revision += 1
        run.save(update_fields=["simulation_time", "revision"])
        choice = freeze_seated_meal_wait_choice(run.pk, first.pk)
        self.answer(choice, f"seated-meal:leave:{first.pk}")
        apply_guest_choice(choice.pk)

        leave_option = next(item for item in choice.packet["options"]
                            if item["action"] == "leave_without_eating")
        first.refresh_from_db()
        queued.refresh_from_db()
        first_guest.refresh_from_db()
        self.assertEqual(first.status, V3RestaurantOrder.Status.RETURNING)
        self.assertEqual(first.meal_outcome, "left_before_meal")
        self.assertIsNone(first.table_id)
        self.assertIsNone(first.preparation_due_at)
        self.assertEqual(
            first.arrival_due_at,
            run.simulation_time + leave_option["estimated_duration_seconds"],
        )
        self.assertEqual(first.seated_wait_choice_request_id, choice.pk)
        self.assertEqual(queued.status, V3RestaurantOrder.Status.SEATED)
        self.assertEqual(queued.seated_at, run.simulation_time)
        self.assertEqual(first_guest.hunger, starting_hunger)
        self.assertFalse(V3RestaurantOrder.objects.filter(
            run=run, cook=cook, status=V3RestaurantOrder.Status.PREPARING,
        ).exists())
        from world.models import WorldEvent
        left_event = WorldEvent.objects.get(
            run=run, kind="v3.restaurant.seated_wait_left",
            payload__order_id=first.pk,
        )
        self.assertEqual(left_event.payload["choice_request_id"], choice.pk)
        self.assertTrue(left_event.payload["cancelled_preparation"])

    def test_seated_wait_choice_cannot_resolve_another_diners_order(self):
        from world.v3.restaurant import RestaurantRuleError, resolve_seated_meal_wait

        run = self.make_run()
        guest, other_guest = list(run.people.filter(
            role=Person.Role.GUEST,
        ).order_by("code")[:2])
        order = self.start_guest_meal(run, guest)
        run.refresh_from_db()
        run.simulation_time = order.seated_wait_review_at
        run.save(update_fields=["simulation_time"])

        with self.assertRaisesMessage(
                RestaurantRuleError, "seated meal wait review is no longer available"):
            resolve_seated_meal_wait(
                order.pk, run.simulation_time, action="continue_waiting",
                choice_request_id=order.choice_request_id, person_id=other_guest.pk,
            )

        order.refresh_from_db()
        self.assertEqual(order.status, V3RestaurantOrder.Status.SEATED)
        self.assertEqual(order.seated_wait_review_at, run.simulation_time)

    def test_resolver_skips_seated_review_during_owner_travel(self):
        from world.v3.choices import next_choice_available
        from world.v3.worker import resolve_guest_one

        run = self.make_run()
        guest, other_guest = list(run.people.filter(
            role=Person.Role.GUEST, v3_room_assignment__isnull=False,
        ).order_by("code")[:2])
        order = self.start_guest_meal(run, guest)
        run.refresh_from_db()
        run.simulation_time = order.seated_wait_review_at
        run.revision += 1
        run.save(update_fields=["simulation_time", "revision"])
        travel_choice = V3ChoiceRequest.objects.create(
            run=run, person=guest, source_revision=run.revision - 1,
            packet={"simulation_time": run.simulation_time},
            answer={"answer": {"option_id": "reading:lounge"}},
            status=V3ChoiceRequest.Status.APPLIED,
        )
        V3RecreationEpisode.objects.create(
            run=run, person=guest, active_person=guest,
            location=run.locations.get(code="lounge"), activity_code="read",
            choice=travel_choice, status=V3RecreationEpisode.Status.TRAVELLING,
            route=["restaurant", "lounge"], selected_at=run.simulation_time,
            arrival_due_at=run.simulation_time + 300,
        )
        other_guest.hunger = other_guest.hunger_tolerance
        other_guest.fatigue = 0
        other_guest.thirst = 0
        other_guest.recreation = 0
        other_guest.save(update_fields=["hunger", "fatigue", "thirst", "recreation"])

        self.assertTrue(next_choice_available(run))
        class StopBeforeProvider(Exception):
            pass

        def stop_before_provider(choice_id, **_kwargs):
            pending = V3ChoiceRequest.objects.get(pk=choice_id)
            self.assertEqual(pending.person_id, other_guest.pk)
            raise StopBeforeProvider

        with patch("world.v3.worker.resolve_frozen_choice", side_effect=stop_before_provider):
            with self.assertRaises(StopBeforeProvider):
                resolve_guest_one(
                    run, runtime=None, owner_id=None,
                    fencing_generation=None, command_id=None,
                )

        order.refresh_from_db()
        self.assertIsNone(order.seated_wait_choice_request_id)

    def test_closed_service_defers_hunger_until_staggered_pre_service_choice(self):
        from world.v3.choices import (
            _meal_choice_available_for_due_hunger, freeze_guest_choice,
            next_choice_available,
            next_guest_meal_opportunity_boundary,
        )

        run = self.make_run(start_time=10 * 3_600, seed=91)
        guest = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        guest.hunger = 0.95
        guest.fatigue = 0
        guest.thirst = 0
        guest.recreation = 0
        guest.save(update_fields=["hunger", "fatigue", "thirst", "recreation"])
        run.people.exclude(pk=guest.pk).update(
            hunger=0, fatigue=0, thirst=0, recreation=0,
        )
        run.v3_housekeeping_obligations.update(due_at=20 * 3_600)

        self.assertFalse(_meal_choice_available_for_due_hunger(run, guest))
        self.assertFalse(next_choice_available(run))
        attention_at = next_guest_meal_opportunity_boundary(run)
        self.assertGreaterEqual(attention_at, 11 * 3_600)
        self.assertLess(attention_at, 12 * 3_600)

        run.simulation_time = attention_at
        run.save(update_fields=["simulation_time"])
        self.assertTrue(_meal_choice_available_for_due_hunger(run, guest))
        choice = freeze_guest_choice(run.pk, guest.pk)
        self.assertIn("restaurant", choice.packet["person"]["known_location_codes"])
        option = next(item for item in choice.packet["options"]
                      if item["id"] == "meal:wait-for-service")
        self.assertEqual(option["kind"], "pre_service_meal_wait")
        self.assertEqual(option["opening_at"], 12 * 3_600)
        self.assertEqual(option["service_window"], "lunch")

    def test_preparation_before_review_retires_the_seated_wait_choice(self):
        from world.codex import StaffScheduleName
        from world.v3.choices import freeze_seated_meal_wait_choice
        from world.v3.restaurant import settle_preparation, start_preparation

        run = self.make_run()
        guest = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        order = self.start_guest_meal(run, guest)
        cook = run.people.filter(job_code="cook").order_by("code").first()
        cook.staff_schedule_code = StaffScheduleName.DAY_COOK_EARLY.value
        cook.location = run.locations.get(code="kitchen")
        cook.save(update_fields=["staff_schedule_code", "location"])
        ready_at = order.seated_at + 899
        start_preparation(order.pk, cook.pk, run.simulation_time, ready_at - run.simulation_time)
        run.simulation_time = ready_at
        run.save(update_fields=["simulation_time"])

        settle_preparation(order.pk, ready_at, attended=True)

        order.refresh_from_db()
        self.assertEqual(order.status, V3RestaurantOrder.Status.READY)
        self.assertIsNone(order.seated_wait_review_at)
        with self.assertRaisesMessage(DecisionError, "no due seated meal review"):
            freeze_seated_meal_wait_choice(run.pk, order.pk)

    def test_preparation_wins_at_the_same_second_as_seated_review(self):
        from world.codex import StaffScheduleName
        from world.v3.choices import freeze_seated_meal_wait_choice
        from world.v3.restaurant import settle_preparation, start_preparation

        run = self.make_run()
        guest = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        order = self.start_guest_meal(run, guest)
        cook = run.people.filter(job_code="cook").order_by("code").first()
        cook.staff_schedule_code = StaffScheduleName.DAY_COOK_EARLY.value
        cook.location = run.locations.get(code="kitchen")
        cook.save(update_fields=["staff_schedule_code", "location"])
        review_at = order.seated_wait_review_at
        start_preparation(order.pk, cook.pk, run.simulation_time, review_at - run.simulation_time)
        run.simulation_time = review_at
        run.save(update_fields=["simulation_time"])

        settle_preparation(order.pk, review_at, attended=True)

        order.refresh_from_db()
        self.assertEqual(order.status, V3RestaurantOrder.Status.READY)
        self.assertIsNone(order.seated_wait_review_at)
        with self.assertRaisesMessage(DecisionError, "no due seated meal review"):
            freeze_seated_meal_wait_choice(run.pk, order.pk)

    def test_worker_settles_preparation_at_review_tie_before_exposing_wait_choice(self):
        from world.codex import StaffScheduleName
        from world.run_runtime_commands import (
            acquire_run_lease, claim_next_run_command, release_run_lease,
            submit_run_command,
        )
        from world.v3.choices import freeze_seated_meal_wait_choice, next_choice_available
        from world.v3.restaurant import start_preparation
        from world.v3.worker import advance_one

        run = create_run(
            HotelStart("first_hotel", 10 * 3_600 + 30 * 60, 1, 4, 1),
            HotelSettings(seed=98123, restaurant_tables=1),
            scenario_definition_version="23",
        )
        run.people.update(hunger=0, thirst=0, fatigue=0, recreation=0)
        run.v3_housekeeping_obligations.update(due_at=20 * 3_600)
        guest = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        order = self.start_guest_meal(run, guest)
        cook = run.people.filter(job_code="cook").order_by("code").first()
        cook.staff_schedule_code = StaffScheduleName.DAY_COOK_LATE.value
        cook.location = run.locations.get(code="kitchen")
        cook.save(update_fields=("staff_schedule_code", "location"))
        review_at = order.seated_wait_review_at
        start_preparation(order.pk, cook.pk, run.simulation_time,
                          review_at - run.simulation_time)
        run.simulation_time = review_at
        run.revision += 1
        run.save(update_fields=("simulation_time", "revision"))

        from world.v3.choices import staff_personal_choice_due
        from world.v3.work_dispatch import next_work_dispatch
        other_due = [
            person.code for person in run.people.filter(role=Person.Role.STAFF)
            if staff_personal_choice_due(person, run.simulation_time)
        ]
        self.assertFalse(
            next_choice_available(run),
            f"other staff due={other_due}, work={next_work_dispatch(run)}",
        )
        with self.assertRaisesMessage(DecisionError, "no due seated meal review"):
            freeze_seated_meal_wait_choice(run.pk, order.pk)

        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        command, _ = submit_run_command(
            run.pk, idempotency_key="seated-review-prep-tie",
            kind=RunCommand.Kind.ADVANCE,
        )
        self.assertEqual(claim_next_run_command(run.pk, owner, generation).pk, command.pk)
        try:
            _, result = advance_one(
                Run.objects.get(pk=run.pk), runtime=None, owner_id=owner,
                fencing_generation=generation, command_id=command.pk,
            )
        finally:
            release_run_lease(run.pk, owner, generation)

        order.refresh_from_db()
        self.assertEqual(result["simulation_time"], review_at)
        self.assertEqual(order.status, V3RestaurantOrder.Status.EATING)
        self.assertIsNone(order.seated_wait_review_at)
        self.assertEqual(V3ChoiceRequest.objects.filter(run=run).count(), 1)

    def test_pending_staff_work_offer_remains_a_choice_when_a_prepared_meal_is_ready(self):
        from world.v3.choices import ready_meal_has_competing_choice

        run = self.make_run(start_time=12 * 3_600)
        staff = run.people.filter(role=Person.Role.STAFF).exclude(
            job_code="cook",
        ).order_by("code").first()
        staff.location = run.locations.get(code="restaurant")
        staff.save(update_fields=["location"])
        order = V3RestaurantOrder.objects.create(
            run=run, person=staff, table=run.restaurant_tables.first(),
            arrival_order=1, arrived_at=run.simulation_time,
            patience_deadline=run.simulation_time + 900,
            meal_choice="standard", meal_outcome="ready",
            status=V3RestaurantOrder.Status.READY,
        )

        self.assertFalse(ready_meal_has_competing_choice(run, order))
        from world.models import V3StaffWorkOffer
        V3StaffWorkOffer.objects.create(
            run=run, code="offer-ready-meal-interruption",
            task_code="guest_room_cleaning",
            task_id="room-001", communicated_facts={}, offered_to=staff,
            created_at=run.simulation_time,
        )

        self.assertTrue(ready_meal_has_competing_choice(run, order))
        from world.v3.restaurant import continue_ready_meals_without_choice
        self.assertEqual(continue_ready_meals_without_choice(run), ())
        order.refresh_from_db()
        self.assertEqual(order.status, V3RestaurantOrder.Status.READY)

    def test_newly_learned_schedule_makes_a_due_pre_service_choice_available(self):
        from world.v3.choices import _meal_choice_available_for_due_hunger, freeze_guest_choice

        run = self.make_run(start_time=10 * 3_600, seed=92)
        guest = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        guest.hunger = 0.95
        guest.fatigue = guest.thirst = guest.recreation = 0
        guest.save(update_fields=["hunger", "fatigue", "thirst", "recreation"])
        run.v3_housekeeping_obligations.update(due_at=20 * 3_600)
        fact = Evidence.objects.get(
            run=run, owner=guest, predicate="meal_service_schedule",
        )
        run.simulation_time = 11 * 3_600 + 600
        run.revision += 1
        run.save(update_fields=["simulation_time", "revision"])
        fact.learned_at = run.simulation_time
        fact.save(update_fields=["learned_at"])

        self.assertTrue(_meal_choice_available_for_due_hunger(run, guest))
        choice = freeze_guest_choice(run.pk, guest.pk)
        self.assertIn("meal:wait-for-service", {
            option["id"] for option in choice.packet["options"]
        })

    def test_ready_meal_continues_from_original_choice_and_applies_effect_at_deadline(self):
        from world.codex import StaffScheduleName
        from world.v3.restaurant import (
            arrive_from_travel, begin_restaurant_journey, continue_ready_meals_without_choice,
            settle_eating, start_preparation,
        )

        run = self.make_run(start_time=12 * 3_600, seed=93)
        guest = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        guest.hunger = 0.5
        guest.thirst = 0
        guest.fatigue = guest.recreation = 0
        guest.save(update_fields=["hunger", "thirst", "fatigue", "recreation"])
        guest.location = run.locations.get(code="restaurant")
        guest.save(update_fields=["location"])
        original = V3ChoiceRequest.objects.create(
            run=run, person=guest, source_revision=run.revision,
            packet={"simulation_time": run.simulation_time},
            answer={"answer": {"option_id": "meal:standard"}},
            status=V3ChoiceRequest.Status.APPLIED,
        )
        order = begin_restaurant_journey(
            run.pk, guest.pk, run.simulation_time, patience_seconds=600,
            meal_choice="standard", choice_request_id=original.pk,
        )
        order = arrive_from_travel(order.pk, run.simulation_time)
        cook = run.people.filter(job_code="cook").order_by("code").first()
        cook.staff_schedule_code = StaffScheduleName.DAY_COOK_EARLY.value
        cook.location = run.locations.get(code="kitchen")
        cook.save(update_fields=["staff_schedule_code", "location"])
        start_preparation(order.pk, cook.pk, run.simulation_time, 300)

        preparation_due = run.simulation_time + 300
        run.simulation_time = preparation_due
        run.save(update_fields=["simulation_time"])
        from world.v3.restaurant import settle_preparation
        settle_preparation(order.pk, preparation_due, attended=True)
        continued = continue_ready_meals_without_choice(Run.objects.get(pk=run.pk))

        order.refresh_from_db()
        guest.refresh_from_db()
        self.assertEqual(continued, (order.pk,))
        self.assertEqual(order.status, V3RestaurantOrder.Status.EATING)
        self.assertEqual(order.consumption_choice_request_id, original.pk)
        self.assertEqual(order.eating_due_at, preparation_due + run.meal_eating_seconds)
        self.assertEqual(V3ChoiceRequest.objects.filter(run=run).count(), 1)
        self.assertEqual(guest.hunger, 0.5)
        self.assertEqual(guest.thirst, 0)
        self.assertTrue(continue_ready_meals_without_choice(Run.objects.get(pk=run.pk)) == ())

        eating_due = order.eating_due_at
        run = Run.objects.get(pk=run.pk)
        run.simulation_time = eating_due
        run.save(update_fields=["simulation_time"])
        guest.thirst = 0.4
        guest.save(update_fields=["thirst"])
        settle_eating(run, order, eating_due)

        order.refresh_from_db()
        guest.refresh_from_db()
        self.assertEqual(order.status, V3RestaurantOrder.Status.SERVED)
        self.assertLess(guest.hunger, 0.5)
        self.assertEqual(guest.thirst, 0)

    def test_prepared_continuation_and_eating_deadline_survive_worker_replacement(self):
        from world.codex import StaffScheduleName
        from world.run_runtime_commands import (
            acquire_run_lease, claim_next_run_command, release_run_lease,
            submit_run_command,
        )
        from world.v3.restaurant import (
            arrive_from_travel, begin_restaurant_journey, start_preparation,
        )
        from world.v3.worker import advance_one

        run = create_run(
            HotelStart("first_hotel", 10 * 3_600 + 30 * 60, 1, 4, 1),
            HotelSettings(seed=94, restaurant_tables=1, meal_eating_seconds=600),
            scenario_definition_version="23",
        )
        run.people.update(hunger=0, thirst=0, fatigue=0, recreation=0)
        run.v3_housekeeping_obligations.update(due_at=20 * 3_600)
        guest = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        guest.location = run.locations.get(code="restaurant")
        guest.save(update_fields=["location"])
        original = V3ChoiceRequest.objects.create(
            run=run, person=guest, source_revision=run.revision,
            packet={"simulation_time": run.simulation_time},
            answer={"answer": {"option_id": "meal:standard"}},
            status=V3ChoiceRequest.Status.APPLIED,
        )
        order = begin_restaurant_journey(
            run.pk, guest.pk, run.simulation_time, patience_seconds=600,
            meal_choice="standard", choice_request_id=original.pk,
        )
        order = arrive_from_travel(order.pk, run.simulation_time)
        cook = run.people.filter(job_code="cook").order_by("code").first()
        cook.staff_schedule_code = StaffScheduleName.DAY_COOK_LATE.value
        cook.location = run.locations.get(code="kitchen")
        cook.save(update_fields=["staff_schedule_code", "location"])
        start_preparation(order.pk, cook.pk, run.simulation_time, 300)
        preparation_due = run.simulation_time + 300
        from world.v3.choices import next_choice_available
        self.assertFalse(next_choice_available(Run.objects.get(pk=run.pk)))

        first_owner = uuid4()
        first_generation = acquire_run_lease(run.pk, first_owner)
        first_command, _ = submit_run_command(
            run.pk, idempotency_key="prepared-continuation-first-worker",
            kind=RunCommand.Kind.ADVANCE,
        )
        self.assertEqual(
            claim_next_run_command(run.pk, first_owner, first_generation).pk,
            first_command.pk,
        )
        try:
            _, first_result = advance_one(
                Run.objects.get(pk=run.pk), runtime=None, owner_id=first_owner,
                fencing_generation=first_generation, command_id=first_command.pk,
            )
        finally:
            release_run_lease(run.pk, first_owner, first_generation)

        order.refresh_from_db()
        self.assertEqual(first_result["simulation_time"], preparation_due)
        self.assertEqual(order.status, V3RestaurantOrder.Status.EATING)
        eating_due = order.eating_due_at
        self.assertEqual(order.consumption_choice_request_id, original.pk)

        replacement_owner = uuid4()
        replacement_generation = acquire_run_lease(run.pk, replacement_owner)
        replacement_command, _ = submit_run_command(
            run.pk, idempotency_key="prepared-continuation-replacement-worker",
            kind=RunCommand.Kind.ADVANCE,
        )
        self.assertEqual(
            claim_next_run_command(run.pk, replacement_owner, replacement_generation).pk,
            replacement_command.pk,
        )
        try:
            _, replacement_result = advance_one(
                Run.objects.get(pk=run.pk), runtime=None, owner_id=replacement_owner,
                fencing_generation=replacement_generation,
                command_id=replacement_command.pk,
            )
        finally:
            release_run_lease(run.pk, replacement_owner, replacement_generation)

        order.refresh_from_db()
        self.assertEqual(replacement_result["simulation_time"], eating_due)
        self.assertEqual(order.status, V3RestaurantOrder.Status.SERVED)
        self.assertEqual(V3ChoiceRequest.objects.filter(run=run).count(), 1)
        self.assertEqual(WorldEvent.objects.filter(
            run=run, kind="v3.restaurant.meal_consumed", payload__order_id=order.pk,
        ).count(), 1)

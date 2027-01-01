from django.db import IntegrityError, transaction
from django.test import TestCase
from unittest.mock import patch
from uuid import uuid4

from world import models
from world.models import (
    Person, Run, V3ChoiceRequest, V3GuestCheckIn, V3HousekeepingObligation,
    V3StaffWorkOffer,
    V3RestaurantOrder, V3ScheduledGuestArrival, V3ReceptionistReturnJourney,
)
from world.scenarios import manifest
from world.v3.hotel import HotelSettings, HotelStart
from world.v3.persistence import create_run


class V3ManagerWorkOfferBootstrapTests(TestCase):
    def test_default_first_hotel_adds_deputy_and_pins_definition_twenty_two_ruleset_twenty(self):
        run = create_run(
            HotelStart("first_hotel", 12 * 3600, 1, 4, 1),
            HotelSettings(seed=7801),
        )

        deputy = run.people.get(job_code="deputy_manager")
        self.assertEqual(run.scenario_manifest["definition_version"], "23")
        self.assertEqual(run.bootstrap_ruleset, "v3.declared_hotel.v21")
        self.assertEqual(deputy.staff_schedule_code, "overnight_deputy")
        self.assertEqual(deputy.supervisor.code, "staff-manager")

    def test_manager_work_offer_is_versioned_without_changing_definition_seven(self):
        supported = Run.objects.create(
            execution_version=Run.ExecutionVersion.V3,
            scenario="first_hotel",
            bootstrap_ruleset="v3.declared_hotel.v6",
            scenario_manifest={
                "schema_version": 1,
                "scenario_code": "first_hotel",
                "definition_version": "8",
            },
        )
        historical = Run.objects.create(
            execution_version=Run.ExecutionVersion.V3,
            scenario="first_hotel",
            bootstrap_ruleset="v3.declared_hotel.v5",
            scenario_manifest={
                "schema_version": 1,
                "scenario_code": "first_hotel",
                "definition_version": "7",
            },
        )

        supports = getattr(manifest, "run_supports_manager_directed_work", None)
        self.assertTrue(callable(supports))
        self.assertTrue(supports(supported))
        self.assertFalse(supports(historical))

    def test_v8_retains_every_definition_seven_first_hotel_behavior(self):
        run = Run.objects.create(
            execution_version=Run.ExecutionVersion.V3,
            scenario="first_hotel",
            bootstrap_ruleset="v3.declared_hotel.v6",
            scenario_manifest={
                "schema_version": 1,
                "scenario_code": "first_hotel",
                "definition_version": "8",
            },
        )

        from world.scenarios.manifest import (
            run_supports_first_hotel_checkin,
            run_supports_first_hotel_hydration,
            run_supports_first_hotel_meal_windows,
            run_supports_off_duty_cook_volunteer,
            run_supports_off_duty_reception_volunteer,
            run_supports_v3_housekeeping_key_entry,
        )

        self.assertTrue(run_supports_first_hotel_checkin(run))
        self.assertTrue(run_supports_first_hotel_hydration(run))
        self.assertTrue(run_supports_first_hotel_meal_windows(run))
        self.assertTrue(run_supports_off_duty_cook_volunteer(run))
        self.assertTrue(run_supports_off_duty_reception_volunteer(run))
        self.assertTrue(run_supports_v3_housekeeping_key_entry(run))

    def test_manager_choice_names_real_seated_demand_and_qualified_staff_without_private_state(self):
        run = create_run(
            HotelStart("first_hotel", 12 * 3600, 1, 4, 1),
            HotelSettings(seed=7803),
        )
        guest = run.people.filter(role=Person.Role.GUEST).first()
        restaurant = run.locations.get(code="restaurant")
        guest.location = restaurant
        guest.save(update_fields=["location"])
        order = V3RestaurantOrder.objects.create(
            run=run, person=guest, arrival_order=1, arrived_at=run.simulation_time,
            patience_deadline=run.simulation_time + 3600,
            status=V3RestaurantOrder.Status.SEATED,
        )

        from world.v3.choices import freeze_manager_work_choice
        manager = run.people.get(code="staff-manager")
        choice = freeze_manager_work_choice(run.pk, manager.pk)

        options = choice.packet["options"]
        offer = next(item for item in options if item["task_id"] == f"v3-order:{order.pk}")
        self.assertEqual(
            offer["target_person_id"],
            run.people.filter(job_code="cook").order_by("code").first().code,
        )
        self.assertIn("guest_name", offer["communicated_facts"])
        self.assertEqual(
            {contact["id"] for contact in choice.packet["staff_contacts"]},
            {item["target_person_id"] for item in options},
        )
        self.assertNotIn("location_id", choice.packet["staff_contacts"][0])
        self.assertNotIn("needs", choice.packet["staff_contacts"][0])

    def test_manager_does_not_offer_second_meal_to_cook_already_preparing(self):
        run = create_run(
            HotelStart("first_hotel", 12 * 3600, 4, 4, 1),
            HotelSettings(seed=78031),
        )
        guests = list(run.people.filter(role=Person.Role.GUEST).order_by("code")[:2])
        restaurant = run.locations.get(code="restaurant")
        for guest in guests:
            guest.location = restaurant
            guest.save(update_fields=["location"])
        preparing = V3RestaurantOrder.objects.create(
            run=run, person=guests[0], arrival_order=1, arrived_at=run.simulation_time,
            patience_deadline=run.simulation_time + 3600,
            status=V3RestaurantOrder.Status.SEATED,
        )
        next_order = V3RestaurantOrder.objects.create(
            run=run, person=guests[1], arrival_order=2, arrived_at=run.simulation_time,
            patience_deadline=run.simulation_time + 3600,
            status=V3RestaurantOrder.Status.SEATED,
        )
        from world.v3.restaurant import start_preparation
        cooks = list(run.people.filter(job_code="cook").order_by("code"))
        cook = next(cook for cook in cooks if cook.location.code == "kitchen")
        start_preparation(preparing.pk, cook.pk, run.simulation_time, 300)

        from world.v3.choices import freeze_manager_work_choice
        manager = run.people.get(code="staff-manager")
        choice = freeze_manager_work_choice(run.pk, manager.pk)

        self.assertFalse(any(
            option["task_id"] == f"v3-order:{next_order.pk}"
            and option["target_person_id"] == cook.code
            for option in choice.packet["options"]
        ))

    def test_manager_does_not_offer_a_cooks_own_seated_order_to_that_cook(self):
        run = create_run(
            HotelStart("first_hotel", 12 * 3600, 4, 4, 1),
            HotelSettings(seed=78033),
        )
        cook, other_cook = list(run.people.filter(job_code="cook").order_by("code")[:2])
        cook.location = run.locations.get(code="restaurant")
        cook.staff_schedule_code = "overnight_cook_early"
        cook.save(update_fields=["location", "staff_schedule_code"])
        other_cook.staff_schedule_code = "day_cook_late"
        other_cook.save(update_fields=["staff_schedule_code"])
        order = V3RestaurantOrder.objects.create(
            run=run, person=cook, arrival_order=1, arrived_at=run.simulation_time,
            patience_deadline=run.simulation_time + 3600,
            status=V3RestaurantOrder.Status.SEATED,
        )

        from world.v3.choices import freeze_manager_work_choice
        manager = run.people.get(job_code="hotel_manager")
        choice = freeze_manager_work_choice(run.pk, manager.pk)
        matching = [option for option in choice.packet["options"]
                    if option["task_id"] == f"v3-order:{order.pk}"]

        self.assertTrue(matching)
        self.assertNotIn(cook.code, {option["target_person_id"] for option in matching})
        self.assertIn(other_cook.code, {option["target_person_id"] for option in matching})

    def test_manager_offer_can_reach_on_shift_cook_away_from_kitchen_and_return_to_prep(self):
        from decimal import Decimal
        from world.codex import StaffWorkCommitmentName
        from world.models import Evidence, V3CookReturnJourney
        from world.v3.choices import (
            apply_manager_work_choice, apply_staff_work_offer_response,
            cook_work_commitment, freeze_manager_work_choice,
            freeze_staff_work_offer_response,
        )
        from world.v3.restaurant import settle_cook_return_journey

        run = create_run(
            HotelStart("first_hotel", 12 * 3600, 1, 4, 1),
            HotelSettings(seed=78034, meal_slot_capacity=4),
        )
        Evidence.objects.filter(run=run, predicate="meal_service_schedule").delete()
        for staff in run.people.filter(role=Person.Role.STAFF):
            staff.hunger = staff.fatigue = staff.thirst = Decimal("0")
            staff.recreation = Decimal("0")
            staff.save(update_fields=["hunger", "fatigue", "thirst", "recreation"])
        cook = run.people.filter(job_code="cook").order_by("code").first()
        cook.staff_schedule_code = "day_cook_early"
        cook.location = run.locations.get(code="lobby")
        cook.save(update_fields=["location", "staff_schedule_code"])
        guest = run.people.filter(role=Person.Role.GUEST).first()
        guest.location = run.locations.get(code="restaurant")
        guest.save(update_fields=["location"])
        order = V3RestaurantOrder.objects.create(
            run=run, person=guest, arrival_order=1, arrived_at=run.simulation_time,
            patience_deadline=run.simulation_time + 3600,
            status=V3RestaurantOrder.Status.SEATED,
        )

        self.assertEqual(
            cook_work_commitment(run, cook, allow_remote_shift_duty=True),
            StaffWorkCommitmentName.SHIFT_DUTY,
        )
        manager = run.people.get(job_code="hotel_manager")
        manager_choice = freeze_manager_work_choice(run.pk, manager.pk)
        selected = next(option for option in manager_choice.packet["options"]
                        if option["task_id"] == f"v3-order:{order.pk}"
                        and option["target_person_id"] == cook.code)
        manager_choice.status = V3ChoiceRequest.Status.ANSWERED
        manager_choice.answer = {"answer": {"option_id": selected["id"]}}
        manager_choice.save(update_fields=["status", "answer"])
        _, offer, _ = apply_manager_work_choice(manager_choice.pk)
        response = freeze_staff_work_offer_response(run.pk, offer.pk)
        accept = next(option for option in response.packet["options"]
                      if option["action"] == "accept")
        decline = next(option for option in response.packet["options"]
                       if option["action"] == "decline")
        self.assertNotEqual(accept["label"], decline["label"])
        self.assertNotEqual(accept["reason"], decline["reason"])
        self.assertIn("scheduled shift work", accept["reason"])
        self.assertEqual(accept["communicated_facts"]["meal_preparation_seconds"],
                         run.meal_preparation_seconds)
        self.assertGreater(accept["communicated_facts"]["travel_seconds"], 0)
        self.assertEqual(accept["estimated_duration_seconds"],
                         run.meal_preparation_seconds
                         + accept["communicated_facts"]["travel_seconds"])
        self.assertEqual(accept["communicated_facts"]["concurrent_meal_capacity"], 4)
        self.assertEqual(accept["communicated_facts"]["free_meal_slots"], 4)
        self.assertEqual(accept["communicated_facts"]["meals_in_preparation"], 0)
        self.assertIn("available for another qualified staff offer", decline["reason"])
        response.status = V3ChoiceRequest.Status.ANSWERED
        response.answer = {"answer": {"option_id": accept["id"]}}
        response.save(update_fields=["status", "answer"])

        _, resolved_offer, _ = apply_staff_work_offer_response(response.pk)

        order.refresh_from_db()
        journey = V3CookReturnJourney.objects.get(order=order)
        self.assertEqual(resolved_offer.status, "accepted")
        self.assertEqual(resolved_offer.commitment, StaffWorkCommitmentName.SHIFT_DUTY.value)
        self.assertEqual(journey.status, V3CookReturnJourney.Status.TRAVELLING)
        self.assertGreater(journey.arrival_due_at, run.simulation_time)
        self.assertEqual(order.status, V3RestaurantOrder.Status.SEATED)
        self.assertEqual(cook.location.code, "lobby")

        journey = settle_cook_return_journey(run, journey.pk, journey.arrival_due_at)

        order.refresh_from_db()
        self.assertEqual(journey.status, V3CookReturnJourney.Status.COMPLETE)
        self.assertEqual(order.status, V3RestaurantOrder.Status.PREPARING)
        self.assertEqual(order.cook_id, cook.pk)
        self.assertEqual(order.preparation_due_at, journey.terminal_at + run.meal_preparation_seconds)

    def test_stale_kitchen_offer_reports_saved_capacity_and_existing_preparation(self):
        from world.v3.choices import (
            apply_manager_work_choice, freeze_manager_work_choice,
            freeze_staff_work_offer_response,
        )
        from world.v3.restaurant import start_preparation

        run = create_run(
            HotelStart("first_hotel", 12 * 3600, 4, 4, 1),
            HotelSettings(seed=78035, meal_slot_capacity=4),
        )
        cook = run.people.filter(job_code="cook").order_by("code").first()
        cook.staff_schedule_code = "day_cook_early"
        cook.location = run.locations.get(code="kitchen")
        cook.save(update_fields=["location", "staff_schedule_code"])
        guests = list(run.people.filter(role=Person.Role.GUEST).order_by("code")[:2])
        restaurant = run.locations.get(code="restaurant")
        for guest in guests:
            guest.location = restaurant
            guest.save(update_fields=["location"])
        orders = [V3RestaurantOrder.objects.create(
            run=run, person=guest, arrival_order=index, arrived_at=run.simulation_time,
            patience_deadline=run.simulation_time + 3600,
            status=V3RestaurantOrder.Status.SEATED,
        ) for index, guest in enumerate(guests, start=1)]

        manager = run.people.get(code="staff-manager")
        manager_choice = freeze_manager_work_choice(run.pk, manager.pk)
        selected = next(option for option in manager_choice.packet["options"]
                        if option["task_id"] == f"v3-order:{orders[0].pk}"
                        and option["target_person_id"] == cook.code)
        manager_choice.status = V3ChoiceRequest.Status.ANSWERED
        manager_choice.answer = {"answer": {"option_id": selected["id"]}}
        manager_choice.save(update_fields=["status", "answer"])
        _, offer, _ = apply_manager_work_choice(manager_choice.pk)

        start_preparation(orders[1].pk, cook.pk, run.simulation_time, 300)
        self.assertEqual(V3RestaurantOrder.objects.filter(
            run=run, cook=cook, status=V3RestaurantOrder.Status.PREPARING,
        ).count(), 1)
        response = freeze_staff_work_offer_response(run.pk, offer.pk)

        self.assertEqual([option["action"] for option in response.packet["options"]], ["decline"])
        decline = response.packet["options"][0]
        facts = decline["communicated_facts"]
        self.assertEqual(facts["concurrent_meal_capacity"], 4)
        self.assertEqual(facts["meals_in_preparation"], 1)
        self.assertEqual(facts["free_meal_slots"], 3)
        self.assertIn("scheduled shift work", facts["recipient_commitment"])
        self.assertIn("available for another qualified staff offer", decline["reason"])

    def test_offer_becomes_unavailable_if_cook_starts_own_meal_before_accepting(self):
        run = create_run(
            HotelStart("first_hotel", 12 * 3600, 4, 4, 1),
            HotelSettings(seed=78032),
        )
        guests = list(run.people.filter(role=Person.Role.GUEST).order_by("code")[:2])
        restaurant = run.locations.get(code="restaurant")
        for guest in guests:
            guest.location = restaurant
            guest.save(update_fields=["location"])
        first_order, offered_order = [
            V3RestaurantOrder.objects.create(
                run=run, person=guest, arrival_order=index, arrived_at=run.simulation_time,
                patience_deadline=run.simulation_time + 3600,
                status=V3RestaurantOrder.Status.SEATED,
            ) for index, guest in enumerate(guests, start=1)
        ]
        from world.v3.choices import (
            apply_manager_work_choice, apply_staff_work_offer_response,
            freeze_manager_work_choice, freeze_staff_work_offer_response,
        )
        manager = run.people.get(code="staff-manager")
        cook = next(item for item in run.people.filter(job_code="cook").order_by("code")
                    if item.location.code == "kitchen")
        manager_choice = freeze_manager_work_choice(run.pk, manager.pk)
        offered_option = next(
            option for option in manager_choice.packet["options"]
            if option["task_id"] == f"v3-order:{offered_order.pk}"
            and option["target_person_id"] == cook.code
        )
        manager_choice.status = V3ChoiceRequest.Status.ANSWERED
        manager_choice.answer = {"answer": {"option_id": offered_option["id"]}}
        manager_choice.save(update_fields=["status", "answer"])
        _, offer, _ = apply_manager_work_choice(manager_choice.pk)

        response = freeze_staff_work_offer_response(run.pk, offer.pk)
        accept = next(option for option in response.packet["options"]
                      if option["action"] == "accept")
        first_order.person = cook
        first_order.status = V3RestaurantOrder.Status.EATING
        first_order.eating_due_at = run.simulation_time + 600
        first_order.save(update_fields=["person", "status", "eating_due_at"])
        response.status = V3ChoiceRequest.Status.ANSWERED
        response.answer = {"answer": {"option_id": accept["id"]}}
        response.save(update_fields=["status", "answer"])

        _, result, _ = apply_staff_work_offer_response(response.pk)

        first_order.refresh_from_db()
        offered_order.refresh_from_db()
        self.assertEqual(result.status, "unavailable")
        self.assertEqual(first_order.status, V3RestaurantOrder.Status.EATING)
        self.assertEqual(first_order.cook_id, None)
        self.assertEqual(offered_order.status, V3RestaurantOrder.Status.SEATED)

    def test_selected_offer_is_delivered_and_decline_is_durable_and_causal(self):
        run = create_run(
            HotelStart("first_hotel", 12 * 3600, 1, 4, 1),
            HotelSettings(seed=7804),
        )
        guest = run.people.filter(role=Person.Role.GUEST).first()
        guest.location = run.locations.get(code="restaurant")
        guest.save(update_fields=["location"])
        order = V3RestaurantOrder.objects.create(
            run=run, person=guest, arrival_order=1, arrived_at=run.simulation_time,
            patience_deadline=run.simulation_time + 3600,
            status=V3RestaurantOrder.Status.SEATED,
        )
        manager = run.people.get(code="staff-manager")
        from world.v3.choices import (
            apply_manager_work_choice, apply_staff_work_offer_response,
            freeze_manager_work_choice, freeze_staff_work_offer_response,
        )
        choice = freeze_manager_work_choice(run.pk, manager.pk)
        selected = next(option for option in choice.packet["options"]
                        if option["task_id"] == f"v3-order:{order.pk}")
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": selected["id"]}}
        choice.save(update_fields=["status", "answer"])

        _, offer, _ = apply_manager_work_choice(choice.pk)

        self.assertEqual(offer.status, "pending")
        self.assertEqual(offer.manager_choice_id, choice.pk)
        self.assertEqual(offer.offered_to.code, selected["target_person_id"])
        self.assertEqual(offer.offer_event.kind, "v3.staff_work.offer_created")
        self.assertEqual(offer.offer_event.person_id, offer.offered_to_id)
        self.assertEqual(offer.offer_event.payload["task_id"], f"v3-order:{order.pk}")

        response = freeze_staff_work_offer_response(run.pk, offer.pk)
        decline = next(item for item in response.packet["options"]
                       if item["action"] == "decline")
        response.status = V3ChoiceRequest.Status.ANSWERED
        response.answer = {"answer": {"option_id": decline["id"]}}
        response.save(update_fields=["status", "answer"])
        _, resolved_offer, _ = apply_staff_work_offer_response(response.pk)

        self.assertEqual(resolved_offer.status, "declined")
        self.assertEqual(resolved_offer.response_choice_id, response.pk)
        self.assertEqual(resolved_offer.response_event.kind, "v3.staff_work.offer_response")
        self.assertEqual(resolved_offer.response_event.causal_event_sequence,
                         resolved_offer.offer_event.sequence)
        self.assertEqual(order.refresh_from_db() or order.status, V3RestaurantOrder.Status.SEATED)

    def test_accepted_offer_revalidates_and_starts_the_specific_meal(self):
        run = create_run(
            HotelStart("first_hotel", 12 * 3600, 1, 4, 1),
            HotelSettings(seed=7805),
        )
        guest = run.people.filter(role=Person.Role.GUEST).first()
        guest.location = run.locations.get(code="restaurant")
        guest.save(update_fields=["location"])
        order = V3RestaurantOrder.objects.create(
            run=run, person=guest, arrival_order=1, arrived_at=run.simulation_time,
            patience_deadline=run.simulation_time + 3600,
            status=V3RestaurantOrder.Status.SEATED,
        )

        from world.v3.choices import (
            apply_manager_work_choice, apply_staff_work_offer_response,
            cook_work_commitment, freeze_manager_work_choice,
            freeze_staff_work_offer_response,
        )
        manager = run.people.get(code="staff-manager")
        manager_choice = freeze_manager_work_choice(run.pk, manager.pk)
        eligible_cook = next(cook for cook in run.people.filter(job_code="cook").order_by("code")
                             if cook_work_commitment(run, cook) is not None)
        selected = next(option for option in manager_choice.packet["options"]
                        if option["task_id"] == f"v3-order:{order.pk}"
                        and option["target_person_id"] == eligible_cook.code)
        manager_choice.status = V3ChoiceRequest.Status.ANSWERED
        manager_choice.answer = {"answer": {"option_id": selected["id"]}}
        manager_choice.save(update_fields=["status", "answer"])
        _, offer, _ = apply_manager_work_choice(manager_choice.pk)
        response = freeze_staff_work_offer_response(run.pk, offer.pk)
        acceptance = next(option for option in response.packet["options"]
                          if option["action"] == "accept")
        response.status = V3ChoiceRequest.Status.ANSWERED
        response.answer = {"answer": {"option_id": acceptance["id"]}}
        response.save(update_fields=["status", "answer"])

        _, resolved_offer, _ = apply_staff_work_offer_response(response.pk)

        order.refresh_from_db()
        self.assertEqual(resolved_offer.status, "accepted")
        self.assertEqual(order.status, V3RestaurantOrder.Status.PREPARING)
        self.assertEqual(order.cook_id, eligible_cook.pk)
        self.assertEqual(order.preparation_due_at, run.simulation_time + run.meal_preparation_seconds)

    def test_acceptance_after_demand_disappears_is_unavailable_without_partial_work(self):
        run = create_run(
            HotelStart("first_hotel", 12 * 3600, 1, 4, 1),
            HotelSettings(seed=7806),
        )
        guest = run.people.filter(role=Person.Role.GUEST).first()
        guest.location = run.locations.get(code="restaurant")
        guest.save(update_fields=["location"])
        order = V3RestaurantOrder.objects.create(
            run=run, person=guest, arrival_order=1, arrived_at=run.simulation_time,
            patience_deadline=run.simulation_time + 3600,
            status=V3RestaurantOrder.Status.SEATED,
        )
        from world.v3.choices import (
            apply_manager_work_choice, apply_staff_work_offer_response,
            cook_work_commitment, freeze_manager_work_choice,
            freeze_staff_work_offer_response,
        )
        manager = run.people.get(code="staff-manager")
        manager_choice = freeze_manager_work_choice(run.pk, manager.pk)
        eligible_cook = next(cook for cook in run.people.filter(job_code="cook").order_by("code")
                             if cook_work_commitment(run, cook) is not None)
        selected = next(option for option in manager_choice.packet["options"]
                        if option["task_id"] == f"v3-order:{order.pk}"
                        and option["target_person_id"] == eligible_cook.code)
        manager_choice.status = V3ChoiceRequest.Status.ANSWERED
        manager_choice.answer = {"answer": {"option_id": selected["id"]}}
        manager_choice.save(update_fields=["status", "answer"])
        _, offer, _ = apply_manager_work_choice(manager_choice.pk)
        response = freeze_staff_work_offer_response(run.pk, offer.pk)
        acceptance = next(option for option in response.packet["options"]
                          if option["action"] == "accept")
        order.status = V3RestaurantOrder.Status.LEFT
        order.save(update_fields=["status"])
        response.status = V3ChoiceRequest.Status.ANSWERED
        response.answer = {"answer": {"option_id": acceptance["id"]}}
        response.save(update_fields=["status", "answer"])

        _, resolved_offer, _ = apply_staff_work_offer_response(response.pk)

        order.refresh_from_db()
        self.assertEqual(resolved_offer.status, "unavailable")
        self.assertEqual(order.status, V3RestaurantOrder.Status.LEFT)
        self.assertIsNone(order.cook_id)

    def test_deputy_can_offer_meal_to_off_duty_cook_as_voluntary_help(self):
        run = create_run(
            HotelStart("first_hotel", 21 * 3600, 1, 4, 1),
            HotelSettings(seed=7809), scenario_definition_version="16",
        )
        guest = run.people.filter(role=Person.Role.GUEST).first()
        guest.location = run.locations.get(code="restaurant")
        guest.save(update_fields=["location"])
        order = V3RestaurantOrder.objects.create(
            run=run, person=guest, arrival_order=1, arrived_at=run.simulation_time,
            patience_deadline=run.simulation_time + 3600,
            status=V3RestaurantOrder.Status.SEATED,
        )
        from world.codex import StaffWorkCommitmentName
        from world.v3.choices import (
            apply_manager_work_choice, apply_staff_work_offer_response,
            cook_work_commitment, freeze_manager_work_choice,
            freeze_staff_work_offer_response,
        )
        deputy = run.people.get(code="staff-deputy")
        manager_choice = freeze_manager_work_choice(run.pk, deputy.pk)
        volunteer = next(cook for cook in run.people.filter(job_code="cook").order_by("code")
                         if cook_work_commitment(run, cook) == StaffWorkCommitmentName.VOLUNTARY)
        selected = next(option for option in manager_choice.packet["options"]
                        if option["task_id"] == f"v3-order:{order.pk}"
                        and option["target_person_id"] == volunteer.code)
        manager_choice.status = V3ChoiceRequest.Status.ANSWERED
        manager_choice.answer = {"answer": {"option_id": selected["id"]}}
        manager_choice.save(update_fields=["status", "answer"])
        _, offer, _ = apply_manager_work_choice(manager_choice.pk)
        response = freeze_staff_work_offer_response(run.pk, offer.pk)
        acceptance = next(option for option in response.packet["options"]
                          if option["action"] == "accept")
        self.assertEqual(acceptance["commitment"], StaffWorkCommitmentName.VOLUNTARY.value)
        response.status = V3ChoiceRequest.Status.ANSWERED
        response.answer = {"answer": {"option_id": acceptance["id"]}}
        response.save(update_fields=["status", "answer"])

        _, resolved_offer, _ = apply_staff_work_offer_response(response.pk)

        order.refresh_from_db()
        self.assertEqual(resolved_offer.status, "accepted")
        self.assertEqual(resolved_offer.commitment, StaffWorkCommitmentName.VOLUNTARY.value)
        self.assertEqual(order.cook_id, volunteer.pk)

    def test_cook_can_accept_a_break_offer_only_as_voluntary_help(self):
        run = create_run(
            HotelStart("first_hotel", 12 * 3600, 1, 4, 1),
            HotelSettings(seed=7811),
        )
        from world.codex import StaffDutyStateName, StaffWorkCommitmentName, staff_duty_context
        manager = run.people.get(code="staff-manager")
        cooks = list(run.people.filter(job_code="cook").order_by("code"))
        selected_time = next(
            at for at in range(6 * 3600, 18 * 3600, 60)
            if staff_duty_context(manager.staff_schedule_code, at)[1]
            == StaffDutyStateName.ON_SHIFT
            and any(staff_duty_context(cook.staff_schedule_code, at)[1]
                    == StaffDutyStateName.BREAK_AVAILABLE
                    and cook.location.code == "kitchen" for cook in cooks)
        )
        run.simulation_time = selected_time
        run.save(update_fields=["simulation_time"])
        volunteer = next(cook for cook in cooks
                         if staff_duty_context(cook.staff_schedule_code, selected_time)[1]
                         == StaffDutyStateName.BREAK_AVAILABLE
                         and cook.location.code == "kitchen")
        guest = run.people.filter(role=Person.Role.GUEST).first()
        guest.location = run.locations.get(code="restaurant")
        guest.save(update_fields=["location"])
        order = V3RestaurantOrder.objects.create(
            run=run, person=guest, arrival_order=1, arrived_at=run.simulation_time,
            patience_deadline=run.simulation_time + 3600,
            status=V3RestaurantOrder.Status.SEATED,
        )
        from world.v3.choices import (
            apply_manager_work_choice, apply_staff_work_offer_response,
            freeze_manager_work_choice, freeze_staff_work_offer_response,
        )
        manager_choice = freeze_manager_work_choice(run.pk, manager.pk)
        selected = next(option for option in manager_choice.packet["options"]
                        if option["task_id"] == f"v3-order:{order.pk}"
                        and option["target_person_id"] == volunteer.code)
        manager_choice.status = V3ChoiceRequest.Status.ANSWERED
        manager_choice.answer = {"answer": {"option_id": selected["id"]}}
        manager_choice.save(update_fields=["status", "answer"])
        _, offer, _ = apply_manager_work_choice(manager_choice.pk)
        response = freeze_staff_work_offer_response(run.pk, offer.pk)
        acceptance = next(option for option in response.packet["options"]
                          if option["action"] == "accept")
        self.assertEqual(acceptance["commitment"], StaffWorkCommitmentName.VOLUNTARY.value)
        response.status = V3ChoiceRequest.Status.ANSWERED
        response.answer = {"answer": {"option_id": acceptance["id"]}}
        response.save(update_fields=["status", "answer"])

        _, resolved_offer, _ = apply_staff_work_offer_response(response.pk)

        order.refresh_from_db()
        self.assertEqual(resolved_offer.status, "accepted")
        self.assertEqual(resolved_offer.commitment, StaffWorkCommitmentName.VOLUNTARY.value)
        self.assertEqual(order.cook_id, volunteer.pk)

    def test_competing_offers_for_one_meal_leave_one_owner_and_record_other_unavailable(self):
        run = create_run(
            HotelStart("first_hotel", 12 * 3600, 1, 4, 1),
            HotelSettings(seed=7812),
        )
        guest = run.people.filter(role=Person.Role.GUEST).first()
        guest.location = run.locations.get(code="restaurant")
        guest.save(update_fields=["location"])
        order = V3RestaurantOrder.objects.create(
            run=run, person=guest, arrival_order=1, arrived_at=run.simulation_time,
            patience_deadline=run.simulation_time + 3600,
            status=V3RestaurantOrder.Status.SEATED,
        )
        from world.codex import StaffWorkCommitmentName
        from world.v3.choices import (
            apply_manager_work_choice, apply_staff_work_offer_response,
            cook_work_commitment, freeze_manager_work_choice,
            freeze_staff_work_offer_response,
        )
        manager = run.people.get(code="staff-manager")
        cooks = list(run.people.filter(job_code="cook").order_by("code"))
        first_cook = next(cook for cook in cooks
                          if cook_work_commitment(run, cook) is not None)
        second_cook = next(cook for cook in cooks if cook.pk != first_cook.pk)

        first_manager_choice = freeze_manager_work_choice(run.pk, manager.pk)
        first_option = next(option for option in first_manager_choice.packet["options"]
                            if option["task_id"] == f"v3-order:{order.pk}"
                            and option["target_person_id"] == first_cook.code)
        first_manager_choice.status = V3ChoiceRequest.Status.ANSWERED
        first_manager_choice.answer = {"answer": {"option_id": first_option["id"]}}
        first_manager_choice.save(update_fields=["status", "answer"])
        _, first_offer, _ = apply_manager_work_choice(first_manager_choice.pk)

        second_manager_choice = freeze_manager_work_choice(run.pk, manager.pk)
        second_option = next(option for option in second_manager_choice.packet["options"]
                             if option["task_id"] == f"v3-order:{order.pk}"
                             and option["target_person_id"] == second_cook.code)
        second_manager_choice.status = V3ChoiceRequest.Status.ANSWERED
        second_manager_choice.answer = {"answer": {"option_id": second_option["id"]}}
        second_manager_choice.save(update_fields=["status", "answer"])
        _, second_offer, _ = apply_manager_work_choice(second_manager_choice.pk)

        first_response = freeze_staff_work_offer_response(run.pk, first_offer.pk)
        second_response = freeze_staff_work_offer_response(run.pk, second_offer.pk)
        for response in (first_response, second_response):
            accept = next(option for option in response.packet["options"]
                          if option["action"] == "accept")
            response.status = V3ChoiceRequest.Status.ANSWERED
            response.answer = {"answer": {"option_id": accept["id"]}}
            response.save(update_fields=["status", "answer"])

        _, first_result, _ = apply_staff_work_offer_response(first_response.pk)
        _, second_result, _ = apply_staff_work_offer_response(second_response.pk)

        order.refresh_from_db()
        self.assertEqual(first_result.status, "accepted")
        self.assertEqual(second_result.status, "unavailable")
        self.assertEqual(order.status, V3RestaurantOrder.Status.PREPARING)
        self.assertEqual(order.cook_id, first_cook.pk)
        self.assertEqual(
            second_result.response_event.causal_event_sequence,
            second_result.offer_event.sequence,
        )
        self.assertIn(StaffWorkCommitmentName(first_result.commitment), {
            StaffWorkCommitmentName.SHIFT_DUTY, StaffWorkCommitmentName.VOLUNTARY,
        })

    def test_due_personal_choice_stays_first_while_delivered_offer_waits(self):
        run = create_run(
            HotelStart("first_hotel", 21 * 3600, 1, 4, 1),
            HotelSettings(seed=7813),
        )
        guest = run.people.filter(role=Person.Role.GUEST).first()
        guest.location = run.locations.get(code="restaurant")
        guest.save(update_fields=["location"])
        order = V3RestaurantOrder.objects.create(
            run=run, person=guest, arrival_order=1, arrived_at=run.simulation_time,
            patience_deadline=run.simulation_time + 3600,
            status=V3RestaurantOrder.Status.SEATED,
        )
        from world.v3.choices import cook_work_commitment
        from world.decision import DecisionError
        from world.v3.choices import (
            apply_manager_work_choice, freeze_manager_work_choice,
            freeze_staff_work_offer_response, freeze_staff_personal_choice,
        )
        deputy = run.people.get(code="staff-deputy")
        manager_choice = freeze_manager_work_choice(run.pk, deputy.pk)
        recipient = next(cook for cook in run.people.filter(job_code="cook").order_by("code")
                         if cook_work_commitment(run, cook) == "voluntary")
        selected = next(option for option in manager_choice.packet["options"]
                        if option["task_id"] == f"v3-order:{order.pk}"
                        and option["target_person_id"] == recipient.code)
        manager_choice.status = V3ChoiceRequest.Status.ANSWERED
        manager_choice.answer = {"answer": {"option_id": selected["id"]}}
        manager_choice.save(update_fields=["status", "answer"])
        _, offer, _ = apply_manager_work_choice(manager_choice.pk)
        recipient.hunger = recipient.hunger_tolerance
        recipient.save(update_fields=["hunger"])

        with self.assertRaises(DecisionError) as error:
            freeze_staff_work_offer_response(run.pk, offer.pk)

        self.assertEqual(error.exception.code, "staff_personal_choice_due")
        offer.refresh_from_db()
        self.assertEqual(offer.status, "pending")
        self.assertIsNone(offer.response_choice_id)
        personal_choice = freeze_staff_personal_choice(run.pk, recipient.pk)
        self.assertEqual(personal_choice.packet["person"]["id"], recipient.code)
        self.assertFalse(any(
            option["kind"] == "v3_staff_work_offer"
            for option in personal_choice.packet["options"]
        ))

    def test_engine_dispatch_and_recipient_response_survive_worker_replacement(self):
        run = create_run(
            HotelStart("first_hotel", 12 * 3600, 1, 4, 1),
            HotelSettings(seed=7810),
        )
        run.provider_attempt_contract_version = 2
        run.save(update_fields=["provider_attempt_contract_version"])
        guest = run.people.filter(role=Person.Role.GUEST).first()
        guest.location = run.locations.get(code="restaurant")
        guest.save(update_fields=["location"])
        order = V3RestaurantOrder.objects.create(
            run=run, person=guest, arrival_order=1, arrived_at=run.simulation_time,
            seated_at=run.simulation_time,
            patience_deadline=run.simulation_time + 3600,
            status=V3RestaurantOrder.Status.SEATED,
        )
        for cook in run.people.filter(job_code="cook").order_by("code"):
            cook.location = run.locations.get(code="lobby")
            cook.staff_schedule_code = "day_cook_early"
            cook.save(update_fields=("location", "staff_schedule_code"))
        from world.decision import ScriptedProvider
        from world.models import RunCommand
        from world.run_runtime_commands import (
            acquire_run_lease, release_run_lease, submit_run_command,
        )
        from world.run_runtime_worker import RunRuntimeWorker
        from world.v3.worker import resolve_staff_work_offer_one
        from world.v3.choices import freeze_staff_work_offer_response

        owner_id = uuid4()
        worker = RunRuntimeWorker(run.pk, owner_id=owner_id)
        try:
            command, _ = submit_run_command(
                run.pk, idempotency_key="work-dispatch-recovery", kind=RunCommand.Kind.RESOLVE,
            )
            with patch("world.v3.worker.resolve_guest_one", return_value=None), \
                    patch("world.v3.worker.resolve_receptionist_one", return_value=None):
                self.assertTrue(worker.run_once())
            command.refresh_from_db()
            result = command.result
            offer = V3StaffWorkOffer.objects.get(pk=result["work_offer_id"])
            dispatched_tasks = set(V3StaffWorkOffer.objects.filter(
                run=run, status=V3StaffWorkOffer.Status.PENDING,
            ).values_list("task_code", flat=True))
            self.assertIn("kitchen_preparation", dispatched_tasks)
            self.assertIn("guest_room_cleaning", dispatched_tasks)
            with patch("world.v3.choices.staff_personal_choice_due", return_value=False):
                response = freeze_staff_work_offer_response(
                    run.pk, offer.pk, owner_id=owner_id,
                    fencing_generation=worker.generation,
                )
        finally:
            worker.close()
        replacement_owner = uuid4()
        replacement_generation = acquire_run_lease(run.pk, replacement_owner)
        try:
            run.refresh_from_db()
            with patch("world.v3.choices.provider_for", return_value=ScriptedProvider()):
                response_result = resolve_staff_work_offer_one(
                    run, owner_id=replacement_owner,
                    fencing_generation=replacement_generation,
                    command_id=None,
                )
        finally:
            release_run_lease(run.pk, replacement_owner, replacement_generation)

        self.assertEqual(result["simulation_time"], run.simulation_time)
        self.assertIsNone(offer.manager_choice_id)
        offer.refresh_from_db()
        self.assertEqual(offer.response_choice_id, response.pk)
        self.assertIsNotNone(response_result)
        self.assertIn(offer.status, {
            V3StaffWorkOffer.Status.ACCEPTED, V3StaffWorkOffer.Status.DECLINED,
            V3StaffWorkOffer.Status.UNAVAILABLE,
        })

    def test_accepted_checkin_offer_uses_existing_reception_service_rules(self):
        run = create_run(
            HotelStart("first_hotel", 12 * 3600, 1, 4, 1),
            HotelSettings(seed=7807),
        )
        guest = run.people.filter(role=Person.Role.GUEST).first()
        guest.v3_room_assignment.delete()
        guest.location = run.locations.get(code="lobby")
        guest.save(update_fields=["location"])
        V3ScheduledGuestArrival.objects.create(
            run=run, person=guest, guest_code=guest.code, arrival_order=1,
            due_at=run.simulation_time, arrived_at=run.simulation_time,
            profile={}, status=V3ScheduledGuestArrival.Status.ARRIVED,
        )
        from world.v3.checkin import request_checkin, receptionist_service_commitment
        checkin = request_checkin(run, guest, run.simulation_time)
        recipient = next(person for person in run.people.filter(job_code="receptionist").order_by("code")
                         if receptionist_service_commitment(run, person, run.simulation_time) is not None)
        from world.v3.choices import (
            apply_manager_work_choice, apply_staff_work_offer_response,
            freeze_manager_work_choice, freeze_staff_work_offer_response,
        )
        manager = run.people.get(code="staff-manager")
        manager_choice = freeze_manager_work_choice(run.pk, manager.pk)
        selected = next(option for option in manager_choice.packet["options"]
                        if option["task_id"] == f"v3-checkin:{checkin.pk}"
                        and option["target_person_id"] == recipient.code)
        manager_choice.status = V3ChoiceRequest.Status.ANSWERED
        manager_choice.answer = {"answer": {"option_id": selected["id"]}}
        manager_choice.save(update_fields=["status", "answer"])
        _, offer, _ = apply_manager_work_choice(manager_choice.pk)
        response = freeze_staff_work_offer_response(run.pk, offer.pk)
        acceptance = next(option for option in response.packet["options"]
                          if option["action"] == "accept")
        response.status = V3ChoiceRequest.Status.ANSWERED
        response.answer = {"answer": {"option_id": acceptance["id"]}}
        response.save(update_fields=["status", "answer"])

        _, resolved_offer, _ = apply_staff_work_offer_response(response.pk)

        checkin.refresh_from_db()
        self.assertEqual(resolved_offer.status, "accepted")
        self.assertEqual(checkin.status, V3GuestCheckIn.Status.SERVICING)
        self.assertEqual(checkin.receptionist_id, recipient.pk)

    def test_remote_reception_offer_travels_then_revalidates_and_starts_service(self):
        from world.models import Evidence, V3ReceptionistReturnJourney
        from world.v3.checkin import (
            request_checkin, receptionist_offer_commitment,
        )
        from world.v3.choices import (
            apply_manager_work_choice, apply_staff_work_offer_response,
            freeze_manager_work_choice, freeze_staff_work_offer_response,
        )

        run = create_run(
            HotelStart("first_hotel", 12 * 3600, 1, 4, 1),
            HotelSettings(seed=78091),
        )
        guest = run.people.filter(role=Person.Role.GUEST).first()
        guest.v3_room_assignment.delete()
        guest.location = run.locations.get(code="lobby")
        guest.save(update_fields=["location"])
        V3ScheduledGuestArrival.objects.create(
            run=run, person=guest, guest_code=guest.code, arrival_order=1,
            due_at=run.simulation_time, arrived_at=run.simulation_time,
            profile={}, status=V3ScheduledGuestArrival.Status.ARRIVED,
        )
        checkin = request_checkin(run, guest, run.simulation_time)
        run.people.update(hunger=0, fatigue=0, thirst=0, recreation=0)
        receptionist = run.people.filter(job_code="receptionist").order_by("code").first()
        receptionist.staff_schedule_code = "day_receptionist"
        receptionist.location = run.locations.get(code="lounge")
        receptionist.save(update_fields=["staff_schedule_code", "location"])
        Evidence.objects.filter(run=run, predicate="meal_service_schedule").delete()
        self.assertIsNotNone(receptionist_offer_commitment(run, receptionist, run.simulation_time))

        manager = run.people.get(code="staff-manager")
        manager_choice = freeze_manager_work_choice(run.pk, manager.pk)
        selected = next(option for option in manager_choice.packet["options"]
                        if option["task_id"] == f"v3-checkin:{checkin.pk}"
                        and option["target_person_id"] == receptionist.code)
        manager_choice.status = V3ChoiceRequest.Status.ANSWERED
        manager_choice.answer = {"answer": {"option_id": selected["id"]}}
        manager_choice.save(update_fields=["status", "answer"])
        _, offer, _ = apply_manager_work_choice(manager_choice.pk)
        response = freeze_staff_work_offer_response(run.pk, offer.pk)
        acceptance = next(option for option in response.packet["options"]
                          if option["action"] == "accept")
        response.status = V3ChoiceRequest.Status.ANSWERED
        response.answer = {"answer": {"option_id": acceptance["id"]}}
        response.save(update_fields=["status", "answer"])

        _, resolved_offer, _ = apply_staff_work_offer_response(response.pk)

        journey = V3ReceptionistReturnJourney.objects.get(checkin=checkin)
        checkin.refresh_from_db()
        receptionist.refresh_from_db()
        self.assertEqual(resolved_offer.status, V3StaffWorkOffer.Status.ACCEPTED)
        self.assertEqual(journey.status, V3ReceptionistReturnJourney.Status.TRAVELLING)
        self.assertGreater(journey.arrival_due_at, run.simulation_time)
        self.assertEqual(checkin.status, V3GuestCheckIn.Status.WAITING)
        self.assertEqual(receptionist.location.code, "lounge")

        from world.models import RunCommand
        from world.run_runtime_commands import (
            acquire_run_lease, claim_next_run_command, release_run_lease,
            submit_run_command,
        )
        from world.v3.persistence import commit_preparation_boundary, runtime_from_sql_snapshot

        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        try:
            arrival_at = journey.arrival_due_at
            run.refresh_from_db()
            runtime = runtime_from_sql_snapshot(
                run.pk, owner_id=owner, fencing_generation=generation,
            )
            command, _ = submit_run_command(
                run.pk, idempotency_key="remote-reception-return-boundary",
                kind=RunCommand.Kind.ADVANCE,
            )
            self.assertEqual(claim_next_run_command(run.pk, owner, generation).pk, command.pk)
            runtime.advance_to(arrival_at)
            with patch("world.v3.choices.next_choice_available", return_value=False):
                result = commit_preparation_boundary(
                    run.pk, runtime, arrival_at, owner_id=owner,
                    fencing_generation=generation, command_id=command.pk,
                )
            journey.refresh_from_db()
            self.assertEqual(result["simulation_time"], arrival_at)
            self.assertEqual(
                result["settled_receptionist_returns"],
                [{"journey_id": journey.pk, "status": V3ReceptionistReturnJourney.Status.COMPLETE,
                  "checkin_id": checkin.pk, "failure_code": ""}],
            )
        finally:
            release_run_lease(run.pk, owner, generation)

        checkin.refresh_from_db()
        receptionist.refresh_from_db()
        self.assertEqual(journey.status, V3ReceptionistReturnJourney.Status.COMPLETE,
                         journey.failure_code)
        self.assertEqual(checkin.status, V3GuestCheckIn.Status.SERVICING)
        self.assertEqual(checkin.receptionist_id, receptionist.pk)
        self.assertEqual(receptionist.location.code, "lobby")

    def test_accepted_housekeeping_offer_claims_the_named_reachable_obligation(self):
        run = create_run(
            HotelStart("first_hotel", 12 * 3600, 1, 4, 1),
            HotelSettings(seed=7808),
        )
        obligation = V3HousekeepingObligation.objects.filter(
            run=run, status=V3HousekeepingObligation.Status.AVAILABLE,
            due_at__lte=run.simulation_time,
        ).order_by("due_at", "room__code").first()
        self.assertIsNotNone(obligation)
        from world.v3.housekeeping import eligible_room_obligations
        housekeeper = next(person for person in run.people.filter(job_code="housekeeper").order_by("code")
                           if obligation.pk in {
                               item.pk for item in eligible_room_obligations(
                                   run.pk, person.pk, run.simulation_time,
                               )
                           })
        from world.v3.choices import (
            apply_manager_work_choice, apply_staff_work_offer_response,
            freeze_manager_work_choice, freeze_staff_work_offer_response,
        )
        manager = run.people.get(code="staff-manager")
        manager_choice = freeze_manager_work_choice(run.pk, manager.pk)
        selected = next(option for option in manager_choice.packet["options"]
                        if option["task_id"] == f"v3-room-obligation:{obligation.pk}"
                        and option["target_person_id"] == housekeeper.code)
        manager_choice.status = V3ChoiceRequest.Status.ANSWERED
        manager_choice.answer = {"answer": {"option_id": selected["id"]}}
        manager_choice.save(update_fields=["status", "answer"])
        _, offer, _ = apply_manager_work_choice(manager_choice.pk)
        response = freeze_staff_work_offer_response(run.pk, offer.pk)
        acceptance = next(option for option in response.packet["options"]
                          if option["action"] == "accept")
        response.status = V3ChoiceRequest.Status.ANSWERED
        response.answer = {"answer": {"option_id": acceptance["id"]}}
        response.save(update_fields=["status", "answer"])

        _, resolved_offer, _ = apply_staff_work_offer_response(response.pk)

        obligation.refresh_from_db()
        self.assertEqual(resolved_offer.status, "accepted")
        self.assertEqual(obligation.status, V3HousekeepingObligation.Status.CLAIMED)
        self.assertEqual(obligation.owner_id, housekeeper.pk)

    def test_second_housekeeping_offer_is_unavailable_after_housekeeper_starts_a_visit(self):
        run = create_run(
            HotelStart("first_hotel", 12 * 3600, 12, 4, 1),
            HotelSettings(seed=7821),
        )
        housekeeper = run.people.get(job_code="housekeeper")
        manager = run.people.get(code="staff-manager")
        obligations = list(V3HousekeepingObligation.objects.filter(
            run=run, status=V3HousekeepingObligation.Status.AVAILABLE,
            due_at__lte=run.simulation_time,
        ).order_by("due_at", "room__code"))
        from world.v3.housekeeping import eligible_room_obligations
        eligible_ids = {
            obligation.pk for obligation in eligible_room_obligations(
                run.pk, housekeeper.pk, run.simulation_time,
            )
        }
        obligations = [obligation for obligation in obligations
                       if obligation.pk in eligible_ids]
        self.assertGreaterEqual(len(obligations), 2)

        from world.v3.choices import (
            apply_manager_work_choice, apply_staff_work_offer_response,
            freeze_housekeeper_choice, freeze_manager_work_choice,
            freeze_staff_work_offer_response,
        )
        from world.decision import DecisionError

        def offer(obligation):
            choice = freeze_manager_work_choice(run.pk, manager.pk)
            option = next(item for item in choice.packet["options"]
                          if item["task_id"] == f"v3-room-obligation:{obligation.pk}"
                          and item["target_person_id"] == housekeeper.code)
            choice.status = V3ChoiceRequest.Status.ANSWERED
            choice.answer = {"answer": {"option_id": option["id"]}}
            choice.save(update_fields=["status", "answer"])
            return apply_manager_work_choice(choice.pk)[1]

        first_offer = offer(obligations[0])
        second_offer = offer(obligations[1])
        first_response = freeze_staff_work_offer_response(run.pk, first_offer.pk)
        for response in (first_response,):
            accept = next(item for item in response.packet["options"]
                          if item["action"] == "accept")
            response.status = V3ChoiceRequest.Status.ANSWERED
            response.answer = {"answer": {"option_id": accept["id"]}}
            response.save(update_fields=["status", "answer"])

        _, first_result, _ = apply_staff_work_offer_response(first_response.pk)
        with self.assertRaisesRegex(DecisionError, "already has an active room visit"):
            freeze_housekeeper_choice(run.pk, housekeeper.pk)
        with self.assertRaisesRegex(DecisionError, "no unoffered eligible staff"):
            freeze_manager_work_choice(run.pk, manager.pk)
        second_response = freeze_staff_work_offer_response(run.pk, second_offer.pk)
        second_accept = next(item for item in second_response.packet["options"]
                             if item["action"] == "accept")
        second_response.status = V3ChoiceRequest.Status.ANSWERED
        second_response.answer = {"answer": {"option_id": second_accept["id"]}}
        second_response.save(update_fields=["status", "answer"])
        _, second_result, _ = apply_staff_work_offer_response(second_response.pk)

        self.assertEqual(first_result.status, V3StaffWorkOffer.Status.ACCEPTED)
        self.assertEqual(second_result.status, V3StaffWorkOffer.Status.UNAVAILABLE)
        self.assertEqual(
            eligible_room_obligations(run.pk, housekeeper.pk, run.simulation_time), [],
        )
        self.assertEqual(
            V3HousekeepingObligation.objects.filter(
                pk__in=[obligations[0].pk, obligations[1].pk],
                status=V3HousekeepingObligation.Status.CLAIMED,
                owner=housekeeper,
            ).count(),
            1,
        )
        self.assertEqual(
            housekeeper.v3_housekeeping_visits.filter(
                status__in=("travelling", "access_pending", "entry_permission_pending",
                            "cleaning", "exiting", "dnd_exiting"),
            ).count(),
            1,
        )


class V3StaffWorkOfferModelTests(TestCase):
    def test_one_durable_offer_per_task_and_recipient(self):
        offer_model = getattr(models, "V3StaffWorkOffer", None)
        self.assertIsNotNone(offer_model)
        run = create_run(
            HotelStart("first_hotel", 12 * 3600, 1, 4, 1),
            HotelSettings(seed=7802),
        )
        manager = run.people.get(code="staff-manager")
        recipient = run.people.filter(job_code="cook").first()
        choice = V3ChoiceRequest.objects.create(
            run=run,
            person=manager,
            source_revision=run.revision,
            packet={"options": []},
        )
        values = {
            "run": run,
            "code": "offer-order-1-cook-1",
            "task_code": "kitchen_preparation",
            "task_id": "v3-order:1",
            "communicated_facts": {
                "reason": "A diner is seated and waiting for a meal.",
                "label": "Prepare the meal for Guest 1",
                "target_location_id": "kitchen",
                "target_location_name": "Kitchen",
                "estimated_duration_seconds": 300,
            },
            "offered_by": manager,
            "offered_to": recipient,
            "created_at": run.simulation_time,
            "status": "pending",
            "manager_choice": choice,
        }
        offer_model.objects.create(**values)

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                offer_model.objects.create(**{**values, "code": "duplicate-offer"})

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                offer_model.objects.create(
                    **{**values, "code": "incomplete-accepted-offer",
                       "task_id": "v3-order:2", "status": "accepted",
                       "commitment": "shift_duty"},
                )

    def test_engine_dispatch_reaches_remote_cook_without_a_manager_choice(self):
        run = create_run(
            HotelStart("first_hotel", 12 * 3600, 1, 4, 1),
            HotelSettings(seed=78101),
        )
        guest = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        restaurant = run.locations.get(code="restaurant")
        guest.location = restaurant
        guest.save(update_fields=("location",))
        order = V3RestaurantOrder.objects.create(
            run=run, person=guest, arrival_order=1, arrived_at=run.simulation_time,
            seated_at=run.simulation_time, patience_deadline=run.simulation_time + 3600,
            status=V3RestaurantOrder.Status.SEATED,
        )
        cook = run.people.filter(job_code="cook").order_by("code").first()
        cook.location = run.locations.get(code="lobby")
        cook.staff_schedule_code = "day_cook_early"
        cook.save(update_fields=("location", "staff_schedule_code"))

        from world.v3.work_dispatch import next_work_dispatch
        candidate = next_work_dispatch(run)
        self.assertIsNotNone(candidate)
        self.assertEqual(candidate.task_id, f"v3-order:{order.pk}")
        self.assertEqual(candidate.recipient.pk, cook.pk)
        self.assertEqual(candidate.commitment, "shift_duty")

        from world.run_runtime_commands import (
            acquire_run_lease, claim_next_run_command, release_run_lease,
            submit_run_command,
        )
        from world.v3.worker import dispatch_staff_work_offer_one
        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        try:
            command, _ = submit_run_command(
                run.pk, idempotency_key="engine-work-dispatch", kind="resolve",
            )
            self.assertEqual(claim_next_run_command(run.pk, owner, generation).pk, command.pk)
            _, result = dispatch_staff_work_offer_one(
                run, owner_id=owner, fencing_generation=generation,
                command_id=command.pk,
            )
        finally:
            release_run_lease(run.pk, owner, generation)

        offer = V3StaffWorkOffer.objects.get(pk=result["work_offer_id"])
        self.assertEqual(offer.task_id, f"v3-order:{order.pk}")
        self.assertEqual(offer.offered_to_id, cook.pk)
        self.assertIsNone(offer.manager_choice_id)
        self.assertIsNone(offer.offered_by_id)
        self.assertEqual(offer.offer_event.person_id, cook.pk)
        self.assertEqual(offer.offer_event.actors, [cook.code])
        self.assertEqual(offer.offer_event.payload["dispatch_source"], "management_work_queue")
        self.assertFalse(V3ChoiceRequest.objects.filter(
            run=run, person__job_code__in=("hotel_manager", "deputy_manager"),
        ).exists())

        from world.v3.choices import freeze_staff_work_offer_response
        with patch("world.v3.choices.staff_personal_choice_due", return_value=False):
            response = freeze_staff_work_offer_response(run.pk, offer.pk)
        accept = next(item for item in response.packet["options"] if item["action"] == "accept")
        decline = next(item for item in response.packet["options"] if item["action"] == "decline")
        self.assertNotEqual(accept["label"], decline["label"])
        self.assertIn("scheduled shift work", accept["reason"])
        self.assertEqual(
            {item["action"] for item in response.packet["options"]}, {"accept", "decline"},
        )
        self.assertTrue(all(
            item.get("offered_by_person_id") is None for item in response.packet["options"]
        ))

    def test_off_duty_kitchen_offer_waits_for_five_minutes_of_seated_demand(self):
        run = create_run(
            HotelStart("first_hotel", 12 * 3600, 1, 4, 1),
            HotelSettings(seed=78102),
        )
        guest = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        guest.location = run.locations.get(code="restaurant")
        guest.save(update_fields=("location",))
        order = V3RestaurantOrder.objects.create(
            run=run, person=guest, arrival_order=1, arrived_at=run.simulation_time,
            seated_at=run.simulation_time, patience_deadline=run.simulation_time + 3600,
            status=V3RestaurantOrder.Status.SEATED,
        )
        for cook in run.people.filter(job_code="cook"):
            cook.location = run.locations.get(code="lobby")
            cook.staff_schedule_code = "overnight_cook_early"
            cook.save(update_fields=("location", "staff_schedule_code"))

        from world.v3.work_dispatch import (
            next_off_duty_kitchen_offer_boundary, work_dispatches,
        )
        before = work_dispatches(run)
        self.assertFalse(any(item.task_id == f"v3-order:{order.pk}" for item in before))
        self.assertEqual(
            next_off_duty_kitchen_offer_boundary(run),
            run.simulation_time + 300,
        )
        run.simulation_time += 300
        run.save(update_fields=("simulation_time",))
        candidate = next(
            (item for item in work_dispatches(run)
             if item.task_id == f"v3-order:{order.pk}"), None,
        )
        self.assertIsNotNone(candidate)
        self.assertEqual(candidate.task_id, f"v3-order:{order.pk}")
        self.assertEqual(candidate.commitment, "voluntary")

    def test_next_choice_reports_an_engine_dispatch_opportunity(self):
        run = create_run(
            HotelStart("first_hotel", 12 * 3600, 1, 4, 1),
            HotelSettings(seed=78103),
        )
        with patch("world.v3.work_dispatch.next_work_dispatch", return_value=object()):
            from world.v3.choices import next_choice_available
            self.assertTrue(next_choice_available(run))

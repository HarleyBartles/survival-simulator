from decimal import Decimal
from django.test import TestCase
from uuid import uuid4
from unittest.mock import patch

from world.codex import DecisionPacket, MealOpportunityDeclineOption
from world.decision import DecisionError
from world.models import Person, Run, RunCommand, V3ChoiceRequest, V3RestaurantOrder
from world.scenarios.manifest import run_supports_first_hotel_guest_meal_opportunities
from world.run_runtime_commands import (
    acquire_run_lease, claim_next_run_command, release_run_lease, submit_run_command,
)
from world.v3.choices import apply_guest_choice, freeze_guest_choice
from world.v3.hotel import HotelSettings, HotelStart
from world.v3.persistence import create_run, runtime_from_sql_snapshot
from world.v3.worker import advance_one


class V3GuestMealOpportunityTests(TestCase):
    def _run(self, definition, *, start_time=7 * 3600, guest_count=1):
        return create_run(
            HotelStart("first_hotel", start_time, guest_count, 4, 1),
            HotelSettings(seed=2026123015),
            scenario_definition_version=definition,
        )

    def _quiet_guest(self, run):
        guest = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        guest.hunger = 0
        guest.fatigue = 0
        guest.thirst = 0
        guest.recreation = 0
        guest.pressure_deferrals = {}
        guest.save(update_fields=[
            "hunger", "fatigue", "thirst", "recreation", "pressure_deferrals",
        ])
        for person in run.people.exclude(pk=guest.pk):
            person.hunger = person.fatigue = person.thirst = person.recreation = 0
            person.pressure_deferrals = {}
            person.save(update_fields=[
                "hunger", "fatigue", "thirst", "recreation", "pressure_deferrals",
            ])
        return guest

    def _at_attention_time(self, run, guest):
        from world.v3.meal_schedule import (
            guest_meal_opportunity_attention_at, meal_service_window_at,
        )
        active = meal_service_window_at(run, run.simulation_time)
        attention_at = guest_meal_opportunity_attention_at(
            run, guest.code, active[0], active[1], active[2],
        )
        run.simulation_time = attention_at
        run.save(update_fields=["simulation_time"])
        return attention_at

    def _answer(self, choice, option_id):
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": option_id, "provider": "scripted"}}
        choice.save(update_fields=["status", "answer"])

    def test_definition_fifteen_freezes_informed_meal_opportunity_below_hunger_tolerance(self):
        from world.models import Evidence

        run = self._run("15", guest_count=4)
        guest = self._quiet_guest(run)
        other_guest = run.people.filter(role=Person.Role.GUEST).exclude(pk=guest.pk).first()
        foreign_schedule = Evidence.objects.get(
            run=run, owner=other_guest, predicate="meal_service_schedule",
        )
        foreign_schedule.value = {"private_marker": "other-guests-private-schedule"}
        foreign_schedule.save(update_fields=["value"])
        attention_at = self._at_attention_time(run, guest)

        self.assertTrue(run_supports_first_hotel_guest_meal_opportunities(run))
        self.assertLess(guest.hunger, guest.hunger_tolerance)
        choice = freeze_guest_choice(run.pk, guest.pk)
        packet = DecisionPacket.model_validate(choice.packet)
        options = {option.id: option for option in packet.options}

        self.assertIn("meal:standard", options)
        self.assertIsInstance(options["meal:pass:breakfast"], MealOpportunityDeclineOption)
        self.assertEqual(options["meal:standard"].service_window.value, "breakfast")
        self.assertEqual(packet.meal_service_windows["breakfast"].start_seconds, 7 * 3600)
        self.assertEqual(packet.meal_service_windows["breakfast"].end_seconds, 9 * 3600)
        self.assertIn("lunch", options["meal:standard"].reason.lower())
        self.assertIn(str(guest.hunger), options["meal:standard"].reason)
        self.assertIn("0.75", options["meal:standard"].reason)
        self.assertIn("thirst", options["meal:standard"].reason.lower())
        self.assertIn("meal_service_schedule", {item.predicate for item in packet.known_evidence})
        self.assertIn(
            "consume_standard_meal",
            {activity.value for activity in packet.activity_definitions},
        )
        self.assertNotIn(
            "other-guests-private-schedule", str(packet.model_dump(mode="json")),
        )
        from world.v3.narrator_contract import narrator_input
        narrated = narrator_input(packet)
        meal_narration = next(item for item in narrated.options if item.id == "meal:standard")
        self.assertIn("lunch", meal_narration.reason.lower())
        self.assertIn("0.75", meal_narration.reason)
        self.assertNotIn(
            "other-guests-private-schedule", str(narrated.model_dump(mode="json")),
        )
        schedule_fact = next(item for item in narrated.evidence
                             if item.predicate == "meal_service_schedule")
        self.assertIn("breakfast", schedule_fact.value)

    def test_definition_sixteen_offers_meal_opportunities_from_public_lobby_and_lounge(self):
        from world.v3.choices import _guest_meal_opportunity_available

        for location_code in ("lobby", "lounge"):
            with self.subTest(location=location_code):
                run = self._run("16")
                guest = self._quiet_guest(run)
                guest.location = run.locations.get(code=location_code)
                guest.save(update_fields=["location"])
                self._at_attention_time(run, guest)

                self.assertTrue(
                    _guest_meal_opportunity_available(
                        Run.objects.get(pk=run.pk), Person.objects.get(pk=guest.pk),
                    ),
                    f"a guest in the public {location_code} should be able to consider a known open meal",
                )

    def test_definition_sixteen_hunger_choice_from_public_origin_includes_actual_route_time(self):
        run = self._run("16")
        guest = self._quiet_guest(run)
        guest.location = run.locations.get(code="lobby")
        guest.hunger = guest.hunger_tolerance
        guest.save(update_fields=["location", "hunger"])
        self._at_attention_time(run, guest)

        intention = freeze_guest_choice(run.pk, guest.pk)
        if intention.packet["decision_envelope"]["phase"] == "intention":
            self._answer(intention, "intention:obtain_food")
            apply_guest_choice(intention.pk)
            choice = freeze_guest_choice(run.pk, guest.pk)
        else:
            choice = intention
        meal = next(item for item in choice.packet["options"]
                    if item["id"] == "meal:standard")

        self.assertEqual(meal["estimated_duration_seconds"], 60)

    def test_definition_fifteen_retains_its_room_or_restaurant_opportunity_boundary(self):
        from world.v3.choices import _guest_meal_opportunity_available

        run = self._run("15")
        guest = self._quiet_guest(run)
        guest.location = run.locations.get(code="lobby")
        guest.save(update_fields=["location"])
        self._at_attention_time(run, guest)

        self.assertFalse(_guest_meal_opportunity_available(
            Run.objects.get(pk=run.pk), Person.objects.get(pk=guest.pk),
        ))

    def test_public_location_route_duration_and_meal_journey_are_persisted_for_lobby_and_lounge(self):
        from world.v3.restaurant import (
            arrive_from_travel, settle_eating, settle_preparation, start_preparation,
        )

        for location_code in ("lobby", "lounge"):
            with self.subTest(location=location_code):
                run = self._run("16")
                guest = self._quiet_guest(run)
                guest.location = run.locations.get(code=location_code)
                guest.save(update_fields=["location"])
                attention_at = self._at_attention_time(run, guest)
                choice = freeze_guest_choice(run.pk, guest.pk)
                meal = next(item for item in choice.packet["options"]
                            if item["id"] == "meal:standard")
                self.assertEqual(meal["estimated_duration_seconds"], 60)
                self._answer(choice, "meal:standard")

                apply_guest_choice(choice.pk)

                order = V3RestaurantOrder.objects.get(run=run, person=guest)
                self.assertEqual(order.status, V3RestaurantOrder.Status.TRAVELLING)
                self.assertEqual(order.travel_route, [location_code, "restaurant"])
                self.assertEqual(order.arrival_due_at, attention_at + 60)
                self.assertEqual(Person.objects.get(pk=guest.pk).location.code, location_code)
                run.simulation_time = order.arrival_due_at
                run.save(update_fields=["simulation_time"])
                arrived = arrive_from_travel(order.pk, order.arrival_due_at)
                self.assertEqual(arrived.status, V3RestaurantOrder.Status.SEATED)
                self.assertEqual(Person.objects.get(pk=guest.pk).location.code, "restaurant")

                cook = run.people.filter(job_code="cook").order_by("code").first()
                cooking = start_preparation(order.pk, cook.pk, run.simulation_time, 60)
                run.simulation_time = cooking.preparation_due_at
                run.save(update_fields=["simulation_time"])
                ready = settle_preparation(cooking.pk, cooking.preparation_due_at, attended=True)
                self.assertEqual(ready.status, V3RestaurantOrder.Status.READY)
                from world.v3.choices import apply_ready_meal_choice, freeze_ready_meal_choice
                eating = freeze_ready_meal_choice(run.pk, guest.pk)
                self._answer(eating, f"consume:{order.pk}")
                apply_ready_meal_choice(eating.pk)
                order.refresh_from_db()
                self.assertEqual(order.status, V3RestaurantOrder.Status.EATING)
                run.simulation_time = order.eating_due_at
                run.save(update_fields=["simulation_time"])
                settle_eating(run, order, order.eating_due_at)
                order.refresh_from_db()
                self.assertEqual(order.status, V3RestaurantOrder.Status.SERVED)
                self.assertEqual(order.meal_outcome, "consumed")

    def test_definition_sixteen_revalidates_public_access_and_route_at_acceptance(self):
        for change in ("access", "route"):
            with self.subTest(change=change):
                run = self._run("16")
                guest = self._quiet_guest(run)
                lobby = run.locations.get(code="lobby")
                guest.location = lobby
                guest.save(update_fields=["location"])
                self._at_attention_time(run, guest)
                choice = freeze_guest_choice(run.pk, guest.pk)
                self._answer(choice, "meal:standard")
                if change == "access":
                    lobby.access_roles = ["staff"]
                    lobby.save(update_fields=["access_roles"])
                else:
                    run.connections.filter(origin=lobby).update(is_locked=True)

                with self.assertRaises(DecisionError) as raised:
                    apply_guest_choice(choice.pk)

                self.assertEqual(raised.exception.code, "meal_opportunity_unavailable")
                self.assertFalse(V3RestaurantOrder.objects.filter(run=run, person=guest).exists())

    def test_definition_sixteen_does_not_offer_an_inaccessible_or_unreachable_public_origin(self):
        from world.v3.choices import _guest_meal_opportunity_available

        for change in ("access", "route"):
            with self.subTest(change=change):
                run = self._run("16")
                guest = self._quiet_guest(run)
                lobby = run.locations.get(code="lobby")
                guest.location = lobby
                guest.save(update_fields=["location"])
                self._at_attention_time(run, guest)
                if change == "access":
                    lobby.access_roles = ["staff"]
                    lobby.save(update_fields=["access_roles"])
                else:
                    run.connections.filter(origin=lobby).update(is_locked=True)

                self.assertFalse(_guest_meal_opportunity_available(
                    Run.objects.get(pk=run.pk), Person.objects.get(pk=guest.pk),
                ))

    def test_definition_sixteen_does_not_offer_meal_from_another_guests_private_room(self):
        from world.v3.choices import _guest_meal_opportunity_available

        run = self._run("16", guest_count=4)
        guest = self._quiet_guest(run)
        other_guest = run.people.filter(role=Person.Role.GUEST).exclude(pk=guest.pk).first()
        guest.location = other_guest.v3_room_assignment.room
        guest.save(update_fields=["location"])
        self._at_attention_time(run, guest)

        self.assertFalse(_guest_meal_opportunity_available(
            Run.objects.get(pk=run.pk), Person.objects.get(pk=guest.pk),
        ))

    def test_person_scoped_attention_time_is_staggered_and_repeatable(self):
        from world.v3.meal_schedule import guest_meal_opportunity_attention_at

        run = self._run("15", guest_count=4)
        guests = list(run.people.filter(role=Person.Role.GUEST).order_by("code"))
        self.assertGreaterEqual(len(guests), 2)
        guest = guests[0]
        first = guest_meal_opportunity_attention_at(
            run, guest.code, "breakfast", 7 * 3600, 9 * 3600,
        )
        repeated = guest_meal_opportunity_attention_at(
            run, guest.code, "breakfast", 7 * 3600, 9 * 3600,
        )
        self.assertEqual(first, repeated)
        self.assertGreaterEqual(first, 7 * 3600)
        self.assertLess(first, 8 * 3600)
        other = guest_meal_opportunity_attention_at(
            run, guests[1].code, "breakfast", 7 * 3600, 9 * 3600,
        )
        self.assertNotEqual(first, other)

    def test_run_choice_availability_surfaces_due_guest_meal_opportunity(self):
        from world.v3.choices import _guest_meal_opportunity_due, next_choice_available

        run = self._run("15")
        guest = self._quiet_guest(run)
        attention_at = self._at_attention_time(run, guest)
        run.simulation_time = attention_at - 1
        run.save(update_fields=["simulation_time"])

        with (patch("world.v3.choices.staff_personal_choice_due", return_value=False),
              patch("world.v3.choices._water_options", return_value=([], [], set())),
              patch("world.v3.housekeeping.active_housekeeping_visit_for_occupant",
                    return_value=None),
              patch("world.v3.housekeeping.eligible_room_obligations", return_value=[]),
              patch("world.v3.choices.guest_hunger_choice_due", return_value=False),
              patch("world.v3.sleep.sleep_choice_due", return_value=False),
              patch("world.v3.choices.guest_recreation_choice_due", return_value=False),
              patch("world.v3.choices.eligible_receptionists_for_checkin", return_value=[])):
            self.assertFalse(next_choice_available(run))

        run.simulation_time = attention_at
        run.save(update_fields=["simulation_time"])
        self.assertTrue(_guest_meal_opportunity_due(run, guest))
        with (patch("world.v3.choices.staff_personal_choice_due", return_value=False),
              patch("world.v3.choices._water_options", return_value=([], [], set())),
              patch("world.v3.housekeeping.active_housekeeping_visit_for_occupant",
                    return_value=None),
              patch("world.v3.housekeeping.eligible_room_obligations", return_value=[]),
              patch("world.v3.choices.guest_hunger_choice_due", return_value=False),
              patch("world.v3.sleep.sleep_choice_due", return_value=False),
              patch("world.v3.choices.guest_recreation_choice_due", return_value=False),
              patch("world.v3.choices.eligible_receptionists_for_checkin", return_value=[])):
            self.assertTrue(next_choice_available(run))

    def test_existing_pressure_decision_can_surface_meal_before_fallback_time(self):
        run = self._run("15")
        guest = self._quiet_guest(run)
        attention_at = self._at_attention_time(run, guest)
        run.simulation_time = attention_at - 1
        run.save(update_fields=["simulation_time"])
        guest.thirst = guest.thirst_tolerance
        guest.save(update_fields=["thirst"])

        choice = freeze_guest_choice(run.pk, guest.pk)

        self.assertLess(choice.packet["simulation_time"], attention_at)
        intention = next(item for item in choice.packet["options"]
                         if item["id"] == "intention:obtain_food")
        self.assertIn("meal:standard", intention["feasible_action_ids"])
        self._answer(choice, "intention:obtain_food")
        apply_guest_choice(choice.pk)

        action = freeze_guest_choice(run.pk, guest.pk)
        option_ids = {item["id"] for item in action.packet["options"]}
        self.assertIn("meal:standard", option_ids)
        self.assertIn("meal:pass:breakfast", option_ids)

    def test_worker_advances_to_one_guest_attention_boundary_not_the_window_opening(self):
        run = self._run("15", start_time=7 * 3600 - 1)
        guest = self._quiet_guest(run)
        from world.v3.meal_schedule import guest_meal_opportunity_attention_at
        attention_at = guest_meal_opportunity_attention_at(
            run, guest.code, "breakfast", 7 * 3600, 9 * 3600,
        )
        self.assertGreater(attention_at, 7 * 3600 - 1)

        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        try:
            runtime = runtime_from_sql_snapshot(
                run.pk, owner_id=owner, fencing_generation=generation,
            )
            command, _ = submit_run_command(
                run.pk, idempotency_key="guest-meal-attention-boundary",
                kind=RunCommand.Kind.ADVANCE,
            )
            self.assertEqual(claim_next_run_command(run.pk, owner, generation).pk, command.pk)
            # This test isolates the worker's next-boundary selection. The
            # bootstrap Run can have unrelated staff/check-in choices due at
            # its current instant; those should be resolved before an advance
            # in production, so do not let them mask the boundary under test.
            with (
                patch("world.v3.worker.next_choice_available", return_value=False),
                patch("world.v3.choices.next_choice_available", return_value=False),
            ):
                _, result = advance_one(
                    Run.objects.get(pk=run.pk), runtime=runtime, owner_id=owner,
                    fencing_generation=generation, command_id=command.pk,
                )
        finally:
            release_run_lease(run.pk, owner, generation)

        self.assertEqual(result["simulation_time"], attention_at)
        refreshed_run = Run.objects.get(pk=run.pk)
        from world.v3.choices import _guest_meal_opportunity_due
        self.assertTrue(_guest_meal_opportunity_due(
            refreshed_run, Person.objects.get(pk=guest.pk),
        ))

    def test_pass_is_causal_durable_and_suppresses_this_window_after_recovery(self):
        run = self._run("15")
        guest = self._quiet_guest(run)
        self._at_attention_time(run, guest)
        choice = freeze_guest_choice(run.pk, guest.pk)
        self.assertIn("meal:pass:breakfast", {item["id"] for item in choice.packet["options"]})
        self._answer(choice, "meal:pass:breakfast")

        apply_guest_choice(choice.pk)

        choice.refresh_from_db()
        self.assertEqual(choice.status, V3ChoiceRequest.Status.APPLIED)
        self.assertTrue(run.events.filter(
            kind="v3.restaurant.meal_opportunity_passed",
            person=guest, payload__service_window="breakfast",
        ).exists())
        self.assertFalse(V3RestaurantOrder.objects.filter(run=run, person=guest).exists())
        from world.v3.choices import _guest_meal_opportunity_available
        self.assertFalse(_guest_meal_opportunity_available(
            Run.objects.get(pk=run.pk), Person.objects.get(pk=guest.pk),
        ))

        guest.hunger = guest.hunger_tolerance
        guest.save(update_fields=["hunger"])
        reconsidered = freeze_guest_choice(run.pk, guest.pk)
        reconsidered_ids = {item["id"] for item in reconsidered.packet["options"]}
        self.assertIn("meal:standard", reconsidered_ids)
        self.assertNotIn("meal:pass:breakfast", reconsidered_ids)

        lunch_run = self._run("15")
        lunch_guest = self._quiet_guest(lunch_run)
        from world.v3.meal_schedule import guest_meal_opportunity_attention_at
        lunch_attention = guest_meal_opportunity_attention_at(
            lunch_run, lunch_guest.code, "lunch", 12 * 3600, 14 * 3600,
        )
        lunch_run.simulation_time = lunch_attention
        lunch_run.save(update_fields=["simulation_time"])
        lunch = freeze_guest_choice(lunch_run.pk, lunch_guest.pk)
        lunch_options = {item["id"]: item for item in lunch.packet["options"]}
        self.assertIn("meal:standard", lunch_options)
        self.assertEqual(lunch_options["meal:standard"]["service_window"], "lunch")

    def test_definition_sixteen_public_origin_pass_survives_sql_reconstruction(self):
        from world.v3.choices import _guest_meal_opportunity_available

        run = self._run("16")
        guest = self._quiet_guest(run)
        guest.location = run.locations.get(code="lobby")
        guest.save(update_fields=["location"])
        self._at_attention_time(run, guest)
        choice = freeze_guest_choice(run.pk, guest.pk)
        self._answer(choice, "meal:pass:breakfast")
        apply_guest_choice(choice.pk)

        rebuilt_run = Run.objects.get(pk=run.pk)
        rebuilt_guest = Person.objects.get(pk=guest.pk)
        self.assertFalse(_guest_meal_opportunity_available(rebuilt_run, rebuilt_guest))
        self.assertTrue(rebuilt_run.events.filter(
            kind="v3.restaurant.meal_opportunity_passed",
            person=rebuilt_guest, payload__service_window="breakfast",
        ).exists())

    def test_food_intention_continues_to_meal_action_and_other_intention_passes_window(self):
        run = self._run("15")
        guest = self._quiet_guest(run)
        self._at_attention_time(run, guest)
        guest.fatigue = guest.fatigue_tolerance
        guest.save(update_fields=["fatigue"])

        food_intention = freeze_guest_choice(run.pk, guest.pk)
        self.assertEqual(food_intention.packet["decision_envelope"]["phase"], "intention")
        self._answer(food_intention, "intention:obtain_food")
        apply_guest_choice(food_intention.pk)
        food_action = freeze_guest_choice(run.pk, guest.pk)
        self.assertEqual(food_action.packet["decision_envelope"]["phase"], "action")
        self.assertIn("meal:standard", {item["id"] for item in food_action.packet["options"]})
        self.assertIn("meal:pass:breakfast", {item["id"] for item in food_action.packet["options"]})

        run = self._run("15")
        guest = self._quiet_guest(run)
        self._at_attention_time(run, guest)
        guest.fatigue = guest.fatigue_tolerance
        guest.save(update_fields=["fatigue"])
        other_intention = freeze_guest_choice(run.pk, guest.pk)
        self._answer(other_intention, "intention:rest")
        apply_guest_choice(other_intention.pk)
        rest_action = freeze_guest_choice(run.pk, guest.pk)
        self.assertEqual(rest_action.packet["decision_envelope"]["active_intention"], "rest")
        self.assertNotIn("meal:standard", {item["id"] for item in rest_action.packet["options"]})

    def test_accepted_meal_starts_existing_journey_without_early_need_effect(self):
        run = self._run("15")
        guest = self._quiet_guest(run)
        guest.thirst = 0.1
        guest.save(update_fields=["thirst"])
        self._at_attention_time(run, guest)
        choice = freeze_guest_choice(run.pk, guest.pk)
        self._answer(choice, "meal:standard")

        apply_guest_choice(choice.pk)

        guest.refresh_from_db()
        order = V3RestaurantOrder.objects.get(run=run, person=guest)
        self.assertEqual(order.status, V3RestaurantOrder.Status.TRAVELLING)
        self.assertEqual(guest.hunger, 0)
        self.assertEqual(guest.thirst, Decimal("0.1"))

    def test_frozen_early_meal_cannot_cross_the_service_close(self):
        run = self._run("15")
        guest = self._quiet_guest(run)
        self._at_attention_time(run, guest)
        choice = freeze_guest_choice(run.pk, guest.pk)
        self._answer(choice, "meal:standard")
        run.refresh_from_db()
        run.simulation_time = 9 * 3600
        run.revision += 1
        run.save(update_fields=["simulation_time", "revision"])

        with self.assertRaises(DecisionError) as raised:
            apply_guest_choice(choice.pk)

        self.assertEqual(raised.exception.code, "stale_guest_choice")
        self.assertFalse(V3RestaurantOrder.objects.filter(run=run, person=guest).exists())

    def test_frozen_early_meal_rechecks_schedule_knowledge_and_location(self):
        from world.models import Evidence

        for change in ("forget_schedule", "leave_eligible_location"):
            with self.subTest(change=change):
                run = self._run("15")
                guest = self._quiet_guest(run)
                self._at_attention_time(run, guest)
                choice = freeze_guest_choice(run.pk, guest.pk)
                self._answer(choice, "meal:standard")
                if change == "forget_schedule":
                    Evidence.objects.filter(
                        run=run, owner=guest, predicate="meal_service_schedule",
                    ).delete()
                else:
                    guest.location = run.locations.get(code="kitchen")
                    guest.save(update_fields=["location"])

                with self.assertRaises(DecisionError) as raised:
                    apply_guest_choice(choice.pk)

                self.assertEqual(raised.exception.code, "meal_opportunity_unavailable")
                self.assertFalse(V3RestaurantOrder.objects.filter(
                    run=run, person=guest,
                ).exists())

    def test_definition_fourteen_does_not_offer_breakfast_before_hunger_is_due(self):
        run = self._run("14")
        guest = self._quiet_guest(run)

        self.assertFalse(run_supports_first_hotel_guest_meal_opportunities(run))
        with self.assertRaises(DecisionError) as raised:
            freeze_guest_choice(run.pk, guest.pk)
        self.assertEqual(raised.exception.code, "guest_choice_unavailable")

    def test_definition_fifteen_keeps_definition_fourteen_hunger_initialization(self):
        older = self._run("14")
        newer = self._run("15")
        older_people = {
            person.code: (person.hunger, person.hunger_tolerance,
                          person.hunger_growth_per_hour, person.hunger_growth_remainder)
            for person in older.people.all()
        }
        newer_people = {
            person.code: (person.hunger, person.hunger_tolerance,
                          person.hunger_growth_per_hour, person.hunger_growth_remainder)
            for person in newer.people.all()
        }

        self.assertEqual(older_people, newer_people)
        self.assertEqual(older.v3_configuration["effective_settings"]["meal_service_windows"],
                         newer.v3_configuration["effective_settings"]["meal_service_windows"])
        self.assertEqual(older.bootstrap_ruleset, "v3.declared_hotel.v12")
        self.assertEqual(newer.bootstrap_ruleset, "v3.declared_hotel.v13")

    def test_unknown_schedule_does_not_receive_an_early_meal_opportunity_or_hours(self):
        from world.models import Evidence

        run = self._run("15")
        guest = self._quiet_guest(run)
        Evidence.objects.filter(
            run=run, owner=guest, predicate="meal_service_schedule",
        ).delete()

        with self.assertRaises(DecisionError):
            freeze_guest_choice(run.pk, guest.pk)

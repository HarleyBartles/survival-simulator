from decimal import Decimal
from uuid import uuid4
from types import SimpleNamespace
from unittest.mock import patch

from django.test import TestCase

from world.codex import StaffDutyStateName, staff_duty_context
from world.models import Person
from world.v3.hotel import HotelSettings, HotelStart
from world.run_runtime_commands import acquire_run_lease, release_run_lease
from world.v3.hunger import next_guest_hunger_boundary
from world.v3.hunger import next_staff_hunger_boundary
from world.v3.persistence import collect_runtime_snapshot, create_run
from world.v3.choices import staff_meal_choice_due


class VoluntaryCookChoiceTests(TestCase):
    def setUp(self):
        from world.models import V3RestaurantOrder

        self.run = create_run(
            HotelStart("first_hotel", 20 * 3600, 1, 4, 1), HotelSettings(seed=6190),
            scenario_definition_version="16",
        )
        self.run.people.update(hunger=0, fatigue=0, thirst=0)
        self.run.people.filter(job_code="cook").update(staff_schedule_code="day_cook_early")
        self.cook = self.run.people.filter(job_code="cook").order_by("code").first()
        self.cook.location = self.run.locations.get(code="kitchen")
        self.cook.save(update_fields=["location"])
        self.guest = self.run.people.get(role=Person.Role.GUEST)
        self.guest.location = self.run.locations.get(code="restaurant")
        self.guest.save(update_fields=["location"])
        self.order = V3RestaurantOrder.objects.create(
            run=self.run, person=self.guest, arrival_order=1, arrived_at=self.run.simulation_time,
            patience_deadline=self.run.simulation_time + 900,
            status=V3RestaurantOrder.Status.SEATED,
        )

    def test_only_real_seated_demand_and_an_available_kitchen_cook_are_eligible(self):
        from world.models import V3RestaurantOrder
        from world.v3.choices import cook_work_commitment

        self.assertEqual(cook_work_commitment(self.run, self.cook), "voluntary")
        self.order.delete()
        self.assertIsNone(cook_work_commitment(self.run, self.cook))

        self.order = V3RestaurantOrder.objects.create(
            run=self.run, person=self.guest, arrival_order=2, arrived_at=self.run.simulation_time,
            patience_deadline=self.run.simulation_time + 900,
            status=V3RestaurantOrder.Status.SEATED,
        )
        self.cook.location = self.run.locations.get(code="lobby")
        self.cook.save(update_fields=["location"])
        self.assertIsNone(cook_work_commitment(self.run, self.cook))

        self.cook.location = self.run.locations.get(code="kitchen")
        self.cook.save(update_fields=["location"])
        from world.models import V3ChoiceRequest, V3CookWorkDeferral
        choice = V3ChoiceRequest.objects.create(
            run=self.run, person=self.cook, source_revision=self.run.revision,
            packet={}, status=V3ChoiceRequest.Status.APPLIED,
        )
        V3CookWorkDeferral.objects.create(
            order=self.order, cook=self.cook, choice=choice,
            deferred_at=self.run.simulation_time,
        )
        self.assertIsNone(cook_work_commitment(self.run, self.cook))

    def test_voluntary_work_is_not_offered_during_a_meal_service_journey(self):
        from world.models import V3ChoiceRequest, V3MealServiceWait
        from world.v3.choices import cook_work_commitment

        choice = V3ChoiceRequest.objects.create(
            run=self.run, person=self.cook, source_revision=self.run.revision,
            packet={}, status=V3ChoiceRequest.Status.APPLIED,
        )
        V3MealServiceWait.objects.create(
            run=self.run, person=self.cook, choice_request=choice,
            origin_location=self.run.locations.get(code="kitchen"),
            travel_route=[], started_at=self.run.simulation_time,
            arrival_due_at=self.run.simulation_time + 30,
            service_open_due_at=self.run.simulation_time + 60,
            status=V3MealServiceWait.Status.TRAVELLING,
        )

        self.assertIsNone(cook_work_commitment(self.run, self.cook))

    def test_off_duty_packet_has_voluntary_accept_and_order_scoped_defer(self):
        from world.codex import DecisionPacket, StaffWorkCommitmentName
        from world.v3.choices import eligible_cook_for_run, freeze_cook_choice

        self.assertEqual(eligible_cook_for_run(self.run).pk, self.cook.pk)
        choice = freeze_cook_choice(self.run.pk, self.cook.pk)
        packet = DecisionPacket.model_validate(choice.packet)
        work = [option for option in packet.options if option.task_id == f"v3-order:{self.order.pk}"]

        self.assertEqual({option.action.value for option in work}, {"accept", "defer"})
        self.assertTrue(all(option.commitment == StaffWorkCommitmentName.VOLUNTARY for option in work))
        self.assertTrue(all(option.remaining_shift_seconds is None for option in work))
        self.assertEqual(packet.person.staff_profile.duty_state, StaffDutyStateName.OFF_SHIFT)

    def test_on_shift_duty_keeps_scheduled_commitment_and_has_no_volunteer_defer(self):
        from world.codex import DecisionPacket, StaffWorkCommitmentName
        from world.v3.choices import freeze_cook_choice
        from world.models import Run

        Run.objects.filter(pk=self.run.pk).update(simulation_time=7 * 3600)
        self.run.refresh_from_db()
        self.cook.staff_schedule_code = "day_cook_early"
        self.cook.save(update_fields=["staff_schedule_code"])

        packet = DecisionPacket.model_validate(freeze_cook_choice(self.run.pk, self.cook.pk).packet)
        tasks = [option for option in packet.options if option.task_id == f"v3-order:{self.order.pk}"]

        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0].commitment, StaffWorkCommitmentName.SHIFT_DUTY)
        self.assertGreater(tasks[0].remaining_shift_seconds, 0)

    def test_worker_does_not_expose_off_duty_work_for_historical_v1_ruleset(self):
        from world.decision import DecisionError
        from world.models import Run
        from world.v3.worker import resolve_cook_one

        self.assertTrue(self.run.v3_restaurant_orders.filter(status="seated").exists())
        Run.objects.filter(pk=self.run.pk).update(bootstrap_ruleset="v3.declared_hotel.v1")
        self.run.refresh_from_db()

        from world.run_runtime_worker import RunRuntimeWorker
        owner = RunRuntimeWorker(self.run.pk, heartbeat_seconds=60)
        try:
            with self.assertRaisesMessage(DecisionError, "There is no on-duty cook in the kitchen"):
                resolve_cook_one(
                    self.run, runtime=None, owner_id=owner.owner_id,
                    fencing_generation=owner.generation, command_id=None,
                )
        finally:
            owner.close()

    def test_worker_freezes_off_duty_v2_work_for_the_same_demand_v1_rejects(self):
        from world.models import V3ChoiceRequest
        from world.v3.worker import resolve_cook_one

        runtime = SimpleNamespace(
            invalidated=False,
            env=SimpleNamespace(now=self.run.simulation_time),
        )
        applied = {}

        def answer_frozen(choice_id, **_kwargs):
            choice = V3ChoiceRequest.objects.get(pk=choice_id)
            choice.status = V3ChoiceRequest.Status.ANSWERED
            choice.answer = {"answer": {"option_id": f"accept-v3-order-{self.order.pk}"}}
            return choice

        def apply_selected(choice_id, **_kwargs):
            choice = V3ChoiceRequest.objects.get(pk=choice_id)
            applied["choice"] = choice
            return choice, self.order, {
                "revision": self.run.revision + 1,
                "decision_state_version": self.run.decision_state_version + 1,
            }

        with patch("world.v3.worker.resolve_frozen_choice", side_effect=answer_frozen), \
                patch("world.v3.worker.apply_cook_choice", side_effect=apply_selected), \
                patch("world.v3.restaurant_runtime.sync_restaurant_timers"):
            resolve_cook_one(
                self.run, runtime=runtime, owner_id=None,
                fencing_generation=None, command_id=None,
            )

        packet = applied["choice"].packet
        selected = next(item for item in packet["options"]
                        if item["id"] == f"accept-v3-order-{self.order.pk}")
        self.assertEqual(selected["commitment"], "voluntary")
        self.assertEqual(applied["choice"].person_id, self.cook.pk)

    def test_personal_pressure_packet_keeps_water_alongside_voluntary_work(self):
        from world.codex import DecisionPacket
        from world.v3.choices import freeze_staff_personal_choice

        self.cook.hunger = 0
        self.cook.fatigue = 0
        self.cook.thirst = self.cook.thirst_tolerance
        self.cook.save(update_fields=["hunger", "fatigue", "thirst"])
        self.run.people.exclude(pk=self.cook.pk).update(hunger=0, fatigue=0, thirst=0)

        packet = DecisionPacket.model_validate(
            freeze_staff_personal_choice(self.run.pk, self.cook.pk).packet,
        )

        feasible_ids = {option_id for option in packet.options
                        if hasattr(option, "feasible_action_ids")
                        for option_id in option.feasible_action_ids}
        self.assertIn("water:drink-here", feasible_ids)
        self.assertIn(f"accept-v3-order-{self.order.pk}", feasible_ids)
        self.assertIn(f"defer-v3-order-{self.order.pk}", feasible_ids)

    def test_accepting_off_duty_work_starts_one_choice_linked_preparation(self):
        from world.models import V3ChoiceRequest, WorldEvent
        from world.v3.choices import apply_cook_choice, freeze_cook_choice

        choice = freeze_cook_choice(self.run.pk, self.cook.pk)
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": f"accept-v3-order-{self.order.pk}"}}
        choice.save(update_fields=["status", "answer"])

        applied, order, _ = apply_cook_choice(choice.pk)

        order.refresh_from_db()
        applied.refresh_from_db()
        self.assertEqual(order.status, "preparing")
        self.assertEqual(order.cook_id, self.cook.pk)
        self.assertEqual(applied.status, V3ChoiceRequest.Status.APPLIED)
        accepted = WorldEvent.objects.get(
            run=self.run, kind="v3.kitchen.work_accepted", person=self.cook,
        )
        self.assertEqual(accepted.payload["choice_request_id"], choice.pk)
        self.assertEqual(accepted.payload["commitment"], "voluntary")

    def test_declining_leaves_order_available_and_persists_person_cause(self):
        from world.models import V3ChoiceRequest, V3CookWorkDeferral, V3RestaurantOrder, WorldEvent
        from world.v3.choices import apply_cook_choice, eligible_cook_for_run, freeze_cook_choice

        other_cook = self.run.people.filter(job_code="cook").exclude(pk=self.cook.pk).order_by("code").first()
        other_cook.staff_schedule_code = "day_cook_early"
        other_cook.location = self.run.locations.get(code="kitchen")
        other_cook.save(update_fields=["staff_schedule_code", "location"])
        choice = freeze_cook_choice(self.run.pk, self.cook.pk)
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": f"defer-v3-order-{self.order.pk}"}}
        choice.save(update_fields=["status", "answer"])

        applied, order, result = apply_cook_choice(choice.pk)

        order.refresh_from_db()
        applied.refresh_from_db()
        deferred = V3CookWorkDeferral.objects.get(order=order, cook=self.cook)
        self.assertEqual(deferred.choice_id, choice.pk)
        self.assertEqual(deferred.deferred_at, self.run.simulation_time)
        self.assertEqual(order.status, V3RestaurantOrder.Status.SEATED)
        self.assertIsNone(order.cook_id)
        self.assertTrue(result["deferred"])
        event = WorldEvent.objects.get(
            run=self.run, kind="v3.kitchen.work_deferred", person=self.cook,
        )
        self.assertEqual(event.payload["order_id"], order.pk)
        self.assertEqual(event.payload["choice_request_id"], choice.pk)
        self.assertEqual(eligible_cook_for_run(self.run).pk, other_cook.pk)

    def test_voluntary_choice_goes_stale_if_run_ruleset_changes_before_application(self):
        from world.decision import DecisionError
        from world.models import Run, V3ChoiceRequest, V3RestaurantOrder, WorldEvent
        from world.v3.choices import apply_cook_choice, freeze_cook_choice

        choice = freeze_cook_choice(self.run.pk, self.cook.pk)
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": f"accept-v3-order-{self.order.pk}"}}
        choice.save(update_fields=["status", "answer"])
        Run.objects.filter(pk=self.run.pk).update(bootstrap_ruleset="v3.declared_hotel.v1")

        with self.assertRaisesMessage(DecisionError, "Run, cook, or diner changed before application"):
            apply_cook_choice(choice.pk)

        choice.refresh_from_db()
        self.order.refresh_from_db()
        self.assertEqual(choice.status, V3ChoiceRequest.Status.STALE)
        self.assertEqual(self.order.status, V3RestaurantOrder.Status.SEATED)
        self.assertFalse(WorldEvent.objects.filter(
            run=self.run, kind="v3.kitchen.work_accepted",
        ).exists())

    def test_decline_hands_demand_to_another_cook_and_new_order_restores_first(self):
        from world.codex import DecisionPacket
        from world.models import Run, V3ChoiceRequest, V3RestaurantOrder
        from world.v3.choices import (
            apply_cook_choice, cook_work_commitment, eligible_cook_for_run,
            freeze_cook_choice, next_choice_available,
        )

        other_cook = self.run.people.filter(job_code="cook").exclude(pk=self.cook.pk).order_by("code").first()
        other_cook.staff_schedule_code = "day_cook_early"
        other_cook.location = self.run.locations.get(code="kitchen")
        other_cook.save(update_fields=["staff_schedule_code", "location"])
        choice = freeze_cook_choice(self.run.pk, self.cook.pk)
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": f"defer-v3-order-{self.order.pk}"}}
        choice.save(update_fields=["status", "answer"])
        apply_cook_choice(choice.pk)

        self.assertTrue(next_choice_available(self.run))
        self.assertEqual(eligible_cook_for_run(self.run).pk, other_cook.pk)
        self.assertIsNone(cook_work_commitment(self.run, self.cook))

        second_order = V3RestaurantOrder.objects.create(
            run=self.run, person=self.guest, arrival_order=2,
            arrived_at=self.run.simulation_time,
            patience_deadline=self.run.simulation_time + 900,
            status=V3RestaurantOrder.Status.SEATED,
        )

        self.assertEqual(cook_work_commitment(self.run, self.cook), "voluntary")
        self.assertIn(f"accept-v3-order-{second_order.pk}", {
            option.id for option in DecisionPacket.model_validate(
                freeze_cook_choice(self.run.pk, self.cook.pk).packet,
            ).options
        })

    def test_advance_waits_for_next_cook_shift_when_every_present_volunteer_declines(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from world.models import V3ChoiceRequest, V3CookWorkDeferral
        from world.v3.choices import next_cook_work_boundary, next_choice_available
        from world.v3.worker import advance_one

        cooks = list(self.run.people.filter(job_code="cook").order_by("code"))
        kitchen = self.run.locations.get(code="kitchen")
        for cook in cooks:
            cook.staff_schedule_code = "day_cook_early"
            cook.location = kitchen
            cook.save(update_fields=["staff_schedule_code", "location"])
            choice = V3ChoiceRequest.objects.create(
                run=self.run, person=cook, source_revision=self.run.revision,
                packet={}, status=V3ChoiceRequest.Status.APPLIED,
            )
            V3CookWorkDeferral.objects.create(
                order=self.order, cook=cook, choice=choice,
                deferred_at=self.run.simulation_time,
            )

        boundary = 30 * 3600
        self.assertFalse(next_choice_available(self.run))
        self.assertEqual(next_cook_work_boundary(self.run), boundary)
        runtime = SimpleNamespace(
            invalidated=False,
            identity=SimpleNamespace(
                revision=self.run.revision,
                decision_state_version=self.run.decision_state_version,
            ),
            env=SimpleNamespace(now=self.run.simulation_time),
            next_person_hunger_due_at=None, next_meal_service_wait_due_at=None,
            next_person_fatigue_due_at=None, next_person_thirst_due_at=None,
            next_person_recreation_due_at=None,
            next_water_journey_due_at=None, next_sleep_due_at=None,
        )
        runtime.advance_to = lambda at: setattr(runtime.env, "now", at)
        with patch("world.v3.worker.commit_preparation_boundary",
                   return_value={"simulation_time": boundary}) as commit:
            _, result = advance_one(
                self.run, runtime=runtime, owner_id="owner", fencing_generation=1,
                command_id=1,
            )

        self.assertEqual(result["simulation_time"], boundary)
        self.assertEqual(runtime.env.now, boundary)
        self.assertEqual(commit.call_args.args[2], boundary)
        type(self.run).objects.filter(pk=self.run.pk).update(simulation_time=boundary)
        self.run.refresh_from_db()
        self.assertTrue(next_choice_available(self.run))


class StaffMealEligibilityTests(TestCase):
    def test_staff_without_schedule_knowledge_keeps_hunger_deferral_without_schedule_leak(self):
        from world.codex import DecisionPacket
        from world.models import Evidence
        from world.v3.choices import freeze_staff_personal_choice
        from world.v3.narrator_contract import narrator_input

        run = create_run(HotelStart("first_hotel", 11 * 3600, 1, 4, 1),
                         HotelSettings(seed=20261292))
        staff = run.people.get(code="receptionist-003")
        staff.hunger = staff.hunger_tolerance
        staff.fatigue = 0
        staff.thirst = 0
        staff.save(update_fields=["hunger", "fatigue", "thirst"])
        run.people.exclude(pk=staff.pk).update(hunger=0, fatigue=0, thirst=0)
        run.v3_housekeeping_obligations.update(due_at=20 * 3600)
        Evidence.objects.filter(
            run=run, owner=staff, predicate="meal_service_schedule",
        ).delete()

        choice = freeze_staff_personal_choice(run.pk, staff.pk)
        options = {option["id"] for option in choice.packet["options"]}

        self.assertIn("defer:hunger", options)
        self.assertNotIn("meal:standard", options)
        self.assertNotIn("meal:wait-for-service", options)
        self.assertNotIn("meal_service_schedule", {
            item["predicate"] for item in choice.packet["known_evidence"]
        })
        self.assertNotIn("meal_service_schedule", {
            item.predicate for item in narrator_input(
                DecisionPacket.model_validate(choice.packet),
            ).evidence
        })

    def test_definition_five_offers_a_durable_service_wait_at_one_hour_before_open(self):
        from world.models import V3ChoiceRequest, V3MealServiceWait, V3RestaurantOrder
        from world.v3.choices import apply_guest_choice, freeze_staff_personal_choice

        run = create_run(HotelStart("first_hotel", 11 * 3600, 1, 4, 1),
                         HotelSettings(seed=20261281))
        manager = run.people.get(code="receptionist-003")
        manager.hunger = manager.hunger_tolerance
        manager.save(update_fields=["hunger"])
        run.people.exclude(pk=manager.pk).update(hunger=0, fatigue=0, thirst=0)
        run.v3_housekeeping_obligations.update(due_at=20 * 3600)

        choice = freeze_staff_personal_choice(run.pk, manager.pk)
        options = {item["id"]: item for item in choice.packet["options"]}

        self.assertIn("meal:wait-for-service", options)
        self.assertNotIn("meal:standard", options)
        self.assertIn("defer:hunger", options)
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": "meal:wait-for-service"}}
        choice.save(update_fields=["status", "answer"])

        apply_guest_choice(choice.pk)

        wait = V3MealServiceWait.objects.get(run=run, person=manager)
        self.assertEqual(wait.status, V3MealServiceWait.Status.TRAVELLING)
        self.assertEqual(wait.service_open_due_at, 12 * 3600)
        self.assertFalse(V3RestaurantOrder.objects.filter(run=run, person=manager).exists())
        self.assertTrue(run.events.filter(
            kind="v3.restaurant.meal_service_wait_chosen", person=manager,
        ).exists())
        from world.v3.choices import staff_personal_choice_due
        self.assertFalse(staff_personal_choice_due(manager, run.simulation_time))

    def test_due_hunger_meal_choice_requires_break_or_off_shift(self):
        run = create_run(HotelStart("staff-meal-duty-eligibility", 18 * 3600, 1, 4, 1),
                         HotelSettings(seed=20261232))
        manager = run.people.get(code="staff-manager")
        manager.hunger = manager.hunger_tolerance
        manager.save(update_fields=["hunger"])
        _, manager_duty, _ = staff_duty_context(manager.staff_schedule_code, 18 * 3600)

        self.assertEqual(manager_duty, StaffDutyStateName.OFF_SHIFT)
        self.assertTrue(staff_meal_choice_due(manager, 18 * 3600))

        cook = run.people.get(code="cook-003")
        cook.hunger = cook.hunger_tolerance
        cook.save(update_fields=["hunger"])
        schedule, _, _ = staff_duty_context(cook.staff_schedule_code, 18 * 3600)
        break_start = schedule.break_start_seconds
        _, before_break, _ = staff_duty_context(cook.staff_schedule_code, break_start - 1)
        _, at_break, _ = staff_duty_context(cook.staff_schedule_code, break_start)

        self.assertEqual(before_break, StaffDutyStateName.ON_SHIFT)
        self.assertFalse(staff_meal_choice_due(cook, break_start - 1))
        self.assertEqual(at_break, StaffDutyStateName.BREAK_AVAILABLE)
        self.assertTrue(staff_meal_choice_due(cook, break_start))
        next_eligible = (break_start if break_start > 18 * 3600 else 30 * 3600)
        self.assertEqual(next_staff_hunger_boundary(cook, 18 * 3600), next_eligible)

    def test_off_shift_staff_hunger_crossing_is_reconstructed_as_a_timer(self):
        run = create_run(HotelStart("staff-meal-hunger-timer", 18 * 3600, 1, 4, 1),
                         HotelSettings(seed=20261234))
        manager = run.people.get(code="staff-manager")
        expected = next_guest_hunger_boundary(manager, run.simulation_time)
        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        try:
            snapshot = collect_runtime_snapshot(
                run.pk, owner_id=owner, fencing_generation=generation,
            )
        finally:
            release_run_lease(run.pk, owner, generation)

        self.assertIn((manager.pk, expected), snapshot.hunger_timers)

    def test_due_staff_meal_does_not_depend_on_staffroom_reachability(self):
        from unittest.mock import patch
        from world.v3.choices import staff_personal_choice_due

        run = create_run(HotelStart("staff-meal-no-sleep-route", 18 * 3600, 1, 4, 1),
                         HotelSettings(seed=20261243))
        manager = run.people.get(code="staff-manager")
        manager.hunger = manager.hunger_tolerance
        manager.fatigue = Decimal("0")
        manager.save(update_fields=["hunger", "fatigue"])

        with patch("world.v3.sleep.sleep_route_available", return_value=False):
            self.assertTrue(staff_personal_choice_due(manager, run.simulation_time))

    def test_off_shift_staff_freezes_a_meal_choice_without_inventing_sleep_pressure(self):
        from world.v3.choices import freeze_staff_personal_choice

        run = create_run(HotelStart("staff-meal-choice", 18 * 3600, 1, 4, 1),
                         HotelSettings(seed=20261233))
        manager = run.people.get(code="staff-manager")
        manager.hunger = manager.hunger_tolerance
        manager.save(update_fields=["hunger"])

        choice = freeze_staff_personal_choice(run.pk, manager.pk)
        option_ids = {option["id"] for option in choice.packet["options"]}

        self.assertIn("meal:standard", option_ids)
        self.assertNotIn("sleep:natural", option_ids)
        self.assertIn("defer:hunger", option_ids)
        self.assertIsNone(choice.packet["person"]["staff_profile"]["reports_to"])

    def test_simultaneous_staff_hunger_and_fatigue_use_first_hotel_intention_phase(self):
        from world.v3.choices import freeze_staff_personal_choice

        run = create_run(HotelStart("first_hotel", 18 * 3600, 1, 4, 1),
                         HotelSettings(seed=20261244))
        manager = run.people.get(code="staff-manager")
        manager.hunger = manager.hunger_tolerance
        manager.fatigue = manager.fatigue_tolerance
        manager.save(update_fields=["hunger", "fatigue"])

        choice = freeze_staff_personal_choice(run.pk, manager.pk)

        self.assertEqual(choice.packet["decision_envelope"]["phase"], "intention")
        intentions = {item["intention_code"]: item
                      for item in choice.packet["options"]}
        self.assertEqual(set(intentions), {"obtain_food", "rest"})
        self.assertIn("meal:standard", intentions["obtain_food"]["feasible_action_ids"])
        self.assertIn("sleep:natural", intentions["rest"]["feasible_action_ids"])

    def test_unversioned_staff_pressure_choices_keep_the_existing_competing_packet(self):
        from world.v3.choices import freeze_staff_personal_choice

        run = create_run(HotelStart("staff-meal-competing-legacy", 18 * 3600, 1, 4, 1),
                         HotelSettings(seed=20261246))
        manager = run.people.get(code="staff-manager")
        manager.hunger = manager.hunger_tolerance
        manager.fatigue = manager.fatigue_tolerance
        manager.save(update_fields=["hunger", "fatigue"])

        choice = freeze_staff_personal_choice(run.pk, manager.pk)

        self.assertEqual(choice.packet["decision_envelope"]["phase"], "competing")
        self.assertEqual(
            {option["id"] for option in choice.packet["options"]},
            {"meal:standard", "defer:hunger", "sleep:natural", "defer:fatigue"},
        )

    def test_staff_meal_packet_is_rejected_by_the_pre_meal_contract(self):
        from world.codex import DecisionPacket
        from world.v3.choices import freeze_staff_personal_choice

        run = create_run(HotelStart("staff-meal-contract", 18 * 3600, 1, 4, 1),
                         HotelSettings(seed=20261239))
        manager = run.people.get(code="staff-manager")
        manager.hunger = manager.hunger_tolerance
        manager.save(update_fields=["hunger"])
        choice = freeze_staff_personal_choice(run.pk, manager.pk)
        old_contract = dict(choice.packet, contract_version=45)

        with self.assertRaisesRegex(ValueError, "staff restaurant choices require"):
            DecisionPacket.model_validate(old_contract)

    def test_staff_meal_choice_starts_restaurant_travel_from_current_location(self):
        from world.v3.choices import apply_guest_choice, freeze_staff_personal_choice
        from world.models import Run, V3ChoiceRequest, V3RestaurantOrder

        run = create_run(HotelStart("staff-meal-travel", 18 * 3600, 1, 4, 1),
                         HotelSettings(seed=20261235))
        manager = run.people.get(code="staff-manager")
        manager.hunger = manager.hunger_tolerance
        manager.save(update_fields=["hunger"])
        choice = freeze_staff_personal_choice(run.pk, manager.pk)
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": "meal:standard"}}
        choice.save(update_fields=["status", "answer"])

        applied, order, _ = apply_guest_choice(choice.pk)

        manager.refresh_from_db()
        order.refresh_from_db()
        self.assertEqual(applied.status, V3ChoiceRequest.Status.APPLIED)
        self.assertEqual(order.status, V3RestaurantOrder.Status.TRAVELLING)
        self.assertEqual(order.return_location.code, "lobby")
        self.assertEqual(manager.location.code, "lobby")

    def test_staff_arrival_is_recorded_as_staff_seating(self):
        from world.v3.restaurant import arrive_from_travel, begin_restaurant_journey

        run = create_run(HotelStart("staff-meal-seating-event", 18 * 3600, 1, 4, 1),
                         HotelSettings(seed=20261242))
        manager = run.people.get(code="staff-manager")
        order = begin_restaurant_journey(
            run.pk, manager.pk, run.simulation_time,
            patience_seconds=600, meal_choice="standard",
        )
        run.simulation_time = order.arrival_due_at
        run.save(update_fields=["simulation_time"])

        arrive_from_travel(order.pk, order.arrival_due_at)

        self.assertTrue(run.events.filter(kind="v3.restaurant.staff_seated", person=manager).exists())
        self.assertFalse(run.events.filter(kind="v3.restaurant.guest_seated", person=manager).exists())

    def test_worker_routes_due_off_shift_staff_to_the_shared_restaurant_journey(self):
        from world.run_runtime_worker import RunRuntimeWorker
        from world.models import V3RestaurantOrder
        from world.v3.worker import resolve_guest_one

        run = create_run(HotelStart("staff-meal-worker", 18 * 3600, 1, 4, 1),
                         HotelSettings(seed=20261236))
        run.provider = "scripted"
        run.save(update_fields=["provider"])
        manager = run.people.get(code="staff-manager")
        manager.hunger = manager.hunger_tolerance
        manager.save(update_fields=["hunger"])
        worker = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        try:
            result = resolve_guest_one(
                run, runtime=worker.runtime, owner_id=worker.owner_id,
                fencing_generation=worker.generation, command_id=None,
            )
        finally:
            worker.close()

        self.assertIsNotNone(result)
        order = run.v3_restaurant_orders.get(person=manager)
        self.assertEqual(order.status, V3RestaurantOrder.Status.TRAVELLING)
        self.assertEqual(order.return_location.code, "lobby")

    def test_worker_does_not_offer_an_on_shift_staff_meal(self):
        from world.run_runtime_worker import RunRuntimeWorker
        from world.v3.worker import resolve_guest_one

        run = create_run(HotelStart("staff-meal-on-shift", 10 * 3600, 1, 4, 1),
                         HotelSettings(seed=20261240))
        run.provider = "scripted"
        run.save(update_fields=["provider"])
        for person in run.people.filter(role__in=(Person.Role.GUEST, Person.Role.STAFF)):
            person.hunger = Decimal("0")
            person.fatigue = Decimal("0")
            person.save(update_fields=["hunger", "fatigue"])
        manager = run.people.get(code="staff-manager")
        manager.hunger = manager.hunger_tolerance
        manager.save(update_fields=["hunger"])
        _, duty, _ = staff_duty_context(manager.staff_schedule_code, run.simulation_time)
        self.assertEqual(duty, StaffDutyStateName.ON_SHIFT)
        from world.v3.choices import staff_meal_choice_due
        self.assertFalse(staff_meal_choice_due(manager, run.simulation_time))

        worker = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        try:
            result = resolve_guest_one(
                run, runtime=worker.runtime, owner_id=worker.owner_id,
                fencing_generation=worker.generation, command_id=None,
            )
        finally:
            worker.close()

        self.assertIsNone(result)
        self.assertFalse(run.v3_restaurant_orders.filter(person=manager).exists())

    def test_worker_reuses_an_answered_first_hotel_staff_intention_after_restart(self):
        from unittest.mock import patch
        from world.models import Run, V3ChoiceRequest
        from world.run_runtime_worker import RunRuntimeWorker
        from world.v3.choices import freeze_staff_personal_choice
        from world.v3.worker import resolve_guest_one

        run = create_run(HotelStart("first_hotel", 18 * 3600, 1, 4, 1),
                         HotelSettings(seed=20261245))
        run.provider = "scripted"
        run.save(update_fields=["provider"])
        manager = run.people.get(code="staff-manager")
        manager.hunger = manager.hunger_tolerance
        manager.fatigue = manager.fatigue_tolerance
        manager.save(update_fields=["hunger", "fatigue"])
        choice = freeze_staff_personal_choice(run.pk, manager.pk)
        self.assertEqual(choice.packet["decision_envelope"]["phase"], "intention")
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": "intention:obtain_food"}}
        choice.save(update_fields=["status", "answer"])

        worker = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        try:
            with patch("world.v3.worker.freeze_staff_personal_choice",
                       wraps=freeze_staff_personal_choice) as freeze_again:
                _, result = resolve_guest_one(
                    Run.objects.get(pk=run.pk), runtime=worker.runtime,
                    owner_id=worker.owner_id, fencing_generation=worker.generation,
                    command_id=None,
                )
                freeze_again.assert_not_called()
        finally:
            worker.close()

        choice.refresh_from_db()
        manager.refresh_from_db()
        self.assertEqual(choice.status, V3ChoiceRequest.Status.APPLIED)
        self.assertEqual(result["applied_choice_id"], choice.pk)
        self.assertEqual(manager.intention, "obtain_food")
        self.assertEqual(V3ChoiceRequest.objects.filter(run=run, person=manager).count(), 1)

    def test_staff_table_leave_uses_persisted_work_location_return_route(self):
        from world.v3.choices import (
            apply_guest_choice, freeze_restaurant_wait_choice,
        )
        from world.models import V3ChoiceRequest, V3RestaurantOrder

        run = create_run(HotelStart("staff-meal-wait-leave", 18 * 3600, 1, 4, 1),
                         HotelSettings(seed=20261237))
        manager = run.people.get(code="staff-manager")
        restaurant = run.locations.get(code="restaurant")
        order = V3RestaurantOrder.objects.create(
            run=run, person=manager, return_location=manager.location,
            arrival_order=1, arrived_at=run.simulation_time,
            patience_deadline=run.simulation_time + 600,
            meal_choice="standard", status=V3RestaurantOrder.Status.WAIT_CHOICE,
        )
        manager.location = restaurant
        manager.save(update_fields=["location"])

        choice = freeze_restaurant_wait_choice(run.pk, order.pk)
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": f"leave:{order.pk}"}}
        choice.save(update_fields=["status", "answer"])
        apply_guest_choice(choice.pk)

        order.refresh_from_db()
        self.assertEqual(order.status, V3RestaurantOrder.Status.RETURNING)
        self.assertEqual(order.return_location.code, "lobby")
        self.assertEqual(order.person.location.code, "restaurant")
        from world.v3.restaurant_runtime import restaurant_timers
        self.assertEqual(restaurant_timers(run), {order.pk: order.arrival_due_at})

    def test_staff_can_choose_a_ready_meal_and_return_to_work_location(self):
        from world.v3.choices import (
            apply_guest_choice, apply_ready_meal_choice,
            freeze_ready_meal_choice, freeze_staff_personal_choice,
        )
        from world.models import V3ChoiceRequest, V3RestaurantOrder
        from world.v3.restaurant import arrive_from_travel

        run = create_run(HotelStart("staff-meal-ready", 18 * 3600, 1, 4, 1),
                         HotelSettings(seed=20261238))
        run.bootstrap_ruleset = "v3.declared_hotel.v2"
        run.save(update_fields=["bootstrap_ruleset"])
        manager = run.people.get(code="staff-manager")
        restaurant = run.locations.get(code="restaurant")
        manager.hunger = manager.hunger_tolerance
        manager.save(update_fields=["hunger"])
        meal_choice = freeze_staff_personal_choice(run.pk, manager.pk)
        meal_choice.status = V3ChoiceRequest.Status.ANSWERED
        meal_choice.answer = {"answer": {"option_id": "meal:standard"}}
        meal_choice.save(update_fields=["status", "answer"])
        _, order, _ = apply_guest_choice(meal_choice.pk)
        manager.location = restaurant
        order.status = V3RestaurantOrder.Status.READY
        order.arrival_due_at = None
        order.save(update_fields=["status", "arrival_due_at"])
        manager.save(update_fields=["location"])

        choice = freeze_ready_meal_choice(run.pk, manager.pk)
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": f"consume:{order.pk}"}}
        choice.save(update_fields=["status", "answer"])
        _, order, _ = apply_ready_meal_choice(choice.pk)

        manager.refresh_from_db()
        order.refresh_from_db()
        self.assertEqual(order.status, V3RestaurantOrder.Status.RETURNING)
        self.assertEqual(order.meal_outcome, "consumed")
        self.assertEqual(order.return_location.code, "lobby")
        self.assertEqual(manager.location.code, "restaurant")
        consumed = run.events.get(kind="v3.restaurant.meal_consumed", person=manager)
        self.assertEqual(consumed.payload["choice_request_id"], choice.pk)
        from world.v3.restaurant_runtime import restaurant_timers
        self.assertEqual(restaurant_timers(run), {order.pk: order.arrival_due_at})
        run.refresh_from_db()
        run.simulation_time = order.arrival_due_at
        run.save(update_fields=["simulation_time"])
        arrive_from_travel(order.pk, order.arrival_due_at)
        returned = run.events.get(kind="v3.restaurant.staff_returned_to_work_location", person=manager)
        self.assertEqual(returned.payload["choice_request_id"], choice.pk)

    def test_v3_staff_return_begins_only_after_timed_eating_completes(self):
        from world.v3.choices import (
            apply_guest_choice, apply_ready_meal_choice,
            freeze_ready_meal_choice, freeze_staff_personal_choice,
        )
        from world.models import Run, V3ChoiceRequest, V3RestaurantOrder
        from world.v3.restaurant import settle_eating

        run = create_run(HotelStart("staff-meal-timed", 18 * 3600, 1, 4, 1),
                         HotelSettings(meal_eating_seconds=600, seed=20261281))
        manager = run.people.get(code="staff-manager")
        manager.hunger = manager.hunger_tolerance
        manager.save(update_fields=["hunger"])
        meal_choice = freeze_staff_personal_choice(run.pk, manager.pk)
        meal_choice.status = V3ChoiceRequest.Status.ANSWERED
        meal_choice.answer = {"answer": {"option_id": "meal:standard"}}
        meal_choice.save(update_fields=["status", "answer"])
        _, order, _ = apply_guest_choice(meal_choice.pk)
        manager.location = run.locations.get(code="restaurant")
        manager.save(update_fields=["location"])
        order.status = V3RestaurantOrder.Status.READY
        order.arrival_due_at = None
        order.save(update_fields=["status", "arrival_due_at"])

        choice = freeze_ready_meal_choice(run.pk, manager.pk)
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": f"consume:{order.pk}"}}
        choice.save(update_fields=["status", "answer"])
        apply_ready_meal_choice(choice.pk)

        order.refresh_from_db()
        manager.refresh_from_db()
        self.assertEqual(order.status, V3RestaurantOrder.Status.EATING)
        self.assertEqual(manager.location.code, "restaurant")
        self.assertIsNone(order.arrival_due_at)
        self.assertFalse(run.events.filter(kind="v3.restaurant.meal_consumed", person=manager).exists())
        eating_due_at = order.eating_due_at

        settle_eating(Run.objects.get(pk=run.pk), order, eating_due_at)

        order.refresh_from_db()
        self.assertEqual(order.status, V3RestaurantOrder.Status.RETURNING)
        self.assertEqual(order.meal_outcome, "consumed")
        self.assertEqual(order.arrival_due_at, eating_due_at + 60)

    def test_staff_ready_meal_packet_does_not_require_direct_supervisor(self):
        from world.codex import DecisionPacket
        from world.models import V3RestaurantOrder
        from world.v3.choices import freeze_ready_meal_choice

        run = create_run(HotelStart("staff-ready-meal-supervisor", 18 * 3600, 1, 4, 1),
                         HotelSettings(seed=20261270))
        cook = run.people.filter(job_code="cook").order_by("code").first()
        restaurant = run.locations.get(code="restaurant")
        cook.location = restaurant
        cook.save(update_fields=["location"])
        V3RestaurantOrder.objects.create(
            run=run, person=cook, arrival_order=1, arrived_at=run.simulation_time,
            patience_deadline=run.simulation_time + 600, meal_choice="standard",
            status=V3RestaurantOrder.Status.READY,
        )

        choice = freeze_ready_meal_choice(run.pk, cook.pk)

        self.assertEqual(choice.packet["contract_version"], 53)
        self.assertIsNone(choice.packet["person"]["staff_profile"]["reports_to"])
        historical = dict(choice.packet, contract_version=47)
        historical["person"]["staff_profile"]["reports_to"] = {
            "id": "staff-head-chef", "name": "Head chef", "job_code": "head_chef",
        }
        self.assertEqual(DecisionPacket.model_validate(historical).contract_version, 47)

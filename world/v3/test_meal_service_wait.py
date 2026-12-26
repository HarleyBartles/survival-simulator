from uuid import uuid4

from django.test import TestCase

from world.codex import DecisionPacket
from world.models import (
    Evidence, Person, RestaurantTable, Run, RunCommand, V3ChoiceRequest, V3MealServiceWait,
    V3RestaurantOrder,
)
from world.run_runtime_commands import (
    acquire_run_lease, claim_next_run_command, release_run_lease, submit_run_command,
)
from world.v3.choices import apply_guest_choice, freeze_guest_choice, next_choice_available
from world.v3.hotel import HotelSettings, HotelStart
from world.v3.persistence import create_run, runtime_from_sql_snapshot
from world.v3.worker import advance_one


class V3MealServiceWaitTests(TestCase):
    def test_unknown_schedule_keeps_hunger_deferral_without_leaking_run_schedule(self):
        run = create_run(HotelStart("first_hotel", 11 * 3600, 1, 4, 1),
                         HotelSettings(seed=20261285), scenario_definition_version="10")
        guest = run.people.get(role=Person.Role.GUEST)
        guest.hunger = guest.hunger_tolerance
        guest.fatigue = 0
        guest.thirst = 0
        guest.save(update_fields=["hunger", "fatigue", "thirst"])
        run.people.exclude(pk=guest.pk).update(hunger=0, fatigue=0, thirst=0)
        run.v3_housekeeping_obligations.update(due_at=20 * 3600)
        Evidence.objects.filter(
            run=run, owner=guest, predicate="meal_service_schedule",
        ).delete()

        self.assertTrue(next_choice_available(run))
        self.assertFalse(V3MealServiceWait.objects.filter(run=run, person=guest).exists())
        choice = freeze_guest_choice(run.pk, guest.pk)
        options = {option["id"] for option in choice.packet["options"]}
        self.assertIn("defer:hunger", options)
        self.assertNotIn("meal:standard", options)
        self.assertNotIn("meal:wait-for-service", options)
        self.assertNotIn("meal_service_schedule", {
            item["predicate"] for item in choice.packet["known_evidence"]
        })
        narrated = DecisionPacket.model_validate(choice.packet)
        from world.v3.narrator_contract import narrator_input
        self.assertNotIn("meal_service_schedule", {
            item.predicate for item in narrator_input(narrated).evidence
        })

    def test_wait_travels_then_replacement_owner_commits_open_and_fresh_choice(self):
        run = create_run(HotelStart("first_hotel", 11 * 3600, 1, 4, 1),
                         HotelSettings(seed=20261282), scenario_definition_version="10")
        guest = run.people.get(role=Person.Role.GUEST)
        guest.hunger = guest.hunger_tolerance
        starting_hunger = guest.hunger
        guest.save(update_fields=["hunger"])
        run.people.exclude(pk=guest.pk).update(hunger=0, fatigue=0, thirst=0)
        run.v3_housekeeping_obligations.update(due_at=20 * 3600)
        choice = freeze_guest_choice(run.pk, guest.pk)
        self.assertIn("meal_service_schedule", {
            item["predicate"] for item in choice.packet["known_evidence"]
        })
        from world.v3.narrator_contract import narrator_input
        narrated = narrator_input(DecisionPacket.model_validate(choice.packet))
        self.assertIn("meal_service_schedule", {item.predicate for item in narrated.evidence})
        self.assertIn("restaurant_meal_wait_choice", {item.kind for item in narrated.options})
        self.assertIn("meal:wait-for-service", {
            option["id"] for option in choice.packet["options"]
        })
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": "meal:wait-for-service"}}
        choice.save(update_fields=["status", "answer"])

        apply_guest_choice(choice.pk)

        wait = V3MealServiceWait.objects.get(run=run, person=guest)
        self.assertFalse(next_choice_available(run))
        self.assertFalse(V3RestaurantOrder.objects.filter(run=run, person=guest).exists())
        from world.people.projections import serialize_person
        travelling_view = serialize_person(run, guest.code)
        self.assertEqual(travelling_view["meal_service_wait"]["status"], "travelling")
        self.assertEqual(travelling_view["meal_service_wait"]["deadline_at"], wait.arrival_due_at)
        first_owner = uuid4()
        first_generation = acquire_run_lease(run.pk, first_owner)
        try:
            first_runtime = runtime_from_sql_snapshot(
                run.pk, owner_id=first_owner, fencing_generation=first_generation,
            )
            self.assertEqual(first_runtime.next_meal_service_wait_due_at, wait.arrival_due_at)
            first_command, _ = submit_run_command(
                run.pk, idempotency_key="meal-wait-arrive-1",
                kind=RunCommand.Kind.ADVANCE,
            )
            self.assertEqual(
                claim_next_run_command(run.pk, first_owner, first_generation).pk,
                first_command.pk,
            )
            first_runtime, _ = advance_one(
                Run.objects.get(pk=run.pk), runtime=first_runtime,
                owner_id=first_owner, fencing_generation=first_generation,
                command_id=first_command.pk,
            )
        finally:
            release_run_lease(run.pk, first_owner, first_generation)

        wait.refresh_from_db()
        guest.refresh_from_db()
        self.assertEqual(wait.status, V3MealServiceWait.Status.WAITING)
        self.assertEqual(guest.location.code, "restaurant")
        self.assertFalse(V3RestaurantOrder.objects.filter(run=run, person=guest).exists())
        waiting_view = serialize_person(Run.objects.get(pk=run.pk), guest.code)
        self.assertEqual(waiting_view["meal_service_wait"]["status"], "waiting")
        self.assertEqual(waiting_view["meal_service_wait"]["deadline_at"], 12 * 3600)

        replacement_owner = uuid4()
        replacement_generation = acquire_run_lease(run.pk, replacement_owner)
        try:
            recovered_runtime = runtime_from_sql_snapshot(
                run.pk, owner_id=replacement_owner,
                fencing_generation=replacement_generation,
            )
            self.assertEqual(recovered_runtime.next_meal_service_wait_due_at, 12 * 3600)
            opening_command, _ = submit_run_command(
                run.pk, idempotency_key="meal-wait-open-2",
                kind=RunCommand.Kind.ADVANCE,
            )
            self.assertEqual(
                claim_next_run_command(run.pk, replacement_owner, replacement_generation).pk,
                opening_command.pk,
            )
            recovered_runtime, _ = advance_one(
                Run.objects.get(pk=run.pk), runtime=recovered_runtime,
                owner_id=replacement_owner, fencing_generation=replacement_generation,
                command_id=opening_command.pk,
            )
        finally:
            release_run_lease(run.pk, replacement_owner, replacement_generation)

        wait.refresh_from_db()
        run.refresh_from_db()
        self.assertEqual(run.simulation_time, 12 * 3600)
        self.assertEqual(wait.status, V3MealServiceWait.Status.COMPLETE)
        self.assertEqual(wait.completed_at, 12 * 3600)
        self.assertGreater(guest.hunger, starting_hunger)
        self.assertFalse(V3RestaurantOrder.objects.filter(run=run, person=guest).exists())
        self.assertFalse(run.events.filter(
            person=guest, kind__in=("v3.kitchen.preparation_settled",
                                    "v3.restaurant.meal_consumed"),
        ).exists())
        self.assertEqual(run.events.filter(
            kind="v3.restaurant.meal_service_wait_completed", person=guest,
        ).count(), 1)
        self.assertTrue(next_choice_available(run))
        opening_choice = freeze_guest_choice(run.pk, guest.pk)
        opening_options = {option["id"] for option in opening_choice.packet["options"]}
        self.assertIn("meal:standard", opening_options)
        self.assertNotIn("meal:wait-for-service", opening_options)

    def test_independent_waiters_share_the_opening_boundary_without_auto_ordering(self):
        run = create_run(HotelStart("first_hotel", 11 * 3600, 4, 4, 2),
                         HotelSettings(seed=20261291), scenario_definition_version="10")
        guests = list(run.people.filter(
            code__in=("guest-003", "guest-004"),
        ).order_by("code"))
        for guest in guests:
            guest.hunger = guest.hunger_tolerance
            guest.fatigue = 0
            guest.thirst = 0
            guest.save(update_fields=["hunger", "fatigue", "thirst"])
        run.people.exclude(pk__in=[guest.pk for guest in guests]).update(
            hunger=0, fatigue=0, thirst=0,
        )
        run.v3_housekeeping_obligations.update(due_at=20 * 3600)
        run.v3_scheduled_guest_arrivals.update(due_at=20 * 3600)

        for guest in guests:
            choice = freeze_guest_choice(run.pk, guest.pk)
            self.assertIn("meal:wait-for-service", {
                option["id"] for option in choice.packet["options"]
            })
            choice.status = V3ChoiceRequest.Status.ANSWERED
            choice.answer = {"answer": {"option_id": "meal:wait-for-service"}}
            choice.save(update_fields=["status", "answer"])
            apply_guest_choice(choice.pk)

        waits = list(V3MealServiceWait.objects.filter(
            run=run,
        ).order_by("person__code"))
        self.assertEqual([wait.person.code for wait in waits], ["guest-003", "guest-004"])
        self.assertEqual({wait.service_open_due_at for wait in waits}, {12 * 3600})
        self.assertFalse(V3RestaurantOrder.objects.filter(run=run).exists())

        first_owner = uuid4()
        first_generation = acquire_run_lease(run.pk, first_owner)
        try:
            first_runtime = runtime_from_sql_snapshot(
                run.pk, owner_id=first_owner, fencing_generation=first_generation,
            )
            self.assertEqual(first_runtime.next_meal_service_wait_due_at, waits[0].arrival_due_at)
            arrival_command, _ = submit_run_command(
                run.pk, idempotency_key="meal-wait-contention-arrival-1",
                kind=RunCommand.Kind.ADVANCE,
            )
            claim_next_run_command(run.pk, first_owner, first_generation)
            first_runtime, _ = advance_one(
                Run.objects.get(pk=run.pk), runtime=first_runtime,
                owner_id=first_owner, fencing_generation=first_generation,
                command_id=arrival_command.pk,
            )
        finally:
            release_run_lease(run.pk, first_owner, first_generation)

        self.assertEqual(
            list(V3MealServiceWait.objects.filter(run=run).values_list("status", flat=True)),
            [V3MealServiceWait.Status.WAITING, V3MealServiceWait.Status.WAITING],
        )

        replacement_owner = uuid4()
        replacement_generation = acquire_run_lease(run.pk, replacement_owner)
        try:
            recovered_runtime = runtime_from_sql_snapshot(
                run.pk, owner_id=replacement_owner,
                fencing_generation=replacement_generation,
            )
            self.assertEqual(recovered_runtime.next_meal_service_wait_due_at, 12 * 3600)
            opening_command, _ = submit_run_command(
                run.pk, idempotency_key="meal-wait-contention-open-2",
                kind=RunCommand.Kind.ADVANCE,
            )
            claim_next_run_command(run.pk, replacement_owner, replacement_generation)
            recovered_runtime, _ = advance_one(
                Run.objects.get(pk=run.pk), runtime=recovered_runtime,
                owner_id=replacement_owner, fencing_generation=replacement_generation,
                command_id=opening_command.pk,
            )
        finally:
            release_run_lease(run.pk, replacement_owner, replacement_generation)

        run.refresh_from_db()
        waits = list(V3MealServiceWait.objects.filter(run=run).order_by("person__code"))
        self.assertEqual(run.simulation_time, 12 * 3600)
        self.assertEqual(
            [(wait.status, wait.completed_at) for wait in waits],
            [(V3MealServiceWait.Status.COMPLETE, 12 * 3600)] * 2,
        )
        self.assertEqual(run.events.filter(
            kind="v3.restaurant.meal_service_wait_completed",
        ).count(), 2)
        self.assertFalse(V3RestaurantOrder.objects.filter(run=run).exists())
        for guest in guests:
            opening_choice = freeze_guest_choice(run.pk, guest.pk)
            options = {option["id"] for option in opening_choice.packet["options"]}
            self.assertIn("meal:standard", options)
            self.assertNotIn("meal:wait-for-service", options)

    def test_simultaneous_opening_orders_obey_one_table_capacity_and_fifo(self):
        from world.v3.restaurant import leave
        from world.v3.choices import freeze_restaurant_wait_choice

        run = create_run(
            HotelStart("first_hotel", 12 * 3600, 12, 4, 2),
            HotelSettings(seed=20261293, restaurant_tables=1), scenario_definition_version="10",
        )
        guests = list(run.people.filter(
            code__in=("guest-003", "guest-004", "guest-005"),
        ).order_by("code"))
        restaurant = run.locations.get(code="restaurant")
        for guest in guests:
            guest.location = restaurant
            guest.hunger = guest.hunger_tolerance
            guest.fatigue = 0
            guest.thirst = 0
            guest.save(update_fields=["location", "hunger", "fatigue", "thirst"])
        run.people.exclude(pk__in=[guest.pk for guest in guests]).update(
            hunger=0, fatigue=0, thirst=0,
        )
        run.v3_housekeeping_obligations.update(due_at=20 * 3600)
        run.v3_scheduled_guest_arrivals.update(due_at=20 * 3600)

        for guest in guests:
            choice = freeze_guest_choice(run.pk, guest.pk)
            choice.status = V3ChoiceRequest.Status.ANSWERED
            choice.answer = {"answer": {"option_id": "meal:standard"}}
            choice.save(update_fields=["status", "answer"])
            apply_guest_choice(choice.pk)

        orders = list(V3RestaurantOrder.objects.filter(
            run=run,
        ).order_by("arrival_order"))
        self.assertEqual(len(orders), 3)
        self.assertEqual({order.arrival_due_at for order in orders}, {12 * 3600})
        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        try:
            runtime = runtime_from_sql_snapshot(
                run.pk, owner_id=owner, fencing_generation=generation,
            )
            arrival_command, _ = submit_run_command(
                run.pk, idempotency_key="meal-window-opening-capacity-1",
                kind=RunCommand.Kind.ADVANCE,
            )
            claim_next_run_command(run.pk, owner, generation)
            runtime, _ = advance_one(
                Run.objects.get(pk=run.pk), runtime=runtime,
                owner_id=owner, fencing_generation=generation,
                command_id=arrival_command.pk,
            )
        finally:
            release_run_lease(run.pk, owner, generation)

        orders = list(V3RestaurantOrder.objects.filter(run=run).order_by("arrival_order"))
        self.assertEqual(orders[0].status, V3RestaurantOrder.Status.SEATED)
        self.assertEqual(
            [order.status for order in orders[1:]],
            [V3RestaurantOrder.Status.WAIT_CHOICE, V3RestaurantOrder.Status.WAIT_CHOICE],
        )
        for order in orders[1:]:
            choice = freeze_restaurant_wait_choice(run.pk, order.pk)
            wait_option = next(
                option["id"] for option in choice.packet["options"]
                if option["id"] == f"wait:{order.pk}"
            )
            choice.status = V3ChoiceRequest.Status.ANSWERED
            choice.answer = {"answer": {"option_id": wait_option}}
            choice.save(update_fields=["status", "answer"])
            apply_guest_choice(choice.pk)

        self.assertEqual(
            list(V3RestaurantOrder.objects.filter(
                run=run, status=V3RestaurantOrder.Status.WAITING,
            ).order_by("arrival_order").values_list("pk", flat=True)),
            [orders[1].pk, orders[2].pk],
        )
        seated_at_open = leave(orders[0].pk, 12 * 3600)

        self.assertEqual(seated_at_open, [orders[1].pk])
        orders = list(V3RestaurantOrder.objects.filter(run=run).order_by("arrival_order"))
        self.assertEqual(orders[1].status, V3RestaurantOrder.Status.SEATED)
        self.assertEqual(orders[2].status, V3RestaurantOrder.Status.WAITING)
        self.assertEqual(V3RestaurantOrder.objects.filter(
            run=run, table__isnull=False,
            status__in=(V3RestaurantOrder.Status.SEATED,
                        V3RestaurantOrder.Status.PREPARING,
                        V3RestaurantOrder.Status.READY),
        ).count(), 1)
        self.assertEqual(RestaurantTable.objects.filter(run=run).count(), 1)

    def test_long_closed_period_offers_defer_but_legacy_definition_keeps_all_day_meal(self):
        run = create_run(HotelStart("first_hotel", 9 * 3600, 1, 4, 1),
                         HotelSettings(seed=20261283), scenario_definition_version="10")
        guest = run.people.get(role=Person.Role.GUEST)
        guest.hunger = guest.hunger_tolerance
        guest.save(update_fields=["hunger"])
        run.people.exclude(pk=guest.pk).update(hunger=0, fatigue=0, thirst=0)
        run.v3_housekeeping_obligations.update(due_at=20 * 3600)

        closed_choice = freeze_guest_choice(run.pk, guest.pk)
        closed_options = {option["id"] for option in closed_choice.packet["options"]}
        self.assertIn("defer:hunger", closed_options)
        self.assertNotIn("meal:standard", closed_options)
        self.assertNotIn("meal:wait-for-service", closed_options)

        legacy = create_run(HotelStart("first_hotel", 11 * 3600, 1, 4, 1),
                            HotelSettings(seed=20261284),
                            scenario_definition_version="4")
        legacy_guest = legacy.people.get(role=Person.Role.GUEST)
        legacy_guest.hunger = legacy_guest.hunger_tolerance
        legacy_guest.save(update_fields=["hunger"])
        legacy.people.exclude(pk=legacy_guest.pk).update(hunger=0, fatigue=0, thirst=0)
        legacy.v3_housekeeping_obligations.update(due_at=20 * 3600)

        legacy_choice = freeze_guest_choice(legacy.pk, legacy_guest.pk)
        legacy_options = {option["id"] for option in legacy_choice.packet["options"]}
        self.assertIn("meal:standard", legacy_options)
        self.assertNotIn("meal:wait-for-service", legacy_options)
        self.assertNotIn("meal_service_schedule", {
            item["predicate"] for item in legacy_choice.packet["known_evidence"]
        })

        legacy_guest.location = legacy.locations.get(code="restaurant")
        legacy_guest.save(update_fields=["location"])
        self.assertFalse(next_choice_available(legacy))

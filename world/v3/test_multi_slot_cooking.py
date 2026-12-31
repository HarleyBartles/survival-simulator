from unittest.mock import patch
from uuid import uuid4

from django.test import TestCase

from world.models import (
    Person, RunCommand, V3ChoiceRequest, V3RestaurantOrder, V3StaffWorkOffer, WorldEvent,
)
from world.codex import StaffWorkCommitmentName, StaffWorkName
from world.v3.hotel import HotelSettings, HotelStart
from world.v3.persistence import (
    commit_preparation_boundary, create_run, runtime_from_sql_snapshot,
)
from world.v3.projections import serialize_run
from world.v3.restaurant import (
    RestaurantRuleError, accept_kitchen_work, allocate_waiters, effective_cook_slot_capacity,
    fill_committed_cook_slots, settle_cook_return_journey, settle_preparation,
)
from world.v3.restaurant_runtime import sync_restaurant_slots
from world.run_runtime_commands import (
    acquire_run_lease, claim_next_run_command, release_run_lease,
    submit_run_command,
)


class MultiSlotCookingAcceptanceTests(TestCase):
    def _run_with_seated_orders(self, *, capacity=3, count=4):
        run = create_run(
            HotelStart("first_hotel", 18 * 3600, 12, 4, 2),
            HotelSettings(meal_slot_capacity=capacity, seed=72_201),
        )
        kitchen = run.locations.get(code="kitchen")
        restaurant = run.locations.get(code="restaurant")
        cook = run.people.get(staff_schedule_code="overnight_cook_early")
        cook.location = kitchen
        cook.save(update_fields=["location"])
        guests = list(run.people.filter(
            role=Person.Role.GUEST, v3_room_assignment__isnull=False,
        ).order_by("code"))[:count]
        for guest in guests:
            guest.location = restaurant
            guest.save(update_fields=["location"])
        orders = [V3RestaurantOrder.objects.create(
            run=run, person=guest, arrival_order=index, arrived_at=run.simulation_time,
            seated_at=run.simulation_time, patience_deadline=run.simulation_time + 3600,
            status=V3RestaurantOrder.Status.SEATED,
        ) for index, guest in enumerate(guests, start=1)]
        choice = V3ChoiceRequest.objects.create(
            run=run, person=cook, source_revision=run.revision,
            packet={"options": []}, status=V3ChoiceRequest.Status.APPLIED,
            answer={"accepted": True},
        )
        return run, cook, orders, choice

    def _accept(self, run, cook, order, choice):
        return accept_kitchen_work(
            order.pk, cook.pk, run.simulation_time, run.meal_preparation_seconds,
            choice.pk, StaffWorkCommitmentName.SHIFT_DUTY,
        )

    def test_accepting_real_kitchen_work_fills_free_slots_in_fifo_order(self):
        run, cook, orders, choice = self._run_with_seated_orders()
        accepted_order = orders[2]

        accepted, journey = self._accept(run, cook, accepted_order, choice)

        active = list(V3RestaurantOrder.objects.filter(
            run=run, cook=cook, status=V3RestaurantOrder.Status.PREPARING,
        ).order_by("arrival_order"))
        self.assertIsNone(journey)
        self.assertEqual(accepted.pk, accepted_order.pk)
        self.assertEqual(len(active), 3)
        self.assertEqual({order.pk for order in active}, {
            orders[0].pk, orders[1].pk, accepted_order.pk,
        })
        self.assertEqual({order.preparation_due_at for order in active}, {
            run.simulation_time + 300,
        })
        self.assertEqual(
            {order.accepted_work_choice_id for order in active}, {choice.pk},
        )
        self.assertEqual(
            {order.accepted_work_commitment for order in active},
            {StaffWorkCommitmentName.SHIFT_DUTY.value},
        )
        projected = serialize_run(run)
        self.assertEqual(
            [item["slot_number"] for item in projected["meal_service"]["active_preparations"]],
            [1, 2, 3],
        )
        self.assertEqual(WorldEvent.objects.filter(
            run=run, kind="v3.kitchen.work_accepted",
        ).count(), 1)
        self.assertEqual(WorldEvent.objects.filter(
            run=run, kind="v3.kitchen.preparation_slot_filled",
        ).count(), 2)

    def test_capacity_four_adds_three_fifo_orders_after_selected_task(self):
        run, cook, orders, choice = self._run_with_seated_orders(capacity=4, count=4)
        self._accept(run, cook, orders[2], choice)

        active_ids = set(V3RestaurantOrder.objects.filter(
            run=run, cook=cook, status=V3RestaurantOrder.Status.PREPARING,
        ).values_list("pk", flat=True))
        self.assertEqual(active_ids, {order.pk for order in orders})
        self.assertEqual(effective_cook_slot_capacity(run), 4)

    def test_declined_or_unaccepted_work_never_fills_slots_implicitly(self):
        run, cook, orders, _ = self._run_with_seated_orders(count=4)

        self.assertEqual(fill_committed_cook_slots(run, run.simulation_time), ())
        self.assertEqual(V3RestaurantOrder.objects.filter(
            run=run, status=V3RestaurantOrder.Status.PREPARING,
        ).count(), 0)
        self.assertEqual(V3RestaurantOrder.objects.filter(
            run=run, status=V3RestaurantOrder.Status.SEATED,
        ).count(), 4)

    def test_departed_seated_diner_is_not_implicitly_assigned(self):
        run, cook, orders, choice = self._run_with_seated_orders(count=4)
        departed_guest = orders[3].person
        departed_guest.location = run.locations.get(code="lobby")
        departed_guest.save(update_fields=["location"])

        self._accept(run, cook, orders[0], choice)

        self.assertFalse(V3RestaurantOrder.objects.filter(
            pk=orders[3].pk, status=V3RestaurantOrder.Status.PREPARING,
        ).exists())
        self.assertEqual(V3RestaurantOrder.objects.filter(
            run=run, cook=cook, status=V3RestaurantOrder.Status.PREPARING,
        ).count(), 3)

    def test_prior_declined_work_offer_is_not_implicitly_assigned(self):
        run, cook, orders, choice = self._run_with_seated_orders(count=4)
        declined = orders[1]
        from world.v3.events import append_event
        response_event = append_event(
            run, "v3.staff_work.offer_response", at=run.simulation_time,
            person_id=cook.pk, actors=(cook.code,), location_id=cook.location_id,
            payload={"response": "decline"},
        )
        V3StaffWorkOffer.objects.create(
            run=run, code="declined-order-offer", task_code=StaffWorkName.KITCHEN_PREPARATION,
            task_id=f"v3-order:{declined.pk}", communicated_facts={},
            offered_to=cook, created_at=run.simulation_time,
            status=V3StaffWorkOffer.Status.DECLINED, response_choice=choice,
            response_event=response_event, resolved_at=run.simulation_time,
        )

        self._accept(run, cook, orders[0], choice)

        declined.refresh_from_db()
        self.assertEqual(declined.status, V3RestaurantOrder.Status.SEATED)
        self.assertEqual(V3RestaurantOrder.objects.filter(
            run=run, cook=cook, status=V3RestaurantOrder.Status.PREPARING,
        ).count(), 3)
        self.assertEqual(set(V3RestaurantOrder.objects.filter(
            run=run, cook=cook, status=V3RestaurantOrder.Status.PREPARING,
        ).values_list("pk", flat=True)), {
            orders[0].pk, orders[2].pk, orders[3].pk,
        })

    def test_order_filled_under_one_commitment_cannot_be_claimed_by_another_cook(self):
        run, cook, orders, choice = self._run_with_seated_orders(count=4)
        self._accept(run, cook, orders[0], choice)
        other_cook = run.people.get(staff_schedule_code="overnight_cook_late")
        other_cook.location = run.locations.get(code="kitchen")
        other_cook.save(update_fields=["location"])
        other_choice = V3ChoiceRequest.objects.create(
            run=run, person=other_cook, source_revision=run.revision,
            packet={"options": []}, status=V3ChoiceRequest.Status.APPLIED,
            answer={"accepted": True},
        )

        with self.assertRaises(RestaurantRuleError):
            self._accept(run, other_cook, orders[1], other_choice)

        orders[1].refresh_from_db()
        self.assertEqual(orders[1].status, V3RestaurantOrder.Status.PREPARING)
        self.assertEqual(orders[1].cook_id, cook.pk)
        self.assertEqual(V3RestaurantOrder.objects.filter(
            run=run, status=V3RestaurantOrder.Status.PREPARING,
        ).count(), 3)

    def test_two_cooks_have_independent_saved_resources(self):
        run, first_cook, orders, first_choice = self._run_with_seated_orders(count=4)
        self._accept(run, first_cook, orders[0], first_choice)
        second_cook = run.people.get(staff_schedule_code="overnight_cook_late")
        second_cook.location = run.locations.get(code="kitchen")
        second_cook.save(update_fields=["location"])
        second_choice = V3ChoiceRequest.objects.create(
            run=run, person=second_cook, source_revision=run.revision,
            packet={"options": []}, status=V3ChoiceRequest.Status.APPLIED,
            answer={"accepted": True},
        )
        self._accept(run, second_cook, orders[3], second_choice)
        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)

        runtime = runtime_from_sql_snapshot(
            run.pk, owner_id=owner, fencing_generation=generation,
        )

        self.assertEqual(runtime.restaurant_slot_resources[first_cook.pk].count, 3)
        self.assertEqual(runtime.restaurant_slot_resources[second_cook.pk].count, 1)

    def test_explicit_off_duty_volunteer_can_fill_slots_without_becoming_duty(self):
        run, _, orders, _ = self._run_with_seated_orders(count=4)
        cook = run.people.get(staff_schedule_code="day_cook_early")
        cook.location = run.locations.get(code="kitchen")
        cook.save(update_fields=["location"])
        choice = V3ChoiceRequest.objects.create(
            run=run, person=cook, source_revision=run.revision,
            packet={"options": []}, status=V3ChoiceRequest.Status.APPLIED,
            answer={"accepted": True},
        )

        accepted_kitchen_work = accept_kitchen_work(
            orders[0].pk, cook.pk, run.simulation_time, run.meal_preparation_seconds,
            choice.pk, StaffWorkCommitmentName.VOLUNTARY,
        )

        self.assertIsNone(accepted_kitchen_work[1])
        active = list(V3RestaurantOrder.objects.filter(
            run=run, cook=cook, status=V3RestaurantOrder.Status.PREPARING,
        ))
        self.assertEqual(len(active), 3)
        self.assertEqual(
            {order.accepted_work_commitment for order in active},
            {StaffWorkCommitmentName.VOLUNTARY.value},
        )

    def test_remote_acceptance_fills_remaining_slots_after_arrival_revalidation(self):
        run, cook, orders, choice = self._run_with_seated_orders(count=4)
        cook.location = run.locations.get(code="lobby")
        cook.save(update_fields=["location"])

        selected, journey = accept_kitchen_work(
            orders[2].pk, cook.pk, run.simulation_time, run.meal_preparation_seconds,
            choice.pk, StaffWorkCommitmentName.SHIFT_DUTY,
            allow_remote_shift_duty=True,
        )

        self.assertIsNotNone(journey)
        acceptance_events = list(WorldEvent.objects.filter(
            run=run, kind="v3.kitchen.work_accepted",
        ).values_list("payload", flat=True))
        self.assertEqual(len(acceptance_events), 1)
        self.assertEqual(acceptance_events[0]["choice_request_id"], choice.pk)
        self.assertFalse(V3RestaurantOrder.objects.filter(
            run=run, status=V3RestaurantOrder.Status.PREPARING,
        ).exists())
        settled = settle_cook_return_journey(run, journey.pk, journey.arrival_due_at)
        acceptance_events = list(WorldEvent.objects.filter(
            run=run, kind="v3.kitchen.work_accepted",
        ).values_list("payload", flat=True))
        self.assertEqual(len(acceptance_events), 1)
        self.assertEqual(acceptance_events[0]["choice_request_id"], choice.pk)
        active = list(V3RestaurantOrder.objects.filter(
            run=run, cook=cook, status=V3RestaurantOrder.Status.PREPARING,
        ).order_by("arrival_order"))
        self.assertEqual(settled.status, "complete")
        self.assertEqual(selected.pk, orders[2].pk)
        self.assertEqual(len(active), 3)
        self.assertEqual({order.preparation_due_at for order in active}, {
            journey.arrival_due_at + run.meal_preparation_seconds,
        })

    def test_newly_seated_demand_fills_a_free_slot_with_its_own_deadline(self):
        run, cook, orders, choice = self._run_with_seated_orders(count=1)
        self._accept(run, cook, orders[0], choice)
        guest = run.people.get(code="guest-004")
        restaurant = run.locations.get(code="restaurant")
        guest.location = restaurant
        guest.save(update_fields=["location"])
        later = V3RestaurantOrder.objects.create(
            run=run, person=guest, arrival_order=2,
            arrived_at=run.simulation_time + 30,
            patience_deadline=run.simulation_time + 3600,
            status=V3RestaurantOrder.Status.WAITING,
        )

        seated = allocate_waiters(run, run.simulation_time + 30)

        later.refresh_from_db()
        orders_now = list(V3RestaurantOrder.objects.filter(
            run=run, cook=cook, status=V3RestaurantOrder.Status.PREPARING,
        ).order_by("arrival_order"))
        self.assertIn(later.pk, seated)
        self.assertEqual(later.status, V3RestaurantOrder.Status.PREPARING)
        self.assertEqual(len(orders_now), 2)
        self.assertEqual(orders_now[0].preparation_due_at, run.simulation_time + 300)
        self.assertEqual(orders_now[1].preparation_due_at, run.simulation_time + 330)

    def test_completed_slot_refills_fifo_and_keeps_deadlines_independent(self):
        run, cook, orders, choice = self._run_with_seated_orders(count=4)
        self._accept(run, cook, orders[0], choice)

        settle_preparation(
            orders[0].pk, run.simulation_time + 300, attended=True,
        )

        active = list(V3RestaurantOrder.objects.filter(
            run=run, cook=cook, status=V3RestaurantOrder.Status.PREPARING,
        ).order_by("arrival_order"))
        self.assertEqual({order.pk for order in active}, {
            orders[1].pk, orders[2].pk, orders[3].pk,
        })
        self.assertEqual(orders[3].pk, active[-1].pk)
        self.assertEqual({order.preparation_due_at for order in active}, {
            run.simulation_time + 300, run.simulation_time + 600,
        })

    def test_same_time_completions_refill_distinct_fifo_orders_once(self):
        run, cook, orders, choice = self._run_with_seated_orders(count=5)
        self._accept(run, cook, orders[2], choice)
        first_due = run.simulation_time + 300

        settle_preparation(orders[0].pk, first_due, attended=True)
        settle_preparation(orders[1].pk, first_due, attended=True)

        assigned = list(V3RestaurantOrder.objects.filter(
            run=run, cook=cook,
        ).exclude(status=V3RestaurantOrder.Status.LEFT).order_by("arrival_order"))
        preparing = [order for order in assigned
                     if order.status == V3RestaurantOrder.Status.PREPARING]
        self.assertEqual(
            [order.pk for order in preparing], [orders[2].pk, orders[3].pk, orders[4].pk],
        )
        self.assertEqual(
            [order.preparation_due_at for order in preparing],
            [first_due, first_due + 300, first_due + 300],
        )
        filled_order_ids = [event.payload["order_id"] for event in WorldEvent.objects.filter(
            run=run, kind="v3.kitchen.preparation_slot_filled",
        ).order_by("sequence")]
        self.assertEqual(filled_order_ids[-2:], [orders[3].pk, orders[4].pk])
        self.assertEqual(
            V3RestaurantOrder.objects.filter(run=run, cook=cook).count(), 5,
        )

    def test_new_runtime_reconstructs_three_slots_and_is_idempotent(self):
        run, cook, orders, choice = self._run_with_seated_orders(count=4)
        self._accept(run, cook, orders[2], choice)
        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)

        runtime = runtime_from_sql_snapshot(
            run.pk, owner_id=owner, fencing_generation=generation,
        )
        resource = runtime.restaurant_slot_resources[cook.pk]
        self.assertEqual(resource.capacity, 3)
        self.assertEqual(resource.count, 3)
        self.assertEqual(len(runtime._restaurant_slot_requests), 3)
        held_requests = dict(runtime._restaurant_slot_requests)
        sync_restaurant_slots(runtime, run)
        self.assertEqual(resource.count, 3)
        self.assertEqual(runtime._restaurant_slot_requests, held_requests)
        due = dict(runtime._scheduled_orders)
        runtime2 = runtime_from_sql_snapshot(
            run.pk, owner_id=owner, fencing_generation=generation,
        )
        self.assertEqual(runtime2.restaurant_slot_resources[cook.pk].count, 3)
        self.assertEqual(len(runtime2._restaurant_slot_requests), 3)
        self.assertEqual(runtime2._scheduled_orders, due)

    def test_replacement_owner_settles_recovered_slots_once_and_refills_fifo(self):
        run, cook, orders, choice = self._run_with_seated_orders(count=4)
        self._accept(run, cook, orders[0], choice)
        first_owner = uuid4()
        first_generation = acquire_run_lease(run.pk, first_owner)
        first_runtime = runtime_from_sql_snapshot(
            run.pk, owner_id=first_owner, fencing_generation=first_generation,
        )
        due_at = run.simulation_time + run.meal_preparation_seconds
        self.assertEqual(set(first_runtime._scheduled_orders.values()), {due_at})
        self.assertEqual(len(first_runtime.restaurant_slot_resources[cook.pk].users), 3)
        release_run_lease(run.pk, first_owner, first_generation)

        replacement_owner = uuid4()
        replacement_generation = acquire_run_lease(run.pk, replacement_owner)
        try:
            recovered = runtime_from_sql_snapshot(
                run.pk, owner_id=replacement_owner,
                fencing_generation=replacement_generation,
            )
            self.assertEqual(set(recovered._scheduled_orders.values()), {due_at})
            self.assertEqual(len(recovered.restaurant_slot_resources[cook.pk].users), 3)
            command, _ = submit_run_command(
                run.pk, idempotency_key="multi-slot-replacement-boundary",
                kind=RunCommand.Kind.ADVANCE,
            )
            self.assertEqual(
                claim_next_run_command(run.pk, replacement_owner,
                                       replacement_generation).pk,
                command.pk,
            )
            recovered.advance_to(due_at)
            with patch("world.v3.choices.next_choice_available", return_value=False):
                result = commit_preparation_boundary(
                    run.pk, recovered, due_at, owner_id=replacement_owner,
                    fencing_generation=replacement_generation,
                    command_id=command.pk,
                    attended_order_ids=(order.pk for order in orders[:3]),
                )
            self.assertEqual(result["settled_orders"], [order.pk for order in orders[:3]])
            self.assertEqual(
                V3RestaurantOrder.objects.filter(
                    run=run, status=V3RestaurantOrder.Status.READY,
                ).count(), 3,
            )
            self.assertEqual(WorldEvent.objects.filter(
                run=run, kind="v3.kitchen.preparation_settled",
            ).count(), 3)
            refilled = orders[3]
            refilled.refresh_from_db()
            self.assertEqual(refilled.status, V3RestaurantOrder.Status.PREPARING)
            self.assertEqual(refilled.cook_id, cook.pk)
            self.assertEqual(refilled.accepted_work_choice_id, choice.pk)
            self.assertEqual(refilled.accepted_work_commitment,
                             StaffWorkCommitmentName.SHIFT_DUTY.value)
            self.assertEqual(refilled.ordered_at, due_at)
            self.assertEqual(refilled.preparation_due_at,
                             due_at + run.meal_preparation_seconds)
            self.assertEqual(WorldEvent.objects.filter(
                run=run, kind="v3.kitchen.preparation_slot_filled",
                payload__order_id=refilled.pk,
            ).count(), 1)
        finally:
            release_run_lease(run.pk, replacement_owner, replacement_generation)

    def test_capacity_one_replacement_boundary_refills_from_just_completed_acceptance(self):
        run, cook, orders, choice = self._run_with_seated_orders(capacity=1, count=2)
        self._accept(run, cook, orders[0], choice)
        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        try:
            runtime = runtime_from_sql_snapshot(
                run.pk, owner_id=owner, fencing_generation=generation,
            )
            due_at = run.simulation_time + run.meal_preparation_seconds
            command, _ = submit_run_command(
                run.pk, idempotency_key="single-slot-completion-refill",
                kind=RunCommand.Kind.ADVANCE,
            )
            self.assertEqual(claim_next_run_command(run.pk, owner, generation).pk,
                             command.pk)
            runtime.advance_to(due_at)
            with patch("world.v3.choices.next_choice_available", return_value=False):
                commit_preparation_boundary(
                    run.pk, runtime, due_at, owner_id=owner,
                    fencing_generation=generation, command_id=command.pk,
                    attended_order_ids=(orders[0].pk,),
                )
            orders[1].refresh_from_db()
            self.assertEqual(orders[1].status, V3RestaurantOrder.Status.PREPARING)
            self.assertEqual(orders[1].cook_id, cook.pk)
            self.assertEqual(orders[1].accepted_work_choice_id, choice.pk)
            self.assertEqual(orders[1].ordered_at, due_at)
            self.assertEqual(orders[1].preparation_due_at,
                             due_at + run.meal_preparation_seconds)
        finally:
            release_run_lease(run.pk, owner, generation)

    def test_reconciliation_releases_a_slot_only_after_sql_completion(self):
        run, cook, orders, choice = self._run_with_seated_orders(count=4)
        self._accept(run, cook, orders[0], choice)
        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        runtime = runtime_from_sql_snapshot(
            run.pk, owner_id=owner, fencing_generation=generation,
        )
        completed = V3RestaurantOrder.objects.get(pk=orders[0].pk)
        completed.status = V3RestaurantOrder.Status.READY
        completed.save(update_fields=["status"])

        sync_restaurant_slots(runtime, run)

        self.assertEqual(runtime.restaurant_slot_resources[cook.pk].count, 2)
        self.assertNotIn(completed.pk, runtime._restaurant_slot_requests)
        self.assertEqual(len(runtime._restaurant_slot_requests), 2)

    def test_runtime_rejects_sql_preparations_over_saved_capacity(self):
        run, cook, orders, _ = self._run_with_seated_orders(capacity=1, count=2)
        for order in orders:
            order.status = V3RestaurantOrder.Status.PREPARING
            order.cook = cook
            order.ordered_at = run.simulation_time
            order.preparation_due_at = run.simulation_time + 300
            order.save(update_fields=[
                "status", "cook", "ordered_at", "preparation_due_at",
            ])
        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)

        with self.assertRaisesRegex(ValueError, "exceed the saved cook slot capacity"):
            runtime_from_sql_snapshot(
                run.pk, owner_id=owner, fencing_generation=generation,
            )

    def test_saved_capacity_one_still_starts_only_the_accepted_order(self):
        run, cook, orders, choice = self._run_with_seated_orders(capacity=1)

        accept_kitchen_work(
            orders[0].pk, cook.pk, run.simulation_time, 300,
            choice.pk, StaffWorkCommitmentName.SHIFT_DUTY,
        )

        self.assertEqual(V3RestaurantOrder.objects.filter(
            run=run, cook=cook, status=V3RestaurantOrder.Status.PREPARING,
        ).count(), 1)

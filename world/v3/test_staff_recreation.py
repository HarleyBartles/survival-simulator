from decimal import Decimal
from uuid import uuid4

from django.test import TransactionTestCase

from world.models import (
    Evidence, Person, RunCommand, V3ChoiceRequest, V3CookReturnJourney,
    V3RecreationEpisode, V3RestaurantOrder, WorldEvent,
)
from world.run_runtime_commands import (
    acquire_run_lease, claim_next_run_command, submit_run_command,
)
from world.v3.choices import (
    apply_cook_choice, apply_guest_choice, freeze_cook_choice,
    freeze_staff_personal_choice, staff_personal_choice_due,
)
from world.v3.hotel import HotelSettings, HotelStart
from world.v3.persistence import create_run
from world.v3.recreation_pressure import profile_for
from world.v3.staff_recreation import staff_reading_places


class StaffRecreationTests(TransactionTestCase):
    def _run(self, *, version="20", at=68_400, seed=91_001):
        run = create_run(
            HotelStart("first_hotel", at, 1, 4, 1),
            HotelSettings(seed=seed), scenario_definition_version=version,
        )
        run.v3_housekeeping_obligations.update(
            status="completed", completed_at=run.simulation_time,
        )
        return run

    def _make_due(self, person):
        person.recreation = Decimal("0.450")
        person.hunger = Decimal("0")
        person.fatigue = Decimal("0")
        person.thirst = Decimal("0")
        person.save(update_fields=["recreation", "hunger", "fatigue", "thirst"])

    @staticmethod
    def _answer(choice, option_id):
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": option_id}}
        choice.save(update_fields=["status", "answer"])

    def test_definition_twenty_seeds_independent_staff_profiles_and_off_shift_reading_places(self):
        from world.v3.hunger import profile_for as hunger_profile_for
        from world.v3.sleep import profile_for as fatigue_profile_for
        from world.v3.thirst import profile_for as thirst_profile_for

        run = self._run()
        staff = list(run.people.filter(role=Person.Role.STAFF).order_by("code"))
        self.assertTrue(staff)
        schedules = {
            "hotel_manager": "day_manager", "deputy_manager": "day_head_chef",
            "head_chef": "day_head_chef", "receptionist": "day_receptionist",
            "housekeeper": "day_housekeeper", "cook": "day_cook_early",
        }
        for person in staff:
            person.staff_schedule_code = schedules[person.job_code]
            self.assertEqual(
                person.recreation_growth_per_hour,
                profile_for(run.seed, person.code, occurrence="initial-staff").growth_per_hour,
            )
            hunger = hunger_profile_for(run.seed, person.code, occurrence="initial-staff")
            fatigue = fatigue_profile_for(run.seed, person.code, occurrence="initial-staff")
            thirst = thirst_profile_for(run.seed, person.code, occurrence="initial-staff")
            self.assertEqual(person.hunger_growth_per_hour, hunger.growth_per_hour)
            self.assertEqual(person.hunger_tolerance, hunger.tolerance)
            self.assertEqual(person.fatigue_growth_per_hour, fatigue.growth_per_hour)
            self.assertEqual(person.fatigue_recovery_seconds, fatigue.recovery_seconds)
            self.assertEqual(person.thirst_growth_per_hour, thirst.growth_per_hour)
            self.assertEqual(person.thirst_tolerance, thirst.tolerance)
            self.assertEqual(person.thirst, thirst.initial_thirst)
            self._make_due(person)
            person.location = run.locations.get(code="lobby")
            person.save(update_fields=["location", "staff_schedule_code"])
            places = staff_reading_places(run, person, run.simulation_time)
            self.assertEqual(
                {place.code for place, _ in places}, {"staffroom", "lobby", "lounge"},
                f"{person.code}: schedule={person.staff_schedule_code}, pressure={person.recreation}, "
                f"facts={list(Evidence.objects.filter(owner=person).values_list('predicate', flat=True))}",
            )
        self.assertGreater(len({person.recreation_growth_per_hour for person in staff}), 1)
        manager = run.people.get(code="staff-manager")
        choice = freeze_staff_personal_choice(run.pk, manager.pk)
        recreation_intention = next(
            (option for option in choice.packet["options"]
             if option.get("kind") == "intention"
             and option.get("intention_code") == "recreation"),
        )
        reading_places = {
            action_id.removeprefix("reading:")
            for action_id in recreation_intention["feasible_action_ids"]
            if action_id.startswith("reading:")
        }
        self.assertEqual(reading_places, {"staffroom", "lobby", "lounge"},
                         repr(choice.packet["options"]))
        self.assertNotIn("guestroom-1", reading_places)

        old = self._run(version="19", seed=91_002)
        self.assertTrue(all(
            person.recreation_growth_per_hour is None
            for person in old.people.filter(role=Person.Role.STAFF)
        ))
        from world.scenarios.manifest import run_supports_first_hotel_staff_recreation
        self.assertFalse(run_supports_first_hotel_staff_recreation(old))

    def test_on_shift_reading_is_limited_to_the_three_role_specific_places(self):
        run = self._run(at=12 * 3600, seed=91_003)
        housekeeper = run.people.get(job_code="housekeeper")
        receptionist = run.people.filter(job_code="receptionist").order_by("code").first()
        cook = run.people.filter(job_code="cook").order_by("code").first()
        for person, location in (
            (housekeeper, "staffroom"), (receptionist, "lobby"), (cook, "staffroom"),
        ):
            self._make_due(person)
            person.location = run.locations.get(code=location)
            person.save(update_fields=["location"])
            self.assertEqual(
                {place.code for place, _ in staff_reading_places(run, person, run.simulation_time)},
                {location},
            )
        for person in run.people.filter(job_code__in=("hotel_manager", "deputy_manager", "head_chef")):
            person.staff_schedule_code = (
                "day_manager" if person.job_code == "hotel_manager" else "day_head_chef"
            )
            person.save(update_fields=["staff_schedule_code"])
            self._make_due(person)
            self.assertEqual(staff_reading_places(run, person, run.simulation_time), [])

    def test_break_reading_uses_only_the_existing_staffroom_break_option(self):
        run = self._run(at=13 * 3600 + 1800, seed=91_009)
        for staff in run.people.filter(role=Person.Role.STAFF):
            staff.staff_schedule_code = "day_manager"
            staff.location = run.locations.get(code="lobby")
            self._make_due(staff)
            staff.save(update_fields=["location", "staff_schedule_code"])
            self.assertEqual(
                {place.code for place, _ in staff_reading_places(
                    run, staff, run.simulation_time,
                )},
                {"staffroom"},
                f"{staff.code} should get only the existing break's staffroom option",
            )

    def test_off_shift_staff_reading_settles_at_its_saved_deadline_once(self):
        from world.v3.persistence import commit_preparation_boundary, runtime_from_sql_snapshot
        from world.v3.recreation_pressure import grow_recreation

        run = self._run(seed=91_011)
        Evidence.objects.filter(run=run, predicate="meal_service_schedule").delete()
        staff = run.people.get(code="staff-manager")
        staff.staff_schedule_code = "day_manager"
        staff.location = run.locations.get(code="lobby")
        self._make_due(staff)
        staff.save(update_fields=["location", "staff_schedule_code"])
        run.people.exclude(pk=staff.pk).update(
            hunger=Decimal("0"), fatigue=Decimal("0"), thirst=Decimal("0"),
            recreation=Decimal("0"), recreation_growth_per_hour=None,
        )

        choice = freeze_staff_personal_choice(run.pk, staff.pk)
        if not any(item["id"] == "reading:lobby" for item in choice.packet["options"]):
            recreation_intent = next(
                (item for item in choice.packet["options"]
                 if item.get("kind") == "intention"
                 and item.get("intention_code") == "recreation"),
            )
            self._answer(choice, recreation_intent["id"])
            apply_guest_choice(choice.pk)
            choice = freeze_staff_personal_choice(run.pk, staff.pk)
        self.assertIn("reading:lobby", {item["id"] for item in choice.packet["options"]})
        self._answer(choice, "reading:lobby")
        apply_guest_choice(choice.pk)
        episode = V3RecreationEpisode.objects.get(person=staff)
        self.assertEqual(episode.status, V3RecreationEpisode.Status.READING)
        from world.v3.choices import next_choice_available
        self.assertFalse(next_choice_available(run))
        expected_recreation, _ = grow_recreation(
            Decimal("0.450"), 0, staff.recreation_growth_per_hour, 1200,
        )

        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        runtime = runtime_from_sql_snapshot(
            run.pk, owner_id=owner, fencing_generation=generation,
        )
        command, _ = submit_run_command(
            run.pk, idempotency_key="staff-reading-saved-deadline",
            kind=RunCommand.Kind.ADVANCE,
        )
        self.assertEqual(claim_next_run_command(run.pk, owner, generation).pk, command.pk)
        due_at = episode.activity_due_at
        runtime.advance_to(due_at)
        commit_preparation_boundary(
            run.pk, runtime, due_at, owner_id=owner,
            fencing_generation=generation, command_id=command.pk,
        )
        episode.refresh_from_db()
        staff.refresh_from_db()
        self.assertEqual(episode.status, V3RecreationEpisode.Status.COMPLETE)
        self.assertEqual(episode.completed_at, due_at)
        self.assertEqual(staff.recreation, max(Decimal("0"), expected_recreation - Decimal("0.2")))
        self.assertEqual(WorldEvent.objects.filter(
            run=run, person=staff, kind="v3.staff.recreation_completed",
            payload__episode_id=episode.pk,
        ).count(), 1)

    def test_staff_threshold_timer_is_rebuilt_and_committed_once(self):
        from world.v3.persistence import commit_preparation_boundary, runtime_from_sql_snapshot

        run = self._run(seed=91_005)
        Evidence.objects.filter(run=run, predicate="meal_service_schedule").delete()
        for person in run.people.all():
            person.hunger = person.fatigue = person.thirst = Decimal("0")
            person.recreation = Decimal("0")
            person.save(update_fields=["hunger", "fatigue", "thirst", "recreation"])
        staff = run.people.get(code="staff-manager")
        staff.recreation = Decimal("0.449")
        staff.recreation_growth_per_hour = Decimal("0.05000")
        staff.recreation_growth_remainder = 0
        staff.save(update_fields=[
            "recreation", "recreation_growth_per_hour", "recreation_growth_remainder",
        ])

        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        runtime = runtime_from_sql_snapshot(
            run.pk, owner_id=owner, fencing_generation=generation,
        )
        self.assertEqual(runtime.next_person_recreation_due_at, run.simulation_time + 72)
        runtime = runtime_from_sql_snapshot(
            run.pk, owner_id=owner, fencing_generation=generation,
        )
        due_at = run.simulation_time + 72
        command, _ = submit_run_command(
            run.pk, idempotency_key="staff-recreation-threshold-recovery",
            kind=RunCommand.Kind.ADVANCE,
        )
        self.assertEqual(claim_next_run_command(run.pk, owner, generation).pk, command.pk)
        runtime.advance_to(due_at)
        commit_preparation_boundary(
            run.pk, runtime, due_at, owner_id=owner,
            fencing_generation=generation, command_id=command.pk,
        )
        staff.refresh_from_db()
        self.assertEqual(staff.recreation, Decimal("0.4500000000"))
        self.assertEqual(WorldEvent.objects.filter(
            run=run, person=staff, kind="v3.staff.recreation_pressure_reached",
        ).count(), 1)

    def test_accepted_cook_work_interrupts_reading_and_worker_rebuild_settles_return_once(self):
        run = self._run(seed=91_004)
        Evidence.objects.filter(run=run, predicate="meal_service_schedule").delete()
        guest = run.people.get(role=Person.Role.GUEST)
        guest.location = run.locations.get(code="restaurant")
        guest.hunger = guest.fatigue = guest.thirst = Decimal("0")
        guest.save(update_fields=["location", "hunger", "fatigue", "thirst"])
        order = V3RestaurantOrder.objects.create(
            run=run, person=guest, arrival_order=1, arrived_at=run.simulation_time,
            patience_deadline=run.simulation_time + 3600,
            status=V3RestaurantOrder.Status.SEATED,
        )
        cook = run.people.filter(job_code="cook").order_by("code").first()
        cook.staff_schedule_code = "day_cook_early"
        cook.location = run.locations.get(code="staffroom")
        cook.save(update_fields=["location", "staff_schedule_code"])
        self._make_due(cook)
        self.assertIn("staffroom", {
            place.code for place, _ in staff_reading_places(run, cook, run.simulation_time)
        }, f"{cook.code} {cook.staff_schedule_code} {cook.location.code}")

        intent_choice = freeze_staff_personal_choice(run.pk, cook.pk)
        self.assertTrue(staff_personal_choice_due(cook, run.simulation_time))
        self.assertTrue(any(item["id"] == "intention:recreation"
                            for item in intent_choice.packet["options"]))
        self._answer(intent_choice, "intention:recreation")
        apply_guest_choice(intent_choice.pk)
        personal = freeze_staff_personal_choice(run.pk, cook.pk)
        self.assertTrue(any(item["id"] == "reading:staffroom"
                            for item in personal.packet["options"]),
                        repr(personal.packet["options"]))
        self._answer(personal, "reading:staffroom")
        apply_guest_choice(personal.pk)
        episode = V3RecreationEpisode.objects.get(person=cook)
        self.assertEqual(episode.status, V3RecreationEpisode.Status.READING)

        work = freeze_cook_choice(run.pk, cook.pk)
        option = next(item for item in work.packet["options"]
                      if item["task_id"] == f"v3-order:{order.pk}"
                      and item["action"] == "accept")
        self.assertEqual(option["interrupts_activity"]["activity_id"], f"v3-recreation:{episode.pk}")
        self._answer(work, option["id"])
        _, _, accepted = apply_cook_choice(work.pk)
        episode.refresh_from_db()
        journey = V3CookReturnJourney.objects.get(order=order)
        self.assertEqual(episode.status, V3RecreationEpisode.Status.INTERRUPTED)
        self.assertFalse(staff_personal_choice_due(cook, run.simulation_time))
        self.assertEqual(accepted["cook_return_journey_id"], journey.pk)
        self.assertGreater(journey.arrival_due_at, run.simulation_time)
        self.assertEqual(order.status, V3RestaurantOrder.Status.SEATED)
        self.assertFalse(WorldEvent.objects.filter(
            run=run, person=cook, kind="v3.staff.recreation_completed",
        ).exists())
        from world.v3.projections import serialize_run
        projected = next(person for person in serialize_run(run)["people"]
                         if person["id"] == cook.code)
        self.assertEqual(projected["work_journey"]["id"], journey.pk)
        from world.history.person_history import _person_event_records
        event_kinds = set(_person_event_records(
            run_id=run.pk, person_code=cook.code, person_id=cook.pk,
        ).values_list("kind", flat=True))
        self.assertIn("v3.staff.recreation_interrupted", event_kinds)

        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        from world.v3.persistence import runtime_from_sql_snapshot
        runtime = runtime_from_sql_snapshot(
            run.pk, owner_id=owner, fencing_generation=generation,
        )
        command, _ = submit_run_command(
            run.pk, idempotency_key="staff-cook-return-recovery",
            kind=RunCommand.Kind.ADVANCE,
        )
        self.assertEqual(claim_next_run_command(run.pk, owner, generation).pk, command.pk)
        from world.v3.worker import advance_one
        run.refresh_from_db()
        runtime, result = advance_one(
            run, runtime=runtime, owner_id=owner,
            fencing_generation=generation, command_id=command.pk,
        )
        journey.refresh_from_db()
        order.refresh_from_db()
        cook.refresh_from_db()
        self.assertEqual(result["simulation_time"], journey.terminal_at)
        self.assertEqual(journey.status, V3CookReturnJourney.Status.COMPLETE, journey.failure_code)
        self.assertEqual(order.status, V3RestaurantOrder.Status.PREPARING)
        self.assertEqual(cook.location.code, "kitchen")
        self.assertEqual(cook.recreation, Decimal("0.4500000000"))
        self.assertEqual(
            WorldEvent.objects.filter(
                run=run, kind="v3.kitchen.cook_return_completed",
                payload__return_journey_id=journey.pk,
            ).count(), 1,
        )

    def test_on_shift_cook_can_accept_new_demand_during_reading_and_returns_before_prep(self):
        run = self._run(at=12 * 3600, seed=91_008)
        Evidence.objects.filter(run=run, predicate="meal_service_schedule").delete()
        cook = run.people.filter(job_code="cook").order_by("code").first()
        cook.staff_schedule_code = "day_cook_early"
        cook.location = run.locations.get(code="staffroom")
        self._make_due(cook)
        cook.save(update_fields=["location", "staff_schedule_code"])

        reading = freeze_staff_personal_choice(run.pk, cook.pk)
        self.assertIn("reading:staffroom",
                      {item["id"] for item in reading.packet["options"]})
        self._answer(reading, "reading:staffroom")
        apply_guest_choice(reading.pk)
        episode = V3RecreationEpisode.objects.get(person=cook)
        self.assertEqual(episode.status, V3RecreationEpisode.Status.READING)

        guest = run.people.get(role=Person.Role.GUEST)
        guest.location = run.locations.get(code="restaurant")
        guest.save(update_fields=["location"])
        order = V3RestaurantOrder.objects.create(
            run=run, person=guest, arrival_order=1, arrived_at=run.simulation_time,
            patience_deadline=run.simulation_time + 3600,
            status=V3RestaurantOrder.Status.SEATED,
        )
        work = freeze_cook_choice(run.pk, cook.pk)
        option = next(item for item in work.packet["options"]
                      if item["task_id"] == f"v3-order:{order.pk}"
                      and item["action"] == "accept")
        self.assertEqual(option["interrupts_activity"]["activity_id"],
                         f"v3-recreation:{episode.pk}")
        self._answer(work, option["id"])
        _, _, accepted = apply_cook_choice(work.pk)
        episode.refresh_from_db()
        journey = V3CookReturnJourney.objects.get(order=order)
        self.assertEqual(episode.status, V3RecreationEpisode.Status.INTERRUPTED)
        self.assertEqual(accepted["cook_return_journey_id"], journey.pk)
        self.assertGreater(journey.arrival_due_at, run.simulation_time)
        self.assertEqual(order.status, V3RestaurantOrder.Status.SEATED)

        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        from world.v3.persistence import runtime_from_sql_snapshot
        runtime = runtime_from_sql_snapshot(
            run.pk, owner_id=owner, fencing_generation=generation,
        )
        command, _ = submit_run_command(
            run.pk, idempotency_key="on-shift-cook-return-recovery",
            kind=RunCommand.Kind.ADVANCE,
        )
        self.assertEqual(claim_next_run_command(run.pk, owner, generation).pk, command.pk)
        from world.v3.worker import advance_one
        run.refresh_from_db()
        _, result = advance_one(
            run, runtime=runtime, owner_id=owner,
            fencing_generation=generation, command_id=command.pk,
        )
        journey.refresh_from_db()
        order.refresh_from_db()
        self.assertEqual(result["simulation_time"], journey.terminal_at)
        self.assertEqual(journey.status, V3CookReturnJourney.Status.COMPLETE)
        self.assertEqual(order.status, V3RestaurantOrder.Status.PREPARING)

    def test_manager_decline_preserves_reading_and_acceptance_interrupts_it_for_remote_cook(self):
        from world.v3.choices import (
            apply_manager_work_choice, apply_staff_work_offer_response,
            freeze_manager_work_choice, freeze_staff_work_offer_response,
        )

        run = self._run(at=12 * 3600, seed=91_006)
        Evidence.objects.filter(run=run, predicate="meal_service_schedule").delete()
        for person in run.people.all():
            person.hunger = person.fatigue = person.thirst = Decimal("0")
            person.recreation = Decimal("0")
            person.save(update_fields=["hunger", "fatigue", "thirst", "recreation"])
        manager = run.people.get(code="staff-manager")
        cook = run.people.filter(job_code="cook").order_by("code").first()
        cook.staff_schedule_code = "overnight_cook_early"
        cook.location = run.locations.get(code="lobby")
        self._make_due(cook)
        cook.save(update_fields=["staff_schedule_code", "location"])
        guest = run.people.get(role=Person.Role.GUEST)
        guest.location = run.locations.get(code="restaurant")
        guest.save(update_fields=["location"])
        orders = [V3RestaurantOrder.objects.create(
            run=run, person=guest, arrival_order=index, arrived_at=run.simulation_time,
            patience_deadline=run.simulation_time + 3600,
            status=V3RestaurantOrder.Status.SEATED,
        ) for index in (1, 2, 3)]

        intent_choice = freeze_staff_personal_choice(run.pk, cook.pk)
        self._answer(intent_choice, "intention:recreation")
        apply_guest_choice(intent_choice.pk)
        personal = freeze_staff_personal_choice(run.pk, cook.pk)
        self._answer(personal, "reading:lobby")
        apply_guest_choice(personal.pk)
        episode = V3RecreationEpisode.objects.get(person=cook)

        manager_choice = freeze_manager_work_choice(run.pk, manager.pk)
        offer_option = next(option for option in manager_choice.packet["options"]
                            if option["task_id"] == f"v3-order:{orders[0].pk}"
                            and option["target_person_id"] == cook.code)
        self._answer(manager_choice, offer_option["id"])
        _, declined_offer, _ = apply_manager_work_choice(manager_choice.pk)
        response = freeze_staff_work_offer_response(run.pk, declined_offer.pk)
        decline = next(option for option in response.packet["options"]
                       if option["action"] == "decline")
        self._answer(response, decline["id"])
        _, declined_offer, _ = apply_staff_work_offer_response(response.pk)
        episode.refresh_from_db()
        self.assertEqual(declined_offer.status, "declined")
        self.assertEqual(episode.status, V3RecreationEpisode.Status.READING)
        self.assertEqual(orders[0].status, V3RestaurantOrder.Status.SEATED)

        next_manager_choice = freeze_manager_work_choice(run.pk, manager.pk)
        offer_option = next(option for option in next_manager_choice.packet["options"]
                            if option["task_id"] == f"v3-order:{orders[1].pk}"
                            and option["target_person_id"] == cook.code)
        self._answer(next_manager_choice, offer_option["id"])
        _, offer, _ = apply_manager_work_choice(next_manager_choice.pk)
        response = freeze_staff_work_offer_response(run.pk, offer.pk)
        accept = next(option for option in response.packet["options"]
                      if option["action"] == "accept")
        self.assertEqual(accept["interrupts_activity"]["activity_id"],
                         f"v3-recreation:{episode.pk}")
        orders[1].status = V3RestaurantOrder.Status.BURNED
        orders[1].save(update_fields=["status"])
        self._answer(response, accept["id"])
        _, stale_offer, _ = apply_staff_work_offer_response(response.pk)
        episode.refresh_from_db()
        self.assertEqual(stale_offer.status, "unavailable")
        self.assertEqual(episode.status, V3RecreationEpisode.Status.READING)

        next_manager_choice = freeze_manager_work_choice(run.pk, manager.pk)
        offer_option = next(option for option in next_manager_choice.packet["options"]
                            if option["task_id"] == f"v3-order:{orders[2].pk}"
                            and option["target_person_id"] == cook.code)
        self._answer(next_manager_choice, offer_option["id"])
        _, offer, _ = apply_manager_work_choice(next_manager_choice.pk)
        response = freeze_staff_work_offer_response(run.pk, offer.pk)
        accept = next(option for option in response.packet["options"]
                      if option["action"] == "accept")
        self.assertEqual(accept["interrupts_activity"]["activity_id"],
                         f"v3-recreation:{episode.pk}")
        self._answer(response, accept["id"])
        _, accepted_offer, _ = apply_staff_work_offer_response(response.pk)
        episode.refresh_from_db()
        journey = V3CookReturnJourney.objects.get(order=orders[2])
        self.assertEqual(accepted_offer.status, "accepted")
        self.assertEqual(episode.status, V3RecreationEpisode.Status.INTERRUPTED)
        self.assertEqual(journey.status, V3CookReturnJourney.Status.TRAVELLING)
        self.assertEqual(orders[2].status, V3RestaurantOrder.Status.SEATED)

    def test_changed_return_route_preserves_demand_for_a_later_cook_choice(self):
        from world.v3.choices import cook_work_orders
        from world.v3.restaurant import settle_cook_return_journey
        from world.codex import StaffWorkCommitmentName

        run = self._run(seed=91_007)
        guest = run.people.get(role=Person.Role.GUEST)
        guest.location = run.locations.get(code="restaurant")
        guest.save(update_fields=["location"])
        order = V3RestaurantOrder.objects.create(
            run=run, person=guest, arrival_order=1, arrived_at=run.simulation_time,
            patience_deadline=run.simulation_time + 3600,
            status=V3RestaurantOrder.Status.SEATED,
        )
        cook = run.people.filter(job_code="cook").order_by("code").first()
        cook.staff_schedule_code = "day_cook_early"
        cook.location = run.locations.get(code="staffroom")
        cook.save(update_fields=["staff_schedule_code", "location"])

        choice = freeze_cook_choice(run.pk, cook.pk)
        option = next(item for item in choice.packet["options"]
                      if item["task_id"] == f"v3-order:{order.pk}"
                      and item["action"] == "accept")
        self._answer(choice, option["id"])
        apply_cook_choice(choice.pk)
        journey = V3CookReturnJourney.objects.get(order=order)
        run.connections.filter(
            origin__code="staffroom", destination__code="kitchen",
        ).update(is_locked=True)

        journey = settle_cook_return_journey(run, journey.pk, journey.arrival_due_at)
        order.refresh_from_db()
        cook.refresh_from_db()
        self.assertEqual(journey.status, V3CookReturnJourney.Status.UNAVAILABLE)
        self.assertEqual(journey.failure_code, "route_changed")
        self.assertEqual(order.status, V3RestaurantOrder.Status.SEATED)
        self.assertEqual(cook.location.code, "staffroom")
        self.assertIn(order, cook_work_orders(run, cook, StaffWorkCommitmentName.VOLUNTARY))

    def test_cook_return_does_not_report_demand_available_after_diner_leaves(self):
        from world.v3.choices import cook_work_orders, freeze_cook_choice
        from world.v3.restaurant import settle_cook_return_journey
        from world.codex import StaffWorkCommitmentName

        run = self._run(seed=91_010)
        guest = run.people.get(role=Person.Role.GUEST)
        guest.location = run.locations.get(code="restaurant")
        guest.save(update_fields=["location"])
        order = V3RestaurantOrder.objects.create(
            run=run, person=guest, arrival_order=1, arrived_at=run.simulation_time,
            patience_deadline=run.simulation_time + 3600,
            status=V3RestaurantOrder.Status.SEATED,
        )
        cook = run.people.filter(job_code="cook").order_by("code").first()
        cook.staff_schedule_code = "day_cook_early"
        cook.location = run.locations.get(code="staffroom")
        cook.save(update_fields=["location", "staff_schedule_code"])
        choice = freeze_cook_choice(run.pk, cook.pk)
        option = next(item for item in choice.packet["options"]
                      if item["task_id"] == f"v3-order:{order.pk}"
                      and item["action"] == "accept")
        self._answer(choice, option["id"])
        apply_cook_choice(choice.pk)
        journey = V3CookReturnJourney.objects.get(order=order)

        guest.location = run.locations.get(code="lobby")
        guest.save(update_fields=["location"])
        journey = settle_cook_return_journey(run, journey.pk, journey.arrival_due_at)

        self.assertEqual(journey.failure_code, "demand_gone")
        self.assertNotIn(order, cook_work_orders(run, cook, StaffWorkCommitmentName.VOLUNTARY))
        event = WorldEvent.objects.get(
            run=run, kind="v3.kitchen.cook_return_unavailable",
            payload__return_journey_id=journey.pk,
        )
        self.assertFalse(event.payload["task_available"])

    def test_cook_is_not_offered_the_order_for_their_own_seated_meal(self):
        from world.codex import StaffWorkCommitmentName
        from world.v3.choices import cook_work_orders, freeze_cook_choice

        run = self._run(version="21", seed=91_014)
        cook, other_cook = list(run.people.filter(job_code="cook").order_by("code")[:2])
        cook.location = run.locations.get(code="restaurant")
        cook.staff_schedule_code = "day_cook_early"
        cook.save(update_fields=["location", "staff_schedule_code"])
        other_cook.staff_schedule_code = "day_cook_late"
        other_cook.save(update_fields=["staff_schedule_code"])
        order = V3RestaurantOrder.objects.create(
            run=run, person=cook, arrival_order=1, arrived_at=run.simulation_time,
            patience_deadline=run.simulation_time + 3600,
            status=V3RestaurantOrder.Status.SEATED,
        )

        self.assertNotIn(
            order, cook_work_orders(run, cook, StaffWorkCommitmentName.VOLUNTARY),
        )
        self.assertIn(
            order, cook_work_orders(run, other_cook, StaffWorkCommitmentName.VOLUNTARY),
        )

    def test_own_diner_return_reconciles_departed_order_instead_of_preparing_it(self):
        from world.models import V3ChoiceRequest
        from world.v3.restaurant import settle_cook_return_journey, shortest_route

        run = self._run(at=7 * 3600, seed=91_015)
        cook = run.people.filter(job_code="cook").order_by("code").first()
        cook.location = run.locations.get(code="restaurant")
        cook.staff_schedule_code = "overnight_cook_early"
        cook.save(update_fields=["location", "staff_schedule_code"])
        order = V3RestaurantOrder.objects.create(
            run=run, person=cook, arrival_order=1, arrived_at=run.simulation_time,
            patience_deadline=run.simulation_time + 3600,
            status=V3RestaurantOrder.Status.SEATED,
            table=run.restaurant_tables.first(),
        )
        choice = V3ChoiceRequest.objects.create(
            run=run, person=cook, source_revision=run.revision,
            packet={"request_id": "preexisting-self-order-choice", "options": []},
        )
        route, seconds = shortest_route(
            run, cook.location_id, run.locations.get(code="kitchen").pk,
        )
        journey = V3CookReturnJourney.objects.create(
            run=run, order=order, cook=cook, active_cook=cook, active_order=order,
            choice=choice, commitment="voluntary", status=V3CookReturnJourney.Status.TRAVELLING,
            route=route, started_at=run.simulation_time,
            arrival_due_at=run.simulation_time + seconds,
        )

        settled = settle_cook_return_journey(run, journey.pk, journey.arrival_due_at)

        order.refresh_from_db()
        self.assertEqual(settled.failure_code, "demand_gone")
        self.assertEqual(order.status, V3RestaurantOrder.Status.LEFT)
        self.assertIsNone(order.table_id)
        self.assertEqual(order.meal_outcome, "diner_left")
        event = WorldEvent.objects.get(
            run=run, kind="v3.kitchen.cook_return_unavailable",
            payload__return_journey_id=journey.pk,
        )
        self.assertFalse(event.payload["task_available"])

    def test_cook_role_change_during_return_ends_journey_without_losing_live_demand(self):
        from world.v3.choices import freeze_cook_choice
        from world.v3.restaurant import settle_cook_return_journey

        run = self._run(seed=91_012)
        guest = run.people.get(role=Person.Role.GUEST)
        guest.location = run.locations.get(code="restaurant")
        guest.save(update_fields=["location"])
        order = V3RestaurantOrder.objects.create(
            run=run, person=guest, arrival_order=1, arrived_at=run.simulation_time,
            patience_deadline=run.simulation_time + 3600,
            status=V3RestaurantOrder.Status.SEATED,
        )
        cook = run.people.filter(job_code="cook").order_by("code").first()
        cook.staff_schedule_code = "day_cook_early"
        cook.location = run.locations.get(code="staffroom")
        cook.save(update_fields=["location", "staff_schedule_code"])
        choice = freeze_cook_choice(run.pk, cook.pk)
        option = next(item for item in choice.packet["options"]
                      if item["task_id"] == f"v3-order:{order.pk}"
                      and item["action"] == "accept")
        self._answer(choice, option["id"])
        apply_cook_choice(choice.pk)
        journey = V3CookReturnJourney.objects.get(order=order)

        cook.job_code = "head_chef"
        cook.save(update_fields=["job_code"])
        journey = settle_cook_return_journey(run, journey.pk, journey.arrival_due_at)
        order.refresh_from_db()
        self.assertEqual(journey.status, V3CookReturnJourney.Status.UNAVAILABLE)
        self.assertEqual(journey.failure_code, "commitment_unavailable")
        self.assertEqual(order.status, V3RestaurantOrder.Status.SEATED)
        self.assertFalse(WorldEvent.objects.filter(
            run=run, kind="v3.kitchen.preparation_started",
            payload__order_id=order.pk,
        ).exists())
        event = WorldEvent.objects.get(
            run=run, kind="v3.kitchen.cook_return_unavailable",
            payload__return_journey_id=journey.pk,
        )
        self.assertTrue(event.payload["task_available"])

from django.test import TestCase
from types import SimpleNamespace
from unittest.mock import patch

from world.decision import DecisionError
from world.models import Evidence, Person, V3ChoiceRequest, V3RestaurantOrder
from world.v3.hotel import HotelSettings, HotelStart
from world.v3.persistence import create_run


class StaffPreHungerMealOpportunityTests(TestCase):
    def test_definition_seventeen_seeds_saved_meal_hours_to_every_staff_owner(self):
        run = create_run(
            HotelStart("first_hotel", 12 * 3600, 1, 4, 1),
            HotelSettings(seed=2026123017), scenario_definition_version="17",
        )

        self.assertEqual(run.scenario_manifest["definition_version"], "17")
        self.assertEqual(run.bootstrap_ruleset, "v3.declared_hotel.v15")
        staff_ids = set(run.people.filter(role=Person.Role.STAFF).values_list("pk", flat=True))
        schedule_facts = list(Evidence.objects.filter(
            run=run, predicate="meal_service_schedule",
        ).values_list("owner_id", "value", "source"))

        self.assertEqual({owner_id for owner_id, _, _ in schedule_facts} & staff_ids, staff_ids)
        self.assertTrue(all(
            value == run.v3_configuration["effective_settings"]["meal_service_windows"]
            for owner_id, value, _ in schedule_facts if owner_id in staff_ids
        ))
        self.assertEqual({source for owner_id, _, source in schedule_facts if owner_id in staff_ids}, {
            "first_hotel_definition_v17",
        })
        manager = run.people.get(code="staff-manager")
        another_staff = run.people.filter(role=Person.Role.STAFF).exclude(pk=manager.pk).first()
        Evidence.objects.filter(
            run=run, owner=another_staff, predicate="meal_service_schedule",
        ).update(value={"breakfast": {"start_seconds": 1, "end_seconds": 2}})
        run.simulation_time = 13 * 3600
        run.save(update_fields=["simulation_time"])
        run.people.update(hunger=0, fatigue=0, thirst=0)
        from world.v3.choices import freeze_staff_personal_choice
        packet = freeze_staff_personal_choice(run.pk, manager.pk).packet
        manager_schedule = next(
            item["value"] for item in packet["known_evidence"]
            if item["predicate"] == "meal_service_schedule"
        )
        self.assertEqual(manager_schedule, run.v3_configuration["effective_settings"]["meal_service_windows"])

    def test_definition_sixteen_keeps_schedule_knowledge_limited_to_receptionists(self):
        run = create_run(
            HotelStart("first_hotel", 12 * 3600, 1, 4, 1),
            HotelSettings(seed=2026123016), scenario_definition_version="16",
        )
        staff_ids = set(run.people.filter(role=Person.Role.STAFF).values_list("pk", flat=True))
        receptionist_ids = set(run.people.filter(
            role=Person.Role.STAFF, job_code="receptionist",
        ).values_list("pk", flat=True))
        schedule_owner_ids = set(Evidence.objects.filter(
            run=run, predicate="meal_service_schedule", owner__role=Person.Role.STAFF,
        ).values_list("owner_id", flat=True))

        self.assertEqual(schedule_owner_ids, receptionist_ids)
        self.assertTrue(receptionist_ids < staff_ids)
        run.simulation_time = 13 * 3600
        run.save(update_fields=["simulation_time"])
        run.people.update(hunger=0, fatigue=0, thirst=0)
        manager = run.people.get(code="staff-manager")
        from world.v3.choices import staff_personal_choice_due
        self.assertFalse(staff_personal_choice_due(manager, run.simulation_time))

    def test_break_choice_can_include_a_voluntary_meal_before_hunger_is_due(self):
        from world.codex import DecisionPacket, MealWindowName
        from world.v3.choices import (
            freeze_staff_personal_choice, staff_personal_choice_due,
        )

        run = create_run(
            HotelStart("first_hotel", 12 * 3600, 1, 4, 1),
            HotelSettings(seed=2026123020), scenario_definition_version="17",
        )
        run.people.update(hunger=0, fatigue=0, thirst=0)
        run.simulation_time = 13 * 3600
        run.save(update_fields=["simulation_time"])
        manager = run.people.get(code="staff-manager")

        self.assertLess(manager.hunger, manager.hunger_tolerance)
        self.assertTrue(staff_personal_choice_due(manager, run.simulation_time))
        choice = freeze_staff_personal_choice(run.pk, manager.pk)
        packet = DecisionPacket.model_validate(choice.packet)
        options = {option.id: option for option in packet.options}

        self.assertEqual(options["meal:standard"].service_window, MealWindowName.LUNCH)
        self.assertEqual(options["meal:pass:lunch"].service_window, MealWindowName.LUNCH)
        self.assertEqual(packet.meal_service_windows[MealWindowName.LUNCH].start_seconds, 12 * 3600)
        self.assertIn("meal_service_schedule", {
            item.predicate for item in packet.known_evidence
        })
        invalid = dict(choice.packet)
        invalid["options"] = [
            ({**option, "service_window": "dinner"}
             if option.get("id") == "meal:standard" else option)
            for option in invalid["options"]
        ]
        with self.assertRaisesRegex(ValueError, "meal opportunity requires"):
            DecisionPacket.model_validate(invalid)

    def test_meal_window_duty_boundaries_trigger_only_when_person_is_eligible(self):
        from world.v3.choices import (
            next_staff_meal_opportunity_boundary, staff_personal_choice_due,
        )

        run = create_run(
            HotelStart("first_hotel", 17 * 3600 + 59 * 60, 1, 4, 1),
            HotelSettings(seed=2026123021), scenario_definition_version="17",
        )
        manager = run.people.get(code="staff-manager")
        run.people.update(hunger=0, fatigue=0, thirst=0)

        self.assertEqual(next_staff_meal_opportunity_boundary(run), 18 * 3600)
        run.simulation_time = 18 * 3600
        run.save(update_fields=["simulation_time"])
        manager.refresh_from_db()
        self.assertTrue(manager.hunger < manager.hunger_tolerance)
        self.assertTrue(staff_personal_choice_due(manager, run.simulation_time))

        run.simulation_time = 12 * 3600
        run.save(update_fields=["simulation_time"])
        manager.refresh_from_db()
        self.assertFalse(staff_personal_choice_due(manager, run.simulation_time))
        run.simulation_time = 14 * 3600
        run.save(update_fields=["simulation_time"])
        manager.refresh_from_db()
        self.assertFalse(staff_personal_choice_due(manager, run.simulation_time))

    def test_worker_advances_to_the_off_shift_opportunity_boundary(self):
        from world.v3.worker import advance_one

        run = create_run(
            HotelStart("first_hotel", 17 * 3600 + 59 * 60, 1, 4, 1),
            HotelSettings(seed=2026123027), scenario_definition_version="17",
        )
        run.people.update(hunger=0, fatigue=0, thirst=0, recreation=0)
        runtime = SimpleNamespace(
            invalidated=False,
            identity=SimpleNamespace(
                revision=run.revision,
                decision_state_version=run.decision_state_version,
            ),
            env=SimpleNamespace(now=run.simulation_time),
            next_person_hunger_due_at=None, next_meal_service_wait_due_at=None,
            next_person_fatigue_due_at=None, next_person_thirst_due_at=None,
            next_person_recreation_due_at=None,
            next_water_journey_due_at=None, next_sleep_due_at=None,
        )
        runtime.advance_to = lambda at: setattr(runtime.env, "now", at)

        with (patch("world.v3.worker.next_choice_available", return_value=False),
              patch("world.v3.worker.commit_preparation_boundary",
                    return_value={"simulation_time": 18 * 3600}) as commit):
            _, result = advance_one(
                run, runtime=runtime, owner_id="owner", fencing_generation=1,
                command_id=1,
            )

        self.assertEqual(result["simulation_time"], 18 * 3600)
        self.assertEqual(commit.call_args.args[2], 18 * 3600)

    def test_pass_is_durable_and_suppresses_repeat_after_sql_reconstruction(self):
        from world.v3.choices import apply_guest_choice, freeze_staff_personal_choice

        run = create_run(
            HotelStart("first_hotel", 13 * 3600, 1, 4, 1),
            HotelSettings(seed=2026123022), scenario_definition_version="17",
        )
        run.people.update(hunger=0, fatigue=0, thirst=0)
        manager = run.people.get(code="staff-manager")
        choice = freeze_staff_personal_choice(run.pk, manager.pk)
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": "meal:pass:lunch", "provider": "scripted"}}
        choice.save(update_fields=["status", "answer"])

        applied, order, _ = apply_guest_choice(choice.pk)

        self.assertEqual(applied.status, V3ChoiceRequest.Status.APPLIED)
        self.assertIsNone(order)
        self.assertTrue(run.events.filter(
            kind="v3.restaurant.meal_opportunity_passed", person=manager,
        ).exists())
        manager.refresh_from_db()
        from world.v3.choices import staff_personal_choice_due
        self.assertFalse(staff_personal_choice_due(manager, run.simulation_time))

    def test_choosing_a_different_personal_option_counts_as_considering_the_window(self):
        from world.v3.choices import (
            _staff_meal_opportunity_available, apply_guest_choice,
            freeze_staff_personal_choice,
        )

        run = create_run(
            HotelStart("first_hotel", 13 * 3600, 1, 4, 1),
            HotelSettings(seed=2026123024), scenario_definition_version="17",
        )
        run.people.update(hunger=0, thirst=0, fatigue=0)
        manager = run.people.get(code="staff-manager")
        manager.thirst = 0.6
        manager.save(update_fields=["thirst"])
        choice = freeze_staff_personal_choice(run.pk, manager.pk)
        self.assertIn("intention:quench_thirst", {
            option["id"] for option in choice.packet["options"]
        })
        self.assertEqual(
            choice.packet["meal_service_windows"]["lunch"]["start_seconds"], 12 * 3600,
        )
        self.assertIn("meal_service_schedule", {
            item["predicate"] for item in choice.packet["known_evidence"]
        })
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": "intention:quench_thirst", "provider": "scripted"}}
        choice.save(update_fields=["status", "answer"])

        apply_guest_choice(choice.pk)

        manager.refresh_from_db()
        self.assertFalse(_staff_meal_opportunity_available(run, manager))

    def test_stale_opportunity_is_rejected_when_staff_leaves_the_eligible_break(self):
        from world.v3.choices import _validate_meal_opportunity

        run = create_run(
            HotelStart("first_hotel", 13 * 3600 + 30 * 60, 1, 4, 1),
            HotelSettings(seed=2026123025), scenario_definition_version="17",
        )
        manager = run.people.get(code="staff-manager")
        manager.staff_schedule_code = "day_security"
        manager.save(update_fields=["staff_schedule_code"])

        with self.assertRaisesRegex(DecisionError, "no longer known, open, or eligible"):
            _validate_meal_opportunity(run, manager, "lunch")

    def test_frozen_pre_hunger_meal_is_rejected_after_service_closes(self):
        from world.v3.choices import apply_guest_choice, freeze_staff_personal_choice

        run = create_run(
            HotelStart("first_hotel", 13 * 3600 + 30 * 60, 1, 4, 1),
            HotelSettings(seed=2026123028), scenario_definition_version="17",
        )
        run.people.update(hunger=0, fatigue=0, thirst=0)
        manager = run.people.get(code="staff-manager")
        choice = freeze_staff_personal_choice(run.pk, manager.pk)
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": "meal:standard", "provider": "scripted"}}
        choice.save(update_fields=["status", "answer"])
        run.simulation_time = 14 * 3600
        run.save(update_fields=["simulation_time"])

        with self.assertRaisesRegex(DecisionError, "no longer known, open, or eligible"):
            apply_guest_choice(choice.pk)

        self.assertFalse(V3RestaurantOrder.objects.filter(run=run, person=manager).exists())

    def test_pre_hunger_acceptance_rechecks_the_current_restaurant_route(self):
        from world.v3.choices import apply_guest_choice, freeze_staff_personal_choice
        from world.v3.restaurant import RestaurantRuleError

        run = create_run(
            HotelStart("first_hotel", 13 * 3600, 1, 4, 1),
            HotelSettings(seed=2026123026), scenario_definition_version="17",
        )
        run.people.update(hunger=0, fatigue=0, thirst=0)
        manager = run.people.get(code="staff-manager")
        choice = freeze_staff_personal_choice(run.pk, manager.pk)
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": "meal:standard", "provider": "scripted"}}
        choice.save(update_fields=["status", "answer"])
        run.connections.update(is_locked=True)

        with self.assertRaisesRegex(RestaurantRuleError, "not reachable"):
            apply_guest_choice(choice.pk)

        self.assertFalse(V3RestaurantOrder.objects.filter(run=run, person=manager).exists())

    def test_unreachable_restaurant_suppresses_the_pre_hunger_opportunity(self):
        from world.v3.choices import (
            _meal_service_choice, _staff_meal_opportunity_available,
            _staff_restaurant_travel_seconds,
        )

        run = create_run(
            HotelStart("first_hotel", 13 * 3600 + 30 * 60, 1, 4, 1),
            HotelSettings(seed=2026123029), scenario_definition_version="17",
        )
        manager = run.people.get(code="staff-manager")
        manager.location = run.locations.get(code="lobby")
        manager.save(update_fields=["location"])
        run.connections.update(is_locked=True)

        self.assertIsNone(_staff_restaurant_travel_seconds(run, manager))
        self.assertFalse(_staff_meal_opportunity_available(run, manager))
        self.assertIsNone(_meal_service_choice(run, manager, False, opportunity=True))

    def test_opening_choice_does_not_interrupt_active_staff_work(self):
        from world.v3.choices import staff_personal_choice_due

        run = create_run(
            HotelStart("first_hotel", 13 * 3600, 1, 4, 1),
            HotelSettings(seed=2026123023), scenario_definition_version="17",
        )
        cook = run.people.get(code="cook-001")
        cook.staff_schedule_code = "day_manager"
        cook.location = run.locations.get(code="kitchen")
        cook.save(update_fields=["staff_schedule_code", "location"])
        guest = run.people.get(role=Person.Role.GUEST)
        V3RestaurantOrder.objects.create(
            run=run, person=guest, cook=cook, arrival_order=1,
            arrived_at=run.simulation_time, ordered_at=run.simulation_time,
            preparation_due_at=run.simulation_time + 300,
            patience_deadline=run.simulation_time + 600,
            status=V3RestaurantOrder.Status.PREPARING,
        )

        self.assertFalse(staff_personal_choice_due(cook, run.simulation_time))

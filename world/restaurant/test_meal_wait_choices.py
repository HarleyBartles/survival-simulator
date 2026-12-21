"""Persisted restaurant meal-wait choice behavior."""

from django.test import TestCase

from world.codex import (
    ActivityKindName,
    ActivityName,
    ActivityStageName,
    ActivityWaitReasonName,
    DecisionOption,
    DecisionPacket,
    IntentionName,
    MealSeatWaitOption,
    MealServiceEventName,
    MealWindowName,
    PreServiceMealWaitOption,
)
from world.decision import DecisionError
from world.models import Activity, Connection, DecisionRequest, MealRequest, Person
from world.run_schedule import resolve_run_schedule
from world.scenario import create_storm_hotel_run
from world.scenario_contract import LIVE_START
from world.services import _apply_boundary, advance_run, freeze_decisions
from world.test_staff_fixtures import (
    LegacyJointChoiceServiceTests,
    freeze_legacy_decisions,
)


class SeatWaitApplicationTests(LegacyJointChoiceServiceTests, TestCase):
    def test_seat_queue_observation_is_frozen_only_for_its_owner(self):
        run = create_storm_hotel_run(
            person_count=20, seed=202612441, provider="scripted"
        )
        guests = list(run.people.filter(role=Person.Role.GUEST).order_by("code")[:3])
        owner, other_waiter, bystander = guests
        restaurant = run.locations.get(code="restaurant")
        for person in guests:
            person.location = restaurant
            person.hunger = 0
            person.thirst = 0.8
            person.fatigue = person.recreation = person.perceived_danger = 0
        Person.objects.bulk_update(
            guests,
            [
                "location",
                "hunger",
                "thirst",
                "fatigue",
                "recreation",
                "perceived_danger",
            ],
        )
        activities = [
            Activity.objects.create(
                run=run,
                person=person,
                kind=ActivityKindName.PERSONAL_ACTIVITY.value,
                activity_code=ActivityName.EAT.value,
                status=Activity.Status.WAITING_RESOURCE,
                origin=restaurant,
                target=restaurant,
                route=[],
                route_index=0,
                stage=ActivityStageName.SERVICE.value,
                created_sequence=900 + index,
                started_at=run.simulation_time,
                due_at=run.simulation_time + 600,
                duration_seconds=600,
                remaining_seconds=600,
                service_window_code=MealWindowName.DINNER.value,
                wait_reason=ActivityWaitReasonName.SEATING.value,
                resource_requested_at=run.simulation_time,
                open_token=person.code,
            )
            for index, person in enumerate((owner, other_waiter))
        ]

        boundary = freeze_legacy_decisions(
            run,
            person_codes=[person.code for person in guests],
            allow_open_activity_person_codes=[owner.code],
            meal_seat_observations={str(activities[0].pk): {"people_ahead": 2}},
        )

        owner_packet = DecisionPacket.model_validate(
            boundary.decisions.get(person=owner).packet
        )
        bystander_packet = DecisionPacket.model_validate(
            boundary.decisions.get(person=bystander).packet
        )
        self.assertEqual(owner_packet.meal_seat_wait.people_ahead, 2)
        self.assertTrue(
            any(
                isinstance(option, MealSeatWaitOption)
                for option in owner_packet.options
            )
        )
        self.assertFalse(boundary.decisions.filter(person=other_waiter).exists())
        self.assertIsNone(bystander_packet.meal_seat_wait)
        self.assertFalse(
            any(
                isinstance(option, MealSeatWaitOption)
                for option in bystander_packet.options
            )
        )

    def test_continue_waiting_preserves_the_existing_seat_request_without_creating_an_order(
        self,
    ):
        run = create_storm_hotel_run(
            person_count=20, seed=202612442, provider="scripted"
        )
        person = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        restaurant = run.locations.get(code="restaurant")
        person.location = restaurant
        person.hunger = 0
        person.thirst = 0.8
        person.fatigue = person.recreation = person.perceived_danger = 0
        person.save(
            update_fields=[
                "location",
                "hunger",
                "thirst",
                "fatigue",
                "recreation",
                "perceived_danger",
            ]
        )
        requested_at = run.simulation_time
        activity = Activity.objects.create(
            run=run,
            person=person,
            kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.EAT.value,
            status=Activity.Status.WAITING_RESOURCE,
            origin=restaurant,
            target=restaurant,
            route=[],
            route_index=0,
            stage=ActivityStageName.SERVICE.value,
            created_sequence=900,
            started_at=requested_at,
            due_at=requested_at + 600,
            duration_seconds=600,
            remaining_seconds=600,
            service_window_code=MealWindowName.DINNER.value,
            wait_reason=ActivityWaitReasonName.SEATING.value,
            resource_requested_at=requested_at,
            open_token=person.code,
        )
        boundary = freeze_legacy_decisions(
            run,
            person_codes=[person.code],
            allow_open_activity_person_codes=[person.code],
            meal_seat_observations={str(activity.pk): {"people_ahead": 0}},
        )
        request = boundary.decisions.get(person=person)
        packet = DecisionPacket.model_validate(request.packet)
        selected = next(
            option
            for option in packet.options
            if isinstance(option, MealSeatWaitOption)
        )
        request.answer = {"option_id": selected.id}
        request.status = DecisionRequest.Status.ANSWERED
        request.save(update_fields=["answer", "status"])

        _apply_boundary(boundary.pk)

        activity.refresh_from_db()
        self.assertEqual(activity.status, Activity.Status.WAITING_RESOURCE)
        self.assertEqual(activity.wait_reason, ActivityWaitReasonName.SEATING.value)
        self.assertEqual(activity.resource_requested_at, requested_at)
        self.assertEqual(activity.open_token, person.code)
        self.assertFalse(MealRequest.objects.filter(activity=activity).exists())
        applied = run.events.get(causal_decision=request, kind="decision_applied")
        self.assertEqual(applied.payload["meal_seat_wait_action"], "continue_waiting")

    def test_stale_seat_wait_rejects_an_inactive_activity_and_rolls_back(self):
        run = create_storm_hotel_run(
            person_count=20, seed=202612445, provider="scripted"
        )
        person = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        restaurant = run.locations.get(code="restaurant")
        person.location = restaurant
        person.hunger = 0
        person.thirst = 0.8
        person.fatigue = person.recreation = person.perceived_danger = 0
        person.save(
            update_fields=[
                "location",
                "hunger",
                "thirst",
                "fatigue",
                "recreation",
                "perceived_danger",
            ]
        )
        requested_at = run.simulation_time
        activity = Activity.objects.create(
            run=run,
            person=person,
            kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.EAT.value,
            status=Activity.Status.WAITING_RESOURCE,
            origin=restaurant,
            target=restaurant,
            route=[],
            route_index=0,
            stage=ActivityStageName.SERVICE.value,
            created_sequence=901,
            started_at=requested_at,
            due_at=requested_at + 600,
            duration_seconds=600,
            remaining_seconds=600,
            service_window_code=MealWindowName.DINNER.value,
            wait_reason=ActivityWaitReasonName.SEATING.value,
            resource_requested_at=requested_at,
            open_token=person.code,
        )
        boundary = freeze_legacy_decisions(
            run,
            person_codes=[person.code],
            allow_open_activity_person_codes=[person.code],
            meal_seat_observations={str(activity.pk): {"people_ahead": 0}},
        )
        request = boundary.decisions.get(person=person)
        packet = DecisionPacket.model_validate(request.packet)
        selected = next(
            option
            for option in packet.options
            if isinstance(option, MealSeatWaitOption)
        )
        request.answer = {"option_id": selected.id}
        request.status = DecisionRequest.Status.ANSWERED
        request.save(update_fields=["answer", "status"])
        activity.status = Activity.Status.INTERRUPTED
        activity.save(update_fields=["status"])

        with self.assertRaises(DecisionError) as stale:
            _apply_boundary(boundary.pk)

        self.assertEqual(stale.exception.code, "stale_meal_seat_wait")
        activity.refresh_from_db()
        self.assertEqual(activity.status, Activity.Status.INTERRUPTED)
        self.assertFalse(
            run.events.filter(
                causal_decision=request,
                kind="decision_applied",
            ).exists()
        )

    def test_singleton_continue_waiting_creates_no_decision_request(self):
        run = create_storm_hotel_run(
            person_count=20, seed=202612444, provider="scripted"
        )
        person = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        restaurant = run.locations.get(code="restaurant")
        person.location = restaurant
        person.intention = ""
        person.hunger = person.thirst = person.fatigue = person.recreation = (
            person.perceived_danger
        ) = 0
        person.save(
            update_fields=[
                "location",
                "intention",
                "hunger",
                "thirst",
                "fatigue",
                "recreation",
                "perceived_danger",
            ]
        )
        activity = Activity.objects.create(
            run=run,
            person=person,
            kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.EAT.value,
            status=Activity.Status.WAITING_RESOURCE,
            origin=restaurant,
            target=restaurant,
            route=[],
            route_index=0,
            stage=ActivityStageName.SERVICE.value,
            created_sequence=900,
            started_at=run.simulation_time,
            due_at=run.simulation_time + 600,
            duration_seconds=600,
            remaining_seconds=600,
            service_window_code=MealWindowName.DINNER.value,
            wait_reason=ActivityWaitReasonName.SEATING.value,
            resource_requested_at=run.simulation_time,
            open_token=person.code,
        )

        boundary = freeze_legacy_decisions(
            run,
            person_codes=[person.code],
            allow_open_activity_person_codes=[person.code],
            meal_seat_observations={str(activity.pk): {"people_ahead": 0}},
        )

        self.assertIsNone(boundary)
        self.assertFalse(run.boundaries.exists())
        self.assertFalse(DecisionRequest.objects.filter(person=person).exists())


class PreServiceMealWaitTests(TestCase):
    def test_frozen_guest_eat_choice_applies_to_owner_activity_with_window(self):
        run = create_storm_hotel_run(
            person_count=12, seed=202612181, provider="scripted"
        )
        owner = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        restaurant = run.locations.get(code="restaurant")
        owner.location = restaurant
        owner.known_location_codes = sorted(
            set(owner.known_location_codes) | {restaurant.code}
        )
        owner.intention = IntentionName.OBTAIN_FOOD.value
        owner.hunger = 0.9
        owner.thirst = owner.fatigue = owner.recreation = owner.perceived_danger = 0
        owner.save(update_fields=[
            "location", "known_location_codes", "intention", "hunger", "thirst", "fatigue",
            "recreation", "perceived_danger",
        ])

        boundary = freeze_decisions(
            run, person_codes=[owner.code], decision_phase_enabled=True
        )
        self.assertIsNotNone(boundary, "eligible dinner meal choice should be frozen for its owner")
        request = boundary.decisions.get(person=owner)
        packet = DecisionPacket.model_validate(request.packet)
        meal = next(
            option for option in packet.options
            if isinstance(option, DecisionOption) and option.activity_code == ActivityName.EAT.value
        )
        self.assertEqual(meal.service_window, MealWindowName.DINNER)
        self.assertIn(meal.id, packet.decision_envelope.candidate_ids)
        request.answer = {"option_id": meal.id}
        request.status = DecisionRequest.Status.ANSWERED
        request.save(update_fields=["answer", "status"])

        _apply_boundary(boundary.pk)

        activity = Activity.objects.get(causal_decision=request, person=owner)
        self.assertEqual(activity.activity_code, ActivityName.EAT.value)
        self.assertEqual(activity.service_window_code, MealWindowName.DINNER.value)
        self.assertEqual(activity.status, Activity.Status.RUNNING)
        self.assertFalse(MealRequest.objects.filter(person=owner).exists())

    def test_pre_service_wait_is_rejected_if_frozen_route_becomes_unreachable(self):
        run = create_storm_hotel_run(
            person_count=12, seed=202612172, provider="scripted"
        )
        owner = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        lobby = run.locations.get(code="lobby")
        restaurant = run.locations.get(code="restaurant")
        opening = LIVE_START + 600
        run.schedule = resolve_run_schedule(
            {
                "meal_windows": {
                    "dinner": {"start_seconds": opening, "end_seconds": opening + 7_200}
                },
                "staff_breaks": {
                    "overnight_cook_early": {
                        "start_seconds": 22 * 3_600,
                        "end_seconds": 23 * 3_600,
                    },
                    "overnight_cook_late": {
                        "start_seconds": 23 * 3_600,
                        "end_seconds": 24 * 3_600,
                    },
                },
                "pre_service_meal_wait_lead_seconds": 900,
            }
        ).model_dump(mode="json")
        run.save(update_fields=["schedule"])
        owner.location = lobby
        owner.known_location_codes = sorted(
            set(owner.known_location_codes) | {restaurant.code}
        )
        owner.hunger = 0.8
        owner.thirst = owner.fatigue = owner.recreation = owner.perceived_danger = 0
        owner.intention = IntentionName.OBTAIN_FOOD.value
        owner.save(
            update_fields=[
                "location",
                "known_location_codes",
                "hunger",
                "thirst",
                "fatigue",
                "recreation",
                "perceived_danger",
                "intention",
            ]
        )

        boundary = freeze_decisions(
            run, person_codes=[owner.code], decision_phase_enabled=True
        )
        request = boundary.decisions.get(person=owner)
        packet = DecisionPacket.model_validate(request.packet)
        (wait,) = [
            option
            for option in packet.options
            if isinstance(option, PreServiceMealWaitOption)
        ]
        self.assertGreater(wait.route_duration_estimate_seconds, 0)
        request.answer = {"option_id": wait.id}
        request.status = DecisionRequest.Status.ANSWERED
        request.save(update_fields=["answer", "status"])

        Connection.objects.filter(run=run).delete()

        with self.assertRaises(DecisionError) as stale:
            _apply_boundary(boundary.pk)

        self.assertEqual(stale.exception.code, "stale_pre_service_meal_wait")
        owner.refresh_from_db()
        self.assertFalse(
            owner.activities.filter(
                activity_code=ActivityName.PRE_SERVICE_MEAL_WAIT.value,
            ).exists()
        )
        self.assertFalse(MealRequest.objects.filter(person=owner).exists())

    def test_pre_service_wait_completes_at_opening_then_offers_voluntary_eat(self):
        run = create_storm_hotel_run(
            person_count=12, seed=202612171, provider="scripted"
        )
        owner = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        restaurant = run.locations.get(code="restaurant")
        opening = LIVE_START + 600
        run.schedule = resolve_run_schedule(
            {
                "meal_windows": {
                    "dinner": {"start_seconds": opening, "end_seconds": opening + 7_200}
                },
                "staff_breaks": {
                    "overnight_cook_early": {
                        "start_seconds": 22 * 3_600,
                        "end_seconds": 23 * 3_600,
                    },
                    "overnight_cook_late": {
                        "start_seconds": 23 * 3_600,
                        "end_seconds": 24 * 3_600,
                    },
                },
                "pre_service_meal_wait_lead_seconds": 900,
            }
        ).model_dump(mode="json")
        run.save(update_fields=["schedule"])
        owner.location = restaurant
        owner.known_location_codes = sorted(
            set(owner.known_location_codes) | {restaurant.code}
        )
        owner.hunger = 0.8
        owner.thirst = owner.fatigue = owner.recreation = owner.perceived_danger = 0
        owner.intention = IntentionName.OBTAIN_FOOD.value
        owner.save(
            update_fields=[
                "location",
                "known_location_codes",
                "hunger",
                "thirst",
                "fatigue",
                "recreation",
                "perceived_danger",
                "intention",
            ]
        )

        boundary = freeze_decisions(
            run, person_codes=[owner.code], decision_phase_enabled=True
        )
        request = boundary.decisions.get(person=owner)
        packet = DecisionPacket.model_validate(request.packet)
        self.assertEqual(packet.pre_service_meal_wait_lead_seconds, 900)
        (wait,) = [
            option
            for option in packet.options
            if isinstance(option, PreServiceMealWaitOption)
        ]
        self.assertEqual(wait.opening_at, opening)
        self.assertEqual(wait.route_duration_estimate_seconds, 0)
        self.assertEqual(packet.decision_envelope.phase.value, "action")
        request.answer = {"option_id": wait.id}
        request.status = DecisionRequest.Status.ANSWERED
        request.save(update_fields=["answer", "status"])

        _apply_boundary(boundary.pk)

        activity = owner.activities.get(open_token=owner.code)
        self.assertEqual(
            activity.activity_code, ActivityName.PRE_SERVICE_MEAL_WAIT.value
        )
        self.assertEqual(activity.route, [])
        self.assertEqual(activity.duration_seconds, 0)
        self.assertEqual(activity.service_window_code, MealWindowName.DINNER.value)
        self.assertFalse(MealRequest.objects.filter(person=owner).exists())
        self.assertFalse(
            run.events.filter(
                kind=MealServiceEventName.ORDER_PLACED.value,
                payload__activity_id=str(activity.pk),
            ).exists()
        )

        result = advance_run(run)

        run.refresh_from_db()
        owner.refresh_from_db()
        activity.refresh_from_db()
        self.assertEqual(result["simulation_time"], opening)
        self.assertEqual(run.simulation_time, opening)
        self.assertEqual(activity.status, Activity.Status.COMPLETE)
        self.assertEqual(activity.completed_at, opening)
        self.assertGreaterEqual(float(owner.hunger), 0.8)
        self.assertFalse(MealRequest.objects.filter(person=owner).exists())
        self.assertFalse(
            run.events.filter(
                kind=MealServiceEventName.ORDER_PLACED.value,
                payload__activity_id=str(activity.pk),
            ).exists()
        )

        fresh_boundary = run.boundaries.order_by("-sequence").first()
        fresh_request = fresh_boundary.decisions.get(person=owner)
        fresh_packet = DecisionPacket.model_validate(fresh_request.packet)
        self.assertEqual(fresh_boundary.simulation_time, opening)
        self.assertEqual(fresh_packet.decision_envelope.phase.value, "action")
        self.assertTrue(
            any(
                isinstance(option, DecisionOption)
                and option.activity_code == ActivityName.EAT.value
                for option in fresh_packet.options
            )
        )
        self.assertFalse(
            any(
                isinstance(option, PreServiceMealWaitOption)
                for option in fresh_packet.options
            )
        )

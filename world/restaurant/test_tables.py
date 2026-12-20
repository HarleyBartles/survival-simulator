import json

from django.db import IntegrityError, transaction
from django.test import Client
from django.test import TestCase

from world.codex import (ActivityKindName, ActivityStageName, ActivityStatusName,
                         ActivityWaitReasonName, MealRequestStatusName)
from world.models import (Activity, Location, MealRequest, Person, RestaurantTable,
                          RestaurantTableClaim, Run, WorldEvent)
from world.restaurant_tables import restaurant_table_definitions
from world.scenario import create_storm_hotel_run
from world.services import _snapshot


class RestaurantTableInventoryTests(TestCase):
    def test_scenario_configuration_publishes_the_default_table_candidate(self):
        response = Client().get("/api/scenario-configuration/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["default_restaurant_table_capacities"], [2, 4])
        self.assertEqual(response.json()["default_staff_room_offer_response_seconds"], 900)

    def test_run_api_rejects_boolean_as_a_table_seat_capacity(self):
        response = Client().post(
            "/api/runs/",
            data=json.dumps({"restaurant_table_capacities": [2, True]}),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "invalid_request")

    def test_inventory_rejects_empty_or_non_integer_seat_capacities(self):
        for capacities in ([], (), [0], [-1], [True], [2.0], ["2"]):
            with self.subTest(capacities=capacities), self.assertRaises(ValueError):
                restaurant_table_definitions(capacities)

    def test_inventory_assigns_stable_codes_without_reordering_configured_tables(self):
        tables = restaurant_table_definitions([4, 2, 4])

        self.assertEqual([(table.code, table.seat_capacity) for table in tables], [
            ("table-001", 4), ("table-002", 2), ("table-003", 4),
        ])


class RestaurantTableSnapshotTests(TestCase):
    def test_scenario_capacity_is_derived_from_its_fixed_table_inventory(self):
        run = create_storm_hotel_run(person_count=12, seed=41)

        tables = list(run.restaurant_tables.order_by("code"))
        restaurant = run.locations.get(code="restaurant")

        self.assertEqual([(table.code, table.seat_capacity) for table in tables], [
            ("table-001", 2), ("table-002", 4),
        ])
        self.assertEqual(restaurant.capacities["eat"], sum(table.seat_capacity for table in tables))

    def test_active_claim_and_order_keep_the_table_identity_in_the_engine_snapshot(self):
        run = Run.objects.create(simulation_time=18 * 3_600)
        restaurant = Location.objects.create(
            run=run, code="restaurant", name="Restaurant", x=0, y=0,
            activities=["eat"], capacities={"eat": 6}, occupant_capacity=100,
        )
        table = RestaurantTable.objects.create(run=run, code="table-002", seat_capacity=2)
        RestaurantTable.objects.create(run=run, code="table-004", seat_capacity=4)
        person = Person.objects.create(
            run=run, code="guest-001", name="Guest", role=Person.Role.GUEST,
            age=30, gender="female", location=restaurant, traits={"patience": 0.5},
        )
        activity = Activity.objects.create(
            run=run, person=person, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code="eat", service_window_code="dinner",
            status=ActivityStatusName.WAITING_RESOURCE.value,
            wait_reason=ActivityWaitReasonName.MEAL_PREPARATION.value,
            origin=restaurant, target=restaurant, route=[], stage=ActivityStageName.SERVICE.value,
            created_sequence=1, started_at=18 * 3_600, due_at=18 * 3_600 + 600,
            duration_seconds=600, remaining_seconds=600,
        )
        source = WorldEvent.objects.create(
            run=run, sequence=1, simulation_time=18 * 3_600,
            kind="meal_order_placed", actors=[person.code], location=restaurant,
            payload={"activity_id": activity.pk},
        )
        claim = RestaurantTableClaim.objects.create(
            run=run, table=table, cohort_code=f"solo-{activity.pk}",
            active_table_code=table.code, claimed_at=18 * 3_600,
        )
        MealRequest.objects.create(
            run=run, person=person, activity=activity, service_location=restaurant,
            service_window="dinner", requested_at=18 * 3_600, sequence=1,
            status=MealRequestStatusName.PENDING.value, causal_event=source,
            table_claim=claim,
        )

        snapshot = _snapshot(run)

        self.assertEqual(snapshot["restaurant_table_claims"], [
            {"table_code": "table-002", "cohort_code": f"solo-{activity.pk}"},
        ])
        self.assertEqual(snapshot["meal_requests"][0]["table_code"], "table-002")
        self.assertEqual(snapshot["meal_requests"][0]["table_claim_code"], f"solo-{activity.pk}")

    def test_released_claim_allows_reuse_but_two_cohorts_cannot_claim_one_table(self):
        run = Run.objects.create()
        table = RestaurantTable.objects.create(run=run, code="table-002", seat_capacity=2)
        RestaurantTableClaim.objects.create(
            run=run, table=table, cohort_code="solo-first", active_table_code=table.code,
            claimed_at=100,
        )

        with self.assertRaises(IntegrityError), transaction.atomic():
            RestaurantTableClaim.objects.create(
                run=run, table=table, cohort_code="solo-conflict", active_table_code=table.code,
                claimed_at=101,
            )

        claim = RestaurantTableClaim.objects.get(run=run, cohort_code="solo-first")
        claim.released_at = 200
        claim.active_table_code = None
        claim.save(update_fields=["released_at", "active_table_code"])
        replacement = RestaurantTableClaim.objects.create(
            run=run, table=table, cohort_code="solo-next", active_table_code=table.code,
            claimed_at=200,
        )

        self.assertEqual(replacement.table_id, table.pk)
        self.assertEqual(replacement.active_table_code, table.code)

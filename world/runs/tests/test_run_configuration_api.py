from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from world.models import Boundary, DecisionRequest, RestaurantTable, Run
from world.runs.pending_decisions import DECISION_CLAIM_LEASE
from .support import create_run


class RunConfigurationApiTests(TestCase):
    def test_v3_setup_exposes_versioned_first_hotel_identity(self):
        response = self.client.get(reverse("runs:setup-v3"))

        self.assertEqual(response.status_code, 200, response.json())
        setup = response.json()
        self.assertEqual(setup["schema_version"], 2)
        self.assertEqual(setup["scenario"], {
            "code": "first_hotel", "label": "First hotel", "version": "2",
        })

    def test_v3_create_rejects_unknown_or_tooling_scenario_without_run(self):
        initial_count = Run.objects.count()
        for code in ("unknown_scenario", "management_coverage_control", 9, None, [], {}):
            with self.subTest(code=code):
                response = self.client.post(
                    reverse("runs:create-v3"),
                    data={
                        "start": {
                            "code": code, "start_time": 64_800,
                            "guest_count": 1, "cook_count": 4, "housekeeper_count": 1,
                        },
                        "settings": {"seed": 712, "restaurant_tables": 1},
                    },
                    content_type="application/json",
                )

                self.assertEqual(response.status_code, 400, response.json())
                self.assertEqual(Run.objects.count(), initial_count)

    def test_v3_setup_exposes_only_declared_first_hotel_inputs_and_effective_defaults(self):
        response = self.client.get(reverse("runs:setup-v3"))

        self.assertEqual(response.status_code, 200, response.json())
        setup = response.json()
        self.assertEqual(set(setup), {
            "schema_version", "scenario", "start", "guest_count_options", "settings",
        })
        self.assertEqual(setup["schema_version"], 2)
        self.assertEqual(setup["scenario"], {
            "code": "first_hotel", "label": "First hotel", "version": "2",
        })
        self.assertEqual(setup["start"], {
            "start_time": 64_800, "cook_count": 4, "housekeeper_count": 2,
        })
        self.assertEqual(setup["guest_count_options"], [1, 4, 12])
        self.assertEqual(set(setup["settings"]), {
            "meal_preparation_seconds", "room_cleaning_seconds", "restaurant_tables",
        })
        self.assertEqual(setup["settings"]["meal_preparation_seconds"], {
            "default": 900, "options": [600, 900, 1200],
        })
        self.assertEqual(setup["settings"]["room_cleaning_seconds"], {
            "default": 600, "options": [300, 600, 900],
        })
        self.assertEqual(setup["settings"]["restaurant_tables"], {"default": 8})

    def test_legacy_scenario_configuration_route_is_removed(self):
        response = self.client.get("/api/scenario-configuration/")

        self.assertEqual(response.status_code, 404)

    def test_run_list_is_newest_first_capped_and_orders_tables_by_code(self):
        created_runs = [
            Run.objects.create(seed=seed, scenario=f"summary-{seed}")
            for seed in range(51)
        ]
        selected = created_runs[-1]
        selected.scenario = "management_coverage_control"
        selected.status = Run.Status.PAUSED
        selected.simulation_time = 36_123
        selected.provider = "scripted"
        selected.seed = 12_345
        selected.meal_slot_capacity = 4
        selected.meal_preparation_seconds = 900
        selected.guest_room_cleaning_seconds = 900
        selected.schedule = {"summary-test": "preserved"}
        selected.observation_end_seconds = 40_000
        selected.staff_room_offer_response_seconds = 2_400
        selected.staff_room_count = 6
        selected.staff_room_time_sharing_enabled = True
        selected.save()
        RestaurantTable.objects.create(run=selected, code="a-table", seat_capacity=8)
        RestaurantTable.objects.create(run=selected, code="b-table", seat_capacity=2)

        response = self.client.get(reverse("runs:list"))

        self.assertEqual(response.status_code, 200, response.json())
        rows = response.json()["runs"]
        self.assertEqual(len(rows), 50)
        self.assertEqual([row["id"] for row in rows], sorted(
            (run.pk for run in created_runs), reverse=True
        )[0:50])
        self.assertNotIn(created_runs[0].pk, [row["id"] for row in rows])
        self.assertEqual(rows[0], {
            "id": selected.pk,
            "execution_version": Run.ExecutionVersion.V2,
            "scenario": "management_coverage_control",
            "status": Run.Status.PAUSED,
            "simulation_time": 36_123,
            "revision": 0,
            "clock": "10:02:03",
            "provider": "scripted",
            "seed": 12_345,
            "meal_slot_capacity": 4,
            "meal_preparation_seconds": 900,
            "guest_room_cleaning_seconds": 900,
            "schedule": {"summary-test": "preserved"},
            "observation_end_seconds": 40_000,
            "staff_room_offer_response_seconds": 2_400,
            "staff_room_count": 6,
            "staff_room_time_sharing_enabled": True,
            "restaurant_table_capacities": [8, 2],
        })







    def test_run_detail_explains_fresh_and_expired_decision_claims(self):
        run = create_run(person_count=12, seed=20261233, provider="scripted")
        boundary = Boundary.objects.create(
            run=run, sequence=1, simulation_time=run.simulation_time,
            status=Boundary.Status.FROZEN, base_revision=run.revision,
        )
        people = list(run.people.order_by("id")[:3])
        decisions = [DecisionRequest.objects.create(
            boundary=boundary, person=person,
            packet={"person": {"id": person.code}, "options": []},
        ) for person in people]
        fresh, stale, pending = decisions
        now = timezone.now()
        fresh.claimed_at = now - timedelta(seconds=30)
        fresh.status = DecisionRequest.Status.CLAIMED
        fresh.claim_token = "fresh-token"
        fresh.save(update_fields=["claimed_at", "status", "claim_token"])
        stale.claimed_at = now - DECISION_CLAIM_LEASE - timedelta(seconds=3)
        stale.status = DecisionRequest.Status.CLAIMED
        stale.claim_token = "stale-token"
        stale.save(update_fields=["claimed_at", "status", "claim_token"])

        detail = self.client.get(reverse("runs:detail", args=[run.pk])).json()
        decisions = {item["id"]: item for item in detail["pending_decisions"]}
        self.assertEqual(decisions[fresh.pk]["claimed_at"], fresh.claimed_at.isoformat())
        self.assertGreaterEqual(decisions[fresh.pk]["claim_age_seconds"], 30)
        self.assertFalse(decisions[fresh.pk]["claim_is_stale"])
        self.assertGreater(decisions[stale.pk]["claim_age_seconds"], DECISION_CLAIM_LEASE.total_seconds())
        self.assertTrue(decisions[stale.pk]["claim_is_stale"])
        self.assertIsNone(decisions[pending.pk]["claimed_at"])
        self.assertIsNone(decisions[pending.pk]["claim_age_seconds"])
        self.assertFalse(decisions[pending.pk]["claim_is_stale"])

    @patch("world.middleware.pending_migrations", return_value=["world.0024_example"])
    def test_api_reports_pending_schema_migrations_before_serving_run_data(self, _pending_migrations):
        response = self.client.get(reverse("runs:list"))

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["error"], "schema_migrations_pending")
        self.assertIn("python manage.py migrate", response.json()["message"])

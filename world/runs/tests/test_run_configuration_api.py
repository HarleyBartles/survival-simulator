import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier, Lock
from unittest.mock import patch

from django.db import close_old_connections
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from world.models import (
    Boundary, DecisionRequest, ProviderInvocation, RestaurantTable, Run, RunCommand,
    RunRuntimeLease,
)
from world.runs.pending_decisions import DECISION_CLAIM_LEASE
from .support import create_run


class RunConfigurationApiTests(TestCase):
    def test_v3_creation_uses_api_defaults_when_request_is_empty(self):
        response = self.client.post(
            reverse("runs:create-v3"), data={}, content_type="application/json",
            HTTP_IDEMPOTENCY_KEY="api-create-empty-defaults",
        )

        self.assertEqual(response.status_code, 201, response.json())
        run = Run.objects.get(pk=response.json()["id"])
        self.assertEqual(response.json()["provider"], "system_one")
        self.assertEqual(run.v3_configuration["start"], {
            "code": "first_hotel", "start_time": 64_800, "guest_count": 12,
            "cook_count": 4, "housekeeper_count": 2,
        })
        effective = run.v3_configuration["effective_settings"]
        self.assertEqual(run.meal_slot_capacity, 3)
        self.assertEqual(effective["meal_slot_capacity"], 3)
        self.assertEqual((effective["meal_preparation_seconds"], effective["meal_eating_seconds"]),
                         (300, 600))
        self.assertEqual(effective["room_cleaning_seconds"], 600)
        self.assertEqual(effective["restaurant_tables"], 6)
        self.assertGreaterEqual(effective["seed"], 0)
        self.assertLess(effective["seed"], 2**31)
        self.assertEqual(response.json()["configuration"], run.v3_configuration)

    def test_v3_creation_resolves_partial_overrides_and_validates_them_at_api(self):
        response = self.client.post(
            reverse("runs:create-v3"),
            data={
                "start": {"guest_count": 1},
                "settings": {"meal_preparation_seconds": 121, "seed": 42},
            },
            content_type="application/json",
            HTTP_IDEMPOTENCY_KEY="api-create-partial-overrides",
        )

        self.assertEqual(response.status_code, 201, response.json())
        run = Run.objects.get(pk=response.json()["id"])
        self.assertEqual(run.v3_configuration["start"], {
            "code": "first_hotel", "start_time": 64_800, "guest_count": 1,
            "cook_count": 4, "housekeeper_count": 2,
        })
        effective = run.v3_configuration["effective_settings"]
        self.assertEqual(effective["meal_preparation_seconds"], 121)
        self.assertEqual(effective["meal_eating_seconds"], 600)
        self.assertEqual(effective["meal_slot_capacity"], 3)
        self.assertEqual(effective["restaurant_tables"], 1)
        self.assertEqual(effective["seed"], 42)

    def test_v3_creation_idempotency_replays_the_persisted_run_without_starting_it(self):
        first_payload = {
            "start": {"code": "first_hotel", "start_time": 64_800,
                      "guest_count": 4, "cook_count": 4, "housekeeper_count": 2},
            "settings": {"seed": 712, "restaurant_tables": 8},
        }
        second_payload = first_payload

        first = self.client.post(
            reverse("runs:create-v3"), data=first_payload, content_type="application/json",
            HTTP_IDEMPOTENCY_KEY="mcp-create-run-replay-1",
        )
        replay = self.client.post(
            reverse("runs:create-v3"), data=second_payload, content_type="application/json",
            HTTP_IDEMPOTENCY_KEY="mcp-create-run-replay-1",
        )

        self.assertEqual(first.status_code, 201, first.json())
        self.assertEqual(replay.status_code, 200, replay.json())
        self.assertTrue(replay.json()["idempotent_replay"])
        self.assertEqual(replay.json()["id"], first.json()["id"])
        self.assertEqual(replay.json()["configuration"], first.json()["configuration"])
        run = Run.objects.get(pk=first.json()["id"])
        self.assertEqual(run.status, Run.Status.READY)
        self.assertEqual(run.simulation_time, 64_800)
        self.assertEqual(run.revision, 0)
        self.assertEqual(run.provider, "system_one")
        self.assertEqual(run.configuration if hasattr(run, "configuration") else run.v3_configuration,
                         first.json()["configuration"])
        self.assertEqual(first.json()["configuration"]["effective_settings"]["meal_service_windows"], {
            "breakfast": {"start_seconds": 25_200, "end_seconds": 32_400},
            "lunch": {"start_seconds": 43_200, "end_seconds": 50_400},
            "dinner": {"start_seconds": 64_800, "end_seconds": 79_200},
        })
        self.assertFalse(RunCommand.objects.filter(run=run).exists())
        self.assertFalse(ProviderInvocation.objects.filter(run=run).exists())
        self.assertFalse(RunRuntimeLease.objects.filter(run=run).exists())

    def test_v3_creation_idempotency_rejects_changed_payload_without_creating_a_second_run(self):
        key = "mcp-create-run-conflict-1"
        payload = {
            "start": {"code": "first_hotel", "start_time": 64_800,
                      "guest_count": 1, "cook_count": 4, "housekeeper_count": 1},
            "settings": {"seed": 713, "restaurant_tables": 8},
        }
        first = self.client.post(reverse("runs:create-v3"), data=payload,
                                 content_type="application/json", HTTP_IDEMPOTENCY_KEY=key)
        changed = {**payload, "settings": {**payload["settings"], "seed": 714}}
        conflict = self.client.post(reverse("runs:create-v3"), data=changed,
                                    content_type="application/json", HTTP_IDEMPOTENCY_KEY=key)

        self.assertEqual(first.status_code, 201, first.json())
        self.assertEqual(conflict.status_code, 409, conflict.json())
        self.assertEqual(conflict.json()["error"], "idempotency_key_conflict")
        self.assertEqual(Run.objects.filter(creation_idempotency_key=key).count(), 1)

    def test_v3_creation_rejects_omitting_values_from_new_fully_explicit_intent(self):
        key = "api-create-explicit-intent-omission"
        explicit = {
            "provider": "system_one",
            "start": {"code": "first_hotel", "start_time": 64_800, "guest_count": 1,
                      "cook_count": 4, "housekeeper_count": 2},
            "settings": {"meal_preparation_seconds": 300, "meal_eating_seconds": 600,
                         "room_cleaning_seconds": 600, "restaurant_tables": 1, "seed": 972},
        }
        first = self.client.post(
            reverse("runs:create-v3"), data=explicit, content_type="application/json",
            HTTP_IDEMPOTENCY_KEY=key,
        )
        omitted = self.client.post(
            reverse("runs:create-v3"), data={}, content_type="application/json",
            HTTP_IDEMPOTENCY_KEY=key,
        )

        self.assertEqual(first.status_code, 201, first.json())
        self.assertEqual(omitted.status_code, 409, omitted.json())
        self.assertEqual(Run.objects.filter(creation_idempotency_key=key).count(), 1)

    def test_v3_creation_retry_replays_original_effective_defaults_after_api_defaults_change(self):
        key = "api-create-default-change-replay"
        original = self.client.post(
            reverse("runs:create-v3"), data={}, content_type="application/json",
            HTTP_IDEMPOTENCY_KEY=key,
        )
        self.assertEqual(original.status_code, 201, original.json())
        original_configuration = original.json()["configuration"]

        with patch("world.runs.setup.creation.api_creation_defaults") as defaults:
            defaults.return_value = (
                {"code": "first_hotel", "start_time": 1, "guest_count": 1,
                 "cook_count": 1, "housekeeper_count": 1},
                {"meal_preparation_seconds": 111, "meal_eating_seconds": 222,
                 "meal_slot_capacity": 1, "room_cleaning_seconds": 300,
                 "restaurant_tables": 1, "seed": 7},
                "scripted",
            )
            replay = self.client.post(
                reverse("runs:create-v3"), data={}, content_type="application/json",
                HTTP_IDEMPOTENCY_KEY=key,
            )

        self.assertEqual(replay.status_code, 200, replay.json())
        self.assertTrue(replay.json()["idempotent_replay"])
        self.assertEqual(replay.json()["id"], original.json()["id"])
        self.assertEqual(replay.json()["configuration"], original_configuration)
        self.assertEqual(Run.objects.filter(creation_idempotency_key=key).count(), 1)

    def test_v3_creation_reconciles_existing_effective_configuration_fingerprint(self):
        key = "api-create-legacy-effective-hash"
        original = self.client.post(
            reverse("runs:create-v3"),
            data={"start": {"guest_count": 1}, "settings": {"seed": 991}},
            content_type="application/json", HTTP_IDEMPOTENCY_KEY=key,
        )
        self.assertEqual(original.status_code, 201, original.json())
        run = Run.objects.get(pk=original.json()["id"])
        saved_start = dict(run.v3_configuration["start"])
        saved_start.pop("code")
        run.v3_configuration = {**run.v3_configuration, "start": saved_start}
        effective_settings = run.v3_configuration["effective_settings"]
        legacy_payload = {
            "provider": run.provider,
            "start": {"code": run.scenario, **saved_start},
            "settings": {name: effective_settings[name] for name in (
                "meal_preparation_seconds", "meal_eating_seconds", "room_cleaning_seconds",
                "restaurant_tables", "seed",
            )},
        }
        canonical = json.dumps(legacy_payload, sort_keys=True, separators=(",", ":"))
        run.creation_payload_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        run.save(update_fields=["creation_payload_hash", "v3_configuration"])

        replay = self.client.post(
            reverse("runs:create-v3"), data={"start": {"guest_count": 1}},
            content_type="application/json", HTTP_IDEMPOTENCY_KEY=key,
        )

        self.assertEqual(replay.status_code, 200, replay.json())
        self.assertEqual(replay.json()["id"], run.pk)
        self.assertEqual(replay.json()["configuration"], run.v3_configuration)

    def test_v3_setup_exposes_versioned_first_hotel_identity(self):
        response = self.client.get(reverse("runs:setup-v3"))

        self.assertEqual(response.status_code, 200, response.json())
        setup = response.json()
        self.assertEqual(setup["schema_version"], 3)
        self.assertEqual(setup["scenario"], {
            "code": "first_hotel", "label": "First hotel", "version": "22",
        })
        self.assertEqual(setup["settings"]["meal_slot_capacity"], {
            "default": 3, "options": [1, 2, 3, 4, 6],
        })
        self.assertEqual(setup["settings"]["meal_preparation_seconds"], {
            "default": 300, "min": 1, "max": 32767,
        })
        self.assertEqual(setup["settings"]["meal_eating_seconds"], {
            "default": 600, "min": 1, "max": 32767,
        })

    def test_v3_create_persists_default_and_overridden_meal_durations(self):
        response = self.client.post(
            reverse("runs:create-v3"),
            data={
                "start": {"code": "first_hotel", "start_time": 64_800,
                          "guest_count": 1, "cook_count": 4, "housekeeper_count": 1},
                "settings": {"seed": 991},
            },
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 201, response.json())
        run = Run.objects.get(pk=response.json()["id"])
        self.assertEqual((run.meal_preparation_seconds, run.meal_eating_seconds), (300, 600))
        self.assertEqual(run.meal_slot_capacity, 3)
        self.assertEqual(run.bootstrap_ruleset, "v3.declared_hotel.v20")
        self.assertEqual(
            (run.v3_configuration["effective_settings"]["meal_preparation_seconds"],
             run.v3_configuration["effective_settings"]["meal_eating_seconds"]),
            (300, 600),
        )
        self.assertEqual(run.v3_configuration["effective_settings"]["meal_slot_capacity"], 3)

        overridden = self.client.post(
            reverse("runs:create-v3"),
            data={
                "start": {"code": "first_hotel", "start_time": 64_800,
                          "guest_count": 1, "cook_count": 4, "housekeeper_count": 1},
                "settings": {"seed": 992, "meal_slot_capacity": 6,
                             "meal_preparation_seconds": 121,
                             "meal_eating_seconds": 733},
            },
            content_type="application/json",
        )
        self.assertEqual(overridden.status_code, 201, overridden.json())
        changed = Run.objects.get(pk=overridden.json()["id"])
        self.assertEqual((changed.meal_preparation_seconds, changed.meal_eating_seconds), (121, 733))
        self.assertEqual(changed.meal_slot_capacity, 6)
        self.assertEqual(
            (changed.v3_configuration["effective_settings"]["meal_preparation_seconds"],
             changed.v3_configuration["effective_settings"]["meal_eating_seconds"]),
            (121, 733),
        )
        self.assertEqual(changed.v3_configuration["effective_settings"]["meal_slot_capacity"], 6)

    def test_v3_create_rejects_out_of_range_meal_durations_without_a_run(self):
        initial_count = Run.objects.count()
        for field, value in (("meal_preparation_seconds", 0),
                             ("meal_preparation_seconds", 32768),
                             ("meal_eating_seconds", 0),
                             ("meal_eating_seconds", 32768)):
            with self.subTest(field=field, value=value):
                response = self.client.post(
                    reverse("runs:create-v3"),
                    data={
                        "start": {"code": "first_hotel", "start_time": 64_800,
                                  "guest_count": 1, "cook_count": 4, "housekeeper_count": 1},
                        "settings": {"seed": 881, field: value},
                    },
                    content_type="application/json",
                )
                self.assertEqual(response.status_code, 400, response.json())
                self.assertEqual(Run.objects.count(), initial_count)

    def test_v3_create_rejects_values_outside_the_setup_catalog_without_a_run(self):
        initial_count = Run.objects.count()
        for payload in (
            {"start": {"guest_count": 3}},
            {"settings": {"room_cleaning_seconds": 450}},
            {"settings": {"meal_slot_capacity": 5}},
        ):
            with self.subTest(payload=payload):
                response = self.client.post(
                    reverse("runs:create-v3"), data=payload, content_type="application/json",
                )
                self.assertEqual(response.status_code, 400, response.json())
                self.assertEqual(Run.objects.count(), initial_count)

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
            "schema_version", "scenario", "start", "arrival_policy",
            "guest_count_options", "settings",
        })
        self.assertEqual(setup["schema_version"], 3)
        self.assertEqual(setup["scenario"], {
            "code": "first_hotel", "label": "First hotel", "version": "22",
        })
        self.assertEqual(setup["settings"]["meal_service_windows"], {
            "breakfast": {"start_seconds": 25_200, "end_seconds": 32_400},
            "lunch": {"start_seconds": 43_200, "end_seconds": 50_400},
            "dinner": {"start_seconds": 64_800, "end_seconds": 79_200},
        })
        self.assertEqual(setup["start"], {
            "start_time": 64_800, "guest_count": 12, "cook_count": 4, "housekeeper_count": 2,
            "receptionist_count": 3,
        })
        self.assertEqual(setup["arrival_policy"], {
            "seconds_after_start_by_guest_code": {
                "guest-001": 1_800,
                "guest-002": 2_700,
            },
            "arrivals_by_guest_count": {"1": 0, "4": 2, "12": 2},
        })
        self.assertEqual(setup["guest_count_options"], [1, 4, 12])
        self.assertEqual(set(setup["settings"]), {
            "meal_slot_capacity", "meal_preparation_seconds", "meal_eating_seconds",
            "room_cleaning_seconds", "restaurant_tables",
            "meal_service_windows",
        })
        self.assertEqual(setup["settings"]["meal_slot_capacity"], {
            "default": 3, "options": [1, 2, 3, 4, 6],
        })
        self.assertEqual(setup["settings"]["meal_preparation_seconds"], {
            "default": 300, "min": 1, "max": 32767,
        })
        self.assertEqual(setup["settings"]["meal_eating_seconds"], {
            "default": 600, "min": 1, "max": 32767,
        })
        self.assertEqual(setup["settings"]["room_cleaning_seconds"], {
            "default": 600, "options": [300, 600, 900],
        })
        self.assertEqual(setup["settings"]["restaurant_tables"], {
            "default": 8, "default_by_guest_count": {"1": 1, "4": 2, "12": 6},
        })

    def test_legacy_scenario_configuration_route_is_removed(self):
        response = self.client.get("/api/scenario-configuration/")

        self.assertEqual(response.status_code, 404)


class ConcurrentRunCreationApiTests(TransactionTestCase):
    def test_same_key_concurrent_requests_create_one_run_and_replay_it(self):
        barrier = Barrier(2)
        synchronized_calls = []
        calls_lock = Lock()
        from world.runs.setup import views
        resolve = views.resolve_v3_creation_intent

        def synchronized_resolve(intent):
            with calls_lock:
                synchronized_calls.append(intent.payload_hash)
            barrier.wait(timeout=15)
            return resolve(intent)

        def post():
            close_old_connections()
            try:
                return Client().post(
                    reverse("runs:create-v3"), data={"start": {"guest_count": 1}},
                    content_type="application/json", HTTP_IDEMPOTENCY_KEY="api-create-concurrent-key",
                )
            finally:
                close_old_connections()

        with patch("world.runs.setup.views.resolve_v3_creation_intent", synchronized_resolve):
            with ThreadPoolExecutor(max_workers=2) as executor:
                responses = list(executor.map(lambda _: post(), range(2)))

        self.assertEqual(len(synchronized_calls), 2)
        self.assertEqual(len(set(synchronized_calls)), 1)
        self.assertEqual(sorted(response.status_code for response in responses), [200, 201])
        self.assertEqual(len({response.json()["id"] for response in responses}), 1)
        self.assertEqual(Run.objects.filter(
            creation_idempotency_key="api-create-concurrent-key",
        ).count(), 1)


class RunApiReadContractTests(TestCase):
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
            "meal_eating_seconds": 0,
            "guest_room_cleaning_seconds": 900,
            "schedule": {"summary-test": "preserved"},
            "observation_end_seconds": 40_000,
            "staff_room_offer_response_seconds": 2_400,
            "staff_room_count": 6,
            "staff_room_time_sharing_enabled": True,
            "restaurant_table_capacities": [8, 2],
        })
        filtered = self.client.get(reverse("runs:list"), {"provider": "scripted"})
        rejected = self.client.get(reverse("runs:list"), {"provider": "unknown-provider"})
        self.assertEqual(filtered.status_code, 200, filtered.json())
        self.assertTrue(all(row["provider"] == "scripted" for row in filtered.json()["runs"]))
        self.assertEqual(rejected.status_code, 400, rejected.json())
        self.assertEqual(rejected.json()["error"], "invalid_request")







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

from datetime import timedelta
from django.db import close_old_connections, connection, transaction
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone
from unittest.mock import patch
from uuid import uuid4
from world.codex import ScenarioEventName, StaffJobName, StaffWorkName
from world.map_layout import doorway_between, grid_capacity
from world.models import Boundary, DecisionRequest, Person, RestaurantTable, Run, RunRuntimeLease, WorldEvent
from world.people.tests.support import roster_fixture
from world.run_runtime_commands import acquire_run_lease, release_run_lease
from world.scenario import INJECTED_BREAKFAST_REPORT_SCENARIO, create_storm_hotel_run
from world.scenario_contract import INJECTED_BREAKFAST_REPORT_AT, INJECTED_BREAKFAST_STOCKOUT_AT
from world.services import _scenario_event_schedule, advance_run, create_run_runtime, resolve_decisions, DECISION_CLAIM_LEASE
import json
import threading
from .support import create_run


class RunConfigurationApiTests(TestCase):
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
            "scenario": "management_coverage_control",
            "status": Run.Status.PAUSED,
            "simulation_time": 36_123,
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

    def test_reception_capacity_is_persisted_and_ready_settings_are_partial_and_frozen(self):
        default_response = self.client.post(
            reverse("runs:list"), data=json.dumps({"provider": "scripted", "seed": 22061}),
            content_type="application/json",
        )
        self.assertEqual(default_response.status_code, 201, default_response.json())
        default_run = Run.objects.get(pk=default_response.json()["id"])
        self.assertEqual(default_run.reception_service_capacity, 1)
        self.assertEqual(default_response.json()["reception_service"]["capacity"], 1)

        run_count = Run.objects.count()
        for invalid in (0, 3, -1, True, "2", 2.0, None):
            invalid_create = self.client.post(
                reverse("runs:list"),
                data=json.dumps({"provider": "scripted", "seed": 22063,
                                 "reception_service_capacity": invalid}),
                content_type="application/json",
            )
            self.assertEqual(invalid_create.status_code, 400, invalid_create.json())
            self.assertEqual(Run.objects.count(), run_count)

        response = self.client.post(
            reverse("runs:list"),
            data=json.dumps({"provider": "scripted", "seed": 22062,
                             "guest_room_cleaning_seconds": 300,
                             "reception_service_capacity": 2}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 201, response.json())
        run = Run.objects.get(pk=response.json()["id"])
        self.assertEqual(run.reception_service_capacity, 2)
        self.assertEqual(response.json()["reception_service"]["capacity"], 2)
        self.assertEqual(response.json()["guest_room_cleaning_seconds"], 300)

        detail = self.client.get(reverse("runs:detail", args=[run.pk]))
        self.assertEqual(detail.status_code, 200, detail.json())
        self.assertEqual(detail.json()["reception_service"]["capacity"], 2)

        update = self.client.post(
            reverse("runs:sandbox-settings", args=[run.pk]),
            data=json.dumps({"reception_service_capacity": 1}),
            content_type="application/json",
        )
        self.assertEqual(update.status_code, 200, update.json())
        self.assertEqual(update.json()["reception_service"]["capacity"], 1)
        self.assertEqual(update.json()["guest_room_cleaning_seconds"], 300)
        run.refresh_from_db()
        self.assertEqual(run.reception_service_capacity, 1)
        self.assertEqual(run.guest_room_cleaning_seconds, 300)

        combined = self.client.post(
            reverse("runs:sandbox-settings", args=[run.pk]),
            data=json.dumps({"guest_room_cleaning_seconds": 900,
                             "reception_service_capacity": 2}),
            content_type="application/json",
        )
        self.assertEqual(combined.status_code, 200, combined.json())
        self.assertEqual(combined.json()["guest_room_cleaning_seconds"], 900)
        self.assertEqual(combined.json()["reception_service"]["capacity"], 2)
        run.refresh_from_db()
        self.assertEqual((run.guest_room_cleaning_seconds, run.reception_service_capacity), (900, 2))

        for invalid in (0, 3, -1, True, "2", 2.0, None):
            invalid_response = self.client.post(
                reverse("runs:sandbox-settings", args=[run.pk]),
                data=json.dumps({"reception_service_capacity": invalid}),
                content_type="application/json",
            )
            self.assertEqual(invalid_response.status_code, 400, invalid_response.json())
            run.refresh_from_db()
            self.assertEqual(run.reception_service_capacity, 2)
            self.assertEqual(run.guest_room_cleaning_seconds, 900)

        run.status = Run.Status.RUNNING
        run.save(update_fields=["status"])
        frozen = self.client.post(
            reverse("runs:sandbox-settings", args=[run.pk]),
            data=json.dumps({"reception_service_capacity": 2}),
            content_type="application/json",
        )
        self.assertEqual(frozen.status_code, 409, frozen.json())
        run.refresh_from_db()
        self.assertEqual(run.reception_service_capacity, 2)

    def test_cleaning_duration_is_run_owned_editable_only_while_ready(self):
        created = self.client.post(
            reverse("runs:list"),
            data=json.dumps({"provider": "scripted", "seed": 2206,
                             "guest_room_cleaning_seconds": 900}),
            content_type="application/json",
        )
        self.assertEqual(created.status_code, 201, created.json())
        self.assertEqual(created.json()["guest_room_cleaning_seconds"], 900)
        run = Run.objects.get(pk=created.json()["id"])
        bootstrap_boundary = run.boundaries.order_by("-sequence").first()
        bootstrap_boundary.status = Boundary.Status.STALE
        bootstrap_boundary.save(update_fields=["status"])
        run.refresh_from_db()
        owner_id = uuid4()
        initial_generation = acquire_run_lease(run.pk, owner_id, lease_seconds=60)
        runtime = create_run_runtime(
            run, owner_id=owner_id, fencing_generation=initial_generation,
        )
        release_run_lease(run.pk, owner_id, initial_generation)
        original_revision = run.revision
        detail = self.client.get(reverse("runs:detail", args=[run.pk]))
        self.assertEqual(detail.status_code, 200, detail.json())
        self.assertEqual(detail.json()["guest_room_cleaning_seconds"], 900)

        response = self.client.post(
            reverse("runs:sandbox-settings", args=[run.pk]),
            data=json.dumps({"guest_room_cleaning_seconds": 300}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200, response.json())
        self.assertEqual(response.json()["guest_room_cleaning_seconds"], 300)
        run.refresh_from_db()
        self.assertEqual(run.guest_room_cleaning_seconds, 300)
        self.assertEqual(run.revision, original_revision + 1)
        generation = acquire_run_lease(run.pk, owner_id, lease_seconds=60)
        with patch.object(runtime, "advance_one_boundary",
                          side_effect=AssertionError("stale runtime reached SimPy")) as advance:
            with self.assertRaisesRegex(RuntimeError, "does not match the committed Run revision"):
                advance_run(
                    run, runtime=runtime, owner_id=owner_id,
                    fencing_generation=generation,
                )
            advance.assert_not_called()
        release_run_lease(run.pk, owner_id, generation)
        runtime.invalidate()
        run.status = Run.Status.RUNNING
        run.save(update_fields=["status"])
        frozen = self.client.post(
            reverse("runs:sandbox-settings", args=[run.pk]),
            data=json.dumps({"guest_room_cleaning_seconds": 600}),
            content_type="application/json",
        )
        self.assertEqual(frozen.status_code, 409)
        run.refresh_from_db()
        self.assertEqual(run.guest_room_cleaning_seconds, 300)

    def test_sandbox_settings_cannot_change_while_a_run_runtime_lease_is_live(self):
        created = self.client.post(
            reverse("runs:list"),
            data=json.dumps({"provider": "scripted", "seed": 2207,
                             "guest_room_cleaning_seconds": 900}),
            content_type="application/json",
        )
        self.assertEqual(created.status_code, 201, created.json())
        run = Run.objects.get(pk=created.json()["id"])
        owner_id = uuid4()
        generation = acquire_run_lease(run.pk, owner_id, lease_seconds=60)
        runtime = create_run_runtime(
            run, owner_id=owner_id, fencing_generation=generation,
        )
        original_revision = run.revision

        response = self.client.post(
            reverse("runs:sandbox-settings", args=[run.pk]),
            data=json.dumps({"guest_room_cleaning_seconds": 300}),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 409, response.json())
        run.refresh_from_db()
        self.assertEqual(run.guest_room_cleaning_seconds, 900)
        self.assertEqual(run.revision, original_revision)
        runtime.assert_current(
            run_id=run.pk, revision=run.revision,
            owner_id=owner_id, fencing_generation=generation,
        )
        runtime.invalidate()
        release_run_lease(run.pk, owner_id, generation)

    def test_sandbox_settings_cannot_change_while_a_run_command_is_queued(self):
        created = self.client.post(
            reverse("runs:list"),
            data=json.dumps({"provider": "scripted", "seed": 2208,
                             "guest_room_cleaning_seconds": 900}),
            content_type="application/json",
        )
        self.assertEqual(created.status_code, 201, created.json())
        run = Run.objects.get(pk=created.json()["id"])
        owner_id = uuid4()
        generation = acquire_run_lease(run.pk, owner_id, lease_seconds=60)
        resolve_decisions(
            run, runtime_owner_id=owner_id, fencing_generation=generation,
        )
        release_run_lease(run.pk, owner_id, generation)
        run.refresh_from_db()
        command = self.client.post(
            reverse("runs:advance", args=[run.pk]),
            data="{}", content_type="application/json",
            HTTP_IDEMPOTENCY_KEY="settings-queued-command",
        )
        self.assertEqual(command.status_code, 202, command.json())
        original_revision = run.revision

        response = self.client.post(
            reverse("runs:sandbox-settings", args=[run.pk]),
            data=json.dumps({"guest_room_cleaning_seconds": 300}),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 409, response.json())
        run.refresh_from_db()
        self.assertEqual(run.guest_room_cleaning_seconds, 900)
        self.assertEqual(run.revision, original_revision)

    def test_new_run_persists_one_personal_live_start_baseline_with_coverage_cursor(self):
        run = create_storm_hotel_run(person_count=12, seed=2205, provider="scripted")

        self.assertEqual(run.history_contract_version, 1)
        self.assertEqual(run.history_coverage_from, run.simulation_time)
        self.assertEqual(run.history_coverage_through, run.simulation_time)
        baselines = list(run.events.filter(kind="person_state_initialized").select_related(
            "person", "location",
        ).order_by("person__code"))
        self.assertEqual(len(baselines), run.people.count())
        self.assertEqual({event.person_id for event in baselines},
                         set(run.people.values_list("id", flat=True)))
        self.assertTrue(all(event.simulation_time == run.history_coverage_from
                            and event.payload == {"activity_state": "none"}
                            and event.location_id == event.person.location_id
                            for event in baselines))
        self.assertEqual(run.history_coverage_through_sequence,
                         run.events.filter(simulation_time=run.history_coverage_through)
                         .order_by("-sequence").values_list("sequence", flat=True).first())

    def test_ratio_scenario_creates_and_reloads_125_person_party_room_snapshot(self):
        response = self.client.post(
            reverse("runs:list"),
            data=json.dumps({
                "provider": "scripted",
                "seed": 20261215,
                "scenario": "ratio_staffed_hotel",
                "staff_roster": [person.model_dump(mode="json") for person in roster_fixture()],
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 201, response.json())
        payload = response.json()
        self.assertEqual(payload["scenario"], "ratio_staffed_hotel")
        self.assertEqual((payload["staff_count"], payload["guest_count"], payload["person_count"]),
                         (25, 100, 125))
        self.assertEqual(payload["staff_room_count"], 9)
        self.assertEqual((payload["guest_room_count"], payload["total_bedroom_count"]),
                         (payload["party_count"], payload["party_count"] + 9))

        run = Run.objects.get(pk=payload["id"])
        self.assertEqual(run.people.count(), 125)
        self.assertEqual(run.people.filter(role=Person.Role.STAFF).count(), 25)
        self.assertEqual(run.people.filter(role=Person.Role.GUEST).count(), 100)
        self.assertEqual(run.locations.filter(designated_staff_bedroom=False,
                                              party_code__gt="").count(), payload["party_count"])
        self.assertEqual(run.locations.filter(designated_staff_bedroom=True).count(), 9)
        expected_staff = {
            item.code: (item.job_code.value, item.schedule_code.value, item.supervisor_code)
            for item in roster_fixture()
        }
        actual_staff = {
            code: (job_code, schedule_code, supervisor_code)
            for code, job_code, schedule_code, supervisor_code in run.people.filter(
                role=Person.Role.STAFF,
            ).order_by("code").values_list(
                "code", "job_code", "staff_schedule_code", "supervisor__code",
            )
        }
        self.assertEqual(actual_staff, expected_staff)

        detail = self.client.get(reverse("runs:detail", args=[run.pk]))
        self.assertEqual(detail.status_code, 200)
        persisted = detail.json()
        self.assertEqual(persisted["scenario"], "ratio_staffed_hotel")
        self.assertEqual(persisted["staff_room_count"], 9)
        self.assertEqual(len(persisted["people"]), 125)
        self.assertEqual(sum(person["role"] == "staff" for person in persisted["people"]), 25)
        self.assertEqual(sum(person["role"] == "guest" for person in persisted["people"]), 100)
        self.assertEqual(sum(room["designated_staff_bedroom"] for room in persisted["locations"]), 9)
        guest_rooms = [room for room in persisted["locations"] if room["party_code"]]
        self.assertEqual(len(guest_rooms), payload["party_count"])
        self.assertEqual({room["party_code"] for room in guest_rooms},
                         {person["party_code"] for person in persisted["people"]
                          if person["role"] == "guest"})
        bedrooms = [room for room in persisted["locations"] if room["sleeping_capacity"] is not None]
        self.assertEqual(len(bedrooms), payload["party_count"] + 9)
        self.assertEqual(payload["bedroom_floor_count"], (len(bedrooms) + 19) // 20)
        self.assertEqual({room["floor"] for room in bedrooms},
                         set(range(1, payload["bedroom_floor_count"] + 1)))
        self.assertLessEqual(max(sum(room["floor"] == floor for room in bedrooms)
                                 for floor in range(1, payload["bedroom_floor_count"] + 1)), 20)
        staff_bedrooms = [room for room in bedrooms if room["designated_staff_bedroom"]]
        self.assertEqual(len(staff_bedrooms), 9)
        for room in staff_bedrooms:
            self.assertEqual(room["access_roles"], ["staff"])
            self.assertEqual(room["known_to_roles"], ["staff"])
            self.assertEqual(room["sleeping_capacity"], 2)
        guest_bedrooms = [room for room in bedrooms if not room["designated_staff_bedroom"]]
        for room in guest_bedrooms:
            self.assertEqual(room["occupant_capacity"], 6)
            self.assertEqual(room["sleeping_capacity"], 3)
        locations_by_code = {location["id"]: location for location in persisted["locations"]}
        adjacency = {}
        for edge in persisted["connections"]:
            adjacency.setdefault(edge["origin"], set()).add(edge["destination"])
            expected_door = doorway_between(
                locations_by_code[edge["origin"]]["map_geometry"],
                locations_by_code[edge["destination"]]["map_geometry"],
            )
            self.assertIsNotNone(expected_door)
            self.assertIsNotNone(edge["door"])
            self.assertEqual(edge["door"], expected_door)

        def can_reach(start, target):
            pending = [start]
            visited = set()
            while pending:
                current = pending.pop()
                if current == target:
                    return True
                if current in visited:
                    continue
                visited.add(current)
                pending.extend(adjacency.get(current, set()) - visited)
            return False

        for room in bedrooms:
            self.assertGreaterEqual(grid_capacity(room["map_geometry"]), room["occupant_capacity"])
            corridor = f"corridor-f{room['floor']}"
            self.assertIn(corridor, adjacency.get(room["id"], set()))
            self.assertIn(room["id"], adjacency.get(corridor, set()))
            self.assertTrue(can_reach(room["id"], "stairs-f0"))
            self.assertTrue(can_reach("stairs-f0", room["id"]))
        for floor in range(1, payload["bedroom_floor_count"] + 1):
            corridor = f"corridor-f{floor}"
            stairs = f"stairs-f{floor}"
            lower_stairs = f"stairs-f{floor - 1}"
            self.assertIn(corridor, adjacency.get(stairs, set()))
            self.assertIn(stairs, adjacency.get(corridor, set()))
            self.assertIn(stairs, adjacency.get(lower_stairs, set()))
            self.assertIn(lower_stairs, adjacency.get(stairs, set()))
        self.assertFalse(any(
            option["kind"] == "staff_room_coallocation"
            for decision in payload["pending_decisions"]
            for option in decision["packet"]["options"]
        ))

        repeated = self.client.post(
            reverse("runs:list"),
            data=json.dumps({
                "provider": "scripted", "seed": 20261215,
                "scenario": "ratio_staffed_hotel",
                "staff_roster": [person.model_dump(mode="json") for person in roster_fixture()],
            }),
            content_type="application/json",
        )
        self.assertEqual(repeated.status_code, 201, repeated.json())
        repeated_people = self.client.get(reverse("runs:detail", args=[repeated.json()["id"]])).json()["people"]
        self.assertEqual(
            [(person["id"], person["party_code"]) for person in persisted["people"]
             if person["role"] == "guest"],
            [(person["id"], person["party_code"]) for person in repeated_people
             if person["role"] == "guest"],
        )

    def test_ratio_run_creation_remains_supported_when_a_family_has_a_coverage_gap(self):
        roster = [member for member in roster_fixture()
                  if member.job_code != StaffJobName.HOUSEKEEPER]
        body = {
            "provider": "scripted", "seed": 20261220,
            "scenario": "ratio_staffed_hotel",
            "staff_roster": [member.model_dump(mode="json") for member in roster],
        }

        preflight = self.client.post(
            reverse("people-roster:validate"),
            data=json.dumps({"staff_roster": body["staff_roster"]}),
            content_type="application/json",
        )

        self.assertEqual(preflight.status_code, 200, preflight.json())
        self.assertTrue(preflight.json()["structural_valid"])
        self.assertFalse(preflight.json()["family_post_coverage_complete"])
        self.assertTrue(preflight.json()["ratio_run_creation_supported"])

        response = self.client.post(
            reverse("runs:list"), data=json.dumps(body), content_type="application/json",
        )

        self.assertEqual(response.status_code, 201, response.json())
        created_payload = response.json()
        preflight_payload = preflight.json()
        self.assertIs(created_payload.get("structural_valid"), preflight_payload["structural_valid"])
        for key in (
                "staff_count", "guest_count", "total_count", "family_counts", "family_gaps",
                "cook_window_gaps", "structural_errors", "family_post_coverage_complete",
                "cook_meal_coverage_complete", "coverage_scope", "current_run_person_limit",
                "within_current_run_person_limit", "ratio_run_creation_supported",
                "resolved_staff_room_count", "ratio_run_creation_reason"):
            with self.subTest(response_field=key):
                self.assertEqual(created_payload.get(key), preflight_payload[key])
        self.assertFalse(created_payload["family_post_coverage_complete"])
        self.assertTrue(created_payload["ratio_run_creation_supported"])
        run = Run.objects.get(pk=response.json()["id"])
        self.assertEqual(run.people.filter(role=Person.Role.STAFF).count(), len(roster))
        cleaning_tasks = run.staff_tasks.filter(template_code=StaffWorkName.GUEST_ROOM_CLEANING.value)
        self.assertFalse(cleaning_tasks.exists())
        self.assertFalse(cleaning_tasks.filter(owner__isnull=False).exists())

    def test_ratio_run_rejects_staff_code_colliding_with_generated_guest_before_persisting(self):
        roster = [person.model_dump(mode="json") for person in roster_fixture()]
        manager_code = next(person["code"] for person in roster
                            if person["job_code"] == StaffJobName.HOTEL_MANAGER.value)
        for person in roster:
            if person["code"] == manager_code:
                person["code"] = "guest-001"
            if person["supervisor_code"] == manager_code:
                person["supervisor_code"] = "guest-001"
        body = {
            "provider": "scripted", "seed": 20261221,
            "scenario": "ratio_staffed_hotel", "staff_roster": roster,
        }

        preflight = self.client.post(
            reverse("people-roster:validate"),
            data=json.dumps({"staff_roster": roster}),
            content_type="application/json",
        )
        response = self.client.post(
            reverse("runs:list"), data=json.dumps(body), content_type="application/json",
        )

        self.assertEqual(preflight.status_code, 200, preflight.json())
        errors = preflight.json()["structural_errors"]
        self.assertIn("reserved_guest_person_code", {error["code"] for error in errors})
        self.assertFalse(preflight.json()["ratio_run_creation_supported"])
        self.assertEqual(response.status_code, 400, response.json())
        self.assertEqual(Run.objects.count(), 0)

    def test_ratio_run_preserves_explicit_staff_room_override(self):
        response = self.client.post(
            reverse("runs:list"),
            data=json.dumps({
                "provider": "scripted", "seed": 20261216,
                "scenario": "ratio_staffed_hotel", "staff_room_count": 2,
                "staff_roster": [person.model_dump(mode="json") for person in roster_fixture()],
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 201, response.json())
        run = Run.objects.get(pk=response.json()["id"])
        self.assertEqual(run.staff_room_count, 2)
        self.assertEqual(run.locations.filter(designated_staff_bedroom=True).count(), 2)
        self.assertEqual(self.client.get(reverse("runs:detail", args=[run.pk])).json()
                         ["staff_room_count"], 2)

    def test_ratio_run_rejects_invalid_staff_room_counts_without_persisting(self):
        for staff_room_count in (True, -1, 32768):
            with self.subTest(staff_room_count=staff_room_count):
                response = self.client.post(
                    reverse("runs:list"),
                    data=json.dumps({
                        "provider": "scripted", "seed": 20261217,
                        "scenario": "ratio_staffed_hotel",
                        "staff_room_count": staff_room_count,
                        "staff_roster": [person.model_dump(mode="json")
                                         for person in roster_fixture()],
                    }),
                    content_type="application/json",
                )

                self.assertEqual(response.status_code, 400, response.json())
                self.assertEqual(Run.objects.count(), 0)

    def test_ratio_run_with_zero_or_six_staff_rooms_never_advertises_coallocation(self):
        for staff_room_count in (0, 6):
            with self.subTest(staff_room_count=staff_room_count):
                response = self.client.post(
                    reverse("runs:list"),
                    data=json.dumps({
                        "provider": "scripted", "seed": 20261218 + staff_room_count,
                        "scenario": "ratio_staffed_hotel",
                        "staff_room_count": staff_room_count,
                        "staff_roster": [person.model_dump(mode="json")
                                         for person in roster_fixture()],
                    }),
                    content_type="application/json",
                )

                self.assertEqual(response.status_code, 201, response.json())
                run = Run.objects.get(pk=response.json()["id"])
                self.assertEqual(run.staff_room_count, staff_room_count)
                self.assertFalse(any(
                    option["kind"] == "staff_room_coallocation"
                    for decision in response.json()["pending_decisions"]
                    for option in decision["packet"]["options"]
                ))

    def test_ratio_run_rejects_person_count_that_could_disagree_with_roster(self):
        response = self.client.post(
            reverse("runs:list"),
            data=json.dumps({
                "provider": "scripted",
                "scenario": "ratio_staffed_hotel",
                "person_count": 125,
                "staff_roster": [person.model_dump(mode="json") for person in roster_fixture()],
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(Run.objects.count(), 0)

    def test_reopening_preserves_historical_closure_for_later_report_schedule(self):
        run = create_storm_hotel_run(person_count=12, seed=2206, provider="scripted",
                                     scenario=INJECTED_BREAKFAST_REPORT_SCENARIO)
        restaurant = run.locations.get(code="restaurant")
        first_sequence = run.events.order_by("-sequence").first().sequence + 1
        closure = WorldEvent.objects.create(
            run=run, sequence=first_sequence, simulation_time=INJECTED_BREAKFAST_STOCKOUT_AT,
            kind=ScenarioEventName.RESTAURANT_MEAL_SERVICE_CLOSED.value, location=restaurant,
            payload={"effective_at": INJECTED_BREAKFAST_STOCKOUT_AT},
        )
        WorldEvent.objects.create(
            run=run, sequence=first_sequence + 1, simulation_time=INJECTED_BREAKFAST_STOCKOUT_AT + 600,
            kind=ScenarioEventName.RESTAURANT_MEAL_SERVICE_REOPENED.value, location=restaurant,
            causal_event_sequence=closure.sequence,
            payload={"effective_at": INJECTED_BREAKFAST_STOCKOUT_AT + 600},
        )
        WorldEvent.objects.create(
            run=run, sequence=first_sequence + 2, simulation_time=INJECTED_BREAKFAST_REPORT_AT,
            kind=ScenarioEventName.HEAD_CHEF_REPORTED_FOOD_STOCKOUT.value,
            actors=["staff-head-chef", "staff-manager"], location=run.locations.get(code="manager-office"),
            causal_event_sequence=closure.sequence,
            payload={"effective_at": INJECTED_BREAKFAST_STOCKOUT_AT},
        )
        run.simulation_time = INJECTED_BREAKFAST_REPORT_AT + 60
        run.save(update_fields=["simulation_time"])

        scheduled, active_outage_at = _scenario_event_schedule(run)

        self.assertIsNone(active_outage_at)
        self.assertEqual(scheduled, [])

    def test_run_detail_explains_fresh_and_expired_decision_claims(self):
        run = create_run(person_count=12, seed=20261233, provider="scripted")
        boundary = run.boundaries.get(status=Boundary.Status.FROZEN)
        fresh, stale, pending = list(boundary.decisions.order_by("id")[:3])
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

    def test_create_run_rejects_population_that_cannot_include_one_guest(self):
        response = self.client.post(
            reverse("runs:list"),
            data=json.dumps({"provider": "scripted", "person_count": 11, "seed": 22}),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("between 12 and 112", response.json()["message"])
        self.assertEqual(Run.objects.count(), 0)

    def test_run_creation_keeps_hotel_variants_explicit_and_defaults_to_ordinary_hotel(self):
        ordinary = self.client.post(
            reverse("runs:list"), data=json.dumps({"provider": "scripted", "seed": 2201}),
            content_type="application/json",
        )
        prototype = self.client.post(
            reverse("runs:list"), data=json.dumps({"provider": "scripted", "seed": 2202,
                                                   "scenario": "injected_breakfast_report"}),
            content_type="application/json",
        )

        self.assertEqual(ordinary.status_code, 201)
        self.assertEqual(prototype.status_code, 201)
        self.assertEqual(ordinary.json()["scenario"], "storm_hotel")
        self.assertEqual(prototype.json()["scenario"], "injected_breakfast_report")
        self.assertEqual(Run.objects.get(pk=ordinary.json()["id"]).scenario, "storm_hotel")
        self.assertEqual(Run.objects.get(pk=prototype.json()["id"]).scenario,
                         "injected_breakfast_report")

    def test_time_sharing_opt_in_is_snapshotted_and_visible_only_when_requested(self):
        response = self.client.post(
            reverse("runs:list"),
            data=json.dumps({"provider": "scripted", "seed": 2205,
                             "scenario": "management_coverage_control",
                             "person_count": 112, "staff_room_count": 6,
                             "staff_room_time_sharing_enabled": True}),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 201, response.json())
        run = Run.objects.get(pk=response.json()["id"])
        self.assertIs(run.staff_room_time_sharing_enabled, True)
        self.assertEqual(run.staff_sleeping_places.count(), 12)
        self.assertIs(response.json()["staff_room_time_sharing_enabled"], True)
        self.assertIs(self.client.get(reverse("runs:detail", args=[run.pk])).json()
                      ["staff_room_time_sharing_enabled"], True)
        listed = self.client.get(reverse("runs:list")).json()["runs"]
        self.assertIs(listed[0]["staff_room_time_sharing_enabled"], True)

        ordinary = self.client.post(
            reverse("runs:list"), data=json.dumps({"provider": "scripted", "seed": 2206}),
            content_type="application/json",
        )
        self.assertEqual(ordinary.status_code, 201, ordinary.json())
        self.assertIs(ordinary.json()["staff_room_time_sharing_enabled"], False)

    def test_time_sharing_rejects_non_boolean_and_unsupported_scenarios(self):
        for supplied in (1, "true", None):
            response = self.client.post(
                reverse("runs:list"), data=json.dumps({"provider": "scripted",
                    "staff_room_time_sharing_enabled": supplied}), content_type="application/json",
            )
            self.assertEqual(response.status_code, 400)
            self.assertIn("must be a boolean", response.json()["message"])

        response = self.client.post(
            reverse("runs:list"), data=json.dumps({"provider": "scripted",
                "staff_room_time_sharing_enabled": True, "staff_room_count": 6}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("management coverage scenario", response.json()["message"])

    def test_run_creation_persists_custom_meal_and_cook_break_schedule(self):
        schedule = {
            "meal_windows": {"dinner": {"start_seconds": 20 * 3_600,
                                         "end_seconds": 22 * 3_600}},
            "staff_breaks": {
                "overnight_cook_early": {"start_seconds": 22 * 3_600,
                                          "end_seconds": 23 * 3_600},
                "overnight_cook_late": {"start_seconds": 23 * 3_600,
                                         "end_seconds": 24 * 3_600},
            },
        }

        response = self.client.post(
            reverse("runs:list"),
            data=json.dumps({"provider": "scripted", "seed": 2203, "schedule": schedule,
                             "observation_end_seconds": 23 * 3_600,
                             "staff_room_offer_response_seconds": 240}),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 201, response.json())
        run = Run.objects.get(pk=response.json()["id"])
        self.assertEqual(run.schedule["meal_windows"]["dinner"], schedule["meal_windows"]["dinner"])
        self.assertEqual(run.schedule["staff_breaks"]["overnight_cook_late"],
                         schedule["staff_breaks"]["overnight_cook_late"])
        self.assertEqual(run.staff_room_offer_response_seconds, 240)
        self.assertEqual(response.json()["staff_room_offer_response_seconds"], 240)
        self.assertEqual(self.client.get(reverse("runs:detail", args=[run.pk])).json()
                         ["staff_room_offer_response_seconds"], 240)
        listed = self.client.get(reverse("runs:list")).json()["runs"]
        self.assertEqual(listed[0]["staff_room_offer_response_seconds"], 240)
        self.assertEqual(run.observation_end_seconds, 23 * 3_600)
        self.assertEqual(response.json()["schedule"], run.schedule)
        self.assertEqual(run.events.filter(kind="observation_window_started").count(), 1)
        packet = response.json()["pending_decisions"][0]["packet"]
        self.assertEqual(packet["meal_service_windows"]["dinner"]["start_seconds"], 20 * 3_600)
        self.assertEqual(packet["meal_service_windows"]["dinner"]["end_seconds"], 22 * 3_600)

    def test_run_creation_rejects_invalid_offer_response_duration(self):
        for value in (0, -1, True, 1.5):
            with self.subTest(value=value):
                response = self.client.post(
                    reverse("runs:list"),
                    data=json.dumps({"provider": "scripted",
                                     "staff_room_offer_response_seconds": value}),
                    content_type="application/json",
                )
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()["error"], "invalid_request")

    def test_run_creation_rejects_unknown_scenario_before_persisting(self):
        response = self.client.post(
            reverse("runs:list"), data=json.dumps({"provider": "scripted", "scenario": "outbreak"}),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("supported storm-hotel variants", response.json()["message"])
        self.assertEqual(Run.objects.count(), 0)


class RunSandboxSettingsLeaseConcurrencyTests(TransactionTestCase):
    def test_settings_wait_for_an_inflight_lease_renewal_before_editing(self):
        run = create_run(person_count=12, seed=8217, provider="scripted",
                         guest_room_cleaning_seconds=900)
        owner_id = uuid4()
        generation = acquire_run_lease(run.pk, owner_id, lease_seconds=60)
        lease = RunRuntimeLease.objects.get(run=run)
        lease.lease_expires_at = timezone.now() - timedelta(seconds=1)
        lease.save(update_fields=["lease_expires_at"])

        renewal_locked = threading.Event()
        finish_renewal = threading.Event()
        settings_lease_query_started = threading.Event()
        response_ready = threading.Event()
        renewal_errors = []
        request_errors = []
        responses = []

        def renew_lease_in_transaction():
            close_old_connections()
            try:
                with transaction.atomic():
                    current = RunRuntimeLease.objects.select_for_update().get(run_id=run.pk)
                    current.lease_expires_at = timezone.now() + timedelta(seconds=60)
                    current.save(update_fields=["lease_expires_at"])
                    renewal_locked.set()
                    if not finish_renewal.wait(10):
                        raise TimeoutError("test did not release the lease renewal")
            except Exception as error:
                renewal_errors.append(error)
            finally:
                close_old_connections()

        def update_settings():
            close_old_connections()
            try:
                def observe_lease_query(execute, sql, params, many, context):
                    if "world_runruntimelease" in sql.lower():
                        settings_lease_query_started.set()
                    return execute(sql, params, many, context)

                with connection.execute_wrapper(observe_lease_query):
                    response = Client().post(
                        reverse("runs:sandbox-settings", args=[run.pk]),
                        data=json.dumps({"guest_room_cleaning_seconds": 300}),
                        content_type="application/json",
                    )
                responses.append(response)
            except Exception as error:
                request_errors.append(error)
            finally:
                response_ready.set()
                close_old_connections()

        renewal_thread = threading.Thread(target=renew_lease_in_transaction)
        request_thread = threading.Thread(target=update_settings)
        renewal_thread.start()
        try:
            self.assertTrue(renewal_locked.wait(5), "renewal did not lock and update the lease")
            request_thread.start()
            self.assertTrue(settings_lease_query_started.wait(5), "settings did not read the lease row")
            self.assertFalse(response_ready.wait(0.2), "settings bypassed the locked lease row")
        finally:
            finish_renewal.set()
            renewal_thread.join(5)
            if request_thread.ident is not None:
                request_thread.join(5)

        self.assertFalse(renewal_thread.is_alive(), "lease renewal transaction did not finish")
        self.assertFalse(request_thread.is_alive(), "settings request did not finish")
        self.assertEqual(renewal_errors, [])
        self.assertEqual(request_errors, [])
        self.assertEqual(len(responses), 1)
        self.assertEqual(responses[0].status_code, 409, responses[0].content)
        run.refresh_from_db()
        self.assertEqual(run.guest_room_cleaning_seconds, 900)
        release_run_lease(run.pk, owner_id, generation)

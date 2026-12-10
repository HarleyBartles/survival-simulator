import json

from django.test import TestCase
from django.urls import reverse

from world.codex import CONTRACT_ID, CONTRACT_VERSION
from world.map_layout import GRID_MARGIN, GRID_PITCH, grid_capacity


class HotelRunApiTests(TestCase):
    def test_codex_endpoint_explains_profile_scales_and_activity_effects(self):
        response = self.client.get(reverse("codex"))

        self.assertEqual(response.status_code, 200)
        codex = response.json()
        self.assertEqual(codex["contract_id"], CONTRACT_ID)
        self.assertEqual(codex["contract_version"], CONTRACT_VERSION)
        self.assertIn("No current fatigue pressure", codex["pressures"]["fatigue"]["zero"])
        self.assertIn("Highest defined fatigue urgency", codex["pressures"]["fatigue"]["one"])
        self.assertIn("informs choice only", codex["traits"]["composure"]["mechanical_effect"])
        self.assertIn("Least able", codex["traits"]["composure"]["zero"])
        self.assertIn("Most able", codex["traits"]["composure"]["one"])
        self.assertIn("signed change", codex["terms"]["activity_effect"])
        self.assertIn("clamped to 0 through 1", codex["terms"]["activity_effect"])
        self.assertIn("privacy", codex["terms"])
        self.assertIn("0 means no privacy", codex["terms"]["privacy"])
        self.assertIn("1 means full privacy", codex["terms"]["privacy"])
        self.assertIn("0 means no social opportunity", codex["terms"]["social_opportunity"])
        self.assertIn("1 means the highest modeled opportunity", codex["terms"]["social_opportunity"])
        self.assertIn("source-attributed", codex["terms"]["evidence"])
        self.assertIn("Observed, reported, experienced, or generated", codex["terms"]["evidence_kind"])
        self.assertEqual(codex["activities"]["rest"]["duration_seconds"], 1200)
        self.assertEqual(codex["settings"]["private"]["privacy"], 0.95)

    def test_100_person_floor_plan_fits_people_and_connects_spaces_at_doors(self):
        created = self.client.post(
            reverse("run-list"),
            data=json.dumps({"provider": "scripted", "person_count": 100, "seed": 20261209}),
            content_type="application/json",
        )

        self.assertEqual(created.status_code, 201)
        run_id = created.json()["id"]
        run = self.client.get(reverse("run-detail", args=[run_id])).json()
        locations = {item["id"]: item for item in run["locations"]}
        for item in locations.values():
            box = item["map_geometry"]
            fit_columns = (box["width"] - 2 * GRID_MARGIN) // GRID_PITCH + 1
            fit_rows = (box["height"] - 2 * GRID_MARGIN) // GRID_PITCH + 1
            self.assertGreaterEqual(fit_columns * fit_rows, item["occupant_capacity"], item["id"])
        occupancy = {}
        for person in run["people"]:
            occupancy[person["location_id"]] = occupancy.get(person["location_id"], 0) + 1
        self.assertTrue(all(count <= locations[code]["occupant_capacity"]
                            for code, count in occupancy.items()))
        for floor in (1, 2):
            rooms = [item for item in run["locations"]
                     if item["floor"] == floor and item["id"].startswith("room-")]
            corridor = locations[f"corridor-f{floor}"]["map_geometry"]
            self.assertEqual(corridor["x"] + corridor["width"],
                             max(room["map_geometry"]["x"] + room["map_geometry"]["width"]
                                 for room in rooms))
            rows = {}
            for room in rooms:
                rows.setdefault(room["map_geometry"]["y"], []).append(room["map_geometry"])
            for row in rows.values():
                row.sort(key=lambda box: box["x"])
                for left, right in zip(row, row[1:]):
                    self.assertEqual(left["x"] + left["width"], right["x"])

        stairs = [item for item in run["locations"] if item["id"].startswith("stairs-f")]
        self.assertEqual(len({tuple(sorted(item["map_geometry"].items())) for item in stairs}), 1)

        for edge in run["connections"]:
            from_space = locations[edge["origin"]]
            to_space = locations[edge["destination"]]
            if from_space["floor"] == to_space["floor"]:
                first = from_space["map_geometry"]
                second = to_space["map_geometry"]
                door = edge["door"]
                if door["axis"] == "vertical":
                    shared_x = [first["x"] + first["width"]] if first["x"] + first["width"] == second["x"] else []
                    if second["x"] + second["width"] == first["x"]:
                        shared_x.append(first["x"])
                    self.assertTrue(shared_x)
                    self.assertIn(door["x"], shared_x)
                    self.assertLessEqual(max(first["y"], second["y"]), door["y"])
                    self.assertLessEqual(door["y"], min(first["y"] + first["height"],
                                                         second["y"] + second["height"]))
                else:
                    shared_y = [first["y"] + first["height"]] if first["y"] + first["height"] == second["y"] else []
                    if second["y"] + second["height"] == first["y"]:
                        shared_y.append(first["y"])
                    self.assertTrue(shared_y)
                    self.assertIn(door["y"], shared_y)
                    self.assertLessEqual(max(first["x"], second["x"]), door["x"])
                    self.assertLessEqual(door["x"], min(first["x"] + first["width"],
                                                         second["x"] + second["width"]))
            else:
                self.assertTrue(edge["origin"].startswith("stairs-f"))
                self.assertTrue(edge["destination"].startswith("stairs-f"))
                self.assertEqual(from_space["map_geometry"], to_space["map_geometry"])
        self.assertGreaterEqual(grid_capacity(locations["corridor-f0"]["map_geometry"]), 100)

    def test_new_run_starts_at_six_pm_with_frozen_person_specific_choices(self):
        created = self.client.post(
            reverse("run-list"),
            data=json.dumps({"provider": "scripted"}),
            content_type="application/json",
        )

        self.assertEqual(created.status_code, 201)
        run_id = created.json()["id"]
        detail = self.client.get(reverse("run-detail", args=[run_id])).json()

        self.assertEqual(detail["simulation_time"], 18 * 60 * 60)
        self.assertEqual(detail["clock"], "18:00:00")
        self.assertTrue(detail["pending_decisions"])
        self.assertTrue(all(request["packet"]["options"] for request in detail["pending_decisions"]))
        self.assertEqual(len({request["packet"]["person"]["id"] for request in detail["pending_decisions"]}),
                         len(detail["pending_decisions"]))

    def test_scripted_answers_apply_once_and_advance_with_simpy_time(self):
        created = self.client.post(
            reverse("run-list"), data=json.dumps({"provider": "scripted"}), content_type="application/json")
        run_id = created.json()["id"]

        resolved = self.client.post(reverse("run-resolve", args=[run_id]),
                                    data=json.dumps({"provider": "scripted"}),
                                    content_type="application/json")
        self.assertEqual(resolved.status_code, 200)
        self.assertGreater(resolved.json()["activities_started"], 0)

        advanced = self.client.post(reverse("run-advance", args=[run_id]), content_type="application/json")
        self.assertEqual(advanced.status_code, 200)
        self.assertGreater(advanced.json()["simulation_time"], 18 * 60 * 60)
        self.assertGreaterEqual(advanced.json()["event_count"], 1)

        repeated = self.client.post(reverse("run-resolve", args=[run_id]),
                                    data=json.dumps({"provider": "scripted"}),
                                    content_type="application/json")
        self.assertEqual(repeated.status_code, 409)

    def test_identical_person_codes_in_separate_runs_can_hold_open_activities(self):
        def create_and_resolve():
            created = self.client.post(
                reverse("run-list"),
                data=json.dumps({"provider": "scripted", "person_count": 6, "seed": 20261209}),
                content_type="application/json",
            )
            self.assertEqual(created.status_code, 201)
            run_id = created.json()["id"]
            resolved = self.client.post(
                reverse("run-resolve", args=[run_id]),
                data=json.dumps({"provider": "scripted"}),
                content_type="application/json",
            )
            return resolved

        first = create_and_resolve()
        second = create_and_resolve()

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)

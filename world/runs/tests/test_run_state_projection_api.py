from django.test import TestCase
from django.urls import reverse
from world.map_layout import SELECTED_MARKER_RADIUS, grid_capacity, marker_grid_for
from world.models import Activity, Person
from world.room_inventory import make_room_inventory
from world.services import _snapshot
from world.services import route_between
import json
from .support import create_run


MINIMUM_MARKER_CLEARANCE = 2

class RunStateProjectionApiTests(TestCase):
    def test_frozen_packets_summarize_only_the_decision_owners_road_knowledge(self):
        run = create_run(person_count=12, seed=19, provider="scripted")
        decisions = {item.person.code: item.packet for item in
                     run.boundaries.order_by("sequence").first().decisions.select_related("person")}

        manager_claims = decisions["staff-manager"]["known_understanding"]
        guest_claims = decisions["guest-001"]["known_understanding"]
        self.assertEqual([(claim["subject_id"], claim["status"], claim["value"])
                          for claim in manager_claims], [("road", "consistent", "closed")])
        self.assertEqual(guest_claims, [])
        manager_profile = decisions["staff-manager"]["person"]["staff_profile"]
        self.assertEqual(manager_profile["job_code"], "hotel_manager")
        self.assertIsNone(manager_profile["reports_to"])
        self.assertNotIn("direct_reports", manager_profile)
        manager_profile = decisions["staff-manager"]["person"]["staff_profile"]
        self.assertEqual(manager_profile["job_code"], "hotel_manager")
        self.assertIsNone(manager_profile["reports_to"])
        self.assertNotIn("direct_reports", manager_profile)

    def test_100_person_floor_plan_fits_people_and_connects_spaces_at_doors(self):
        created = self.client.post(
            reverse("runs:list"),
            data=json.dumps({"provider": "scripted", "person_count": 100, "seed": 20261209}),
            content_type="application/json",
        )

        self.assertEqual(created.status_code, 201)
        run_id = created.json()["id"]
        run = self.client.get(reverse("runs:detail", args=[run_id])).json()
        locations = {item["id"]: item for item in run["locations"]}
        for item in locations.values():
            box = item["map_geometry"]
            self.assertGreaterEqual(grid_capacity(box), item["occupant_capacity"], item["id"])
        occupancy = {}
        for person in run["people"]:
            occupancy[person["location_id"]] = occupancy.get(person["location_id"], 0) + 1
        self.assertTrue(all(count <= locations[code]["occupant_capacity"]
                            for code, count in occupancy.items()))
        guest_parties = {person["party_code"] for person in run["people"]
                         if person["role"] == Person.Role.GUEST}
        bedrooms = [item for item in run["locations"] if item["sleeping_capacity"] is not None]
        guest_floors = sorted({item["floor"] for item in bedrooms})
        self.assertEqual(guest_floors, list(range(1, len(guest_floors) + 1)))
        self.assertEqual(len(guest_floors), len(guest_parties) // 20 + 1)
        self.assertTrue(all(sum(item["floor"] == floor for item in bedrooms) == 20
                            for floor in guest_floors))
        assigned_rooms = [item for item in bedrooms if item["party_code"]]
        self.assertCountEqual([item["party_code"] for item in assigned_rooms], guest_parties)
        self.assertTrue(all(item["sleeping_capacity"] == 3 for item in bedrooms))
        housekeeping_targets = {item["target_id"] for item in run["staff_tasks"]
                                if item["template_code"] == "guest_room_cleaning"}
        self.assertEqual(housekeeping_targets, set())
        for location in locations.values():
            box = location["map_geometry"]
            grid = location["marker_grid"]
            self.assertLessEqual(location["occupant_capacity"], grid_capacity(box), location["id"])
            self.assertEqual(len(grid["slots"]), occupancy.get(location["id"], 0), location["id"])
            for slot in grid["slots"]:
                self.assertGreaterEqual(slot["x"] - SELECTED_MARKER_RADIUS, box["x"], location["id"])
                self.assertLessEqual(slot["x"] + SELECTED_MARKER_RADIUS,
                                     box["x"] + box["width"], location["id"])
                self.assertGreaterEqual(slot["y"] - SELECTED_MARKER_RADIUS, box["y"], location["id"])
                self.assertLessEqual(slot["y"] + SELECTED_MARKER_RADIUS,
                                     box["y"] + box["height"], location["id"])
            minimum_spacing_squared = (2 * SELECTED_MARKER_RADIUS + MINIMUM_MARKER_CLEARANCE) ** 2
            for first_index, first in enumerate(grid["slots"]):
                for second in grid["slots"][first_index + 1:]:
                    distance_squared = (first["x"] - second["x"]) ** 2 + (first["y"] - second["y"]) ** 2
                    self.assertGreaterEqual(distance_squared, minimum_spacing_squared, location["id"])
            capacity_grid = marker_grid_for(box, location["occupant_capacity"])
            self.assertEqual(capacity_grid["display_count"], location["occupant_capacity"], location["id"])
            capacity_slots = capacity_grid["slots"]
            for slot in capacity_slots:
                self.assertGreaterEqual(slot["x"] - SELECTED_MARKER_RADIUS, box["x"], location["id"])
                self.assertLessEqual(slot["x"] + SELECTED_MARKER_RADIUS,
                                     box["x"] + box["width"], location["id"])
                self.assertGreaterEqual(slot["y"] - SELECTED_MARKER_RADIUS, box["y"], location["id"])
                self.assertLessEqual(slot["y"] + SELECTED_MARKER_RADIUS,
                                     box["y"] + box["height"], location["id"])
            for first_index, first in enumerate(capacity_slots):
                for second in capacity_slots[first_index + 1:]:
                    distance_squared = (first["x"] - second["x"]) ** 2 + (first["y"] - second["y"]) ** 2
                    self.assertGreaterEqual(distance_squared, minimum_spacing_squared, location["id"])
        kitchen = locations["kitchen"]
        self.assertEqual(kitchen["access_roles"], ["staff"])
        self.assertLess(locations["lounge"]["x"], locations["restaurant"]["x"])
        for origin, destination in (("restaurant", "kitchen"), ("kitchen", "staff-room"),
                                    ("staff-room", "reception"), ("reception", "lobby")):
            edge = next(item for item in run["connections"]
                        if item["origin"] == origin and item["destination"] == destination)
            self.assertIsNotNone(edge["door"], f"{origin} to {destination} must meet at a door")
        self.assertTrue(any(edge["origin"] == "staff-room" and edge["destination"] == "kitchen"
                            for edge in run["connections"]))
        graph = {}
        for edge in run["connections"]:
            graph.setdefault(edge["origin"], []).append((edge["destination"], edge["travel_seconds"]))
        self.assertEqual(route_between(graph, "staff-room", "kitchen"),
                         [{"to": "kitchen", "seconds": 30}])
        room_by_party = {item["party_code"]: item["id"] for item in assigned_rooms}
        for person in run["people"]:
            if person["role"] == Person.Role.GUEST:
                self.assertIsNotNone(route_between(graph, person["location_id"],
                                                   room_by_party[person["party_code"]]))
        for floor in guest_floors:
            rooms = [item for item in run["locations"]
                     if item["floor"] == floor and item["sleeping_capacity"] is not None]
            self.assertEqual(len(rooms), 20)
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

        ground_floor = [item for item in locations.values() if item["floor"] == 0]
        for index, first in enumerate(ground_floor):
            first_box = first["map_geometry"]
            for second in ground_floor[index + 1:]:
                second_box = second["map_geometry"]
                overlap_x = min(first_box["x"] + first_box["width"],
                                second_box["x"] + second_box["width"]) - max(first_box["x"], second_box["x"])
                overlap_y = min(first_box["y"] + first_box["height"],
                                second_box["y"] + second_box["height"]) - max(first_box["y"], second_box["y"])
                self.assertFalse(overlap_x > 0 and overlap_y > 0,
                                 f"{first['id']} overlaps {second['id']}")

    def test_synthetic_inventory_reaches_floor_ten_without_a_larger_run(self):
        party_codes = [f"party-{index:03}" for index in range(1, 182)]

        inventory = make_room_inventory(party_codes=party_codes, rooms_per_floor=20, seed=20261210)

        floor_ten = [item for item in inventory if item[0] == 10]
        self.assertEqual(len(floor_ten), 20)
        self.assertEqual({item[0] for item in inventory}, set(range(1, 11)))
        vacancies_by_floor = [sum(item[2] is None for item in inventory if item[0] == floor)
                              for floor in range(1, 11)]
        self.assertEqual(sum(vacancies_by_floor), 19)
        self.assertLessEqual(max(vacancies_by_floor) - min(vacancies_by_floor), 1)

    def test_run_detail_exposes_the_saved_travel_route_without_moving_the_person(self):
        run = create_run(person_count=12, seed=20261209, provider="scripted")
        person = run.people.order_by("id").first()
        target = run.locations.get(code="restaurant")
        graph = {}
        for origin, destination, seconds in run.connections.values_list(
                "origin__code", "destination__code", "travel_seconds"):
            graph.setdefault(origin, []).append((destination, seconds))
        route = route_between(graph, person.location.code, target.code)
        self.assertTrue(route)
        Activity.objects.create(
            run=run, person=person, kind="pursue_activity", activity_code="eat",
            status=Activity.Status.RUNNING, origin=person.location, target=target, route=route,
            route_index=0, stage="travel", created_sequence=1, started_at=run.simulation_time,
            due_at=run.simulation_time + route[0]["seconds"], duration_seconds=1200,
            remaining_seconds=route[0]["seconds"], open_token=person.code,
            departure_recorded_route_index=0,
        )

        saved_snapshot = _snapshot(run)
        saved_activity, = [item for item in saved_snapshot["activities"] if item["person_id"] == person.code]
        self.assertEqual(saved_activity["departure_recorded_route_index"], 0)

        detail = self.client.get(reverse("runs:detail", args=[run.id])).json()
        projected = next(item for item in detail["people"] if item["id"] == person.code)
        self.assertEqual(projected["location_id"], person.location.code)
        self.assertEqual(projected["activity"]["origin_id"], person.location.code)
        self.assertEqual(projected["activity"]["target_id"], target.code)
        self.assertEqual(projected["activity"]["route"], route)
        self.assertEqual(projected["activity"]["current_leg"], route[0])
        self.assertIsNone(next(item for item in detail["people"] if item["id"] != person.code)["activity"])

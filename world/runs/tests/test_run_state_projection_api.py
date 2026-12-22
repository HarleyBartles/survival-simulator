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

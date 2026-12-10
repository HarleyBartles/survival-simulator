from copy import deepcopy

from django.test import SimpleTestCase

from world.engine import advance_to_next_boundary


def shared_resource_snapshot():
    return {
        "simulation_time": 0,
        "people": [
            {"id": "p1", "location_id": "lounge", "needs": {"hunger": 0.8, "thirst": 0.0, "fatigue": 0.0, "recreation": 0.0}},
            {"id": "p2", "location_id": "lounge", "needs": {"hunger": 0.8, "thirst": 0.0, "fatigue": 0.0, "recreation": 0.0}},
        ],
        "locations": [
            {"id": "lounge", "activities": ["eat"], "capacities": {"eat": 1}},
        ],
        "connections": [],
        "activities": [
            {"id": 1, "person_id": "p1", "activity_code": "eat", "target_location_id": "lounge",
             "route": [], "route_index": 0, "stage": "service", "status": "running",
             "remaining_seconds": 10, "duration_seconds": 10, "created_sequence": 1},
            {"id": 2, "person_id": "p2", "activity_code": "eat", "target_location_id": "lounge",
             "route": [], "route_index": 0, "stage": "service", "status": "waiting_resource",
             "remaining_seconds": 10, "duration_seconds": 10, "created_sequence": 2},
        ],
    }


class ReconstructedSimPyTests(SimpleTestCase):
    def test_reconstructed_fifo_resource_releases_capacity_at_completion(self):
        before = shared_resource_snapshot()

        result = advance_to_next_boundary(before)

        self.assertEqual(result["simulation_time"], 10)
        activities = {activity["id"]: activity for activity in result["activities"]}
        self.assertEqual(activities[1]["status"], "complete")
        self.assertEqual(activities[2]["status"], "running")
        self.assertEqual(activities[2]["remaining_seconds"], 10)
        self.assertEqual(result["events"][0]["kind"], "activity_completed")
        self.assertEqual(before["simulation_time"], 0)

    def test_reconstructed_travel_moves_through_each_persisted_route_leg(self):
        state = {
            "simulation_time": 100,
            "people": [{"id": "p1", "location_id": "room", "needs": {
                "hunger": 0.1, "thirst": 0.1, "fatigue": 0.1, "recreation": 0.1}}],
            "locations": [
                {"id": "room", "activities": ["rest"], "capacities": {}},
                {"id": "corridor", "activities": [], "capacities": {}},
                {"id": "lounge", "activities": ["drink"], "capacities": {"drink": 2}},
            ],
            "connections": [],
            "activities": [{"id": 1, "person_id": "p1", "activity_code": "drink", "target_location_id": "lounge",
                "route": [{"to": "corridor", "seconds": 5}, {"to": "lounge", "seconds": 7}],
                "route_index": 0, "stage": "travel", "status": "running", "remaining_seconds": 5,
                "duration_seconds": 600, "created_sequence": 1}],
        }

        first = advance_to_next_boundary(state)
        second = advance_to_next_boundary(first)

        self.assertEqual(first["simulation_time"], 105)
        self.assertEqual(first["people"][0]["location_id"], "corridor")
        self.assertEqual(second["simulation_time"], 112)
        self.assertEqual(second["people"][0]["location_id"], "lounge")
        self.assertTrue(any(event["kind"] == "person_arrived" and event["location_id"] == "corridor"
                            for event in first["events"]))
        self.assertEqual(state["simulation_time"], 100)

    def test_same_time_events_keep_simpy_queue_order(self):
        state = {
            "simulation_time": 0,
            "people": [
                {"id": "p-arriving", "location_id": "room", "needs": {
                    "hunger": 0.1, "thirst": 0.1, "fatigue": 0.1, "recreation": 0.1}},
                {"id": "p-finishing", "location_id": "restaurant", "needs": {
                    "hunger": 0.1, "thirst": 0.1, "fatigue": 0.1, "recreation": 0.1}},
            ],
            "locations": [
                {"id": "room", "activities": [], "capacities": {}},
                {"id": "lounge", "activities": ["drink"], "capacities": {"drink": 1}},
                {"id": "restaurant", "activities": ["eat"], "capacities": {"eat": 1}},
            ],
            "connections": [],
            "activities": [
                {"id": 1, "person_id": "p-arriving", "activity_code": "drink", "target_location_id": "lounge",
                 "route": [{"to": "lounge", "seconds": 10}], "route_index": 0, "stage": "travel",
                 "status": "running", "remaining_seconds": 10, "duration_seconds": 15, "created_sequence": 1},
                {"id": 2, "person_id": "p-finishing", "activity_code": "eat", "target_location_id": "restaurant",
                 "route": [], "route_index": 0, "stage": "service", "status": "running",
                 "remaining_seconds": 10, "duration_seconds": 10, "created_sequence": 2},
            ],
        }

        result = advance_to_next_boundary(state)

        self.assertEqual(result["simulation_time"], 10)
        self.assertEqual([event["kind"] for event in result["events"]],
                         ["person_arrived", "activity_completed"])

    def test_all_people_reaching_the_same_pressure_threshold_are_recorded(self):
        state = {
            "simulation_time": 0,
            "people": [
                {"id": person_id, "location_id": "lobby", "needs": {
                    "hunger": 0.299, "thirst": 0.8, "fatigue": 0.8, "recreation": 0.8}}
                for person_id in ("p1", "p2")
            ],
            "locations": [{"id": "lobby", "activities": [], "capacities": {}}],
            "connections": [],
            "activities": [],
        }

        result = advance_to_next_boundary(state)

        thresholds = [event for event in result["events"]
                      if event["kind"] == "pressure_threshold_reached"]
        self.assertEqual(result["simulation_time"], 66)
        self.assertEqual([(event["person_id"], event["pressure"]) for event in thresholds],
                         [("p1", "hunger"), ("p2", "hunger")])

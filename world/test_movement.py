from django.test import SimpleTestCase

from world import bootstrap
from world.movement import route_between


class RouteBetweenTests(SimpleTestCase):
    def test_selects_the_lower_total_travel_time_not_the_fewer_hops(self):
        graph = {
            "origin": [("destination", 20), ("via", 4)],
            "via": [("destination", 4)],
        }

        self.assertEqual(route_between(graph, "origin", "destination"), [
            {"to": "via", "seconds": 4},
            {"to": "destination", "seconds": 4},
        ])

    def test_equal_cost_candidates_keep_the_existing_heap_tie_result(self):
        graph = {
            "origin": [("zeta", 1), ("alpha", 1)],
            "alpha": [("destination", 1)],
            "zeta": [("destination", 1)],
        }

        self.assertEqual(route_between(graph, "origin", "destination"), [
            {"to": "alpha", "seconds": 1},
            {"to": "destination", "seconds": 1},
        ])

    def test_bootstrap_route_uses_the_existing_equal_cost_tie_result(self):
        graph = {
            "origin": [("zeta", 1), ("alpha", 1)],
            "alpha": [("destination", 1)],
            "zeta": [("destination", 1)],
        }

        self.assertEqual(bootstrap._route(graph, "origin", "destination"), [
            {"to": "alpha", "seconds": 1},
            {"to": "destination", "seconds": 1},
        ])

    def test_same_location_has_no_travel_legs(self):
        self.assertEqual(route_between({}, "lobby", "lobby"), [])

    def test_unreachable_destination_has_no_route(self):
        self.assertIsNone(route_between({"origin": [("nearby", 5)]}, "origin", "destination"))

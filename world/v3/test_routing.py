from django.test import TestCase

from world.models import Connection, Location, Run
from world.v3.routing import reachable_distances, shortest_route


class SharedRouteFindingTests(TestCase):
    def setUp(self):
        self.run = Run.objects.create(scenario="routing_test")

    def location(self, code):
        return Location.objects.create(
            run=self.run, code=code, name=code, x=0, y=0,
        )

    def edge(self, origin, destination, seconds, *, locked=False):
        return Connection.objects.create(
            run=self.run, origin=origin, destination=destination,
            travel_seconds=seconds, is_locked=locked,
        )

    def test_shortest_route_is_directed_and_excludes_locked_connections(self):
        lobby = self.location("lobby")
        hall = self.location("hall")
        long_hall = self.location("long-hall")
        service_corridor = self.location("service-corridor")
        room = self.location("room")
        self.edge(lobby, hall, 8)
        self.edge(hall, room, 9)
        self.edge(lobby, long_hall, 12)
        self.edge(long_hall, room, 12)
        self.edge(lobby, service_corridor, 1, locked=True)
        self.edge(service_corridor, room, 1)

        self.assertEqual(shortest_route(self.run, lobby.pk, room.pk),
                         (["lobby", "hall", "room"], 17))
        self.assertEqual(shortest_route(self.run, room.pk, lobby.pk), (None, None))

    def test_equal_cost_routes_keep_location_id_path_tie_breaking(self):
        origin = self.location("origin")
        id_first = self.location("z-code")
        code_first = self.location("a-code")
        target = self.location("target")
        self.edge(origin, id_first, 5)
        self.edge(id_first, target, 5)
        self.edge(origin, code_first, 5)
        self.edge(code_first, target, 5)

        self.assertLess(id_first.pk, code_first.pk)
        self.assertEqual(shortest_route(self.run, origin.pk, target.pk),
                         (["origin", "z-code", "target"], 10))

    def test_same_location_and_unreachable_routes_keep_existing_results(self):
        origin = self.location("origin")
        isolated = self.location("isolated")
        self.edge(origin, isolated, 1, locked=True)

        self.assertEqual(shortest_route(self.run, origin.pk, origin.pk),
                         (["origin"], 0))
        self.assertEqual(shortest_route(self.run, origin.pk, isolated.pk),
                         (None, None))

    def test_reachable_distances_share_directed_unlocked_shortest_paths(self):
        origin = self.location("origin")
        hall = self.location("hall")
        room = self.location("room")
        isolated = self.location("isolated")
        self.edge(origin, hall, 7)
        self.edge(hall, room, 11)
        self.edge(origin, room, 1, locked=True)
        self.edge(room, origin, 3)

        self.assertEqual(reachable_distances(self.run, origin.pk), {
            origin.pk: 0,
            hall.pk: 7,
            room.pk: 18,
        })
        self.assertNotIn(isolated.pk, reachable_distances(self.run, origin.pk))

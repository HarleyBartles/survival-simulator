from collections import Counter
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from faker import Faker

from world import scenario
from world.map_layout import grid_capacity
from world.models import Location, Person, Run, StaffTask
from world.room_inventory import make_room_inventory
from world.scenario import create_storm_hotel_run
from world.scenario_contract import BOOTSTRAP_RULESET_ID


class RoomInventoryTests(SimpleTestCase):
    def assert_inventory(self, *, party_count, rooms_per_floor, expected_floors,
                         expected_vacancies, seed=61308):
        party_codes = [f"party-{index:03}" for index in range(1, party_count + 1)]

        inventory = make_room_inventory(
            party_codes=party_codes,
            rooms_per_floor=rooms_per_floor,
            seed=seed,
        )

        self.assertEqual(len(inventory), expected_floors * rooms_per_floor)
        self.assertEqual(
            [(floor, position) for floor, position, _ in inventory],
            [(floor, position)
             for floor in range(1, expected_floors + 1)
             for position in range(1, rooms_per_floor + 1)],
        )
        assigned = [party_code for _, _, party_code in inventory if party_code]
        self.assertCountEqual(assigned, party_codes)
        self.assertEqual(len(assigned), party_count)

        vacancy_counts = Counter(
            floor for floor, _, party_code in inventory if party_code is None
        )
        self.assertEqual(sum(vacancy_counts.values()), expected_vacancies)
        counts = [vacancy_counts[floor] for floor in range(1, expected_floors + 1)]
        self.assertLessEqual(max(counts) - min(counts), 1)
        return inventory, counts

    def test_party_assignments_cover_balanced_floor_inventory(self):
        cases = [
            (40, 20, 3, 20, [6, 7, 7]),
            (42, 20, 3, 18, [6, 6, 6]),
            (19, 20, 1, 1, [1]),
            (20, 20, 2, 20, [10, 10]),
            (1, 1, 2, 1, [0, 1]),
            (79, 20, 4, 1, [0, 0, 0, 1]),
        ]
        for party_count, rooms_per_floor, floor_count, vacancies, expected in cases:
            with self.subTest(party_count=party_count, rooms_per_floor=rooms_per_floor):
                _, counts = self.assert_inventory(
                    party_count=party_count,
                    rooms_per_floor=rooms_per_floor,
                    expected_floors=floor_count,
                    expected_vacancies=vacancies,
                )
                self.assertCountEqual(counts, expected)

    def test_assignments_are_reproducible_and_room_placement_varies_by_seed(self):
        party_codes = [f"party-{index:03}" for index in range(1, 43)]

        layouts = [
            make_room_inventory(party_codes=party_codes, rooms_per_floor=20, seed=seed)
            for seed in (11, 22, 33, 44)
        ]

        self.assertEqual(layouts[0], make_room_inventory(
            party_codes=party_codes, rooms_per_floor=20, seed=11
        ))
        self.assertGreater(len({tuple(layout) for layout in layouts}), 1)

    def test_rejects_invalid_party_codes_floor_capacity_and_seed(self):
        invalid_cases = [
            {"party_codes": [], "rooms_per_floor": 20, "seed": 1},
            {"party_codes": ["party-1", ""], "rooms_per_floor": 20, "seed": 1},
            {"party_codes": ["party-1", "party-1"], "rooms_per_floor": 20, "seed": 1},
            {"party_codes": ["party-1"], "rooms_per_floor": 0, "seed": 1},
            {"party_codes": ["party-1"], "rooms_per_floor": True, "seed": 1},
            {"party_codes": ["party-1"], "rooms_per_floor": 20, "seed": True},
            {"party_codes": ["party-1"], "rooms_per_floor": 20, "seed": "1"},
            {"party_codes": ["party-1"], "rooms_per_floor": 20, "seed": -1},
            {"party_codes": ["party-1"], "rooms_per_floor": 20, "seed": 2**31},
        ]
        for arguments in invalid_cases:
            with self.subTest(arguments=arguments), self.assertRaises(ValueError):
                make_room_inventory(**arguments)


class RoomInventoryScenarioTests(TestCase):
    def make_test_run(self, *, person_count=12, seed=61308):
        return create_storm_hotel_run(
            person_count=person_count,
            seed=seed,
            provider="scripted",
        )

    def test_scenario_persists_balanced_bedrooms_assignments_and_connected_geometry(self):
        for person_count, seed in ((12, 61308), (100, 61309)):
            with self.subTest(person_count=person_count, seed=seed):
                run = self.make_test_run(person_count=person_count, seed=seed)
                people = list(run.people.all())
                guests = [person for person in people if person.role == Person.Role.GUEST]
                bedrooms = list(run.locations.filter(sleeping_capacity__isnull=False))
                party_codes = sorted({person.party_code for person in guests})
                expected_floors = len(party_codes) // 20 + 1

                self.assertEqual(run.bootstrap_ruleset, BOOTSTRAP_RULESET_ID)
                self.assertEqual(len(bedrooms), expected_floors * 20)
                self.assertEqual(
                    Counter(room.floor for room in bedrooms),
                    Counter({floor: 20 for floor in range(1, expected_floors + 1)}),
                )
                self.assertTrue(all(room.sleeping_capacity == 3 for room in bedrooms))
                self.assertTrue(all(room.occupant_capacity == 6 for room in bedrooms))
                self.assertTrue(all(grid_capacity(room.map_geometry) >= 6 for room in bedrooms))

                room_by_party = {}
                for party_code in party_codes:
                    assigned = [room for room in bedrooms if room.party_code == party_code]
                    self.assertEqual(len(assigned), 1)
                    room_by_party[party_code] = assigned[0]
                vacant_rooms = [room for room in bedrooms if not room.party_code]
                self.assertEqual(len(vacant_rooms), expected_floors * 20 - len(party_codes))
                for person in guests:
                    self.assertIn(room_by_party[person.party_code].code, person.known_location_codes)
                    party_size = sum(other.party_code == person.party_code for other in guests)
                    self.assertLessEqual(party_size, room_by_party[person.party_code].sleeping_capacity)

                self.assertFalse(StaffTask.objects.filter(target__in=vacant_rooms).exists())
                self.assertFalse(StaffTask.objects.filter(target__sleeping_capacity__isnull=False,
                                                          target__party_code="").exists())

                graph = {}
                for edge in run.connections.all():
                    graph.setdefault(edge.origin.code, set()).add(edge.destination.code)
                reachable = {"stairs-f0"}
                pending = ["stairs-f0"]
                while pending:
                    for destination in graph.get(pending.pop(), set()) - reachable:
                        reachable.add(destination)
                        pending.append(destination)
                self.assertEqual({room.code for room in bedrooms} - reachable, set())

    def test_seeded_room_placement_and_names_do_not_perturb_profiles(self):
        baseline = self.make_test_run(person_count=100, seed=99173)
        baseline_people = list(baseline.people.order_by("code"))
        baseline_rooms = list(baseline.locations.filter(sleeping_capacity__isnull=False)
                              .order_by("code"))
        persisted_run = Run.objects.get(pk=baseline.pk)
        persisted_rooms = list(persisted_run.locations.filter(sleeping_capacity__isnull=False)
                               .order_by("code"))
        repeated_run = self.make_test_run(person_count=100, seed=99173)
        repeated_rooms = list(repeated_run.locations.filter(sleeping_capacity__isnull=False)
                              .order_by("code"))
        self.assertEqual(
            [(room.code, room.floor, room.party_code) for room in baseline_rooms],
            [(room.code, room.floor, room.party_code) for room in persisted_rooms],
        )
        self.assertEqual(
            [(room.code, room.floor, room.party_code) for room in baseline_rooms],
            [(room.code, room.floor, room.party_code) for room in repeated_rooms],
        )

        original_allocator = scenario.make_room_inventory

        def alternate_room_seed(**kwargs):
            return original_allocator(**{**kwargs, "seed": kwargs["seed"] + 1})

        with patch.object(scenario, "make_room_inventory", side_effect=alternate_room_seed):
            alternate_layout = self.make_test_run(person_count=100, seed=99173)

        alternate_people = list(alternate_layout.people.order_by("code"))
        alternate_rooms = list(alternate_layout.locations.filter(sleeping_capacity__isnull=False)
                               .order_by("code"))
        self.assertNotEqual(
            [(room.code, room.party_code) for room in baseline_rooms],
            [(room.code, room.party_code) for room in alternate_rooms],
        )
        baseline_room_routes = list(
            baseline.connections.filter(origin__sleeping_capacity__isnull=False)
            .order_by("origin__code").values_list("origin__code", "travel_seconds")
        )
        alternate_room_routes = list(
            alternate_layout.connections.filter(origin__sleeping_capacity__isnull=False)
            .order_by("origin__code").values_list("origin__code", "travel_seconds")
        )
        self.assertEqual(baseline_room_routes, alternate_room_routes)

        class OffsetNameSeedFaker(Faker):
            def seed_instance(self, seed=None):
                return super().seed_instance(seed + 1)

        with patch.object(scenario, "Faker", OffsetNameSeedFaker):
            changed_names = self.make_test_run(person_count=100, seed=99173)
        changed_name_people = list(changed_names.people.order_by("code"))

        for expected_people, actual_people in (
            (baseline_people, alternate_people),
            (baseline_people, changed_name_people),
        ):
            self.assertEqual(
                [(person.code, person.party_code, person.traits, person.age, person.gender)
                 for person in expected_people],
                [(person.code, person.party_code, person.traits, person.age, person.gender)
                 for person in actual_people],
            )
        self.assertNotEqual(
            [person.name for person in baseline_people],
            [person.name for person in changed_name_people],
        )

    def test_sleeping_capacity_is_nullable_positive_and_database_enforced(self):
        run = Run.objects.create(seed=1, provider="scripted")
        room = Location.objects.create(
            run=run,
            code="test-room",
            name="Test bedroom",
            floor=1,
            x=0,
            y=0,
            map_geometry={},
            sleeping_capacity=3,
        )
        common = {
            "run": run,
            "name": "Test space",
            "floor": 0,
            "x": 0,
            "y": 0,
            "map_geometry": {},
        }
        non_bedroom = Location.objects.create(code="test-public", sleeping_capacity=None, **common)
        self.assertIsNone(non_bedroom.sleeping_capacity)
        self.assertEqual(room.sleeping_capacity, 3)

        invalid = Location(code="test-invalid", sleeping_capacity=0, **common)
        with self.assertRaises(ValidationError):
            invalid.full_clean()
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Location.objects.filter(pk=room.pk).update(sleeping_capacity=0)

    def test_run_inspection_exposes_bedroom_capacity_and_null_for_nonbedrooms(self):
        run = self.make_test_run()

        response = self.client.get(reverse("run-detail", args=[run.pk]))

        self.assertEqual(response.status_code, 200)
        locations = {location["id"]: location for location in response.json()["locations"]}
        room = next(location for location in locations.values() if location["party_code"])
        self.assertEqual(room["sleeping_capacity"], 3)
        self.assertIsNone(locations["lobby"]["sleeping_capacity"])

    def test_scenario_rejects_party_larger_than_room_sleeping_capacity(self):
        class OversizedPartyRandom:
            def choices(self, population, weights):
                return [4]

        original_rng_factory = scenario._scenario_rng

        def oversized_party_rng(seed, namespace):
            if namespace == "party-sizes":
                return OversizedPartyRandom()
            return original_rng_factory(seed, namespace)

        with patch.object(scenario, "_scenario_rng", side_effect=oversized_party_rng):
            with self.assertRaisesRegex(ValueError, "sleeping capacity"):
                self.make_test_run(person_count=16)

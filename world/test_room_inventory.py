from collections import Counter

from django.test import SimpleTestCase

from world.room_inventory import make_room_inventory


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

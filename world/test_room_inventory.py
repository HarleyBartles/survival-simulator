from collections import Counter
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from faker import Faker

from world import scenario
from world.codex import ActivityEventName
from world.decision import DecisionError
from world.map_layout import grid_capacity
from world.models import (Activity, Boundary, Connection, DecisionRequest, Location, Person,
                          RestaurantTable, Run, StaffTask)
from world.room_inventory import (
    RoomSlot,
    make_exact_room_slots,
    make_room_inventory,
    make_staff_room_inventory,
)
from world.scenario import create_storm_hotel_run
from world.scenario_contract import BOOTSTRAP_RULESET_ID
from world.services import _snapshot, create_run
from world.codex import ActivityKindName, ActivityStageName
from world.engine import advance_to_next_boundary
from world.test_staff_fixtures import (LegacyJointChoiceServiceTests,
                                       freeze_legacy_decisions as freeze_decisions)
from world.test_runtime_fixtures import (advance_run_with_owner,
                                         freeze_decisions_with_owner,
                                         resolve_decisions_with_owner)


class RoomInventoryTests(SimpleTestCase):
    def test_exact_room_slots_use_one_stable_sequence_without_vacancies(self):
        for party_count, staff_room_count in (
            (1, 0), (19, 1), (19, 21), (20, 0), (20, 1),
            (21, 0), (39, 2), (40, 0), (41, 21),
        ):
            with self.subTest(party_count=party_count, staff_room_count=staff_room_count):
                party_codes = [f"party-{index:03}" for index in range(1, party_count + 1)]
                slots = make_exact_room_slots(
                    party_codes=party_codes,
                    staff_room_count=staff_room_count,
                )
                total_count = party_count + staff_room_count
                self.assertEqual(len(slots), total_count)
                self.assertEqual(len({(slot.floor, slot.position) for slot in slots}), total_count)
                self.assertEqual(
                    [(slot.floor, slot.position) for slot in slots],
                    [((number - 1) // 20 + 1, (number - 1) % 20 + 1)
                     for number in range(1, total_count + 1)],
                )
                self.assertEqual(
                    [slot.party_code for slot in slots[:party_count]],
                    party_codes,
                )
                self.assertTrue(all(
                    slot.room_kind == "guest-bedroom" and slot.party_code is not None
                    for slot in slots[:party_count]
                ))
                self.assertTrue(all(
                    slot.room_kind == "staff-bedroom" and slot.party_code is None
                    for slot in slots[party_count:]
                ))
                expected_floor_count = (total_count + 19) // 20
                self.assertEqual(max(slot.floor for slot in slots), expected_floor_count)
                self.assertTrue(all(isinstance(slot, RoomSlot) for slot in slots))

    def test_exact_room_slots_are_repeatable_and_reject_invalid_inputs(self):
        arguments = {"party_codes": ["party-001", "party-002"], "staff_room_count": 3}
        first = make_exact_room_slots(**arguments)
        self.assertEqual(first, make_exact_room_slots(**arguments))

        invalid_arguments = (
            {"party_codes": [], "staff_room_count": 0},
            {"party_codes": ["party-001", "party-001"], "staff_room_count": 0},
            {"party_codes": ["party-001", ""], "staff_room_count": 0},
            {"party_codes": ["party-001"], "staff_room_count": True},
            {"party_codes": ["party-001"], "staff_room_count": -1},
            {"party_codes": ["party-001"], "staff_room_count": 1.0},
            {"party_codes": ["party-001"], "staff_room_count": "1"},
        )
        for invalid in invalid_arguments:
            with self.subTest(arguments=invalid), self.assertRaises(ValueError):
                make_exact_room_slots(**invalid)

    def test_staff_room_inventory_is_an_opt_in_appended_floor(self):
        guest_floor_count = 6

        self.assertEqual(make_staff_room_inventory(
            guest_floor_count=guest_floor_count, staff_room_count=0,
        ), [])

        first = make_staff_room_inventory(guest_floor_count=guest_floor_count, staff_room_count=6)
        second = make_staff_room_inventory(guest_floor_count=guest_floor_count, staff_room_count=6)

        self.assertEqual(first, second)
        self.assertEqual([floor for floor, _, _ in first], [guest_floor_count + 1] * 6)
        self.assertEqual([position for _, position, _ in first], list(range(1, 7)))
        self.assertEqual([code for _, _, code in first], [f"staff-bedroom-{index:02}" for index in range(1, 7)])

    def test_staff_room_inventory_rejects_unsupported_values_and_bool(self):
        for count in (True, 1, 5, 7, 6.0, "6"):
            with self.subTest(count=count):
                with self.assertRaises(ValueError):
                    make_staff_room_inventory(guest_floor_count=6, staff_room_count=count)

        for floor_count in (True, 0, -1, 1.5):
            with self.subTest(floor_count=floor_count):
                with self.assertRaises(ValueError):
                    make_staff_room_inventory(guest_floor_count=floor_count, staff_room_count=6)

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


class RoomInventoryScenarioTests(LegacyJointChoiceServiceTests, TestCase):
    def make_test_run(self, *, person_count=12, seed=61308):
        return create_storm_hotel_run(
            person_count=person_count,
            seed=seed,
            provider="scripted",
        )

    def test_constructor_persists_ordered_layout_payloads_and_seeded_connection_specs(self):
        run = self.make_test_run(person_count=12, seed=61308)

        lobby = run.locations.get(code="lobby")
        self.assertEqual(lobby.map_geometry,
                         {"x": 800, "y": 400, "width": 300, "height": 200})
        self.assertEqual(lobby.activities, ["read"])
        room = run.locations.get(code="room-001")
        self.assertEqual(room.floor, 1)
        self.assertEqual(room.map_geometry,
                         {"x": 220, "y": 245, "width": 105, "height": 155})
        self.assertEqual((room.x, room.y), (272.5, 322.5))
        self.assertEqual(room.known_to_roles, ["staff"])
        self.assertEqual(room.activities, ["rest", "sleep", "watch_tv", "read", "drink_water"])
        corridor = run.locations.get(code="corridor-f1")
        self.assertEqual(corridor.map_geometry,
                         {"x": 220, "y": 400, "width": 1050, "height": 140})
        self.assertEqual(corridor.x, 745)

        ordered_connections = list(run.connections.order_by("id").values_list(
            "origin__code", "destination__code", "travel_seconds",
        ))
        self.assertEqual(ordered_connections[:4], [
            ("lobby", "corridor-f0", 45), ("corridor-f0", "lobby", 45),
            ("reception", "lobby", 30), ("lobby", "reception", 30),
        ])
        room_edge = run.connections.get(origin=room, destination=corridor)
        reverse_room_edge = run.connections.get(origin=corridor, destination=room)
        self.assertEqual(room_edge.travel_seconds, 43)
        self.assertEqual(room_edge.door,
                         {"axis": "horizontal", "x": 272.5, "y": 400.0})
        self.assertEqual(reverse_room_edge.travel_seconds, room_edge.travel_seconds)
        self.assertEqual(reverse_room_edge.door, room_edge.door)

        injected = create_storm_hotel_run(
            person_count=12, seed=61310, provider="scripted",
            scenario=scenario.INJECTED_BREAKFAST_REPORT_SCENARIO,
        )
        reception = injected.locations.get(code="reception")
        self.assertEqual(reception.activities, ["read"])
        self.assertEqual(reception.capacities, {"read": 4})

        management = create_storm_hotel_run(
            person_count=112, seed=7311, provider="scripted",
            scenario=scenario.MANAGEMENT_COVERAGE_EXPERIMENTAL_SCENARIO,
            staff_room_count=6,
        )
        guest_floor = max(management.locations.filter(
            sleeping_capacity__isnull=False, designated_staff_bedroom=False,
        ).values_list("floor", flat=True))
        staff_floor = guest_floor + 1
        staff_room = management.locations.get(code="staff-bedroom-01")
        self.assertEqual(staff_room.floor, staff_floor)
        self.assertEqual(staff_room.known_to_roles, ["staff"])
        self.assertEqual(staff_room.map_geometry,
                         {"x": 220, "y": 245, "width": 105, "height": 155})
        staff_corridor = management.locations.get(code=f"corridor-f{staff_floor}")
        self.assertEqual(staff_corridor.map_geometry,
                         {"x": 220, "y": 400, "width": 315, "height": 140})
        staff_edge = management.connections.get(origin=staff_room, destination=staff_corridor)
        self.assertEqual(staff_edge.travel_seconds, 30)
        self.assertEqual(staff_edge.door,
                         {"axis": "horizontal", "x": 272.5, "y": 400.0})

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
        baseline = self.make_test_run(person_count=24, seed=99173)
        baseline_people = list(baseline.people.order_by("code"))
        baseline_rooms = list(baseline.locations.filter(sleeping_capacity__isnull=False)
                              .order_by("code"))
        persisted_run = Run.objects.get(pk=baseline.pk)
        persisted_rooms = list(persisted_run.locations.filter(sleeping_capacity__isnull=False)
                               .order_by("code"))
        repeated_run = self.make_test_run(person_count=24, seed=99173)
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
            alternate_layout = self.make_test_run(person_count=24, seed=99173)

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
            changed_names = self.make_test_run(person_count=24, seed=99173)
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

        response = self.client.get(reverse("runs:detail", args=[run.pk]))

        self.assertEqual(response.status_code, 200)
        locations = {location["id"]: location for location in response.json()["locations"]}
        room = next(location for location in locations.values() if location["party_code"])
        self.assertEqual(room["sleeping_capacity"], 3)
        self.assertIsNone(locations["lobby"]["sleeping_capacity"])

    def test_legacy_run_remains_readable_but_all_state_changes_are_guarded(self):
        run = create_run(person_count=12, seed=61512, provider="scripted")
        legacy_room = run.locations.filter(sleeping_capacity__isnull=False).exclude(party_code="").first()
        legacy_room.sleeping_capacity = None
        legacy_room.save(update_fields=["sleeping_capacity"])
        run.bootstrap_ruleset = "storm-hotel-bootstrap-v13"
        run.save(update_fields=["bootstrap_ruleset"])
        before_revision = run.revision
        before_events = run.events.count()

        response = self.client.get(reverse("runs:detail", args=[run.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["bootstrap_ruleset"], "storm-hotel-bootstrap-v13")
        for index, endpoint in enumerate(
                ("runs:resolve", "runs:advance", "runs:pause", "runs:resume"), 1):
            api_response = self.client.post(reverse(endpoint, args=[run.pk]), data="{}",
                                            content_type="application/json",
                                            HTTP_IDEMPOTENCY_KEY=f"legacy-state-change-{index}")
            self.assertEqual(api_response.status_code, 409)
            self.assertEqual(api_response.json()["error"], "historical_run_read_only")
        with self.assertRaisesRegex(DecisionError, "older ruleset") as freeze_error:
            freeze_decisions_with_owner(run)
        self.assertEqual(freeze_error.exception.code, "incompatible_ruleset")
        with patch("world.services.provider_for") as provider_factory:
            with self.assertRaises(DecisionError) as resolve_error:
                resolve_decisions_with_owner(run)
        self.assertEqual(resolve_error.exception.code, "incompatible_ruleset")
        provider_factory.assert_not_called()
        with self.assertRaises(DecisionError) as advance_error:
            advance_run_with_owner(run)
        self.assertEqual(advance_error.exception.code, "incompatible_ruleset")
        self.assertEqual(run.events.count(), before_events)
        run.refresh_from_db()
        self.assertEqual(run.revision, before_revision)
        self.assertIsNone(legacy_room.__class__.objects.get(pk=legacy_room.pk).sleeping_capacity)
        snapshot = _snapshot(run)
        owner = next(item for item in snapshot["people"]
                     if item["role"] == Person.Role.GUEST and item["party_code"] == legacy_room.party_code)
        self.assertEqual(owner["party_code"], legacy_room.party_code)
        fresh_run = create_run(person_count=12, seed=61515, provider="scripted")
        self.assertTrue(resolve_decisions_with_owner(fresh_run)["applied"])

    def test_travel_rechecks_room_assignment_before_arrival_and_releases_activity(self):
        run = create_storm_hotel_run(person_count=12, seed=61513, provider="scripted")
        room = run.locations.filter(sleeping_capacity__isnull=False).exclude(party_code="").first()
        person = run.people.get(role=Person.Role.GUEST, party_code=room.party_code)
        corridor = run.locations.get(code=f"corridor-f{room.floor}")
        lobby = run.locations.get(code="lobby")
        person.location = lobby
        person.save(update_fields=["location"])
        Connection.objects.get_or_create(run=run, origin=lobby, destination=corridor,
                                        defaults={"travel_seconds": 1})
        room.party_code = "party-reassigned"
        room.save(update_fields=["party_code"])
        activity = Activity.objects.create(
            run=run, person=person, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code="rest", status=Activity.Status.RUNNING,
            origin=lobby, target=room, route=[{"to": corridor.code, "seconds": 1},
                                              {"to": room.code, "seconds": 1}], route_index=0,
            stage=ActivityStageName.TRAVEL.value, created_sequence=1,
            started_at=run.simulation_time, due_at=run.simulation_time + 1,
            duration_seconds=600, remaining_seconds=1, open_token=person.code,
        )

        first_result = advance_to_next_boundary(_snapshot(run))
        first_person = next(item for item in first_result["people"] if item["id"] == person.code)
        first_activity = next(item for item in first_result["activities"] if item["id"] == activity.pk)
        self.assertEqual(first_person["location_id"], corridor.code)
        self.assertEqual(first_activity["route_index"], 1)
        person.location = corridor
        person.save(update_fields=["location"])
        activity.route_index = first_activity["route_index"]
        activity.remaining_seconds = first_activity["remaining_seconds"]
        activity.due_at = first_result["simulation_time"] + activity.remaining_seconds
        activity.save(update_fields=["route_index", "remaining_seconds", "due_at"])

        result = advance_to_next_boundary(_snapshot(run))

        moved_person = next(item for item in result["people"] if item["id"] == person.code)
        moved_activity = next(item for item in result["activities"] if item["id"] == activity.pk)
        self.assertEqual(moved_person["location_id"], corridor.code)
        self.assertEqual(moved_activity["status"], Activity.Status.FAILED)
        self.assertIsNone(moved_activity["open_token"])
        self.assertFalse(any(event.get("kind") == "person_arrived"
                             and event.get("location_id") == room.code for event in result["events"]))
        failure = next(event for event in result["events"]
                       if event.get("kind") == ActivityEventName.FAILED.value
                       and event.get("activity_id") == activity.pk)
        self.assertEqual(failure["reason_code"], "room_assignment_changed")

    def test_changed_room_assignment_stales_saved_choice_and_freezes_replacement(self):
        run = create_storm_hotel_run(person_count=12, seed=61514, provider="scripted")
        room = run.locations.filter(sleeping_capacity__isnull=False).exclude(party_code="").first()
        person = run.people.get(role=Person.Role.GUEST, party_code=room.party_code)
        person.fatigue = 0.95
        person.save(update_fields=["fatigue"])
        boundary = freeze_decisions(run, person_codes=[person.code])
        request = boundary.decisions.get(person=person)
        rest_option = next(option for option in request.packet["options"]
                            if option["activity_code"] == "rest"
                            and (option["target_location_id"] or person.location.code) == room.code)
        request.answer = {"option_id": rest_option["id"]}
        request.status = DecisionRequest.Status.ANSWERED
        request.save(update_fields=["answer", "status"])
        boundary.status = Boundary.Status.ANSWERED
        boundary.save(update_fields=["status"])
        room.party_code = "party-reassigned"
        room.save(update_fields=["party_code"])
        run.revision += 1
        run.save(update_fields=["revision"])

        with patch("world.services.provider_for") as provider_factory:
            with self.assertRaises(DecisionError) as raised:
                resolve_decisions_with_owner(run)

        self.assertEqual(raised.exception.code, "room_use_conflict")
        provider_factory.assert_not_called()
        boundary.refresh_from_db()
        request.refresh_from_db()
        self.assertEqual(boundary.status, Boundary.Status.STALE)
        self.assertEqual(request.answer["option_id"], rest_option["id"])
        self.assertEqual(request.status, DecisionRequest.Status.ANSWERED)
        replacement = Boundary.objects.filter(run=run).order_by("-sequence").first()
        self.assertGreater(replacement.sequence, boundary.sequence)
        self.assertEqual(replacement.decisions.count(), 1)
        self.assertFalse(run.activities.filter(causal_decision=request).exists())

    def test_scenario_rejects_party_larger_than_room_sleeping_capacity(self):
        class OversizedPartyRandom:
            def choices(self, population, weights):
                return [4]

        original_rng_factory = scenario._scenario_rng

        def oversized_party_rng(seed, namespace):
            if namespace == "party-sizes":
                return OversizedPartyRandom()
            return original_rng_factory(seed, namespace)

        before = {
            "runs": Run.objects.count(),
            "tables": RestaurantTable.objects.count(),
            "locations": Location.objects.count(),
        }
        with patch.object(scenario, "_scenario_rng", side_effect=oversized_party_rng):
            with self.assertRaisesRegex(ValueError, "sleeping capacity"):
                self.make_test_run(person_count=16)
        self.assertEqual(Run.objects.count(), before["runs"])
        self.assertEqual(RestaurantTable.objects.count(), before["tables"])
        self.assertEqual(Location.objects.count(), before["locations"])

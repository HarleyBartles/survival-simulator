from decimal import Decimal

from django.test import SimpleTestCase, TestCase

from world.models import Person
from world.v3.hotel import HotelSettings, HotelStart
from world.v3.persistence import create_run

from world.v3.thirst import profile_for


class ThirstProfileTests(SimpleTestCase):
    def test_shared_draw_refactor_preserves_existing_profile_outputs(self):
        from world.v3.hunger import profile_for as hunger_profile_for
        from world.v3.recreation_pressure import profile_for as recreation_profile_for
        from world.v3.sleep import profile_for as fatigue_profile_for

        self.assertEqual(
            hunger_profile_for(9901, "guest-001"),
            type(hunger_profile_for(9901, "guest-001"))(
                Decimal("0.05323"), Decimal("0.540"),
            ),
        )
        self.assertEqual(
            hunger_profile_for(7781, "cook-001", occurrence="initial-staff").growth_per_hour,
            Decimal("0.04942"),
        )
        self.assertEqual(
            fatigue_profile_for(44, "guest-001"),
            type(fatigue_profile_for(44, "guest-001"))(
                Decimal("0.05451"), Decimal("0.923"), 33_549,
            ),
        )
        self.assertEqual(
            fatigue_profile_for(7781, "cook-001", occurrence="initial-staff").recovery_seconds,
            30_393,
        )
        self.assertEqual(recreation_profile_for(41_003, "guest-001").growth_per_hour,
                         Decimal("0.05144"))

    def test_profile_draws_are_stable_personal_and_within_provisional_ranges(self):
        first = profile_for(206_122_901, "guest-001")
        repeated = profile_for(206_122_901, "guest-001")
        another = profile_for(206_122_901, "guest-002")

        self.assertEqual(first, repeated)
        self.assertNotEqual(first, another)
        self.assertGreaterEqual(first.growth_per_hour, Decimal("0.03500"))
        self.assertLessEqual(first.growth_per_hour, Decimal("0.04500"))
        self.assertGreaterEqual(first.tolerance, Decimal("0.220"))
        self.assertLessEqual(first.tolerance, Decimal("0.320"))
        self.assertGreaterEqual(first.initial_thirst, Decimal("0.000"))
        self.assertLessEqual(first.initial_thirst, Decimal("0.050"))
        self.assertEqual(first, type(first)(Decimal("0.04499"), Decimal("0.228"), Decimal("0.048")))
        self.assertEqual(
            profile_for(206_122_901, "cook-001", occurrence="initial-staff"),
            type(first)(Decimal("0.04420"), Decimal("0.276"), Decimal("0.000")),
        )

    def test_exact_growth_and_threshold_use_saved_personal_rate_and_tolerance(self):
        from types import SimpleNamespace

        from world.v3.thirst import grow_thirst, next_person_thirst_boundary

        rate = Decimal("0.04000")
        whole = grow_thirst(Decimal("0.003"), 17, 7_201, growth_per_hour=rate)
        split = grow_thirst(
            *grow_thirst(Decimal("0.003"), 17, 2_003, growth_per_hour=rate),
            5_198, growth_per_hour=rate,
        )
        self.assertEqual(whole, split)

        person = SimpleNamespace(
            thirst=Decimal("0.200"), thirst_growth_remainder=0,
            thirst_growth_per_hour=rate, thirst_tolerance=Decimal("0.300"),
        )
        self.assertEqual(next_person_thirst_boundary(person, 500), 9_500)


class SeededThirstRunTests(TestCase):
    def test_definition_fourteen_seeds_every_person_and_future_arrival(self):
        run = create_run(
            HotelStart("first_hotel", 70_000, 4, 4, 1), HotelSettings(seed=206_122_901),
        )

        for person in run.people.all():
            expected = profile_for(
                run.seed, person.code,
                occurrence="initial-staff" if person.role == Person.Role.STAFF else "initial-guest",
            )
            self.assertEqual(person.thirst_growth_per_hour, expected.growth_per_hour)
            self.assertEqual(person.thirst_tolerance, expected.tolerance)
            self.assertEqual(person.thirst, expected.initial_thirst)
            self.assertEqual(person.thirst_growth_remainder, 0)

        for arrival in run.v3_scheduled_guest_arrivals.all():
            expected = profile_for(run.seed, arrival.guest_code)
            self.assertEqual(Decimal(arrival.profile["thirst_growth_per_hour"]),
                             expected.growth_per_hour)
            self.assertEqual(Decimal(arrival.profile["thirst_tolerance"]), expected.tolerance)
            self.assertEqual(Decimal(arrival.profile["initial_thirst"]), expected.initial_thirst)

    def test_definition_thirteen_keeps_fixed_historical_thirst_profile(self):
        run = create_run(
            HotelStart("first_hotel", 70_000, 1, 4, 1), HotelSettings(seed=206_122_902),
            scenario_definition_version="13",
        )

        for person in run.people.all():
            self.assertEqual(person.thirst, Decimal("0.000"))
            self.assertEqual(person.thirst_growth_per_hour, Decimal("0.06000"))
            self.assertIsNone(person.thirst_tolerance)

    def test_choice_availability_and_packet_pressure_share_saved_tolerance(self):
        from world.codex import PressureName
        from world.v3.choices import _water_options, freeze_guest_choice

        run = create_run(
            HotelStart("first_hotel", 70_000, 4, 4, 1), HotelSettings(seed=206_122_903),
        )
        guest = run.people.get(code="guest-003")
        other = run.people.get(code="guest-004")
        guest.thirst_tolerance = Decimal("0.240")
        guest.thirst = Decimal("0.250")
        other.thirst_tolerance = Decimal("0.300")
        other.thirst = Decimal("0.250")
        guest.save(update_fields=["thirst", "thirst_tolerance"])
        other.save(update_fields=["thirst", "thirst_tolerance"])

        self.assertTrue(_water_options(run, guest)[0])
        self.assertEqual(_water_options(run, other)[0], [])
        choice = freeze_guest_choice(run.pk, guest.pk)
        self.assertEqual(
            Decimal(str(choice.packet["person"]["pressure_tolerances"][PressureName.THIRST])),
            Decimal("0.240"),
        )

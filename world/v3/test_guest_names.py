from unittest.mock import patch
from uuid import uuid4

from django.test import TestCase
from faker import Faker

from world.v3.guest_names import gender_for, guest_names_for
from world.models import Run, RunCommand
from world.run_runtime_commands import (
    acquire_run_lease, claim_next_run_command, release_run_lease, submit_run_command,
)
from world.v3.hotel import HotelSettings, HotelStart
from world.v3.persistence import create_run
from world.v3.projections import serialize_run
from world.v3.seeded_draws import stable_integer


class SeededGuestNameTests(TestCase):
    def test_gender_is_a_stable_individual_binary_draw(self):
        first = {code: gender_for(4815, code)
                 for code in ("guest-001", "guest-002", "staff-manager", "cook-001")}
        repeated = {code: gender_for(4815, code) for code in reversed(tuple(first))}

        self.assertEqual(first, repeated)
        self.assertTrue(set(first.values()).issubset({"female", "male"}))
        self.assertTrue(any(value == "female" for value in first.values()))
        self.assertTrue(any(value == "male" for value in first.values()))

    def test_names_are_repeatable_per_guest_and_independent_of_input_order(self):
        first = guest_names_for(4815, ["guest-001", "guest-002", "guest-003"])
        reordered = guest_names_for(4815, ["guest-003", "guest-001", "guest-002"])

        self.assertEqual(first, reordered)
        self.assertEqual(first, guest_names_for(4815, ["guest-001", "guest-002", "guest-003"]))
        self.assertEqual(len(set(first.values())), 3)
        self.assertTrue(all(len(name.split()) >= 2 for name in first.values()))

    def test_name_uses_the_matching_gendered_provider(self):
        seed = 9271
        names = guest_names_for(seed, ["guest-001", "guest-002"])
        for code, actual in names.items():
            faker = Faker("en_US")
            faker.seed_instance(stable_integer(
                seed, code, "guest-full-name", "candidate-0", 1 << 64,
            ))
            expected = (faker.name_female() if gender_for(seed, code) == "female"
                        else faker.name_male())
            self.assertEqual(actual, expected)

    def test_initial_and_scheduled_guests_use_same_saved_name_without_shifting_profiles(self):
        settings = HotelSettings(seed=4815)
        single_guest_run = create_run(
            HotelStart("first_hotel", 70_000, 1, 4, 1), settings,
            scenario_definition_version="18",
        )
        scheduled_run = create_run(
            HotelStart("first_hotel", 70_000, 4, 4, 1), settings,
            scenario_definition_version="18",
        )
        old_run = create_run(
            HotelStart("first_hotel", 70_000, 4, 4, 1), settings,
            scenario_definition_version="17",
        )

        in_house = single_guest_run.people.get(code="guest-001")
        arrival = scheduled_run.v3_scheduled_guest_arrivals.get(guest_code="guest-001")
        old_guest = old_run.v3_scheduled_guest_arrivals.get(guest_code="guest-001")
        self.assertEqual(in_house.name, arrival.profile["name"])
        self.assertNotEqual(in_house.name, "Guest 1")
        self.assertEqual(in_house.gender, gender_for(4815, "guest-001"))
        self.assertEqual(arrival.profile["gender"], in_house.gender)
        self.assertEqual(old_guest.profile["name"], "Guest 1")
        self.assertEqual(old_guest.profile["gender"], "unspecified")
        for staff in scheduled_run.people.filter(role="staff"):
            self.assertEqual(staff.gender, gender_for(4815, staff.code))
        self.assertEqual(scheduled_run.people.get(code="staff-manager").name, "Hotel manager")
        projection = serialize_run(scheduled_run)
        projected_in_house = next(person for person in projection["people"]
                                  if person["code"] == "guest-003")
        self.assertEqual(projected_in_house["name"], scheduled_run.people.get(
            code="guest-003",
        ).name)
        self.assertNotIn(arrival.profile["name"], {
            person["name"] for person in projection["people"]
        })
        self.assertEqual(projection["guest_counts"]["pending_arrivals"], 2)
        from world.v3.choices import freeze_guest_choice

        frozen = freeze_guest_choice(scheduled_run.pk, scheduled_run.people.get(
            code="guest-003",
        ).pk)
        self.assertEqual(frozen.packet["person"]["name"], projected_in_house["name"])
        self.assertEqual(frozen.packet["person"]["gender"], gender_for(4815, "guest-003"))

        for code in ("guest-001", "guest-002", "guest-003", "guest-004"):
            current = self._profile(scheduled_run, code)
            previous = self._profile(old_run, code)
            for field in (
                "hunger_growth_per_hour", "hunger_tolerance", "fatigue_growth_per_hour",
                "fatigue_tolerance", "fatigue_recovery_seconds", "recreation_growth_per_hour",
                "thirst_growth_per_hour", "thirst_tolerance", "initial_thirst",
            ):
                self.assertEqual(current[field], previous[field], f"{field} changed for {code}")

    def test_scheduled_guest_materialization_copies_frozen_name(self):
        run = create_run(
            HotelStart("first_hotel", 70_000, 4, 4, 1), HotelSettings(seed=4816),
            scenario_definition_version="18",
        )
        arrival = run.v3_scheduled_guest_arrivals.get(guest_code="guest-001")
        expected_name = arrival.profile["name"]
        expected_gender = arrival.profile["gender"]
        arrival.due_at = run.simulation_time
        arrival.save(update_fields=["due_at"])

        from world.v3.worker import advance_one

        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        command, _ = submit_run_command(
            run.pk, idempotency_key="guest-name-arrival", kind=RunCommand.Kind.ADVANCE,
        )
        claim_next_run_command(run.pk, owner, generation)
        # Isolate the arrival boundary: this test verifies frozen profile copying,
        # not the unrelated first-hotel choice scheduler.
        with (patch("world.v3.choices.next_choice_available", return_value=False),
              patch("world.v3.worker.next_choice_available", return_value=False)):
            advance_one(
                Run.objects.get(pk=run.pk), runtime=None, owner_id=owner,
                fencing_generation=generation, command_id=command.pk,
            )
        guest = run.people.get(code="guest-001")
        arrival.refresh_from_db()
        self.assertEqual(guest.name, expected_name)
        self.assertEqual(guest.gender, expected_gender)
        self.assertEqual(guest.gender, gender_for(4816, "guest-001"))
        self.assertEqual(arrival.status, arrival.Status.ARRIVED)
        release_run_lease(run.pk, owner, generation)

    @staticmethod
    def _profile(run, code):
        arrival = run.v3_scheduled_guest_arrivals.filter(guest_code=code).first()
        if arrival is not None:
            return arrival.profile
        person = run.people.get(code=code)
        return {
            "hunger_growth_per_hour": str(person.hunger_growth_per_hour),
            "hunger_tolerance": str(person.hunger_tolerance),
            "fatigue_growth_per_hour": str(person.fatigue_growth_per_hour),
            "fatigue_tolerance": str(person.fatigue_tolerance),
            "fatigue_recovery_seconds": person.fatigue_recovery_seconds,
            "recreation_growth_per_hour": str(person.recreation_growth_per_hour),
            "thirst_growth_per_hour": str(person.thirst_growth_per_hour),
            "thirst_tolerance": str(person.thirst_tolerance),
            "initial_thirst": str(person.thirst),
        }

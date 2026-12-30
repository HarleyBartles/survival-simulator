from unittest.mock import patch
from uuid import uuid4

from django.test import TestCase
from django.urls import reverse
from faker import Faker

from world.codex import STAFF_JOB_DEFINITIONS, StaffJobName
from world.v3.guest_names import gender_for, guest_names_for, staff_names_for
from world.models import Person, Run, RunCommand
from world.run_runtime_commands import (
    acquire_run_lease, claim_next_run_command, release_run_lease, submit_run_command,
)
from world.v3.hotel import HotelSettings, HotelStart
from world.v3.persistence import create_run
from world.v3.persistence import runtime_from_sql_snapshot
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

    def test_staff_names_use_explicit_gender_and_a_separate_stable_purpose(self):
        seed = 9272
        genders = {"staff-manager": "female", "cook-001": "male",
                   "housekeeper-001": "female"}
        first = staff_names_for(seed, genders)
        reordered = staff_names_for(seed, dict(reversed(tuple(genders.items()))))

        self.assertEqual(first, reordered)
        self.assertEqual(len({name.casefold() for name in first.values()}), len(genders))
        for code, gender in genders.items():
            faker = Faker("en_US")
            faker.seed_instance(stable_integer(
                seed, code, "staff-full-name", "candidate-0", 1 << 64,
            ))
            expected = faker.name_female() if gender == "female" else faker.name_male()
            self.assertEqual(first[code], expected)

        with self.assertRaisesRegex(ValueError, "female or male"):
            staff_names_for(seed, {"staff-legacy": "unspecified"})

    def test_definition_19_persists_staff_names_without_shifting_guest_names_or_profiles(self):
        settings = HotelSettings(seed=4817)
        previous = create_run(
            HotelStart("first_hotel", 46_800, 4, 4, 1), settings,
            scenario_definition_version="18",
        )
        current = create_run(
            HotelStart("first_hotel", 46_800, 4, 4, 1), settings,
            scenario_definition_version="19",
        )

        self.assertEqual(current.scenario_manifest["definition_version"], "19")
        self.assertEqual(current.bootstrap_ruleset, "v3.declared_hotel.v17")
        previous_people = {person.code: person for person in previous.people.select_related(
            "location", "supervisor")}
        current_people = {person.code: person for person in current.people.select_related(
            "location", "supervisor")}
        self.assertEqual(set(previous_people), set(current_people))
        for code, old_person in previous_people.items():
            new_person = current_people[code]
            self.assertEqual(self._profile_signature(old_person),
                             self._profile_signature(new_person), code)
            if old_person.role == Person.Role.GUEST:
                self.assertEqual(old_person.name, new_person.name, code)
            else:
                self.assertEqual(new_person.gender, gender_for(4817, code), code)
                self.assertNotEqual(new_person.name, old_person.name, code)
                self.assertGreaterEqual(len(new_person.name.split()), 2, code)
        self.assertEqual(
            {person.code: person.name for person in current_people.values()
             if person.role == Person.Role.STAFF},
            staff_names_for(4817, {
                person.code: person.gender for person in current_people.values()
                if person.role == Person.Role.STAFF
            }),
        )
        self.assertEqual(
            len({person.name.casefold() for person in current_people.values()
                 if person.role == Person.Role.STAFF}),
            sum(person.role == Person.Role.STAFF for person in current_people.values()),
        )

        previous_arrivals = {arrival.guest_code: arrival.profile
                             for arrival in previous.v3_scheduled_guest_arrivals.all()}
        current_arrivals = {arrival.guest_code: arrival.profile
                            for arrival in current.v3_scheduled_guest_arrivals.all()}
        self.assertEqual(previous_arrivals.keys(), current_arrivals.keys())
        for code, old_profile in previous_arrivals.items():
            self.assertEqual(old_profile["name"], current_arrivals[code]["name"], code)
            self.assertEqual({key: value for key, value in old_profile.items() if key != "name"},
                             {key: value for key, value in current_arrivals[code].items()
                              if key != "name"}, code)

        manager = current_people["staff-manager"]
        job = StaffJobName(manager.job_code)
        expected_title = STAFF_JOB_DEFINITIONS[job].title
        api = self.client.get(reverse("runs:detail", args=[current.pk])).json()
        projected_manager = next(person for person in api["people"]
                                 if person["code"] == manager.code)
        self.assertEqual(projected_manager["name"], manager.name)
        self.assertEqual(projected_manager["staff_profile"]["title"], expected_title)
        person_detail = self.client.get(reverse(
            "people:detail", args=[current.pk, manager.code],
        ))
        self.assertEqual(person_detail.status_code, 200, person_detail.json())
        self.assertEqual(person_detail.json()["name"], manager.name)
        self.assertEqual(person_detail.json()["staff_profile"]["title"], expected_title)
        self.assertEqual(
            person_detail.json()["staff_profile"]["department"],
            STAFF_JOB_DEFINITIONS[job].department,
        )

        from world.v3.choices import freeze_staff_personal_choice

        with (patch("world.v3.choices.staff_personal_choice_due", return_value=True),
              patch("world.v3.choices._staff_meal_opportunity_available", return_value=True)):
            choice = freeze_staff_personal_choice(current.pk, manager.pk)
        self.assertEqual(choice.packet["person"]["id"], manager.code)
        self.assertEqual(choice.packet["person"]["name"], manager.name)
        self.assertEqual(choice.packet["person"]["staff_profile"]["title"], expected_title)

    def test_staff_names_are_loaded_from_durable_person_rows_after_runtime_rebuild(self):
        run = create_run(
            HotelStart("first_hotel", 50_400, 4, 4, 1), HotelSettings(seed=4818),
            scenario_definition_version="19",
        )
        manager = run.people.get(code="staff-manager")
        saved_name = manager.name
        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        try:
            with patch("world.v3.persistence.staff_names_for",
                       side_effect=AssertionError("recovery must not regenerate names")):
                runtime_from_sql_snapshot(
                    run.pk, owner_id=owner, fencing_generation=generation,
                )
            manager.refresh_from_db()
            self.assertEqual(manager.name, saved_name)
        finally:
            release_run_lease(run.pk, owner, generation)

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

    @staticmethod
    def _profile_signature(person):
        result = {}
        for field in person._meta.concrete_fields:
            if field.name in {"id", "run", "name"}:
                continue
            if field.is_relation:
                related = getattr(person, field.name)
                result[field.name] = getattr(related, "code", None) if related is not None else None
            else:
                result[field.name] = getattr(person, field.attname)
        return result

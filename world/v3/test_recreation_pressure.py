from decimal import Decimal
from uuid import uuid4

from django.test import SimpleTestCase, TransactionTestCase

from world.models import Person, Run, RunCommand, V3ChoiceRequest, V3SleepEpisode, WorldEvent
from world.run_runtime_commands import (
    acquire_run_lease, claim_next_run_command, release_run_lease, submit_run_command,
)
from world.v3.hotel import HotelSettings, HotelStart
from world.v3.persistence import commit_preparation_boundary, create_run, runtime_from_sql_snapshot
from world.v3.choices import (
    _meal_service_choice, apply_guest_choice, freeze_guest_choice, next_choice_available,
)
from world.v3.recreation_pressure import profile_for


class RecreationPressureArithmeticTests(SimpleTestCase):
    def test_guest_rate_is_seeded_per_person_and_inside_provisional_band(self):
        from world.v3.recreation_pressure import profile_for

        first = profile_for(41_003, "guest-001")
        repeated = profile_for(41_003, "guest-001")
        other = profile_for(41_003, "guest-002")

        self.assertEqual(first, repeated)
        self.assertGreaterEqual(first.growth_per_hour, Decimal("0.04500"))
        self.assertLessEqual(first.growth_per_hour, Decimal("0.05500"))
        self.assertNotEqual(first.growth_per_hour, other.growth_per_hour)

    def test_exact_growth_is_partition_invariant_and_threshold_boundary_is_first_second(self):
        from world.v3.recreation_pressure import grow_recreation, seconds_until_threshold

        combined = grow_recreation(Decimal("0.100"), 0, Decimal("0.05000"), 1800)
        first_half = grow_recreation(Decimal("0.100"), 0, Decimal("0.05000"), 900)
        partitioned = grow_recreation(*first_half, Decimal("0.05000"), 900)
        self.assertEqual(combined, partitioned)
        self.assertEqual(combined, (Decimal("0.125"), 0))

        seconds = seconds_until_threshold(
            Decimal("0.449"), 0, Decimal("0.05000"), Decimal("0.450"),
        )
        self.assertEqual(seconds, 72)
        before = grow_recreation(Decimal("0.449"), 0, Decimal("0.05000"), seconds - 1)
        at = grow_recreation(Decimal("0.449"), 0, Decimal("0.05000"), seconds)
        self.assertLess(Decimal(before[0]) + Decimal(before[1]) / Decimal(360_000_000),
                        Decimal("0.450"))
        self.assertGreaterEqual(Decimal(at[0]), Decimal("0.450"))


class GuestRecreationPressurePersistenceTests(TransactionTestCase):
    def _run(self, *, version="12", seed=41_003, guest_count=1):
        run = create_run(
            HotelStart("first_hotel", 36_000, guest_count, 4, 1),
            HotelSettings(seed=seed), scenario_definition_version=version,
        )
        run.v3_housekeeping_obligations.update(
            status="completed", completed_at=run.simulation_time,
        )
        return run

    def _set_recreation(self, guest, value="0.440", rate="0.05000", remainder=0):
        guest.recreation = Decimal(value)
        guest.recreation_growth_per_hour = Decimal(rate) if rate is not None else None
        guest.recreation_growth_remainder = remainder
        guest.hunger = Decimal("0")
        guest.fatigue = Decimal("0")
        guest.thirst = Decimal("0")
        guest.save(update_fields=[
            "recreation", "recreation_growth_per_hour", "recreation_growth_remainder",
            "hunger", "fatigue", "thirst",
        ])

    def _advance_boundary(self, run, runtime, owner_id, generation, at, key):
        command, _ = submit_run_command(
            run.pk, idempotency_key=key, kind=RunCommand.Kind.ADVANCE,
        )
        self.assertEqual(claim_next_run_command(run.pk, owner_id, generation).pk,
                         command.pk)
        runtime.advance_to(at)
        result = commit_preparation_boundary(
            run.pk, runtime, at, owner_id=owner_id,
            fencing_generation=generation, command_id=command.pk,
        )
        command.refresh_from_db()
        self.assertEqual(command.status, RunCommand.Status.COMPLETE)
        return result

    def test_definition_twelve_persists_guest_profile_and_definition_eleven_has_no_growth(self):
        old_run = self._run(version="11")
        old_guest = old_run.people.get(role=Person.Role.GUEST)
        self.assertEqual(old_run.bootstrap_ruleset, "v3.declared_hotel.v9")
        self.assertIsNone(old_guest.recreation_growth_per_hour)

        run = self._run(seed=41_004, guest_count=4)
        guest = run.people.get(code="guest-003")
        arrival = run.v3_scheduled_guest_arrivals.get(guest_code="guest-001")
        self.assertEqual(run.bootstrap_ruleset, "v3.declared_hotel.v10")
        self.assertIsNotNone(guest.recreation_growth_per_hour)
        self.assertEqual(guest.recreation_growth_per_hour,
                         profile_for(41_004, guest.code).growth_per_hour)
        self.assertEqual(arrival.profile["recreation_growth_per_hour"],
                         str(profile_for(41_004, "guest-001").growth_per_hour))
        self.assertEqual(guest.recreation_growth_remainder, 0)
        self.assertEqual(run.people.filter(
            role=Person.Role.STAFF, recreation_growth_per_hour__isnull=False,
        ).count(), 0)

    def test_recreation_packet_carries_guest_rate_and_keeps_other_due_needs(self):
        run = self._run(seed=41_006)
        run.simulation_time = 12 * 3600
        run.save(update_fields=["simulation_time"])
        guest = run.people.get(role=Person.Role.GUEST)
        run.v3_housekeeping_obligations.update(
            status="completed", completed_at=run.simulation_time,
        )
        guest.hunger = guest.hunger_tolerance
        guest.fatigue = guest.fatigue_tolerance
        guest.thirst = Decimal("0.250")
        guest.recreation = Decimal("0.450")
        guest.save(update_fields=["hunger", "fatigue", "thirst", "recreation"])

        choice = freeze_guest_choice(run.pk, guest.pk)
        meal = _meal_service_choice(run, guest, meal_due=True)

        self.assertEqual(
            choice.packet["person"]["pressure_growth_per_hour"]["recreation"],
            float(guest.recreation_growth_per_hour),
        )
        intentions = {item["intention_code"] for item in choice.packet["options"]}
        self.assertTrue({"obtain_food", "quench_thirst", "rest", "recreation"}
                        .issubset(intentions))
        self.assertIsNotNone(meal)
        self.assertEqual(meal.id, "meal:standard")

    def test_recreation_threshold_commits_exactly_once_across_worker_replacement(self):
        run = self._run()
        guest = run.people.get(code="guest-001")
        self._set_recreation(guest)
        start = run.simulation_time
        first_owner = uuid4()
        first_generation = acquire_run_lease(run.pk, first_owner)
        try:
            runtime = runtime_from_sql_snapshot(
                run.pk, owner_id=first_owner, fencing_generation=first_generation,
            )
            self.assertEqual(runtime.next_person_recreation_due_at, start + 720)
            self._advance_boundary(
                run, runtime, first_owner, first_generation, start + 300,
                "recreation-growth-first-part",
            )
            guest.refresh_from_db()
            self.assertEqual(guest.recreation, Decimal("0.444"))
            self.assertEqual(guest.recreation_growth_remainder, 60_000)
        finally:
            release_run_lease(run.pk, first_owner, first_generation)

        second_owner = uuid4()
        second_generation = acquire_run_lease(run.pk, second_owner)
        try:
            recovered = runtime_from_sql_snapshot(
                run.pk, owner_id=second_owner, fencing_generation=second_generation,
            )
            due_at = start + 720
            self.assertEqual(recovered.next_person_recreation_due_at, due_at)
            result = self._advance_boundary(
                run, recovered, second_owner, second_generation, due_at,
                "recreation-growth-after-replacement",
            )
            guest.refresh_from_db()
            events = WorldEvent.objects.filter(
                run=run, person=guest, kind="v3.guest.recreation_pressure_reached",
            )
            self.assertEqual(guest.recreation, Decimal("0.450"))
            self.assertEqual(guest.recreation_growth_remainder, 0)
            self.assertEqual(events.count(), 1)
            self.assertEqual(result["recreation_boundaries"], [guest.pk])
            self.assertEqual(result["recreation_pressure_reached"], [guest.pk])
            self.assertTrue(next_choice_available(Run.objects.get(pk=run.pk)))

            choice = freeze_guest_choice(run.pk, guest.pk)
            tv = next(option for option in choice.packet["options"]
                      if option["id"] == "tv:assigned-room")
            choice.status = V3ChoiceRequest.Status.ANSWERED
            choice.answer = {"answer": {"option_id": tv["id"]}}
            choice.save(update_fields=["status", "answer"])
            applied, _, tv_result = apply_guest_choice(
                choice.pk, owner_id=second_owner,
                fencing_generation=second_generation,
            )
            self.assertEqual(applied.status, V3ChoiceRequest.Status.APPLIED)
            run.refresh_from_db()
            episode = run.v3_recreation_episodes.get(pk=tv_result["recreation_episode_id"])
            self.assertEqual(episode.status, "watching")
            tv_runtime = runtime_from_sql_snapshot(
                run.pk, owner_id=second_owner, fencing_generation=second_generation,
            )
            self.assertIsNone(tv_runtime.next_person_recreation_due_at)
            watch_due_at = episode.watch_due_at
            self._advance_boundary(
                run, tv_runtime, second_owner, second_generation, watch_due_at,
                "recreation-growth-tv-completion",
            )
            guest.refresh_from_db()
            self.assertEqual(guest.recreation, Decimal("0.175"))
            self.assertEqual(guest.recreation_growth_remainder, 0)
            self.assertEqual(
                tv_runtime.next_person_recreation_due_at, watch_due_at + 19_800,
            )
        finally:
            release_run_lease(run.pk, second_owner, second_generation)

    def test_sleeping_interval_does_not_grow_pressure_and_wake_restores_exact_timer(self):
        run = self._run(seed=41_005)
        guest = run.people.get(code="guest-001")
        self._set_recreation(guest)
        start = run.simulation_time
        choice = V3ChoiceRequest.objects.create(
            run=run, person=guest, source_revision=run.revision,
            status=V3ChoiceRequest.Status.APPLIED, packet={},
        )
        V3SleepEpisode.objects.create(
            run=run, person=guest, active_person=guest, choice=choice,
            kind=V3SleepEpisode.Kind.NATURAL,
            status=V3SleepEpisode.Status.SLEEPING,
            selected_at=start, sleep_started_at=start,
            wake_due_at=start + 300, initial_fatigue=guest.fatigue,
            recovery_seconds=24_000,
        )
        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        try:
            runtime = runtime_from_sql_snapshot(
                run.pk, owner_id=owner, fencing_generation=generation,
            )
            self.assertIsNone(runtime.next_person_recreation_due_at)
            self._advance_boundary(
                run, runtime, owner, generation, start + 300,
                "recreation-growth-wake-boundary",
            )
            guest.refresh_from_db()
            self.assertEqual(guest.recreation, Decimal("0.440"))
            self.assertEqual(guest.recreation_growth_remainder, 0)
            self.assertEqual(runtime.next_person_recreation_due_at, start + 1_020)
        finally:
            release_run_lease(run.pk, owner, generation)

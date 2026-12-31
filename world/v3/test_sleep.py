from decimal import Decimal
import threading
from uuid import uuid4
from unittest.mock import patch

from django.db import close_old_connections
from django.test import SimpleTestCase, TestCase, TransactionTestCase
from django.urls import reverse

from world.codex import DecisionPacket, DecisionPhaseName
from world.decision import DecisionError
from world.models import Person, Run, RunCommand, V3ChoiceRequest, V3SleepEpisode, WorldEvent
from world.run_runtime_commands import (
    RunRuntimeOwnershipError, acquire_run_lease, claim_next_run_command,
    release_run_lease, submit_run_command,
)
from world.v3.hotel import HotelSettings, HotelStart
from world.v3.persistence import (
    collect_runtime_snapshot, commit_preparation_boundary, create_run,
    runtime_from_sql_snapshot,
)
from world.v3.sleep import (
    effective_fatigue, grow_fatigue, initial_guest_fatigue, predicted_wake_at,
    profile_for, sleep_kind_at, seconds_until_tolerance,
)
from world.v3.choices import apply_guest_choice, freeze_guest_choice, next_choice_available
from world.v3.housekeeping import (
    arrive_at_room, claim_room_obligation, eligible_room_obligations, start_room_visit,
)


class FatigueModelTests(SimpleTestCase):
    def test_profile_is_stable_person_scoped_and_inside_provisional_bounds(self):
        profile = profile_for(44, "guest-001")

        self.assertEqual(profile, profile_for(44, "guest-001"))
        self.assertNotEqual(profile, profile_for(44, "guest-002"))
        self.assertGreaterEqual(profile.growth_per_hour, Decimal("0.04500"))
        self.assertLessEqual(profile.growth_per_hour, Decimal("0.05500"))
        self.assertGreaterEqual(profile.tolerance, Decimal("0.800"))
        self.assertLessEqual(profile.tolerance, Decimal("0.950"))
        self.assertGreaterEqual(profile.recovery_seconds, 5 * 3600)
        self.assertLessEqual(profile.recovery_seconds, 10 * 3600)

    def test_growth_is_partition_independent_and_saturates_without_remainder(self):
        rate = Decimal("0.05000")
        one = grow_fatigue(Decimal("0.100"), 0, rate, 3600)
        many = (Decimal("0.100"), 0)
        for _ in range(60):
            many = grow_fatigue(*many, rate, 60)

        self.assertEqual(one, many)
        self.assertEqual(grow_fatigue(Decimal("0.999"), 350_000, rate, 3600),
                         (Decimal("1.000"), 0))

    def test_initial_guest_fatigue_uses_a_reproducible_bounded_wake_clock(self):
        first = initial_guest_fatigue(721, "guest-001", 18 * 3600,
                                      profile_for(721, "guest-001").growth_per_hour)
        replay = initial_guest_fatigue(721, "guest-001", 18 * 3600,
                                       profile_for(721, "guest-001").growth_per_hour)
        other = initial_guest_fatigue(721, "guest-002", 18 * 3600,
                                      profile_for(721, "guest-002").growth_per_hour)

        self.assertEqual(first, replay)
        self.assertGreater(first[0], Decimal("0"))
        self.assertLessEqual(first[0], Decimal("0.700"))
        self.assertNotEqual(first, other)
        self.assertEqual(initial_guest_fatigue(721, "guest-001", 5 * 3600,
                                               profile_for(721, "guest-001").growth_per_hour),
                         (Decimal("0"), 0))

    def test_sleep_kind_boundaries_and_forecast_are_person_specific(self):
        self.assertEqual(sleep_kind_at(5 * 3600 + 59 * 60), "natural")
        self.assertEqual(sleep_kind_at(6 * 3600), "nap")
        self.assertEqual(sleep_kind_at(19 * 3600 + 59 * 60), "nap")
        self.assertEqual(sleep_kind_at(20 * 3600), "natural")
        self.assertEqual(predicted_wake_at(100, Decimal("0.9"), 8 * 3600, "nap"),
                         100 + 90 * 60)
        self.assertEqual(predicted_wake_at(100, Decimal("0.9"), 8 * 3600, "natural"),
                         100 + 7 * 3600 + 12 * 60)
        self.assertEqual(seconds_until_tolerance(Decimal("0"), 0, Decimal("0.5"),
                                                 Decimal("0.05000")), 10 * 3600)
        self.assertEqual(seconds_until_tolerance(Decimal("0"), 0, Decimal("0.5"),
                                                 Decimal("0.04000")), 45_000)


class SleepHousekeepingInteractionTests(TestCase):
    def test_definition_twenty_one_persists_guest_fatigue_at_run_and_scheduled_arrival_times(self):
        from world.v3.hunger import profile_for as hunger_profile_for
        from world.v3.thirst import profile_for as thirst_profile_for

        seed = 72_101
        run = create_run(
            HotelStart("first_hotel", 18 * 3600, 4, 4, 1),
            HotelSettings(seed=seed),
        )
        guests = list(run.people.filter(role=Person.Role.GUEST).order_by("code"))
        for guest in guests:
            expected = initial_guest_fatigue(
                seed, guest.code, run.simulation_time,
                profile_for(seed, guest.code).growth_per_hour,
            )
            self.assertEqual((guest.fatigue, guest.fatigue_growth_remainder), expected)
            self.assertEqual(guest.hunger_growth_per_hour,
                             hunger_profile_for(seed, guest.code).growth_per_hour)
            self.assertEqual(guest.thirst_growth_per_hour,
                             thirst_profile_for(seed, guest.code).growth_per_hour)
        self.assertGreater(len({guest.fatigue for guest in guests}), 1)

        arrival = run.v3_scheduled_guest_arrivals.get(guest_code="guest-001")
        expected_arrival = initial_guest_fatigue(
            seed, arrival.guest_code, arrival.due_at,
            profile_for(seed, arrival.guest_code).growth_per_hour,
        )
        self.assertEqual(Decimal(arrival.profile["initial_fatigue"]), expected_arrival[0])
        self.assertEqual(arrival.profile["initial_fatigue_growth_remainder"], expected_arrival[1])

    def test_scheduled_guest_materializes_saved_fatigue_at_arrival_once(self):
        from world.v3.persistence import commit_preparation_boundary, runtime_from_sql_snapshot

        run = create_run(
            HotelStart("first_hotel", 10 * 3600, 4, 4, 1),
            HotelSettings(seed=72_102),
        )
        run.people.update(
            hunger=Decimal("0"), fatigue=Decimal("0"), thirst=Decimal("0"),
            recreation=Decimal("0"), pressure_deferrals={},
        )
        run.v3_housekeeping_obligations.update(
            status="completed", completed_at=run.simulation_time,
        )
        arrival = run.v3_scheduled_guest_arrivals.get(guest_code="guest-001")
        expected_fatigue = Decimal(arrival.profile["initial_fatigue"])
        expected_remainder = arrival.profile["initial_fatigue_growth_remainder"]
        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        try:
            runtime = runtime_from_sql_snapshot(
                run.pk, owner_id=owner, fencing_generation=generation,
            )
            command, _ = submit_run_command(
                run.pk, idempotency_key="scheduled-arrival-initial-fatigue",
                kind=RunCommand.Kind.ADVANCE,
            )
            claim_next_run_command(run.pk, owner, generation)
            runtime.advance_to(arrival.due_at)
            commit_preparation_boundary(
                run.pk, runtime, arrival.due_at, owner_id=owner,
                fencing_generation=generation, command_id=command.pk,
            )
        finally:
            release_run_lease(run.pk, owner, generation)

        guest = run.people.get(code=arrival.guest_code)
        self.assertEqual((guest.fatigue, guest.fatigue_growth_remainder),
                         (expected_fatigue, expected_remainder))
        self.assertEqual(run.events.filter(
            person=guest, kind="v3.guest.arrived",
        ).count(), 1)

    def test_thirst_crosses_during_nap_without_waking_and_is_offered_after_recovery(self):
        run = create_run(
            HotelStart("first_hotel", 8 * 3600, 1, 4, 1),
            HotelSettings(seed=448), scenario_definition_version="14",
        )
        run.v3_housekeeping_obligations.update(
            status="completed", completed_at=run.simulation_time,
        )
        guest = run.people.get(role=Person.Role.GUEST)
        guest.fatigue = Decimal("1.000")
        guest.recreation = Decimal("0.000")
        guest.save(update_fields=["fatigue", "recreation"])
        choice = freeze_guest_choice(run.pk, guest.pk)
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": "sleep:nap"}}
        choice.save(update_fields=["status", "answer"])
        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        from world.v3.sleep import apply_sleep_choice
        apply_sleep_choice(choice.pk, owner_id=owner, generation=generation)

        episode = V3SleepEpisode.objects.get(person=guest)
        self.assertEqual(episode.status, V3SleepEpisode.Status.SLEEPING)
        guest.refresh_from_db()
        guest.thirst = guest.thirst_tolerance - Decimal("0.001")
        guest.thirst_growth_remainder = 0
        guest.save(update_fields=["thirst", "thirst_growth_remainder"])

        try:
            snapshot = collect_runtime_snapshot(
                run.pk, owner_id=owner, fencing_generation=generation,
            )
            self.assertNotIn(guest.pk, dict(snapshot.thirst_timers))
            runtime = runtime_from_sql_snapshot(
                run.pk, owner_id=owner, fencing_generation=generation,
            )
            command, _ = submit_run_command(
                run.pk, idempotency_key="sleep-thirst-crossing-no-wake",
                kind=RunCommand.Kind.ADVANCE,
            )
            self.assertEqual(claim_next_run_command(run.pk, owner, generation).pk, command.pk)
            runtime.advance_to(episode.wake_due_at)
            result = commit_preparation_boundary(
                run.pk, runtime, episode.wake_due_at, owner_id=owner,
                fencing_generation=generation, command_id=command.pk,
            )
        finally:
            release_run_lease(run.pk, owner, generation)

        guest.refresh_from_db()
        episode.refresh_from_db()
        self.assertEqual(result["simulation_time"], episode.wake_due_at)
        self.assertEqual(episode.status, V3SleepEpisode.Status.COMPLETE)
        self.assertGreaterEqual(guest.thirst, guest.thirst_tolerance)
        self.assertTrue(next_choice_available(Run.objects.get(pk=run.pk)))

    def test_unversioned_mixed_pressure_keeps_the_existing_single_choice_contract(self):
        run = create_run(HotelStart("sleep-choice-legacy", 20 * 3600, 1, 4, 1),
                         HotelSettings(seed=443))
        guest = run.people.get(role=Person.Role.GUEST)
        guest.hunger = guest.hunger_tolerance
        guest.fatigue = Decimal("0.900")
        guest.save(update_fields=["hunger", "fatigue"])

        choice = freeze_guest_choice(run.pk, guest.pk)
        self.assertEqual(choice.packet["decision_envelope"]["phase"], "competing")
        option_ids = {item["id"] for item in choice.packet["options"]}
        self.assertIn("meal:standard", option_ids)
        self.assertIn("sleep:natural", option_ids)
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": "meal:standard"}}
        choice.save(update_fields=["status", "answer"])
        initial_revision = run.revision

        apply_guest_choice(choice.pk)

        run.refresh_from_db()
        guest.refresh_from_db()
        self.assertEqual(run.revision, initial_revision + 1)
        self.assertFalse(guest.intention)
        self.assertFalse(run.events.filter(kind="v3.intention.selected").exists())

    def test_new_hotel_seeds_staff_pressure_profiles_without_changing_guest_draws(self):
        from world.v3.hunger import profile_for as hunger_profile_for
        from world.v3.sleep import profile_for as fatigue_profile_for

        run = create_run(HotelStart("staff-pressure-profile", 18 * 3600, 1, 4, 1),
                         HotelSettings(seed=7781))
        staff = run.people.filter(role=Person.Role.STAFF).order_by("code").first()
        guest = run.people.get(role=Person.Role.GUEST)
        staff_hunger = hunger_profile_for(7781, staff.code, occurrence="initial-staff")
        staff_fatigue = fatigue_profile_for(7781, staff.code, occurrence="initial-staff")

        self.assertEqual(guest.hunger_growth_per_hour,
                         hunger_profile_for(7781, guest.code).growth_per_hour)
        self.assertEqual(guest.fatigue_growth_per_hour,
                         fatigue_profile_for(7781, guest.code).growth_per_hour)
        self.assertEqual(staff.hunger_growth_per_hour, staff_hunger.growth_per_hour)
        self.assertEqual(staff.hunger_tolerance, staff_hunger.tolerance)
        self.assertEqual(staff.fatigue_growth_per_hour, staff_fatigue.growth_per_hour)
        self.assertEqual(staff.fatigue_tolerance, staff_fatigue.tolerance)
        self.assertEqual(staff.fatigue_recovery_seconds, staff_fatigue.recovery_seconds)

    def test_only_off_shift_staff_can_route_to_the_staffroom_for_sleep(self):
        from world.v3.sleep import sleep_route_available

        run = create_run(HotelStart("staff-sleep-route", 18 * 3600, 1, 4, 1),
                         HotelSettings(seed=7782))
        off_shift_manager = run.people.get(code="staff-manager")
        on_shift_cook = run.people.get(code="cook-003")

        self.assertTrue(sleep_route_available(off_shift_manager))
        self.assertFalse(sleep_route_available(on_shift_cook))

    def test_snapshot_keeps_tired_on_shift_staff_sleep_ineligible_until_shift_end(self):
        run = create_run(HotelStart("staff-sleep-shift-boundary", 18 * 3600, 1, 4, 1),
                         HotelSettings(seed=7783))
        cook = run.people.get(code="cook-003")
        cook.fatigue = Decimal("1.000")
        cook.save(update_fields=["fatigue"])
        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        try:
            snapshot = collect_runtime_snapshot(
                run.pk, owner_id=owner, fencing_generation=generation,
            )
        finally:
            release_run_lease(run.pk, owner, generation)

        self.assertIn((cook.pk, 30 * 3600), snapshot.fatigue_timers)

    def test_committed_awake_boundary_grows_staff_fatigue_once(self):
        from world.v3.persistence import commit_preparation_boundary

        run = create_run(HotelStart("staff-fatigue-boundary", 18 * 3600, 1, 4, 1),
                         HotelSettings(seed=7784))
        manager = run.people.get(code="staff-manager")
        rate = manager.fatigue_growth_per_hour
        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        try:
            runtime = runtime_from_sql_snapshot(
                run.pk, owner_id=owner, fencing_generation=generation,
            )
            command, _ = submit_run_command(
                run.pk, idempotency_key="staff-fatigue-boundary",
                kind=RunCommand.Kind.ADVANCE, payload={},
            )
            claimed = claim_next_run_command(run.pk, owner, generation)
            self.assertEqual(claimed.pk, command.pk)
            runtime.advance_to(19 * 3600)
            commit_preparation_boundary(
                run.pk, runtime, 19 * 3600, owner_id=owner,
                fencing_generation=generation, command_id=command.pk,
            )
        finally:
            release_run_lease(run.pk, owner, generation)

        manager.refresh_from_db()
        self.assertEqual(effective_fatigue(manager.fatigue, manager.fatigue_growth_remainder), rate)

    def test_due_off_shift_staff_fatigue_blocks_advance_for_a_person_choice(self):
        run = create_run(HotelStart("staff-sleep-choice-boundary", 18 * 3600, 1, 4, 1),
                         HotelSettings(seed=7785))
        manager = run.people.get(code="staff-manager")
        manager.fatigue = Decimal("1.000")
        manager.save(update_fields=["fatigue"])

        self.assertTrue(next_choice_available(run))

    def test_resolve_worker_routes_off_shift_staff_to_staffroom_without_guest_dnd(self):
        from world.run_runtime_worker import RunRuntimeWorker
        from world.v3.worker import resolve_guest_one

        run = create_run(HotelStart("staff-sleep-worker", 18 * 3600, 1, 4, 1),
                         HotelSettings(seed=7786))
        run.provider = "scripted"
        run.save(update_fields=["provider"])
        manager = run.people.get(code="staff-manager")
        manager.fatigue = Decimal("1.000")
        manager.save(update_fields=["fatigue"])

        worker = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        try:
            result = resolve_guest_one(
                run, runtime=worker.runtime, owner_id=worker.owner_id,
                fencing_generation=worker.generation, command_id=None,
            )
            self.assertIsNotNone(result)
        finally:
            worker.close()

        episode = run.v3_sleep_episodes.get(person=manager)
        self.assertEqual(episode.choice.packet["contract_version"], 53)
        legacy_staff_packet = dict(episode.choice.packet)
        legacy_staff_packet["contract_version"] = 44
        with self.assertRaises(ValueError):
            DecisionPacket.model_validate(legacy_staff_packet)
        manager.refresh_from_db()
        self.assertEqual(episode.choice.answer["answer"]["option_id"], "sleep:natural")
        self.assertEqual(episode.status, V3SleepEpisode.Status.TRAVELLING)
        self.assertEqual(episode.return_location.code, "lobby")
        self.assertEqual(manager.location.code, "lobby")
        self.assertFalse(episode.dnd_was_enabled)
        self.assertFalse(next_choice_available(run))

    def test_staff_sleep_route_deadline_is_recovered_from_sql_snapshot(self):
        from world.run_runtime_worker import RunRuntimeWorker
        from world.v3.worker import resolve_guest_one

        run = create_run(HotelStart("staff-sleep-recovery", 18 * 3600, 1, 4, 1),
                         HotelSettings(seed=7787))
        run.provider = "scripted"
        run.save(update_fields=["provider"])
        manager = run.people.get(code="staff-manager")
        manager.fatigue = Decimal("1.000")
        manager.save(update_fields=["fatigue"])
        first = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        try:
            resolve_guest_one(
                run, runtime=first.runtime, owner_id=first.owner_id,
                fencing_generation=first.generation, command_id=None,
            )
        finally:
            first.close()

        episode = run.v3_sleep_episodes.get(person=manager)
        self.assertEqual(episode.status, V3SleepEpisode.Status.TRAVELLING)
        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        try:
            recovered = runtime_from_sql_snapshot(
                run.pk, owner_id=owner, fencing_generation=generation,
            )
            self.assertEqual(recovered.next_sleep_due_at, episode.arrival_due_at)
        finally:
            release_run_lease(run.pk, owner, generation)

    def test_woken_off_shift_cook_returns_to_kitchen_for_next_scheduled_shift(self):
        from world.codex import next_staff_shift_start
        from world.run_runtime_worker import RunRuntimeWorker
        from world.v3.sleep import arrive_for_sleep_boundary, settle_sleep_boundary
        from world.v3.worker import resolve_guest_one
        from world.v3.hotel import cook_is_available

        run = create_run(HotelStart("staff-cook-sleep-return", 18 * 3600, 1, 4, 1),
                         HotelSettings(seed=7788))
        run.provider = "scripted"
        run.save(update_fields=["provider"])
        cook = run.people.get(code="cook-001")
        cook.fatigue = Decimal("1.000")
        cook.save(update_fields=["fatigue"])
        worker = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        try:
            resolve_guest_one(
                run, runtime=worker.runtime, owner_id=worker.owner_id,
                fencing_generation=worker.generation, command_id=None,
            )
        finally:
            worker.close()

        episode = run.v3_sleep_episodes.get(person=cook)
        run.simulation_time = episode.arrival_due_at
        run.save(update_fields=["simulation_time"])
        episode = arrive_for_sleep_boundary(episode.pk, at=episode.arrival_due_at)
        run.simulation_time = episode.wake_due_at
        run.save(update_fields=["simulation_time"])
        settle_sleep_boundary(episode.pk, at=episode.wake_due_at)

        cook.refresh_from_db()
        next_shift = next_staff_shift_start(cook.staff_schedule_code, run.simulation_time)
        self.assertEqual(cook.location.code, "kitchen")
        self.assertTrue(cook_is_available(cook.staff_schedule_code, next_shift))

    def test_applied_sleep_choice_persists_owner_belief_without_changing_nap_mechanics(self):
        from world.models import ProviderInvocation, ProviderSubmission, V3PersonBelief
        from world.v3.narrator_contract import NarratorOutput, narrator_input, narrator_payload
        from world.v3.fingerprints import canonical_json_digest
        from world.v3.sleep import apply_sleep_choice

        run = create_run(HotelStart("sleep-belief-application", 8 * 3600, 1, 4, 1),
                         HotelSettings(seed=448))
        guest = run.people.get(role=Person.Role.GUEST)
        guest.fatigue = Decimal("1.000")
        guest.save(update_fields=["fatigue"])
        choice = freeze_guest_choice(run.pk, guest.pk)
        packet = DecisionPacket.model_validate(choice.packet)
        option = next(item for item in packet.options if item.id == "sleep:nap")
        facts = narrator_input(packet)
        output = NarratorOutput(
            scene="You are tired in your room and considering a short rest.",
            knowledge=[item.model_dump(mode="json") for item in facts.knowledge_references],
            options=[{"id": item.id, "description": item.label} for item in facts.options],
            question="What would you like to do?",
            beliefs=[{
                "claim": "You worry that a short nap may not leave you fully refreshed.",
                "uncertainty": 0.45, "source_ids": ["situation"], "revision_of": None,
            }],
        )
        output.render_for(facts)
        source_input = narrator_payload(facts)
        invocation = ProviderInvocation.objects.create(
            run=run, v3_choice_request=choice, source_revision=choice.source_revision,
            ordinal=1, owner_generation=1, claim_token=str(uuid4()),
            requested_provider="ollama", status=ProviderInvocation.Status.COMPLETED,
        )
        submission = ProviderSubmission.objects.create(
            invocation=invocation, ordinal=1,
            task=ProviderSubmission.Task.PERSON_PRESENTATION,
            provider=ProviderSubmission.Provider.OLLAMA, owner_generation=1,
            model_code="v3_narrator_qwen3_5_4b", status=ProviderSubmission.Status.ANSWERED,
        )
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": "sleep:nap"}}
        choice.presentation = {
            "state": "ready", "source": "qwen", "version": "typed-person-scene-test",
            "owner_person_id": guest.pk, "submission_id": str(submission.pk),
            "packet_digest": canonical_json_digest(choice.packet),
            "input_digest": canonical_json_digest(source_input), "input": source_input,
            "narration": output.model_dump(mode="json"),
        }
        choice.save(update_fields=["status", "answer", "presentation"])
        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        try:
            applied, episode, _ = apply_sleep_choice(
                choice.pk, owner_id=owner, generation=generation,
            )
        finally:
            release_run_lease(run.pk, owner, generation)

        self.assertEqual(applied.status, V3ChoiceRequest.Status.APPLIED)
        self.assertEqual(episode.kind, "nap")
        self.assertEqual(episode.wake_due_at, option.expected_wake_at)
        belief = V3PersonBelief.objects.get(origin_choice=choice, owner=guest)
        self.assertEqual(belief.origin_submission_id, submission.pk)
        self.assertEqual(belief.source_ids, ["situation"])

    def test_exact_sleep_window_boundaries_freeze_matching_d1_and_narrator_forecasts(self):
        from world.v3.narrator_contract import narrator_input

        for start_at, expected_kind in ((6 * 3600, "nap"), (20 * 3600, "natural")):
            with self.subTest(start_at=start_at):
                run = create_run(
                    HotelStart(f"sleep-packet-boundary-{start_at}", start_at, 1, 4, 1),
                    HotelSettings(seed=start_at),
                )
                guest = run.people.get(role=Person.Role.GUEST)
                guest.fatigue = guest.fatigue_tolerance
                guest.save(update_fields=["fatigue"])

                choice = freeze_guest_choice(run.pk, guest.pk)
                packet = DecisionPacket.model_validate(choice.packet)
                option = next(item for item in packet.options
                              if item.id == f"sleep:{expected_kind}")
                scene_option = next(item for item in narrator_input(packet).options
                                    if item.id == option.id)

                self.assertGreater(option.expected_wake_at, start_at)
                self.assertEqual(scene_option.details["expected_wake_at"],
                                 option.expected_wake_at)
                self.assertEqual(scene_option.details["expected_wake_label"],
                                 option.expected_wake_label)

    def test_sleeping_guest_dnd_blocks_housekeeping_without_waking_guest(self):
        run = create_run(HotelStart("sleep-dnd", 8 * 3600, 1, 4, 1),
                         HotelSettings(seed=441))
        run.provider = "scripted"
        run.save(update_fields=["provider"])
        guest = run.people.get(role=Person.Role.GUEST)
        guest.fatigue = Decimal("1.000")
        guest.save(update_fields=["fatigue"])
        choice = freeze_guest_choice(run.pk, guest.pk)
        self.assertIn("sleep:nap", {item["id"] for item in choice.packet["options"]})
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": "sleep:nap"}}
        choice.save(update_fields=["status", "answer"])
        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        housekeeper = run.people.get(job_code="housekeeper")
        housekeeper.location = run.locations.get(code="lobby")
        housekeeper.save(update_fields=["location"])
        obligation = run.v3_housekeeping_obligations.get()
        claimed = claim_room_obligation(run.pk, housekeeper.pk, run.simulation_time)
        visit = start_room_visit(claimed.pk, housekeeper.pk, run.simulation_time)

        from world.v3.sleep import apply_sleep_choice
        _, episode, _ = apply_sleep_choice(choice.pk, owner_id=owner, generation=generation)

        guest.v3_room_assignment.refresh_from_db()
        self.assertTrue(guest.v3_room_assignment.do_not_disturb)
        detail = self.client.get(reverse("people:detail", args=[run.pk, guest.code])).json()
        self.assertEqual(detail["sleep"]["status"], "sleeping")
        self.assertTrue(detail["sleep"]["door_dnd"])
        self.assertIsNotNone(detail["fatigue_profile"])
        guest.hunger = guest.hunger_tolerance
        guest.save(update_fields=["hunger"])
        with self.assertRaises(DecisionError):
            freeze_guest_choice(run.pk, guest.pk)
        blocked = arrive_at_room(visit.pk, visit.arrived_at)

        episode.refresh_from_db()
        guest.refresh_from_db()
        obligation.refresh_from_db()
        self.assertEqual(blocked.status, "dnd_blocked")
        skipped = WorldEvent.objects.filter(run=run, kind="v3.housekeeping.dnd_blocked").get()
        self.assertEqual(skipped.payload["work_outcome"], "not_done_dnd")
        self.assertFalse(skipped.payload["knock_attempted"])
        self.assertFalse(WorldEvent.objects.filter(
            run=run, kind="v3.housekeeping.access_requested",
        ).exists())
        self.assertFalse(blocked.consents.exists())
        self.assertEqual(episode.status, "sleeping")
        self.assertIsNone(episode.wake_at)
        self.assertEqual(obligation.status, "available")
        self.assertEqual(guest.location_id, guest.v3_room_assignment.room_id)
        self.assertEqual(eligible_room_obligations(run.pk, housekeeper.pk, blocked.arrived_at), [])
        self.assertFalse(next_choice_available(run))
        guest.v3_room_assignment.do_not_disturb = False
        guest.v3_room_assignment.save(update_fields=["do_not_disturb"])
        self.assertTrue(next_choice_available(run))
        self.assertEqual(
            [row.pk for row in eligible_room_obligations(run.pk, housekeeper.pk, blocked.arrived_at)],
            [obligation.pk],
        )

    def test_daytime_nap_choice_keeps_its_mode_when_arrival_crosses_2000(self):
        run = create_run(HotelStart("sleep-travel-boundary", 19 * 3600 + 59 * 60,
                                    1, 4, 1), HotelSettings(seed=445))
        guest = run.people.get(role=Person.Role.GUEST)
        guest.location = run.locations.get(code="restaurant")
        guest.fatigue = Decimal("1.000")
        guest.save(update_fields=["location", "fatigue"])
        choice = freeze_guest_choice(run.pk, guest.pk)
        option = next(item for item in choice.packet["options"] if item["id"] == "sleep:nap")
        self.assertEqual(option["expected_wake_at"], run.simulation_time + 60 + 90 * 60)
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": "sleep:nap"}}
        choice.save(update_fields=["status", "answer"])
        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        from world.v3.sleep import apply_sleep_choice
        _, episode, _ = apply_sleep_choice(choice.pk, owner_id=owner, generation=generation)
        self.assertEqual(episode.status, "travelling")
        self.assertEqual(episode.kind, "nap")
        runtime = runtime_from_sql_snapshot(run.pk, owner_id=owner,
                                            fencing_generation=generation)
        command, _ = submit_run_command(
            run.pk, idempotency_key="sleep-travel-crosses-2000", kind=RunCommand.Kind.ADVANCE,
        )
        self.assertEqual(claim_next_run_command(run.pk, owner, generation).pk, command.pk)
        runtime.advance_to(episode.arrival_due_at)
        commit_preparation_boundary(
            run.pk, runtime, episode.arrival_due_at, owner_id=owner,
            fencing_generation=generation, command_id=command.pk,
        )

        episode.refresh_from_db()
        self.assertEqual(episode.status, "sleeping")
        self.assertEqual(episode.kind, "nap")
        self.assertEqual(episode.wake_due_at, episode.sleep_started_at + 90 * 60)
        self.assertEqual(episode.sleep_started_at % 86_400, 20 * 3600)

    def test_mixed_pressure_choice_and_qwen_input_include_frozen_wake_forecast(self):
        run = create_run(HotelStart("first_hotel", 20 * 3600, 1, 4, 1),
                         HotelSettings(seed=442))
        guest = run.people.get(role=Person.Role.GUEST)
        guest.hunger = guest.hunger_tolerance
        guest.fatigue = Decimal("0.900")
        guest.save(update_fields=["hunger", "fatigue"])

        choice = freeze_guest_choice(run.pk, guest.pk)
        packet = DecisionPacket.model_validate(choice.packet)
        intentions = {option.intention_code.value: option for option in packet.options}
        self.assertEqual(packet.decision_envelope.phase, DecisionPhaseName.INTENTION)
        rest = intentions["rest"]
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": rest.id}}
        choice.save(update_fields=["status", "answer"])
        apply_guest_choice(choice.pk)
        choice = freeze_guest_choice(run.pk, guest.pk)
        packet = DecisionPacket.model_validate(choice.packet)
        options = {option.id: option for option in packet.options}
        self.assertEqual(packet.decision_envelope.phase, DecisionPhaseName.ACTION)
        self.assertNotIn("meal:standard", options)
        self.assertIn("sleep:natural", options)
        self.assertIn("defer:fatigue", options)
        self.assertGreater(options["sleep:natural"].expected_wake_at, run.simulation_time)
        self.assertEqual(options["sleep:natural"].travel_seconds, 0)
        expected_recovery = (options["sleep:natural"].expected_wake_at
                             - run.simulation_time)
        self.assertEqual(packet.activity_definitions["sleep"].duration_seconds,
                         expected_recovery)
        self.assertIn("Day 2,", options["sleep:natural"].expected_wake_label)

        from world.v3.narrator_contract import narrator_input
        scene_input = narrator_input(packet)
        sleep = next(item for item in scene_input.options if item.id == "sleep:natural")
        self.assertEqual(sleep.details["expected_wake_at"],
                         options["sleep:natural"].expected_wake_at)
        self.assertEqual(sleep.details["expected_wake_label"],
                         options["sleep:natural"].expected_wake_label)

    def test_natural_wake_reconstructs_durable_timer_and_clears_sleep_dnd_once(self):
        run = create_run(HotelStart("sleep-recovery", 20 * 3600, 1, 4, 1),
                         HotelSettings(seed=443))
        run.provider = "scripted"
        run.save(update_fields=["provider"])
        guest = run.people.get(role=Person.Role.GUEST)
        guest.fatigue = Decimal("0.900")
        guest.hunger = guest.hunger_tolerance - Decimal("0.001")
        guest.save(update_fields=["fatigue", "hunger"])
        choice = freeze_guest_choice(run.pk, guest.pk)
        self.assertIn("sleep:natural", {item["id"] for item in choice.packet["options"]})
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": "sleep:natural"}}
        choice.save(update_fields=["status", "answer"])
        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        from world.v3.sleep import apply_sleep_choice
        _, episode, _ = apply_sleep_choice(choice.pk, owner_id=owner, generation=generation)
        due_at = episode.wake_due_at

        # A replacement owner runtime recovers only the SQL deadline after a process loss.
        runtime = runtime_from_sql_snapshot(run.pk, owner_id=owner,
                                            fencing_generation=generation)
        self.assertEqual(runtime.next_sleep_due_at, due_at)
        runtime.invalidate()
        runtime = runtime_from_sql_snapshot(run.pk, owner_id=owner,
                                            fencing_generation=generation)
        self.assertEqual(runtime.next_sleep_due_at, due_at)
        command, _ = submit_run_command(
            run.pk, idempotency_key="sleep-natural-wake", kind=RunCommand.Kind.ADVANCE,
        )
        self.assertEqual(claim_next_run_command(run.pk, owner, generation).pk, command.pk)
        runtime.advance_to(due_at)

        result = commit_preparation_boundary(
            run.pk, runtime, due_at, owner_id=owner,
            fencing_generation=generation, command_id=command.pk,
        )

        episode.refresh_from_db()
        guest.refresh_from_db()
        guest.v3_room_assignment.refresh_from_db()
        self.assertEqual(result["settled_sleep"],
                         [{"episode_id": episode.pk, "status": "complete",
                           "wake_due_at": due_at}])
        self.assertEqual(episode.wake_at, due_at)
        self.assertEqual(episode.status, "complete")
        self.assertEqual(guest.fatigue, Decimal("0.000"))
        self.assertFalse(guest.v3_room_assignment.do_not_disturb)
        self.assertIsNone(runtime.next_sleep_due_at)
        detail = self.client.get(reverse("people:detail", args=[run.pk, guest.code])).json()
        self.assertEqual(detail["sleep"]["status"], "complete")
        self.assertEqual(detail["sleep"]["wake_at"], due_at)
        from world.v3.sleep import settle_sleep_boundary
        with self.assertRaises(ValueError):
            settle_sleep_boundary(episode.pk, at=due_at)
        self.assertEqual(WorldEvent.objects.filter(
            run=run, person=guest, kind="v3.sleep.woke",
        ).count(), 1)
        post_wake_choice = freeze_guest_choice(run.pk, guest.pk)
        self.assertIn("meal:standard", {item["id"] for item in post_wake_choice.packet["options"]})
        from world.v3.presentation import _recent_history
        self.assertEqual(_recent_history(post_wake_choice)[0].outcome,
                         "You woke refreshed after natural sleep.")

    def test_capped_nap_reconsiders_only_when_residual_fatigue_is_still_high(self):
        run = create_run(HotelStart("sleep-nap-review", 12 * 3600, 1, 4, 1),
                         HotelSettings(seed=446))
        guest = run.people.get(role=Person.Role.GUEST)
        guest.fatigue = Decimal("1.000")
        guest.fatigue_tolerance = Decimal("0.800")
        guest.fatigue_recovery_seconds = 10 * 3600
        guest.save(update_fields=["fatigue", "fatigue_tolerance", "fatigue_recovery_seconds"])
        choice = freeze_guest_choice(run.pk, guest.pk)
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": "sleep:nap"}}
        choice.save(update_fields=["status", "answer"])
        owner = uuid4()
        generation = acquire_run_lease(run.pk, owner)
        from world.v3.sleep import apply_sleep_choice
        _, episode, _ = apply_sleep_choice(choice.pk, owner_id=owner, generation=generation)
        run.v3_housekeeping_obligations.update(due_at=episode.wake_due_at + 1)
        runtime = runtime_from_sql_snapshot(run.pk, owner_id=owner,
                                            fencing_generation=generation)
        command, _ = submit_run_command(
            run.pk, idempotency_key="sleep-nap-review", kind=RunCommand.Kind.ADVANCE,
        )
        claim_next_run_command(run.pk, owner, generation)
        runtime.advance_to(episode.wake_due_at)
        commit_preparation_boundary(
            run.pk, runtime, episode.wake_due_at, owner_id=owner,
            fencing_generation=generation, command_id=command.pk,
        )

        guest.refresh_from_db()
        self.assertGreaterEqual(guest.fatigue, guest.fatigue_tolerance)
        self.assertEqual(guest.pressure_deferrals["fatigue"]["review_at"],
                         episode.wake_due_at + 2 * 3600)
        guest.hunger = guest.hunger_tolerance
        guest.save(update_fields=["hunger"])
        run.refresh_from_db()
        next_choice = freeze_guest_choice(run.pk, guest.pk)
        from world.v3.presentation import _recent_history
        self.assertEqual(_recent_history(next_choice)[0].outcome,
                         "Your nap ended at its time limit.")

    def test_resolve_api_and_worker_apply_the_frozen_sleep_choice_and_keep_runtime(self):
        from world.run_runtime_worker import RunRuntimeWorker

        run = create_run(HotelStart("sleep-worker-choice", 8 * 3600, 1, 4, 1),
                         HotelSettings(seed=447))
        run.provider = "scripted"
        run.save(update_fields=["provider"])
        guest = run.people.get(role=Person.Role.GUEST)
        guest.fatigue = Decimal("1.000")
        guest.save(update_fields=["fatigue"])
        response = self.client.post(
            reverse("runs:resolve", args=[run.pk]), data="{}",
            content_type="application/json", HTTP_IDEMPOTENCY_KEY="sleep-worker-choice",
        )
        self.assertEqual(response.status_code, 202, response.content)

        worker = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        try:
            self.assertTrue(worker.run_once())
            self.assertIsNotNone(worker.runtime)
            self.assertFalse(worker.runtime.invalidated)
        finally:
            worker.close()

        episode = run.v3_sleep_episodes.get(person=guest)
        choice = episode.choice
        self.assertEqual(choice.status, V3ChoiceRequest.Status.APPLIED)
        self.assertEqual(choice.answer["answer"]["option_id"], "sleep:nap")
        self.assertEqual(episode.status, "sleeping")
        self.assertEqual(episode.wake_due_at, run.simulation_time + 90 * 60)


class SleepIndependentWriterTests(TransactionTestCase):
    def test_successor_fence_rejects_old_owner_wake_before_any_sleep_state_commits(self):
        from world.run_runtime_worker import RunRuntimeWorker

        run = create_run(HotelStart("sleep-successor-fence", 8 * 3600, 1, 4, 1),
                         HotelSettings(seed=445))
        guest = run.people.get(role=Person.Role.GUEST)
        guest.fatigue = Decimal("1.000")
        guest.save(update_fields=["fatigue"])
        choice = freeze_guest_choice(run.pk, guest.pk)
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": "sleep:nap"}}
        choice.save(update_fields=["status", "answer"])

        first = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        second = None
        old_runtime = None
        try:
            from world.v3.sleep import apply_sleep_choice
            _, episode, _ = apply_sleep_choice(
                choice.pk, owner_id=first.owner_id, generation=first.generation,
            )
            run.v3_housekeeping_obligations.update(due_at=episode.wake_due_at + 1)
            old_runtime = runtime_from_sql_snapshot(
                run.pk, owner_id=first.owner_id,
                fencing_generation=first.generation,
            )
            old_runtime.advance_to(episode.wake_due_at)
            command, _ = submit_run_command(
                run.pk, idempotency_key="sleep-stale-wake-owner", kind=RunCommand.Kind.ADVANCE,
            )
            claim_next_run_command(run.pk, first.owner_id, first.generation)

            release_run_lease(run.pk, first.owner_id, first.generation)
            second = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
            claimed = claim_next_run_command(run.pk, second.owner_id, second.generation)
            self.assertEqual(claimed.pk, command.pk)
            self.assertEqual(claimed.owner_generation, second.generation)

            outcomes, errors = [], []

            def stale_wake_connection():
                close_old_connections()
                try:
                    from world.v3.persistence import commit_preparation_boundary
                    # Isolate the outer Run fence from the command receipt's own fence.
                    with patch("world.v3.persistence.complete_run_command_locked"):
                        outcomes.append(commit_preparation_boundary(
                            run.pk, old_runtime, episode.wake_due_at,
                            owner_id=first.owner_id, fencing_generation=first.generation,
                            command_id=command.pk,
                        ))
                except Exception as error:
                    errors.append(error)
                finally:
                    close_old_connections()

            stale = threading.Thread(target=stale_wake_connection)
            stale.start()
            stale.join(15)
            self.assertFalse(stale.is_alive(), "stale wake writer did not finish")
            self.assertEqual(outcomes, [])
            self.assertEqual(len(errors), 1)
            self.assertIsInstance(errors[0], RunRuntimeOwnershipError)
            self.assertEqual(V3SleepEpisode.objects.get(pk=episode.pk).status,
                             V3SleepEpisode.Status.SLEEPING)
            run.refresh_from_db()
            guest.refresh_from_db()
            self.assertEqual(run.simulation_time, 8 * 3600)
            self.assertEqual(guest.fatigue, Decimal("1.000"))
            self.assertFalse(WorldEvent.objects.filter(
                run=run, person=guest, kind="v3.sleep.woke",
            ).exists())

            fresh = runtime_from_sql_snapshot(
                run.pk, owner_id=second.owner_id,
                fencing_generation=second.generation,
            )
            fresh.advance_to(episode.wake_due_at)
            result = commit_preparation_boundary(
                run.pk, fresh, episode.wake_due_at,
                owner_id=second.owner_id, fencing_generation=second.generation,
                command_id=command.pk,
            )
            self.assertEqual(result["settled_sleep"], [{
                "episode_id": episode.pk, "status": V3SleepEpisode.Status.COMPLETE,
                "wake_due_at": episode.wake_due_at,
            }])
            self.assertEqual(WorldEvent.objects.filter(
                run=run, person=guest, kind="v3.sleep.woke",
            ).count(), 1)
            command.refresh_from_db()
            self.assertEqual(command.status, RunCommand.Status.COMPLETE)
            self.assertEqual(command.owner_generation, second.generation)
        finally:
            if old_runtime is not None:
                old_runtime.invalidate()
            try:
                first.close()
            except RunRuntimeOwnershipError:
                pass
            if second is not None:
                second.close()

    def test_second_connection_sleep_writer_invalidates_snapshot_and_restores_timer(self):
        from world.run_runtime_worker import RunRuntimeWorker
        from world.v3.persistence import collect_runtime_snapshot, runtime_snapshot_is_current
        from world.v3.sleep import apply_sleep_choice

        run = create_run(HotelStart("sleep-independent-writer", 8 * 3600, 1, 4, 1),
                         HotelSettings(seed=444))
        guest = run.people.get(role=Person.Role.GUEST)
        guest.fatigue = Decimal("1.000")
        guest.save(update_fields=["fatigue"])
        choice = freeze_guest_choice(run.pk, guest.pk)
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {"option_id": "sleep:nap"}}
        choice.save(update_fields=["status", "answer"])
        owner = RunRuntimeWorker(run.pk, heartbeat_seconds=60)
        try:
            snapshot = collect_runtime_snapshot(
                run.pk, owner_id=owner.owner_id,
                fencing_generation=owner.generation,
            )
            self.assertEqual(snapshot.sleep_timers, ())
            outcome, errors = [], []

            def apply_on_second_connection():
                close_old_connections()
                try:
                    outcome.append(apply_sleep_choice(
                        choice.pk, owner_id=owner.owner_id,
                        generation=owner.generation,
                    )[1].wake_due_at)
                except Exception as error:
                    errors.append(error)
                finally:
                    close_old_connections()

            thread = threading.Thread(target=apply_on_second_connection)
            thread.start()
            thread.join(15)
            self.assertFalse(thread.is_alive(), "sleep writer did not finish on the second connection")
            self.assertEqual(errors, [])
            self.assertEqual(len(outcome), 1)
            self.assertFalse(runtime_snapshot_is_current(
                snapshot, owner_id=owner.owner_id,
                fencing_generation=owner.generation,
            ))
            recovered = runtime_from_sql_snapshot(
                run.pk, owner_id=owner.owner_id,
                fencing_generation=owner.generation,
            )
            self.assertEqual(recovered.next_sleep_due_at, outcome[0])
        finally:
            owner.close()

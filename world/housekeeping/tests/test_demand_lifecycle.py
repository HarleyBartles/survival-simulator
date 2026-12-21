from unittest.mock import patch

from django.db import IntegrityError, transaction
from django.db.models import Max
from django.test import TestCase

from world.codex import (
    ActivityEventName, ActivityFailureReason, ActivityKindName, ActivityStageName, DecisionPacket,
    IntentionChoiceOption, IntentionName, PersonHistoryEventName, RoomVisitEventName,
    RoomVisitPurposeName, StaffJobName, StaffScheduleName,
    StaffWorkActionName,
    StaffWorkCommitmentName, StaffWorkEventName, StaffWorkName, StaffWorkOfferStatusName,
    StaffWorkOption,
)
from world.models import (
    Activity, Boundary, DecisionRequest, Location, Person, RoomVisitRequest, RoomVisitResponse, StaffTask,
    StaffWorkOffer, WorldEvent,
)
from world.scenario import create_storm_hotel_run
from world.scenario_contract import SECONDS_PER_DAY
from world.services import (
    OPEN_ACTIVITY_STATUSES, _adjacency, _apply_boundary, _ensure_housekeeping_work,
    _select_room_cleaning_task,
    advance_run, create_room_visit_request, create_run_runtime,
)
from world.test_staff_fixtures import (
    LegacyJointChoiceServiceTests, freeze_legacy_decisions,
)
from world.housekeeping.tests.fixtures import (
    HousekeepingTestFixtureMixin, _add_room_cleaning_fixture, create_run,
)


class HousekeepingDemandLifecycleTests(
    HousekeepingTestFixtureMixin, LegacyJointChoiceServiceTests, TestCase,
):
    def test_off_shift_night_housekeeper_cannot_volunteer_for_daytime_cleaning(self):
        run = create_storm_hotel_run(person_count=12, seed=202612181, provider="scripted")
        self._rewind_fixture_run(run, 12 * 3_600)
        housekeeper = run.people.get(job_code=StaffJobName.HOUSEKEEPER.value)
        housekeeper.staff_schedule_code = StaffScheduleName.R_NIGHT_HOUSEKEEPER.value
        housekeeper.known_location_codes = list(dict.fromkeys(
            [*housekeeper.known_location_codes, *run.locations.filter(
                party_code__gt="").values_list("code", flat=True)]))
        housekeeper.save(update_fields=["staff_schedule_code", "known_location_codes"])
        task = _add_room_cleaning_fixture(run)
        boundary = freeze_legacy_decisions(run, person_codes=[housekeeper.code])
        packet = DecisionPacket.model_validate(boundary.decisions.get(person=housekeeper).packet)
        self.assertFalse(any(isinstance(option, StaffWorkOption)
                             and option.task_code == StaffWorkName.GUEST_ROOM_CLEANING
                             and option.action == StaffWorkActionName.ACCEPT
                             for option in packet.options))

        selected, _route = _select_room_cleaning_task(
            run, housekeeper, [task.code], _adjacency(run), StaffWorkCommitmentName.VOLUNTARY,
        )

        self.assertIsNone(selected)


    def test_overdue_room_cleaning_is_selected_before_recently_cleaned_room(self):
        run = create_storm_hotel_run(person_count=100, seed=202612182, provider="scripted")
        self._rewind_fixture_run(run, 2 * 86_400 + 12 * 3_600)
        housekeeper = run.people.get(job_code=StaffJobName.HOUSEKEEPER.value)
        recent_room, overdue_room = list(
            run.locations.filter(party_code__gt="").order_by("code")[:2]
        )
        housekeeper.known_location_codes = sorted(
            set(housekeeper.known_location_codes) | {recent_room.code, overdue_room.code}
        )
        housekeeper.save(update_fields=["known_location_codes"])
        now = run.simulation_time
        for room, completed_at in ((recent_room, now - 86_399), (overdue_room, now - 86_401)):
            StaffTask.objects.create(
                run=run, code=f"prior-clean:{room.code}",
                template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
                status=StaffTask.Status.COMPLETE, target=room,
                available_at=0, expires_at=1, completed_at=completed_at,
            )
        recent_task, overdue_task = [
            StaffTask.objects.create(
                run=run, code=f"fixture-clean:{room.code}",
                template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
                status=StaffTask.Status.AVAILABLE, target=room,
                available_at=run.simulation_time, expires_at=run.simulation_time + 86_400,
            )
            for room in (recent_room, overdue_room)
        ]

        selected, _route = _select_room_cleaning_task(
            run, housekeeper, [recent_task.code, overdue_task.code], _adjacency(run),
            StaffWorkCommitmentName.SHIFT_DUTY,
        )

        self.assertEqual(selected.pk, overdue_task.pk)


    def test_housekeeping_round_creates_one_named_task_per_guest_room(self):
        run = create_run(person_count=20, seed=20261230, provider="scripted")
        rooms = set(Location.objects.filter(run=run, code__startswith="room-").exclude(party_code="")
                    .values_list("code", flat=True))
        self.assertFalse(run.staff_tasks.filter(
            template_code=StaffWorkName.GUEST_ROOM_CLEANING.value).exists())
        used_empty_room = run.events.filter(kind=PersonHistoryEventName.INITIALIZED.value,
                                            person__role=Person.Role.GUEST,
                                            location__party_code__gt="").select_related(
                                                "location").order_by("sequence").first().location
        replacement_room = run.locations.filter(code__startswith="room-").exclude(
            pk=used_empty_room.pk).order_by("code").first()
        Person.objects.filter(run=run, role=Person.Role.GUEST, location=used_empty_room).update(
            location=replacement_room)
        self.assertFalse(Person.objects.filter(run=run, role=Person.Role.GUEST,
                                               location=used_empty_room).exists())
        expected_targets = set(Person.objects.filter(
            run=run, role=Person.Role.GUEST, location__party_code__gt="",
        ).values_list("location__code", flat=True)) | set(run.events.filter(
            kind__in=(PersonHistoryEventName.INITIALIZED.value,
                      PersonHistoryEventName.ARRIVED.value),
            person__role=Person.Role.GUEST, location__party_code__gt="",
        ).values_list("location__code", flat=True))
        run.simulation_time = SECONDS_PER_DAY + 6 * 3_600
        run.history_coverage_through = run.simulation_time
        run.history_coverage_through_sequence = run.events.aggregate(value=Max("sequence"))["value"] or 0
        run.save(update_fields=["simulation_time", "history_coverage_through",
                                "history_coverage_through_sequence"])
        WorldEvent.objects.create(run=run,
                                  sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
                                  simulation_time=run.simulation_time,
                                  kind="housekeeping_demand_generation_due")
        tasks_created, actors = _ensure_housekeeping_work(run)
        tasks = list(run.staff_tasks.filter(template_code=StaffWorkName.GUEST_ROOM_CLEANING.value)
                     .values_list("code", "target__code", "available_at", "expires_at"))

        self.assertEqual(len(tasks_created), len(expected_targets),
                         f"expected={expected_targets}, rooms={rooms}, created="
                         f"{[task.target.code for task in tasks_created]}")
        self.assertTrue(actors)
        self.assertEqual({target for _, target, _, _ in tasks}, expected_targets)
        self.assertEqual(len(tasks), len(expected_targets))
        self.assertEqual({available_at for _, _, available_at, _ in tasks}, {run.simulation_time})
        self.assertTrue(all(code.startswith(f"{StaffWorkName.GUEST_ROOM_CLEANING.value}:room-")
                            for code, _, _, _ in tasks))

        replay = create_run(person_count=20, seed=20261230, provider="scripted")
        self.assertFalse(replay.staff_tasks.filter(
            template_code=StaffWorkName.GUEST_ROOM_CLEANING.value).exists())


    def test_stale_same_tick_history_sequence_fails_closed_only_for_empty_rooms(self):
        run = create_run(person_count=12, seed=202612182, provider="scripted")
        guest = run.people.filter(role=Person.Role.GUEST,
                                  location__party_code__gt="").order_by("code").first()
        occupied_room_ids = set(Person.objects.filter(
            run=run, role=Person.Role.GUEST, location__party_code__gt="",
        ).values_list("location_id", flat=True))
        empty_room = run.locations.filter(code__startswith="room-", party_code="").exclude(
            pk__in=occupied_room_ids,
        ).order_by("code").first()
        self.assertIsNotNone(empty_room)
        empty_room.party_code = "party-stale-history-sequence"
        empty_room.save(update_fields=["party_code"])

        tick = SECONDS_PER_DAY + 6 * 3_600
        stale_sequence = run.events.aggregate(value=Max("sequence"))["value"] or 0
        run.simulation_time = tick
        run.history_coverage_through = tick
        run.history_coverage_through_sequence = stale_sequence
        run.save(update_fields=["simulation_time", "history_coverage_through",
                                "history_coverage_through_sequence"])
        WorldEvent.objects.create(
            run=run, sequence=stale_sequence + 1, simulation_time=tick,
            kind=PersonHistoryEventName.ARRIVED.value, person=guest, location=empty_room,
            actors=[guest.code], payload={"destination_code": empty_room.code},
        )
        WorldEvent.objects.create(
            run=run, sequence=stale_sequence + 2, simulation_time=tick,
            kind="housekeeping_demand_generation_due",
        )

        tasks, _actors = _ensure_housekeeping_work(run)

        self.assertEqual({task.target_id for task in tasks}, occupied_room_ids)
        self.assertNotIn(empty_room.pk, {task.target_id for task in tasks})


    def test_daily_housekeeping_retry_is_idempotent_and_replaces_missed_work(self):
        run = create_run(person_count=12, seed=20261231, provider="scripted")
        tick = SECONDS_PER_DAY + 6 * 3_600

        def emit_tick(at):
            run.simulation_time = at
            run.history_coverage_through = at
            run.history_coverage_through_sequence = run.events.aggregate(value=Max("sequence"))["value"] or 0
            run.save(update_fields=["simulation_time", "history_coverage_through",
                                    "history_coverage_through_sequence"])
            WorldEvent.objects.create(
                run=run, sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
                simulation_time=at, kind="housekeeping_demand_generation_due",
            )

        emit_tick(tick)
        first, _ = _ensure_housekeeping_work(run)
        self.assertTrue(first)
        target_task = first[0]
        self.assertEqual(_ensure_housekeeping_work(run)[0], [])

        target_task.status = StaffTask.Status.EXPIRED
        target_task.expires_at = tick + SECONDS_PER_DAY
        target_task.save(update_fields=["status", "expires_at"])
        emit_tick(tick + SECONDS_PER_DAY)
        replacement, _ = _ensure_housekeeping_work(run)
        current_for_room = list(run.staff_tasks.filter(
            target=target_task.target, template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status__in=(StaffTask.Status.SCHEDULED, StaffTask.Status.AVAILABLE,
                        StaffTask.Status.OFFERED, StaffTask.Status.CLAIMED, StaffTask.Status.PAUSED),
        ))
        self.assertEqual(len(current_for_room), 1)
        self.assertEqual(current_for_room[0].available_at, tick + SECONDS_PER_DAY)
        self.assertTrue(run.events.filter(kind="housekeeping_clean_missed",
                                          payload__task_id=target_task.code).exists())


    def test_running_cleaning_crosses_daily_cutoff_without_restarting_or_duplicating(self):
        run = create_storm_hotel_run(person_count=12, seed=20261231, provider="scripted")
        room = run.people.filter(role=Person.Role.GUEST,
                                 location__party_code__gt="").order_by("code").first().location
        housekeeper = run.people.get(job_code=StaffJobName.HOUSEKEEPER.value)
        tick = SECONDS_PER_DAY + 6 * 3_600
        run.simulation_time = tick
        run.history_coverage_through = tick
        run.history_coverage_through_sequence = run.events.aggregate(value=Max("sequence"))["value"] or 0
        run.save(update_fields=["simulation_time", "history_coverage_through",
                                "history_coverage_through_sequence"])
        task = StaffTask.objects.create(
            run=run, code=f"prior-running-clean:{room.code}",
            template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status=StaffTask.Status.CLAIMED, target=room, available_at=tick - 600,
            expires_at=tick, owner=housekeeper,
        )
        activity = Activity.objects.create(
            run=run, person=housekeeper, kind=ActivityKindName.STAFF_WORK.value,
            activity_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status=Activity.Status.RUNNING, origin=room, target=room, route=[], route_index=0,
            stage=ActivityStageName.SERVICE.value, created_sequence=1,
            started_at=tick - 300, due_at=tick + 300, duration_seconds=600,
            remaining_seconds=300, open_token=housekeeper.code, staff_task=task,
        )
        WorldEvent.objects.create(
            run=run, sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
            simulation_time=tick, kind="housekeeping_demand_generation_due",
        )

        _ensure_housekeeping_work(run)

        task.refresh_from_db()
        activity.refresh_from_db()
        self.assertEqual(task.status, StaffTask.Status.CLAIMED)
        self.assertEqual(task.owner_id, housekeeper.pk)
        self.assertEqual(task.expires_at, tick + SECONDS_PER_DAY)
        self.assertEqual(activity.status, Activity.Status.RUNNING)
        self.assertEqual(activity.due_at, tick + 300)
        self.assertEqual(activity.remaining_seconds, 300)
        self.assertEqual(run.staff_tasks.filter(
            target=room,
            template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status__in=(StaffTask.Status.SCHEDULED, StaffTask.Status.AVAILABLE,
                        StaffTask.Status.OFFERED, StaffTask.Status.CLAIMED, StaffTask.Status.PAUSED),
        ).count(), 1)
        self.assertFalse(run.events.filter(
            kind="housekeeping_clean_missed", payload__task_id=task.code,
        ).exists())

        second_tick = tick + SECONDS_PER_DAY
        run.simulation_time = second_tick
        run.history_coverage_through = second_tick
        run.history_coverage_through_sequence = run.events.aggregate(value=Max("sequence"))["value"] or 0
        run.save(update_fields=["simulation_time", "history_coverage_through",
                                "history_coverage_through_sequence"])
        WorldEvent.objects.create(
            run=run, sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
            simulation_time=second_tick, kind="housekeeping_demand_generation_due",
        )

        _ensure_housekeeping_work(run)

        task.refresh_from_db()
        activity.refresh_from_db()
        self.assertEqual(task.status, StaffTask.Status.CLAIMED)
        self.assertEqual(task.owner_id, housekeeper.pk)
        self.assertEqual(task.expires_at, second_tick + SECONDS_PER_DAY)
        self.assertEqual(activity.status, Activity.Status.RUNNING)
        self.assertEqual(activity.due_at, tick + 300)
        self.assertEqual(run.staff_tasks.filter(
            target=room,
            template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status__in=(StaffTask.Status.SCHEDULED, StaffTask.Status.AVAILABLE,
                        StaffTask.Status.OFFERED, StaffTask.Status.CLAIMED, StaffTask.Status.PAUSED),
        ).count(), 1)
        rebuilt = create_run_runtime(run)
        rebuilt_activity = next(item for item in rebuilt.initial_snapshot["activities"]
                                if item["id"] == activity.pk)
        rebuilt_task = next(item for item in rebuilt.initial_snapshot["staff_tasks"]
                            if item["id"] == task.code)
        self.assertEqual(rebuilt_activity["due_at"], tick + 300)
        self.assertEqual(rebuilt_task["expires_at"], second_tick + SECONDS_PER_DAY)

        activity.status = Activity.Status.INTERRUPTED
        activity.interrupted_at = second_tick
        activity.open_token = None
        activity.save(update_fields=["status", "interrupted_at", "open_token"])
        task.status = StaffTask.Status.PAUSED
        task.save(update_fields=["status"])
        boundary = freeze_legacy_decisions(run, person_codes=[housekeeper.code])
        request = boundary.decisions.get(person=housekeeper)
        packet = DecisionPacket.model_validate(request.packet)
        release_options = [option for option in packet.options
                           if isinstance(option, StaffWorkOption)
                           and option.task_id == task.code
                           and option.action == StaffWorkActionName.RELEASE]
        self.assertTrue(release_options, f"No RELEASE option in {packet.options!r}")
        release = release_options[0]
        request.answer = {"option_id": release.id}
        request.status = DecisionRequest.Status.ANSWERED
        request.save(update_fields=["answer", "status"])
        _apply_boundary(boundary.pk)

        task.refresh_from_db()
        activity.refresh_from_db()
        self.assertEqual(task.status, StaffTask.Status.AVAILABLE)
        self.assertIsNone(task.owner_id)
        self.assertEqual(task.expires_at, second_tick + SECONDS_PER_DAY)
        self.assertEqual(activity.status, Activity.Status.INTERRUPTED)
        self.assertEqual(activity.staff_task_id, task.pk)
        self.assertEqual(run.staff_tasks.filter(
            target=room,
            status__in=(StaffTask.Status.SCHEDULED, StaffTask.Status.AVAILABLE,
                        StaffTask.Status.OFFERED, StaffTask.Status.CLAIMED, StaffTask.Status.PAUSED),
        ).count(), 1)
        released = run.events.get(kind=StaffWorkEventName.RELEASED.value,
                                  causal_decision=request)
        self.assertEqual(released.payload["task_id"], task.code)
        self.assertEqual(released.payload["task_action"], StaffWorkActionName.RELEASE.value)


    def test_releasing_paused_cleaning_without_demand_closes_the_obligation(self):
        run = create_storm_hotel_run(person_count=12, seed=202612381, provider="scripted")
        room = run.locations.filter(code__startswith="room-").order_by("code").first()
        room.party_code = "release-test-room"
        room.save(update_fields=["party_code"])
        housekeeper = run.people.get(job_code=StaffJobName.HOUSEKEEPER.value)
        housekeeper.location = room
        housekeeper.known_location_codes = sorted(set(housekeeper.known_location_codes) | {room.code})
        housekeeper.save(update_fields=["location", "known_location_codes"])
        guest = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        guest.location = room
        guest.save(update_fields=["location"])
        at = SECONDS_PER_DAY + 12 * 3_600
        run.simulation_time = at
        run.history_contract_version = 1
        run.history_coverage_from = 0
        run.history_coverage_through = at
        run.save(update_fields=["simulation_time", "history_contract_version", "history_coverage_from",
                                "history_coverage_through"])
        WorldEvent.objects.create(
            run=run, sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
            simulation_time=at - 601, kind=StaffWorkEventName.COMPLETED.value,
            actors=[housekeeper.code], location=room,
            payload={"task_code": StaffWorkName.GUEST_ROOM_CLEANING.value,
                     "reason": "fixture_completed_before_guest_demand"},
        )
        run.history_coverage_through_sequence = run.events.aggregate(value=Max("sequence"))["value"] or 0
        run.save(update_fields=["history_coverage_through_sequence"])
        task = StaffTask.objects.create(
            run=run, code="released-cleaning-without-demand",
            template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status=StaffTask.Status.PAUSED, target=room, available_at=at - 600,
            expires_at=at, owner=housekeeper,
        )
        activity = Activity.objects.create(
            run=run, person=housekeeper, kind=ActivityKindName.STAFF_WORK.value,
            activity_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status=Activity.Status.INTERRUPTED, origin=room, target=room, route=[], route_index=0,
            stage=ActivityStageName.SERVICE.value, created_sequence=1,
            started_at=at - 300, due_at=at + 300, duration_seconds=600,
            remaining_seconds=300, interrupted_at=at - 60, open_token=None, staff_task=task,
        )
        boundary = freeze_legacy_decisions(run, person_codes=[housekeeper.code])
        request = boundary.decisions.get(person=housekeeper)
        packet = DecisionPacket.model_validate(request.packet)
        release_options = [option for option in packet.options
                           if isinstance(option, StaffWorkOption)
                           and option.task_id == task.code
                           and option.action == StaffWorkActionName.RELEASE]
        self.assertTrue(release_options, (
            f"No RELEASE option for task {task.code}; person location={housekeeper.location_id}, "
            f"known={housekeeper.known_location_codes}, options={packet.options!r}"
        ))
        release = release_options[0]
        request.answer = {"option_id": release.id}
        request.status = DecisionRequest.Status.ANSWERED
        request.save(update_fields=["answer", "status"])
        guest.location = run.locations.get(code="lobby")
        guest.save(update_fields=["location"])

        _apply_boundary(boundary.pk)

        task.refresh_from_db()
        activity.refresh_from_db()
        self.assertEqual(task.status, StaffTask.Status.EXPIRED)
        self.assertIsNone(task.owner_id)
        self.assertEqual(activity.status, Activity.Status.INTERRUPTED)
        self.assertEqual(activity.staff_task_id, task.pk)
        self.assertEqual(run.staff_tasks.filter(
            target=room, template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status__in=(StaffTask.Status.SCHEDULED, StaffTask.Status.AVAILABLE,
                        StaffTask.Status.OFFERED, StaffTask.Status.CLAIMED, StaffTask.Status.PAUSED),
        ).count(), 0)
        released = run.events.get(kind=StaffWorkEventName.RELEASED.value,
                                  causal_decision=request)
        missed = run.events.get(kind="housekeeping_clean_missed", payload__task_id=task.code)
        self.assertEqual(missed.causal_event_sequence, released.sequence)
        self.assertEqual(missed.payload["reason"], "voluntary_release_no_demand")
        self.assertNotIn("failure_event_sequence", missed.payload)
        self.assertEqual(missed.actors, [housekeeper.code])
        self.assertEqual(missed.sequence, released.sequence + 1)


    def test_running_cleaning_continues_at_cutoff_even_without_current_demand(self):
        run = create_run(person_count=12, seed=20261232, provider="scripted")
        room = run.locations.filter(code__startswith="room-").order_by("code").first()
        room.party_code = "unused-housekeeping-room"
        room.save(update_fields=["party_code"])
        tick = SECONDS_PER_DAY + 6 * 3_600
        run.simulation_time = tick
        run.history_coverage_through = tick
        run.history_coverage_through_sequence = run.events.aggregate(value=Max("sequence"))["value"] or 0
        run.save(update_fields=["simulation_time", "history_coverage_through",
                                "history_coverage_through_sequence"])
        housekeeper = run.people.get(job_code=StaffJobName.HOUSEKEEPER.value)
        task = StaffTask.objects.create(
            run=run, code="continued-without-demand", template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status=StaffTask.Status.CLAIMED, target=room, available_at=tick - 600,
            expires_at=tick, owner=housekeeper,
        )
        activity = Activity.objects.create(
            run=run, person=housekeeper, kind=ActivityKindName.STAFF_WORK.value,
            activity_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status=Activity.Status.RUNNING, origin=room, target=room, route=[], route_index=0,
            stage=ActivityStageName.SERVICE.value, created_sequence=1,
            started_at=tick - 300, due_at=tick + 300, duration_seconds=600,
            remaining_seconds=300, open_token=housekeeper.code, staff_task=task,
        )
        WorldEvent.objects.create(
            run=run, sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
            simulation_time=tick, kind="housekeeping_demand_generation_due",
        )

        _ensure_housekeeping_work(run)

        task.refresh_from_db()
        activity.refresh_from_db()
        self.assertEqual(task.status, StaffTask.Status.CLAIMED)
        self.assertEqual(task.owner_id, housekeeper.pk)
        self.assertEqual(activity.status, Activity.Status.RUNNING)
        self.assertEqual(activity.due_at, tick + 300)
        self.assertEqual(run.staff_tasks.filter(target=room).count(), 1)


    def test_cleaning_completion_at_six_is_persisted_before_demand_generation(self):
        run = create_run(person_count=12, seed=20261235, provider="scripted")
        housekeeper = run.people.get(job_code=StaffJobName.HOUSEKEEPER.value)
        initial_boundary = Boundary.objects.filter(run=run).order_by("-sequence").first()
        for request in initial_boundary.decisions.select_related("person").order_by("person_id"):
            packet = DecisionPacket.model_validate(request.packet)
            request.answer = {"option_id": packet.options[0].id}
            request.status = DecisionRequest.Status.ANSWERED
            request.save(update_fields=["answer", "status"])
        _apply_boundary(initial_boundary.pk)
        run.refresh_from_db()
        # Replace the fixture owner's bootstrap action with the explicit
        # cleaning Activity below, retaining real runtime reconstruction.
        Activity.objects.filter(run=run, person=housekeeper,
                                status__in=OPEN_ACTIVITY_STATUSES).update(
            status=Activity.Status.INTERRUPTED, open_token=None,
        )
        room = run.people.filter(role=Person.Role.GUEST,
                                 location__party_code__gt="").order_by("code").first().location
        tick = 2 * SECONDS_PER_DAY + 6 * 3_600
        start = tick - 1
        run.simulation_time = start
        run.status = run.Status.RUNNING
        run.save(update_fields=["simulation_time", "status"])
        task = StaffTask.objects.create(
            run=run, code="six-am-completion", template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status=StaffTask.Status.CLAIMED, target=room, available_at=start,
            expires_at=tick, owner=housekeeper,
        )
        activity = Activity.objects.create(
            run=run, person=housekeeper, kind=ActivityKindName.STAFF_WORK.value,
            activity_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status=Activity.Status.RUNNING, origin=room, target=room, route=[], route_index=0,
            stage=ActivityStageName.SERVICE.value, created_sequence=1,
            started_at=tick - 600, due_at=tick, duration_seconds=600,
            remaining_seconds=1, open_token=housekeeper.code, staff_task=task,
        )
        # Advance through any intervening event boundaries until the exact
        # cleaning finish, resolving ordinary choices as needed.
        for _ in range(12):
            boundary = Boundary.objects.filter(run=run).order_by("-sequence").first()
            if boundary and boundary.status not in (Boundary.Status.APPLIED, Boundary.Status.STALE):
                for request in boundary.decisions.select_related("person").order_by("person_id"):
                    packet = DecisionPacket.model_validate(request.packet)
                    request.answer = {"option_id": packet.options[0].id}
                    request.status = DecisionRequest.Status.ANSWERED
                    request.save(update_fields=["answer", "status"])
                _apply_boundary(boundary.pk)
            run.refresh_from_db()
            if run.simulation_time >= tick:
                break
            runtime = create_run_runtime(run)
            advance_run(run, runtime=runtime)
        else:
            self.fail("The simulation did not reach the exact 06:00 cleaning finish")

        run.refresh_from_db()
        task.refresh_from_db()
        activity.refresh_from_db()
        completed_rows = list(run.events.filter(kind=StaffWorkEventName.COMPLETED.value,
                                                 payload__activity_id=activity.pk))
        self.assertEqual(len(completed_rows), 1)
        completed = completed_rows[0]
        generation = run.events.get(
            kind="housekeeping_demand_generation_due", simulation_time=tick,
        )
        self.assertEqual(run.simulation_time, tick)
        self.assertEqual(task.status, StaffTask.Status.COMPLETE)
        self.assertEqual(activity.status, Activity.Status.COMPLETE)
        self.assertEqual(completed.simulation_time, tick)
        self.assertLess(completed.sequence, generation.sequence)
        self.assertEqual(run.staff_tasks.filter(
            target=room, template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status__in=(StaffTask.Status.SCHEDULED, StaffTask.Status.AVAILABLE,
                        StaffTask.Status.OFFERED, StaffTask.Status.CLAIMED, StaffTask.Status.PAUSED),
        ).count(), 0)


    def test_paused_cleaning_closes_at_cutoff_without_demand_but_keeps_activity_history(self):
        run = create_run(person_count=12, seed=20261233, provider="scripted")
        room = run.locations.filter(code__startswith="room-").order_by("code").first()
        room.party_code = "unused-paused-housekeeping-room"
        room.save(update_fields=["party_code"])
        housekeeper = run.people.get(job_code=StaffJobName.HOUSEKEEPER.value)
        tick = SECONDS_PER_DAY + 6 * 3_600
        run.simulation_time = tick
        run.history_coverage_through = tick
        run.history_coverage_through_sequence = run.events.aggregate(value=Max("sequence"))["value"] or 0
        run.save(update_fields=["simulation_time", "history_coverage_through",
                                "history_coverage_through_sequence"])
        task = StaffTask.objects.create(
            run=run, code="paused-no-demand", template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status=StaffTask.Status.PAUSED, target=room, available_at=tick - 600,
            expires_at=tick, owner=housekeeper,
        )
        activity = Activity.objects.create(
            run=run, person=housekeeper, kind=ActivityKindName.STAFF_WORK.value,
            activity_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status=Activity.Status.INTERRUPTED, origin=room, target=room, route=[], route_index=0,
            stage=ActivityStageName.SERVICE.value, created_sequence=1,
            started_at=tick - 600, due_at=tick + 3_000, duration_seconds=3_600,
            remaining_seconds=3_000, interrupted_at=tick - 60, open_token=None, staff_task=task,
        )
        WorldEvent.objects.create(
            run=run, sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
            simulation_time=tick, kind="housekeeping_demand_generation_due",
        )

        _ensure_housekeeping_work(run)
        _ensure_housekeeping_work(run)

        task.refresh_from_db()
        activity.refresh_from_db()
        self.assertEqual(task.status, StaffTask.Status.EXPIRED)
        self.assertIsNone(task.owner_id)
        self.assertEqual(activity.status, Activity.Status.INTERRUPTED)
        self.assertEqual(run.staff_tasks.filter(target=room).count(), 1)
        missed = run.events.filter(kind="housekeeping_clean_missed",
                                   payload__task_id=task.code, simulation_time=tick)
        self.assertEqual(missed.count(), 1)
        self.assertEqual(missed.get().payload["reason"], "daily_demand_closed_no_demand")


    def test_paused_cleaning_with_unknown_history_replays_and_completes_fresh_activity_once(self):
        run = create_run(person_count=12, seed=202612331, provider="scripted")
        initial_boundary = Boundary.objects.filter(run=run).order_by("-sequence").first()
        if initial_boundary and initial_boundary.status not in (
                Boundary.Status.APPLIED, Boundary.Status.STALE):
            for request in initial_boundary.decisions.select_related("person").order_by("person_id"):
                packet = DecisionPacket.model_validate(request.packet)
                request.answer = {"option_id": packet.options[0].id}
                request.status = DecisionRequest.Status.ANSWERED
                request.save(update_fields=["answer", "status"])
            _apply_boundary(initial_boundary.pk)
        occupied_room_ids = set(run.people.filter(
            role=Person.Role.GUEST, location__party_code__gt="",
        ).values_list("location_id", flat=True))
        room = run.locations.filter(code__startswith="room-", party_code="").exclude(
            pk__in=occupied_room_ids,
        ).order_by("code").first()
        room.party_code = "unknown-history-paused-room"
        room.save(update_fields=["party_code"])
        housekeeper = run.people.get(job_code=StaffJobName.HOUSEKEEPER.value)
        tick = 2 * SECONDS_PER_DAY + 6 * 3_600
        run.simulation_time = tick
        run.history_contract_version = None
        run.history_coverage_from = None
        run.history_coverage_through = None
        run.history_coverage_through_sequence = None
        run.save(update_fields=["simulation_time", "history_contract_version", "history_coverage_from",
                                "history_coverage_through", "history_coverage_through_sequence"])
        task = StaffTask.objects.create(
            run=run, code="unknown-history-paused-cleaning",
            template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status=StaffTask.Status.PAUSED, target=room, available_at=tick - 600,
            expires_at=tick, owner=housekeeper,
        )
        original_task_id = task.pk
        activity = Activity.objects.create(
            run=run, person=housekeeper, kind=ActivityKindName.STAFF_WORK.value,
            activity_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status=Activity.Status.INTERRUPTED, origin=room, target=room, route=[], route_index=0,
            stage=ActivityStageName.ACCESS_CHECK.value, created_sequence=1,
            started_at=tick - 600, due_at=tick - 60, duration_seconds=600,
            remaining_seconds=60, interrupted_at=tick - 60, open_token=None, staff_task=task,
        )
        deadline = WorldEvent.objects.create(
            run=run, sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
            simulation_time=tick - 60, kind=RoomVisitEventName.DEADLINE_REACHED.value,
            actors=[housekeeper.code], location=room,
            payload={"request_id": "expired-unknown-history-visit"},
        )
        interrupted = WorldEvent.objects.create(
            run=run, person=housekeeper, activity_pk=activity.pk,
            sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
            simulation_time=tick - 60, kind=ActivityEventName.INTERRUPTED.value,
            actors=[housekeeper.code], location=room, causal_event_sequence=deadline.sequence,
            payload={"activity_id": str(activity.pk), "reason": RoomVisitEventName.DEADLINE_REACHED.value},
        )
        offer = StaffWorkOffer.objects.create(
            run=run, code="pending-offer-for-paused-cleaning", template_code=task.template_code,
            offered_by=housekeeper.supervisor, offered_to=housekeeper,
            candidate_task_codes=[task.code], created_at=tick - 120, expires_at=tick + 300,
            status=StaffWorkOfferStatusName.PENDING.value, active_key="pending-paused-cleaning",
        )
        requester = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        visit = RoomVisitRequest.objects.create(
            run=run, code="pending-visit-for-paused-cleaning", task=task, active_task=task,
            activity=activity, requester=requester, target=room,
            purpose=RoomVisitPurposeName.GUEST_ROOM_CLEANING.value,
            requested_at=tick - 120, deadline_at=tick + 300, causal_event=interrupted,
        )
        response = RoomVisitResponse.objects.create(
            request=visit, person=requester, status=RoomVisitResponse.Status.PENDING,
        )
        WorldEvent.objects.create(
            run=run, sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
            simulation_time=tick, kind="housekeeping_demand_generation_due",
        )

        _ensure_housekeeping_work(run)
        task.refresh_from_db()
        activity.refresh_from_db()
        offer.refresh_from_db()
        visit.refresh_from_db()
        response.refresh_from_db()
        self.assertEqual(
            task.status, StaffTask.Status.AVAILABLE,
            "incomplete history must keep the existing paused obligation available",
        )
        carried, = run.events.filter(
            simulation_time=tick, kind=StaffWorkEventName.AVAILABLE.value,
            payload__task_id=task.code,
            payload__reason="unfinished_paused_attempt_carried_forward",
        )
        self.assertEqual(StaffTask.objects.get(run=run, code=task.code).pk, original_task_id)
        self.assertEqual(task.status, StaffTask.Status.AVAILABLE)
        self.assertIsNone(task.owner_id)
        self.assertEqual(task.expires_at, tick + SECONDS_PER_DAY)
        self.assertEqual(task.causal_event_id, carried.pk)
        self.assertEqual(str(activity.pk), carried.payload["activity_id"])
        self.assertEqual(activity.status, Activity.Status.INTERRUPTED)
        self.assertEqual(carried.causal_event_sequence, interrupted.sequence)
        self.assertEqual(carried.payload["outcome"], "unfinished_obligation_retained")
        self.assertNotIn("failure_event_sequence", carried.payload)
        self.assertEqual(offer.status, StaffWorkOfferStatusName.EXPIRED.value)
        self.assertIsNone(offer.active_key)
        self.assertEqual(visit.status, RoomVisitRequest.Status.CANCELLED)
        self.assertIsNone(visit.active_task_id)
        self.assertEqual(response.status, RoomVisitResponse.Status.IGNORED)
        self.assertEqual(response.responded_at, tick)
        self.assertEqual(visit.deadline_at, tick + 300,
                         "cutoff must not extend the guest's consent deadline")
        self.assertEqual(run.staff_tasks.filter(target=room, template_code=task.template_code,
                                                status__in=(StaffTask.Status.SCHEDULED,
                                                            StaffTask.Status.AVAILABLE,
                                                            StaffTask.Status.OFFERED,
                                                            StaffTask.Status.CLAIMED,
                                                            StaffTask.Status.PAUSED)).count(), 1)

        _ensure_housekeeping_work(run)

        self.assertEqual(run.events.filter(
            simulation_time=tick, kind=StaffWorkEventName.AVAILABLE.value,
            payload__task_id=task.code,
            payload__reason="unfinished_paused_attempt_carried_forward",
        ).count(), 1)
        task.refresh_from_db()
        self.assertEqual(task.pk, original_task_id)
        self.assertEqual(StaffTask.objects.filter(run=run, target=room,
                                                  template_code=task.template_code).count(), 1)

        # Rebuild from SQL, replay the same cutoff, then use the carried task
        # through a real D1 packet rather than resuming the old Activity.
        run.refresh_from_db()
        cutoff_runtime = create_run_runtime(run)
        restored_task = next(
            row for row in cutoff_runtime.initial_snapshot["staff_tasks"]
            if row["id"] == task.code
        )
        self.assertEqual(restored_task["status"], StaffTask.Status.AVAILABLE)
        _ensure_housekeeping_work(run)
        self.assertEqual(run.events.filter(
            simulation_time=tick, kind=StaffWorkEventName.AVAILABLE.value,
            payload__task_id=task.code,
            payload__reason="unfinished_paused_attempt_carried_forward",
        ).count(), 1)

        run.status = run.Status.RUNNING
        run.save(update_fields=["status"])
        run.people.update(hunger=0, thirst=0, fatigue=0, recreation=0, perceived_danger=0)
        replacement_housekeeper = Person.objects.create(
            run=run, code="unknown-history-replacement-housekeeper",
            name="Replacement Housekeeper", role=Person.Role.STAFF,
            job_code=StaffJobName.HOUSEKEEPER.value,
            staff_schedule_code=StaffScheduleName.DAY_HOUSEKEEPER.value,
            supervisor=housekeeper.supervisor, age=housekeeper.age, gender=housekeeper.gender,
            conditions=housekeeper.conditions, location=room,
            known_location_codes=[room.code],
        )

        intention_boundary = freeze_legacy_decisions(
            run, person_codes=[replacement_housekeeper.code],
        )
        self.assertIsNotNone(intention_boundary)
        intention_request = intention_boundary.decisions.get(person=replacement_housekeeper)
        intention_packet = DecisionPacket.model_validate(intention_request.packet)
        task_accepts = [option for option in intention_packet.options
                        if isinstance(option, StaffWorkOption)
                        and option.action == StaffWorkActionName.ACCEPT
                        and (option.task_id == task.code
                             or task.code in (option.candidate_task_ids or []))]
        if not task_accepts:
            do_work = next((option for option in intention_packet.options
                            if isinstance(option, IntentionChoiceOption)
                            and option.intention_code == IntentionName.DO_WORK), None)
            self.assertIsNotNone(do_work, intention_packet.model_dump(mode="json"))
            intention_request.answer = {"option_id": do_work.id}
            intention_request.status = DecisionRequest.Status.ANSWERED
            intention_request.save(update_fields=["answer", "status"])
            _apply_boundary(intention_boundary.pk)
            action_boundary = freeze_legacy_decisions(
                run, person_codes=[replacement_housekeeper.code],
            )
            action_request = action_boundary.decisions.get(person=replacement_housekeeper)
            action_packet = DecisionPacket.model_validate(action_request.packet)
        else:
            action_boundary = intention_boundary
            action_request = intention_request
            action_packet = intention_packet
        accepts = [option for option in action_packet.options
                   if isinstance(option, StaffWorkOption)
                   and option.action == StaffWorkActionName.ACCEPT
                   and (option.task_id == task.code
                        or task.code in (option.candidate_task_ids or []))]
        self.assertTrue(accepts, action_packet.model_dump(mode="json"))
        action_request.answer = {"option_id": accepts[0].id}
        action_request.status = DecisionRequest.Status.ANSWERED
        action_request.save(update_fields=["answer", "status"])
        _apply_boundary(action_boundary.pk)

        task.refresh_from_db()
        old_activity_id = activity.pk
        new_activity = Activity.objects.get(
            run=run, person=replacement_housekeeper, staff_task=task,
            activity_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status=Activity.Status.RUNNING,
        )
        self.assertNotEqual(new_activity.pk, old_activity_id)
        self.assertEqual(activity.status, Activity.Status.INTERRUPTED)
        self.assertEqual(new_activity.duration_seconds, run.guest_room_cleaning_seconds)
        self.assertEqual(new_activity.due_at,
                         new_activity.started_at + run.guest_room_cleaning_seconds)
        self.assertEqual(task.status, StaffTask.Status.CLAIMED)
        self.assertEqual(task.owner_id, replacement_housekeeper.pk)
        self.assertEqual(StaffTask.objects.filter(run=run, target=room,
                                                  template_code=task.template_code).count(), 1)

        completion_runtime = create_run_runtime(run)
        restored_activity = next(
            row for row in completion_runtime.initial_snapshot["activities"]
            if row["id"] == new_activity.pk
        )
        self.assertEqual(restored_activity["status"], Activity.Status.RUNNING)
        self.assertEqual(restored_activity["due_at"], new_activity.due_at)
        result = advance_run(run, runtime=completion_runtime)
        for _ in range(100):
            new_activity.refresh_from_db()
            if new_activity.status == Activity.Status.COMPLETE:
                break
            pending = Boundary.objects.filter(run=run).order_by("-sequence").first()
            if pending and pending.status not in (Boundary.Status.APPLIED, Boundary.Status.STALE):
                for request in pending.decisions.select_related("person").order_by("person_id"):
                    packet = DecisionPacket.model_validate(request.packet)
                    request.answer = {"option_id": packet.options[0].id}
                    request.status = DecisionRequest.Status.ANSWERED
                    request.save(update_fields=["answer", "status"])
                _apply_boundary(pending.pk)
            result = advance_run(run)

        new_activity.refresh_from_db()
        self.assertEqual(
            new_activity.status, Activity.Status.COMPLETE,
            "the accepted fresh cleaning Activity must reach its persisted completion",
        )
        task.refresh_from_db()
        activity.refresh_from_db()
        new_activity.refresh_from_db()
        run.refresh_from_db()
        self.assertEqual(result["simulation_time"], new_activity.due_at)
        self.assertEqual(task.status, StaffTask.Status.COMPLETE)
        self.assertEqual(new_activity.status, Activity.Status.COMPLETE)
        self.assertEqual(new_activity.completed_at, result["simulation_time"])
        self.assertEqual(activity.status, Activity.Status.INTERRUPTED)
        completion_events = [event for event in run.events.filter(
            kind=StaffWorkEventName.COMPLETED.value,
        ) if str(event.payload.get("activity_id")) == str(new_activity.pk)]
        self.assertEqual(len(completion_events), 1)
        self.assertEqual(completion_events[0].actors, [replacement_housekeeper.code])
        self.assertEqual(StaffTask.objects.filter(run=run, target=room,
                                                  template_code=task.template_code).count(), 1)


    def test_releasing_existing_paused_cleaning_with_unknown_history_keeps_same_task_available(self):
        run = create_storm_hotel_run(person_count=12, seed=202612332, provider="scripted")
        room = run.locations.filter(code__startswith="room-").order_by("code").first()
        room.party_code = "unknown-history-released-room"
        room.save(update_fields=["party_code"])
        housekeeper = run.people.get(job_code=StaffJobName.HOUSEKEEPER.value)
        housekeeper.location = room
        housekeeper.known_location_codes = sorted(set(housekeeper.known_location_codes) | {room.code})
        housekeeper.save(update_fields=["location", "known_location_codes"])
        guest = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        guest.location = room
        guest.save(update_fields=["location"])
        at = SECONDS_PER_DAY + 12 * 3_600
        run.simulation_time = at
        run.history_contract_version = None
        run.history_coverage_from = None
        run.history_coverage_through = None
        run.history_coverage_through_sequence = None
        run.save(update_fields=["simulation_time", "history_contract_version", "history_coverage_from",
                                "history_coverage_through", "history_coverage_through_sequence"])
        task = StaffTask.objects.create(
            run=run, code="unknown-history-released-cleaning",
            template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status=StaffTask.Status.PAUSED, target=room, available_at=at - 600,
            expires_at=at, owner=housekeeper,
        )
        original_task_id = task.pk
        activity = Activity.objects.create(
            run=run, person=housekeeper, kind=ActivityKindName.STAFF_WORK.value,
            activity_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status=Activity.Status.INTERRUPTED, origin=room, target=room, route=[], route_index=0,
            stage=ActivityStageName.SERVICE.value, created_sequence=1,
            started_at=at - 300, due_at=at + 300, duration_seconds=600,
            remaining_seconds=300, interrupted_at=at - 60, open_token=None, staff_task=task,
        )
        boundary = freeze_legacy_decisions(run, person_codes=[housekeeper.code])
        request = boundary.decisions.get(person=housekeeper)
        packet = DecisionPacket.model_validate(request.packet)
        release_options = [option for option in packet.options
                           if isinstance(option, StaffWorkOption)
                           and option.task_id == task.code
                           and option.action == StaffWorkActionName.RELEASE]
        self.assertTrue(release_options, f"No RELEASE option in {packet.options!r}")
        release = release_options[0]
        request.answer = {"option_id": release.id}
        request.status = DecisionRequest.Status.ANSWERED
        request.save(update_fields=["answer", "status"])
        guest.location = run.locations.get(code="lobby")
        guest.save(update_fields=["location"])

        _apply_boundary(boundary.pk)

        task.refresh_from_db()
        activity.refresh_from_db()
        self.assertEqual(StaffTask.objects.get(run=run, code=task.code).pk, original_task_id)
        self.assertEqual(task.status, StaffTask.Status.AVAILABLE)
        self.assertIsNone(task.owner_id)
        self.assertEqual(task.expires_at, at + SECONDS_PER_DAY)
        self.assertEqual(activity.status, Activity.Status.INTERRUPTED)
        self.assertEqual(activity.staff_task_id, task.pk)
        self.assertEqual(run.events.filter(kind=StaffWorkEventName.RELEASED.value,
                                           causal_decision=request).count(), 1)
        self.assertFalse(run.events.filter(kind="housekeeping_clean_missed",
                                           payload__task_id=task.code).exists())
        release_event = run.events.get(kind=StaffWorkEventName.RELEASED.value,
                                       causal_decision=request)
        carry = run.events.get(kind=StaffWorkEventName.AVAILABLE.value,
                               payload__task_id=task.code,
                               payload__reason="released_obligation_carried_forward")
        self.assertEqual(carry.causal_event_sequence, release_event.sequence)
        self.assertEqual(carry.payload["outcome"], "unfinished_obligation_retained")
        self.assertEqual(task.causal_event_id, carry.pk)
        self.assertEqual(run.staff_tasks.filter(target=room,
                                                template_code=task.template_code).count(), 1)


    def test_locked_door_failure_with_unknown_history_keeps_same_obligation_available(self):
        run = create_run(person_count=12, seed=202612333, provider="scripted")
        room = run.locations.filter(code__startswith="room-", party_code="").order_by("code").first()
        room.party_code = "unknown-history-failed-room"
        room.save(update_fields=["party_code"])
        housekeeper = run.people.get(job_code=StaffJobName.HOUSEKEEPER.value)
        at = SECONDS_PER_DAY + 7 * 3_600
        run.simulation_time = at
        run.history_contract_version = None
        run.history_coverage_from = None
        run.history_coverage_through = None
        run.history_coverage_through_sequence = None
        run.save(update_fields=["simulation_time", "history_contract_version", "history_coverage_from",
                                "history_coverage_through", "history_coverage_through_sequence"])
        task = StaffTask.objects.create(
            run=run, code="unknown-history-failed-cleaning",
            template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status=StaffTask.Status.CLAIMED, target=room, available_at=at - 600,
            expires_at=at, owner=housekeeper,
        )
        original_task_id = task.pk
        activity = Activity.objects.create(
            run=run, person=housekeeper, kind=ActivityKindName.STAFF_WORK.value,
            activity_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status=Activity.Status.FAILED, origin=housekeeper.location, target=room,
            route=[], route_index=0, stage=ActivityStageName.TRAVEL.value, created_sequence=1,
            started_at=at - 300, due_at=at, duration_seconds=600,
            remaining_seconds=0, open_token=None, staff_task=task,
        )
        failure = WorldEvent.objects.create(
            run=run, person=housekeeper, activity_pk=activity.pk,
            sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
            simulation_time=at - 1, kind=ActivityEventName.FAILED.value,
            actors=[housekeeper.code], location=room,
            payload={"activity_id": str(activity.pk),
                     "reason_code": ActivityFailureReason.PHYSICAL_DOOR_LOCKED.value},
        )

        _ensure_housekeeping_work(run)

        task.refresh_from_db()
        activity.refresh_from_db()
        self.assertEqual(StaffTask.objects.get(run=run, code=task.code).pk, original_task_id)
        self.assertEqual(task.status, StaffTask.Status.AVAILABLE)
        self.assertIsNone(task.owner_id)
        self.assertEqual(task.expires_at, at + SECONDS_PER_DAY)
        self.assertEqual(activity.status, Activity.Status.FAILED)
        available = run.events.get(kind=StaffWorkEventName.AVAILABLE.value,
                                   payload__task_id=task.code)
        self.assertEqual(available.causal_event_sequence, failure.sequence)
        self.assertEqual(available.payload["reason"], "physical_door_locked")
        self.assertEqual(available.payload["failure_event_sequence"], failure.sequence)
        self.assertEqual(run.staff_tasks.filter(target=room,
                                                template_code=task.template_code).count(), 1)


    def test_expired_unknown_history_obligation_carries_only_without_recorded_outcome(self):
        run = create_run(person_count=12, seed=202612334, provider="scripted")
        rooms = list(run.locations.filter(code__startswith="room-", party_code="")
                     .order_by("code")[:3])
        self.assertEqual(len(rooms), 3)
        for room, party_code in zip(rooms, ("unknown-expired-unresolved", "unknown-expired-missed",
                                            "unknown-expired-completed")):
            room.party_code = party_code
            room.save(update_fields=["party_code"])
        at = 2 * SECONDS_PER_DAY + 6 * 3_600
        run.simulation_time = at
        run.history_contract_version = None
        run.history_coverage_from = None
        run.history_coverage_through = None
        run.history_coverage_through_sequence = None
        run.save(update_fields=["simulation_time", "history_contract_version", "history_coverage_from",
                                "history_coverage_through", "history_coverage_through_sequence"])
        unresolved, missed_closed, completed_closed = [StaffTask.objects.create(
            run=run, code=f"expired-without-outcome-{room.code}",
            template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status=StaffTask.Status.EXPIRED, target=room, available_at=at - SECONDS_PER_DAY,
            expires_at=at,
        ) for room in rooms]
        closure = WorldEvent.objects.create(
            run=run, sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
            simulation_time=at - 1, kind="housekeeping_clean_missed", location=missed_closed.target,
            payload={"task_id": missed_closed.code, "reason": "daily_demand_closed_no_demand"},
        )
        missed_closed.causal_event = closure
        missed_closed.save(update_fields=["causal_event"])
        completed = WorldEvent.objects.create(
            run=run, sequence=closure.sequence + 1, simulation_time=at - 1,
            kind=StaffWorkEventName.COMPLETED.value, location=completed_closed.target,
            payload={"task_id": completed_closed.code,
                     "task_code": StaffWorkName.GUEST_ROOM_CLEANING.value},
        )
        completed_closed.causal_event = completed
        completed_closed.save(update_fields=["causal_event"])
        WorldEvent.objects.create(
            run=run, sequence=completed.sequence + 1,
            simulation_time=at, kind="housekeeping_demand_generation_due",
        )

        _ensure_housekeeping_work(run)

        unresolved.refresh_from_db()
        missed_closed.refresh_from_db()
        completed_closed.refresh_from_db()
        self.assertEqual(unresolved.status, StaffTask.Status.AVAILABLE)
        self.assertEqual(unresolved.expires_at, at + SECONDS_PER_DAY)
        self.assertEqual(unresolved.causal_event.payload["reason"],
                         "unresolved_obligation_carried_forward")
        self.assertEqual(missed_closed.status, StaffTask.Status.EXPIRED)
        self.assertEqual(missed_closed.causal_event_id, closure.pk)
        self.assertEqual(completed_closed.status, StaffTask.Status.EXPIRED)
        self.assertEqual(completed_closed.causal_event_id, completed.pk)
        self.assertEqual(run.staff_tasks.filter(
            target__in=rooms, template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status__in=(StaffTask.Status.SCHEDULED, StaffTask.Status.AVAILABLE,
                        StaffTask.Status.OFFERED, StaffTask.Status.CLAIMED, StaffTask.Status.PAUSED),
        ).count(), 1)


    def test_unknown_history_does_not_create_a_new_housekeeping_obligation(self):
        run = create_run(person_count=12, seed=202612335, provider="scripted")
        room = run.locations.filter(code__startswith="room-", party_code="").order_by("code").first()
        room.party_code = "unknown-history-no-existing-task"
        room.save(update_fields=["party_code"])
        at = 2 * SECONDS_PER_DAY + 6 * 3_600
        run.simulation_time = at
        run.history_contract_version = None
        run.history_coverage_from = None
        run.history_coverage_through = None
        run.history_coverage_through_sequence = None
        run.save(update_fields=["simulation_time", "history_contract_version", "history_coverage_from",
                                "history_coverage_through", "history_coverage_through_sequence"])
        due = WorldEvent.objects.create(
            run=run, sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
            simulation_time=at, kind="housekeeping_demand_generation_due",
        )

        _ensure_housekeeping_work(run)

        self.assertFalse(run.staff_tasks.filter(
            target=room, template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
        ).exists())
        self.assertEqual(run.events.filter(
            simulation_time=at, kind=StaffWorkEventName.AVAILABLE.value,
            location=room,
        ).count(), 0)
        self.assertTrue(run.events.filter(pk=due.pk).exists())


    def test_missed_event_write_failure_rolls_back_cutoff_task_and_activity_state(self):
        run = create_run(person_count=12, seed=20261236, provider="scripted")
        room = run.locations.filter(code__startswith="room-").order_by("code").first()
        room.party_code = "unused-rollback-room"
        room.save(update_fields=["party_code"])
        housekeeper = run.people.get(job_code=StaffJobName.HOUSEKEEPER.value)
        tick = SECONDS_PER_DAY + 6 * 3_600
        run.simulation_time = tick
        run.history_coverage_through = tick
        run.history_coverage_through_sequence = run.events.aggregate(value=Max("sequence"))["value"] or 0
        run.save(update_fields=["simulation_time", "history_coverage_through",
                                "history_coverage_through_sequence"])
        task = StaffTask.objects.create(
            run=run, code="paused-rollback-cleaning",
            template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status=StaffTask.Status.PAUSED, target=room, available_at=tick - 600,
            expires_at=tick, owner=housekeeper,
        )
        activity = Activity.objects.create(
            run=run, person=housekeeper, kind=ActivityKindName.STAFF_WORK.value,
            activity_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status=Activity.Status.WAITING_ACCESS, origin=room, target=room, route=[], route_index=0,
            stage=ActivityStageName.ACCESS_CHECK.value, created_sequence=1,
            started_at=tick - 600, due_at=tick + 3_000, duration_seconds=3_600,
            remaining_seconds=3_000, open_token=housekeeper.code, staff_task=task,
        )
        WorldEvent.objects.create(
            run=run, sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
            simulation_time=tick, kind="housekeeping_demand_generation_due",
        )
        save_event = WorldEvent.save

        def fail_activity_cancellation(event, *args, **kwargs):
            saved = save_event(event, *args, **kwargs)
            if event.kind == "housekeeping_clean_missed":
                raise IntegrityError("injected missed-event write failure")
            return saved

        with self.assertRaisesRegex(IntegrityError, "injected missed-event"):
            with transaction.atomic(), patch(
                "world.housekeeping.rollover.WorldEvent.save",
                new=fail_activity_cancellation,
            ):
                _ensure_housekeeping_work(run)

        task.refresh_from_db()
        activity.refresh_from_db()
        self.assertEqual(task.status, StaffTask.Status.PAUSED)
        self.assertEqual(task.owner_id, housekeeper.pk)
        self.assertEqual(task.expires_at, tick)
        self.assertEqual(activity.status, Activity.Status.WAITING_ACCESS)
        self.assertFalse(run.events.filter(
            kind="housekeeping_clean_missed", payload__task_id=task.code,
        ).exists())


    def test_locked_door_cleaning_failure_releases_one_obligation_with_causal_actor_and_cause(self):
        run = create_run(person_count=12, seed=20261234, provider="scripted")
        room = run.people.filter(role=Person.Role.GUEST,
                                 location__party_code__gt="").order_by("code").first().location
        housekeeper = run.people.get(job_code=StaffJobName.HOUSEKEEPER.value)
        at = SECONDS_PER_DAY + 7 * 3_600
        run.simulation_time = at
        run.save(update_fields=["simulation_time"])
        task = StaffTask.objects.create(
            run=run, code="failed-door-cleaning", template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status=StaffTask.Status.CLAIMED, target=room, available_at=at - 600,
            expires_at=at + 3_600, owner=housekeeper,
        )
        activity = Activity.objects.create(
            run=run, person=housekeeper, kind=ActivityKindName.STAFF_WORK.value,
            activity_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status=Activity.Status.FAILED, origin=housekeeper.location, target=room,
            route=[], route_index=0, stage=ActivityStageName.TRAVEL.value, created_sequence=1,
            started_at=at - 300, due_at=at, duration_seconds=600,
            remaining_seconds=0, open_token=None, staff_task=task,
        )
        failure = WorldEvent.objects.create(
            run=run, person=housekeeper, activity_pk=activity.pk,
            sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
            simulation_time=at - 1, kind=ActivityEventName.FAILED.value,
            actors=[housekeeper.code], location=housekeeper.location,
            payload={"activity_id": str(activity.pk),
                     "reason_code": ActivityFailureReason.PHYSICAL_DOOR_LOCKED.value},
        )

        _ensure_housekeeping_work(run)

        task.refresh_from_db()
        activity.refresh_from_db()
        self.assertEqual(task.status, StaffTask.Status.AVAILABLE)
        self.assertIsNone(task.owner_id)
        self.assertEqual(activity.status, Activity.Status.FAILED)
        self.assertEqual(activity.person_id, housekeeper.pk)
        self.assertEqual(activity.staff_task_id, task.pk)
        available = run.events.get(kind=StaffWorkEventName.AVAILABLE.value,
                                   payload__task_id=task.code)
        self.assertEqual(available.causal_event_sequence, failure.sequence)
        self.assertEqual(available.payload["reason"], "physical_door_locked")
        self.assertEqual(available.payload["failure_event_sequence"], failure.sequence)
        self.assertIn(housekeeper.code, available.actors)
        self.assertEqual(run.staff_tasks.filter(target=room,
                                                status=StaffTask.Status.AVAILABLE).count(), 1)


    def test_locked_door_failure_closes_when_no_room_demand_remains(self):
        run = create_run(person_count=12, seed=20261237, provider="scripted")
        room = run.locations.filter(code__startswith="room-", party_code="").order_by("code").first()
        room.party_code = "unused-failed-cleaning-room"
        room.save(update_fields=["party_code"])
        housekeeper = run.people.get(job_code=StaffJobName.HOUSEKEEPER.value)
        at = SECONDS_PER_DAY + 7 * 3_600
        run.simulation_time = at
        run.history_contract_version = 1
        run.history_coverage_from = 0
        run.history_coverage_through = at
        run.save(update_fields=["simulation_time", "history_contract_version",
                                "history_coverage_from", "history_coverage_through"])
        task = StaffTask.objects.create(
            run=run, code="failed-door-cleaning-no-demand",
            template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status=StaffTask.Status.CLAIMED, target=room, available_at=at - 600,
            expires_at=at + 3_600, owner=housekeeper,
        )
        activity = Activity.objects.create(
            run=run, person=housekeeper, kind=ActivityKindName.STAFF_WORK.value,
            activity_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status=Activity.Status.FAILED, origin=housekeeper.location, target=room,
            route=[], route_index=0, stage=ActivityStageName.TRAVEL.value, created_sequence=1,
            started_at=at - 300, due_at=at, duration_seconds=600,
            remaining_seconds=0, open_token=None, staff_task=task,
        )
        failure = WorldEvent.objects.create(
            run=run, person=housekeeper, activity_pk=activity.pk,
            sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
            simulation_time=at - 1, kind=ActivityEventName.FAILED.value,
            actors=[housekeeper.code], location=room,
            payload={"activity_id": str(activity.pk),
                     "reason_code": ActivityFailureReason.PHYSICAL_DOOR_LOCKED.value},
        )

        _ensure_housekeeping_work(run)

        task.refresh_from_db()
        activity.refresh_from_db()
        self.assertEqual(task.status, StaffTask.Status.EXPIRED)
        self.assertIsNone(task.owner_id)
        self.assertEqual(activity.status, Activity.Status.FAILED)
        self.assertFalse(run.events.filter(
            kind=StaffWorkEventName.AVAILABLE.value, payload__task_id=task.code,
        ).exists())
        missed = run.events.get(kind="housekeeping_clean_missed", payload__task_id=task.code)
        self.assertEqual(missed.actors, [housekeeper.code])
        self.assertEqual(missed.causal_event_sequence, failure.sequence)
        self.assertEqual(missed.payload["reason"], "physical_door_locked_no_demand")
        self.assertEqual(missed.payload["failure_event_sequence"], failure.sequence)


    def test_locked_door_failure_at_cutoff_keeps_cause_for_replacement_or_closure(self):
        for demand_present in (False, True):
            with self.subTest(demand_present=demand_present):
                run = create_run(person_count=12, seed=20261239 + int(demand_present), provider="scripted")
                if demand_present:
                    room = run.people.filter(
                        role=Person.Role.GUEST, location__party_code__gt="",
                    ).order_by("code").first().location
                else:
                    room = run.locations.filter(code__startswith="room-", party_code="").order_by(
                        "code").first()
                    room.party_code = "unused-cutoff-failure-room"
                    room.save(update_fields=["party_code"])
                housekeeper = run.people.get(job_code=StaffJobName.HOUSEKEEPER.value)
                tick = 2 * SECONDS_PER_DAY + 6 * 3_600
                run.simulation_time = tick
                run.history_contract_version = 1
                run.history_coverage_from = 0
                run.history_coverage_through = tick
                run.history_coverage_through_sequence = run.events.aggregate(
                    value=Max("sequence"))["value"] or 0
                run.save(update_fields=["simulation_time", "history_contract_version",
                                        "history_coverage_from", "history_coverage_through",
                                        "history_coverage_through_sequence"])
                task = StaffTask.objects.create(
                    run=run, code=f"failed-at-cutoff-{demand_present}",
                    template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
                    status=StaffTask.Status.CLAIMED, target=room, available_at=tick - 600,
                    expires_at=tick, owner=housekeeper,
                )
                activity = Activity.objects.create(
                    run=run, person=housekeeper, kind=ActivityKindName.STAFF_WORK.value,
                    activity_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
                    status=Activity.Status.FAILED, origin=housekeeper.location, target=room,
                    route=[], route_index=0, stage=ActivityStageName.TRAVEL.value, created_sequence=1,
                    started_at=tick - 300, due_at=tick, duration_seconds=600,
                    remaining_seconds=0, open_token=None, staff_task=task,
                )
                failure = WorldEvent.objects.create(
                    run=run, person=housekeeper, activity_pk=activity.pk,
                    sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
                    simulation_time=tick, kind=ActivityEventName.FAILED.value,
                    actors=[housekeeper.code], location=room,
                    payload={"activity_id": str(activity.pk),
                             "reason_code": ActivityFailureReason.PHYSICAL_DOOR_LOCKED.value},
                )
                WorldEvent.objects.create(
                    run=run, sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
                    simulation_time=tick, kind="housekeeping_demand_generation_due",
                )

                _ensure_housekeeping_work(run)

                task.refresh_from_db()
                activity.refresh_from_db()
                self.assertEqual(task.status, StaffTask.Status.EXPIRED)
                self.assertIsNone(task.owner_id)
                self.assertEqual(activity.status, Activity.Status.FAILED)
                missed = run.events.get(kind="housekeeping_clean_missed",
                                        payload__task_id=task.code, simulation_time=tick)
                self.assertEqual(missed.actors, [housekeeper.code])
                self.assertEqual(missed.causal_event_sequence, failure.sequence)
                self.assertEqual(missed.payload["failure_event_sequence"], failure.sequence)
                self.assertEqual(missed.payload["failure_reason_code"],
                                 ActivityFailureReason.PHYSICAL_DOOR_LOCKED.value)
                if demand_present:
                    replacement = run.staff_tasks.get(target=room, status=StaffTask.Status.AVAILABLE)
                    self.assertEqual(missed.payload["reason"], "daily_demand_replaced")
                    self.assertEqual(missed.payload["replacement_task_id"], replacement.code)
                    self.assertEqual(replacement.causal_event.causal_event_sequence, missed.sequence)
                else:
                    self.assertEqual(missed.payload["reason"], "physical_door_locked_no_demand")
                    self.assertFalse(run.staff_tasks.filter(target=room).exclude(pk=task.pk).exists())


    def test_unsupported_cleaning_failure_cause_does_not_release_claim(self):
        run = create_run(person_count=12, seed=20261238, provider="scripted")
        room = run.people.filter(role=Person.Role.GUEST,
                                 location__party_code__gt="").order_by("code").first().location
        housekeeper = run.people.get(job_code=StaffJobName.HOUSEKEEPER.value)
        at = SECONDS_PER_DAY + 7 * 3_600
        run.simulation_time = at
        run.save(update_fields=["simulation_time"])
        task = StaffTask.objects.create(
            run=run, code="unsupported-cleaning-failure",
            template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status=StaffTask.Status.CLAIMED, target=room, available_at=at - 600,
            expires_at=at + 3_600, owner=housekeeper,
        )
        activity = Activity.objects.create(
            run=run, person=housekeeper, kind=ActivityKindName.STAFF_WORK.value,
            activity_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status=Activity.Status.FAILED, origin=housekeeper.location, target=room,
            route=[], route_index=0, stage=ActivityStageName.TRAVEL.value, created_sequence=1,
            started_at=at - 300, due_at=at, duration_seconds=600,
            remaining_seconds=0, open_token=None, staff_task=task,
        )
        failure = WorldEvent.objects.create(
            run=run, person=housekeeper, activity_pk=activity.pk,
            sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
            simulation_time=at - 1, kind=ActivityEventName.FAILED.value,
            actors=[housekeeper.code], location=room,
            payload={"activity_id": str(activity.pk),
                     "reason_code": ActivityFailureReason.OFFERING_UNAVAILABLE.value},
        )

        _ensure_housekeeping_work(run)

        task.refresh_from_db()
        activity.refresh_from_db()
        self.assertEqual(task.status, StaffTask.Status.CLAIMED)
        self.assertEqual(task.owner_id, housekeeper.pk)
        self.assertEqual(activity.status, Activity.Status.FAILED)
        self.assertFalse(run.events.filter(
            kind=StaffWorkEventName.AVAILABLE.value, payload__task_id=task.code,
        ).exists())
        persisted_failure = run.events.get(pk=failure.pk)
        self.assertEqual(persisted_failure.actors, [housekeeper.code])
        self.assertEqual(persisted_failure.payload["reason_code"],
                         ActivityFailureReason.OFFERING_UNAVAILABLE.value)


    def test_housekeeping_replacement_cancels_pending_offer_and_room_visit(self):
        run = create_run(person_count=20, seed=202612311, provider="scripted")
        tick = SECONDS_PER_DAY + 6 * 3_600
        guest_party_codes = run.people.filter(role=Person.Role.GUEST).order_by(
            "party_code").values_list("party_code", flat=True).distinct()
        occupied_rooms = list(run.locations.filter(
            code__startswith="room-", party_code__in=guest_party_codes,
        ).order_by("code")[:2])
        self.assertEqual(len(occupied_rooms), 2)
        guests = [run.people.filter(role=Person.Role.GUEST, party_code=room.party_code).order_by("code").first()
                  for room in occupied_rooms]
        for guest, room in zip(guests, occupied_rooms):
            guest.location = room
            guest.save(update_fields=["location"])

        def emit_tick(at):
            run.simulation_time = at
            run.history_coverage_through = at
            run.history_coverage_through_sequence = run.events.aggregate(value=Max("sequence"))["value"] or 0
            run.save(update_fields=["simulation_time", "history_coverage_through",
                                    "history_coverage_through_sequence"])
            WorldEvent.objects.create(
                run=run, sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
                simulation_time=at, kind="housekeeping_demand_generation_due",
            )

        emit_tick(tick)
        first, _ = _ensure_housekeeping_work(run)
        target_task = next(task for task in first if task.target_id == occupied_rooms[0].pk)
        offered_task = next(task for task in first if task.target_id == occupied_rooms[1].pk)
        housekeeper = run.people.get(job_code=StaffJobName.HOUSEKEEPER.value)
        manager = housekeeper.supervisor
        guest = guests[0]
        review_boundary = freeze_legacy_decisions(run, person_codes=[manager.code])
        review_decision = review_boundary.decisions.get(person=manager)
        offer = StaffWorkOffer.objects.create(
            run=run, code=f"category-offer:{offered_task.code}",
            template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            offered_by=manager, offered_to=housekeeper,
            candidate_task_codes=[offered_task.code], created_at=tick, expires_at=tick + 600,
            status=StaffWorkOfferStatusName.PENDING.value, active_key=f"pending:{offered_task.code}",
        )
        offered_task.status = StaffTask.Status.OFFERED
        offered_task.offered_by = manager
        offered_task.offered_to = housekeeper
        offered_task.offer_expires_at = tick + 600
        offered_task.review_at = tick + 60
        offered_task.review_decision = review_decision
        offered_task.save(update_fields=["status", "offered_by", "offered_to", "offer_expires_at",
                                         "review_at", "review_decision"])
        target_task.status = StaffTask.Status.CLAIMED
        target_task.owner = housekeeper
        target_task.save(update_fields=["status", "owner"])
        activity = Activity.objects.create(
            run=run, person=housekeeper, kind=ActivityKindName.STAFF_WORK.value,
            activity_code=target_task.template_code, status=Activity.Status.WAITING_ACCESS,
            origin=housekeeper.location, target=target_task.target, route=[], route_index=0,
            stage=ActivityStageName.ACCESS_CHECK.value, created_sequence=1,
            started_at=tick, due_at=tick + 600, duration_seconds=600,
            remaining_seconds=600, open_token=housekeeper.code, staff_task=target_task,
        )
        arrival = WorldEvent.objects.create(
            run=run, sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
            simulation_time=tick, kind=RoomVisitEventName.ARRIVED.value,
            actors=[housekeeper.code], location=target_task.target,
            payload={"activity_id": str(activity.pk), "task_id": target_task.code},
        )
        visit = create_room_visit_request(
            run=run, requester=housekeeper, task=target_task, activity=activity,
            requested_at=tick, arrival_event=arrival,
        )
        response = visit.responses.get(person=guest)

        replacement_tick = tick + SECONDS_PER_DAY
        emit_tick(replacement_tick)
        _ensure_housekeeping_work(run)

        target_task.refresh_from_db()
        offered_task.refresh_from_db()
        offer.refresh_from_db()
        visit.refresh_from_db()
        response.refresh_from_db()
        activity.refresh_from_db()
        self.assertEqual(target_task.status, StaffTask.Status.EXPIRED)
        self.assertIsNone(target_task.owner_id)
        self.assertEqual(offered_task.status, StaffTask.Status.EXPIRED)
        self.assertIsNone(offered_task.offered_by_id)
        self.assertIsNone(offered_task.offered_to_id)
        self.assertIsNone(offered_task.offer_expires_at)
        self.assertIsNone(offered_task.review_at)
        self.assertIsNone(offered_task.review_decision_id)
        self.assertEqual(offer.status, StaffWorkOfferStatusName.EXPIRED.value)
        self.assertIsNone(offer.active_key)
        self.assertEqual(visit.status, RoomVisitRequest.Status.CANCELLED)
        self.assertIsNone(visit.active_task_id)
        self.assertEqual(response.status, RoomVisitResponse.Status.IGNORED)
        self.assertEqual(response.responded_at, replacement_tick)
        self.assertEqual(activity.status, Activity.Status.CANCELLED)
        self.assertIsNone(activity.open_token)

        missed = run.events.get(kind="housekeeping_clean_missed",
                                payload__task_id=target_task.code)
        self.assertEqual(missed.actors, [housekeeper.code])
        self.assertEqual(missed.payload, {
            "task_id": target_task.code,
            "replacement_task_id": f"guest_room_cleaning:{target_task.target.code}:{replacement_tick:010d}",
            "reason": "daily_demand_replaced",
        })
        cancelled = run.events.get(activity_pk=activity.pk, kind=ActivityEventName.CANCELLED.value)
        self.assertEqual(cancelled.causal_event_sequence, missed.sequence)
        self.assertEqual(cancelled.payload, {
            "activity_id": str(activity.pk), "reason": "housekeeping_task_replaced",
        })
        replacement = run.staff_tasks.get(
            run=run, target=target_task.target,
            code=f"guest_room_cleaning:{target_task.target.code}:{replacement_tick:010d}",
        )
        available = replacement.causal_event
        self.assertEqual(available.payload, {
            "task_id": replacement.code,
            "task_code": StaffWorkName.GUEST_ROOM_CLEANING.value,
            "available_at": replacement_tick,
        })
        self.assertEqual(available.causal_event_sequence, missed.sequence)
        self.assertLess(missed.sequence, cancelled.sequence)
        self.assertLess(cancelled.sequence, available.sequence)
        self.assertEqual(available.actors, sorted(set(available.actors)))
        housekeeping_codes = set(run.people.filter(
            role=Person.Role.STAFF, job_code=StaffJobName.HOUSEKEEPER.value,
        ).values_list("code", flat=True))
        direct_supervisor_codes = set(run.people.filter(
            code__in=housekeeping_codes, supervisor__isnull=False,
        ).values_list("supervisor__code", flat=True))
        self.assertLessEqual(set(available.actors), housekeeping_codes | direct_supervisor_codes)
        self.assertNotIn(guest.code, available.actors)

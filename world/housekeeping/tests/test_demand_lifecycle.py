from django.db.models import Max
from django.test import TestCase

from world.codex import (
    ActivityEventName, ActivityKindName, ActivityStageName, DecisionPacket,
    PersonHistoryEventName, RoomVisitEventName, StaffJobName, StaffScheduleName,
    StaffWorkActionName,
    StaffWorkCommitmentName, StaffWorkName, StaffWorkOfferStatusName,
    StaffWorkOption,
)
from world.models import (
    Activity, Location, Person, RoomVisitRequest, RoomVisitResponse, StaffTask,
    StaffWorkOffer, WorldEvent,
)
from world.scenario import create_storm_hotel_run
from world.scenario_contract import SECONDS_PER_DAY
from world.services import (
    _adjacency, _ensure_housekeeping_work, _select_room_cleaning_task,
    create_room_visit_request,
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


    def test_housekeeping_round_creates_one_deterministic_task_per_guest_room(self):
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

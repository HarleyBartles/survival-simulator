"""Daily guest-room housekeeping demand persistence, owned by the caller's Run transaction."""

from django.db.models import Max, Q

from world.codex import (ActivityEventName, ActivityName, PersonHistoryEventName,
                         StaffDutyStateName, StaffJobName, StaffWorkEventName,
                         StaffWorkName, StaffWorkOfferStatusName,
                         activity_is_interruptible, staff_duty_context)
from world.models import (Activity, Location, Person, RoomVisitRequest,
                          RoomVisitResponse, StaffTask, StaffWorkOffer, WorldEvent)
from world.run_schedule import run_schedule_for
from world.scenario_contract import LIVE_START


def ensure_housekeeping_work(run, *, next_event_sequence, open_activity_statuses):
    """Generate daily room obligations once from persisted occupancy and covered use."""
    from world.codex import HousekeepingDemandEventName
    now = run.simulation_time
    if (now % 86_400 != 21_600 or not run.events.filter(
            simulation_time=now, kind=HousekeepingDemandEventName.GENERATION_DUE.value).exists()):
        return [], set()
    same_tick_use_sequence = run.events.filter(
        simulation_time=now,
        kind__in=(PersonHistoryEventName.INITIALIZED.value, PersonHistoryEventName.ARRIVED.value),
        person__role=Person.Role.GUEST, location__party_code__gt="",
    ).aggregate(value=Max("sequence"))["value"] or 0
    history_complete = (run.history_contract_version == 1
                        and run.history_coverage_from is not None
                        and run.history_coverage_from <= LIVE_START
                        and run.history_coverage_through is not None
                        and run.history_coverage_through >= now
                        and run.history_coverage_through_sequence is not None
                        and run.history_coverage_through_sequence >= same_tick_use_sequence)
    created, actors = [], set()
    for room in Location.objects.filter(run=run).exclude(party_code="").order_by("code"):
        occupied = Person.objects.filter(run=run, role=Person.Role.GUEST, location=room).exists()
        last_clean = run.events.filter(kind=StaffWorkEventName.COMPLETED.value,
                                       location=room).order_by("-simulation_time", "-sequence").first()
        used = False
        if not occupied and history_complete:
            uses = run.events.filter(kind__in=(PersonHistoryEventName.INITIALIZED.value,
                                               PersonHistoryEventName.ARRIVED.value),
                                     person__role=Person.Role.GUEST, location=room)
            if last_clean:
                uses = uses.filter(Q(simulation_time__gt=last_clean.simulation_time)
                                   | Q(simulation_time=last_clean.simulation_time,
                                       sequence__gt=last_clean.sequence))
            used = uses.exists()
        if not occupied and not used:
            continue
        code = f"guest_room_cleaning:{room.code}:{now:010d}"
        if StaffTask.objects.filter(run=run, code=code).exists():
            continue
        old_tasks = list(StaffTask.objects.select_for_update().filter(
            run=run, target=room, template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
        ).filter(Q(status__in=(StaffTask.Status.SCHEDULED, StaffTask.Status.AVAILABLE,
                               StaffTask.Status.OFFERED, StaffTask.Status.CLAIMED, StaffTask.Status.PAUSED))
                 | Q(status=StaffTask.Status.EXPIRED, expires_at=now)).select_related("owner"))
        causal = None
        for old in old_tasks:
            causal = WorldEvent.objects.create(
                run=run, sequence=next_event_sequence(run), simulation_time=now,
                kind=HousekeepingDemandEventName.MISSED.value,
                actors=[old.owner.code] if old.owner_id else [], location=room,
                payload={"task_id": old.code, "replacement_task_id": code,
                         "reason": "daily_demand_replaced"},
            )
            StaffWorkOffer.objects.filter(run=run, status=StaffWorkOfferStatusName.PENDING.value,
                                          candidate_task_codes__contains=[old.code]).update(
                status=StaffWorkOfferStatusName.EXPIRED.value, active_key=None)
            for visit in RoomVisitRequest.objects.select_for_update().filter(
                    task=old, status=RoomVisitRequest.Status.PENDING):
                visit.status = RoomVisitRequest.Status.CANCELLED
                visit.active_task = None
                visit.save(update_fields=["status", "active_task"])
                visit.responses.filter(status=RoomVisitResponse.Status.PENDING).update(
                    status=RoomVisitResponse.Status.IGNORED, responded_at=now)
            for activity in Activity.objects.select_for_update().filter(
                    staff_task=old, status__in=open_activity_statuses):
                activity.status = Activity.Status.CANCELLED
                activity.open_token = None
                activity.save(update_fields=["status", "open_token"])
                WorldEvent.objects.create(
                    run=run, person=activity.person, activity_pk=activity.pk,
                    sequence=next_event_sequence(run), simulation_time=now,
                    kind=ActivityEventName.CANCELLED.value, actors=[activity.person.code], location=room,
                    causal_event_sequence=causal.sequence,
                    payload={"activity_id": str(activity.pk), "reason": "housekeeping_task_replaced"},
                )
            old.status = StaffTask.Status.EXPIRED
            old.owner = old.offered_by = old.offered_to = None
            old.offer_expires_at = old.review_at = None
            old.review_decision = None
            old.save(update_fields=["status", "owner", "offered_by", "offered_to",
                                    "offer_expires_at", "review_at", "review_decision"])
        break_windows = run_schedule_for(run).staff_breaks
        eligible_staff = []
        for candidate in Person.objects.filter(
                run=run, role=Person.Role.STAFF, job_code=StaffJobName.HOUSEKEEPER.value,
        ).select_related("supervisor").order_by("code"):
            if (not candidate.staff_schedule_code
                    or staff_duty_context(candidate.staff_schedule_code, now, break_windows)[1]
                    != StaffDutyStateName.ON_SHIFT):
                continue
            activities = Activity.objects.filter(
                run=run, person=candidate, status__in=open_activity_statuses,
            ).only("activity_code", "status", "wait_reason")
            if any(activity.activity_code == ActivityName.SLEEP.value
                   or not activity_is_interruptible(activity.activity_code, activity.status,
                                                    activity.wait_reason)
                   for activity in activities):
                continue
            eligible_staff.append(candidate)
        task_actors = {person.code for person in eligible_staff}
        task_actors.update(person.supervisor.code for person in eligible_staff if person.supervisor_id)
        event = WorldEvent.objects.create(
            run=run, sequence=next_event_sequence(run), simulation_time=now,
            kind=StaffWorkEventName.AVAILABLE.value,
            actors=sorted(task_actors),
            location=room, causal_event_sequence=causal.sequence if causal else None,
            payload={"task_id": code, "task_code": StaffWorkName.GUEST_ROOM_CLEANING.value,
                     "available_at": now},
        )
        task = StaffTask.objects.create(
            run=run, code=code, template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status=StaffTask.Status.AVAILABLE, target=room, available_at=now,
            expires_at=now + 86_400, causal_event=event,
        )
        actors.update(event.actors)
        created.append(task)
    return created, actors

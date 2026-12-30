"""Role-aware staff recreation availability and interruption context."""

from world.codex import (
    ActivityInterruptionContext, ActivityName, ActivityStageName, ActivityStatusName,
    StaffDutyStateName, StaffJobName, staff_duty_context,
)
from world.knowledge import EvidencePredicate
from world.models import (
    Evidence, Person, V3CookReturnJourney, V3GuestCheckIn,
    V3HousekeepingObligation, V3HousekeepingVisit, V3RecreationEpisode,
    V3RestaurantOrder,
)
from world.scenarios.manifest import run_supports_first_hotel_staff_recreation
from world.v3.recreation_pressure import THRESHOLD, effective_recreation


ACTIVE_RECREATION_STATUSES = (
    V3RecreationEpisode.Status.TRAVELLING,
    V3RecreationEpisode.Status.WATCHING,
    V3RecreationEpisode.Status.READING,
)


def active_episode_for(staff: Person):
    return V3RecreationEpisode.objects.filter(
        run=staff.run, person=staff, status__in=ACTIVE_RECREATION_STATUSES,
    ).first()


def interruption_context(episode, at: int) -> ActivityInterruptionContext:
    stage = (ActivityStageName.TRAVEL
             if episode.status == V3RecreationEpisode.Status.TRAVELLING
             else ActivityStageName.SERVICE)
    deadline = episode.arrival_due_at if stage == ActivityStageName.TRAVEL else episode.activity_due_at
    return ActivityInterruptionContext(
        activity_id=f"v3-recreation:{episode.pk}",
        activity_code=ActivityName(episode.activity_code),
        status=ActivityStatusName.RUNNING,
        stage=stage,
        remaining_seconds=max(0, int(deadline or at) - at),
    )


def active_work_for(staff: Person) -> bool:
    run = staff.run
    job = StaffJobName(staff.job_code)
    if job == StaffJobName.COOK and (
        V3RestaurantOrder.objects.filter(
            run=run, cook=staff, status=V3RestaurantOrder.Status.PREPARING,
        ).exists()
        or V3CookReturnJourney.objects.filter(
            run=run, cook=staff, status=V3CookReturnJourney.Status.TRAVELLING,
        ).exists()
    ):
        return True
    if job == StaffJobName.RECEPTIONIST and V3GuestCheckIn.objects.filter(
        run=run, receptionist=staff,
        status__in=(V3GuestCheckIn.Status.TRAVELLING, V3GuestCheckIn.Status.SERVICING),
    ).exists():
        return True
    if job == StaffJobName.HOUSEKEEPER and V3HousekeepingVisit.objects.filter(
        run=run, housekeeper=staff,
        status__in=(V3HousekeepingVisit.Status.TRAVELLING,
                    V3HousekeepingVisit.Status.ACCESS_PENDING,
                    V3HousekeepingVisit.Status.ENTRY_PERMISSION_PENDING,
                    V3HousekeepingVisit.Status.CLEANING,
                    V3HousekeepingVisit.Status.EXITING,
                    V3HousekeepingVisit.Status.DND_EXITING),
    ).exists():
        return True
    return False


def staff_reading_places(run, staff: Person, at: int):
    """Return only this staff owner's known, accessible declared reading places."""
    if (staff.role != Person.Role.STAFF
            or not run_supports_first_hotel_staff_recreation(run)
            or effective_recreation(staff.recreation, staff.recreation_growth_remainder) < THRESHOLD):
        return []
    deferral = (staff.pressure_deferrals or {}).get("recreation", {})
    if deferral.get("review_at") is not None and int(deferral["review_at"]) > at:
        return []
    if active_episode_for(staff) is not None or active_work_for(staff):
        return []
    place_facts = {
        row.subject_code: row
        for row in Evidence.objects.filter(
            run=run, owner=staff,
            predicate=EvidencePredicate.READING_PLACE_OFFERED.value,
            learned_at__lte=at,
        ).select_related("event")
        if row.value == {"activity_code": "read", "place_code": row.subject_code}
    }
    places = {place.code: place for place in run.locations.filter(
        code__in=place_facts,
    ).order_by("code") if "read" in place.activities
        and staff.role in place.known_to_roles
        and (not place.access_roles or staff.role in place.access_roles)
        and place.code in {"staffroom", "lobby", "lounge"}}
    _, duty, _ = staff_duty_context(staff.staff_schedule_code, at)
    job = StaffJobName(staff.job_code)
    kitchen_demand_due = V3RestaurantOrder.objects.filter(
        run=run, status=V3RestaurantOrder.Status.SEATED,
        person__location__code="restaurant",
    ).exists()
    if duty == StaffDutyStateName.OFF_SHIFT:
        allowed = set(places)
    elif duty == StaffDutyStateName.BREAK_AVAILABLE:
        allowed = {"staffroom"} & set(places)
    elif job == StaffJobName.HOUSEKEEPER:
        due = V3HousekeepingVisit.objects.filter(
            run=run, housekeeper=staff,
            status__in=(V3HousekeepingVisit.Status.TRAVELLING,
                        V3HousekeepingVisit.Status.ACCESS_PENDING,
                        V3HousekeepingVisit.Status.ENTRY_PERMISSION_PENDING,
                        V3HousekeepingVisit.Status.CLEANING,
                        V3HousekeepingVisit.Status.EXITING,
                        V3HousekeepingVisit.Status.DND_EXITING),
        ).exists()
        has_obligation = V3HousekeepingObligation.objects.filter(
            run=run, owner=staff,
            status=V3HousekeepingObligation.Status.AVAILABLE, due_at__lte=at,
        ).exists()
        allowed = {"staffroom"} & set(places) if not due and not has_obligation else set()
    elif job == StaffJobName.RECEPTIONIST:
        due = V3GuestCheckIn.objects.filter(
            run=run, status=V3GuestCheckIn.Status.WAITING,
        ).exists()
        allowed = ({"lobby"} & set(places)
                   if staff.location.code == "lobby" and not due else set())
    elif job == StaffJobName.COOK:
        allowed = ({"staffroom"} & set(places)
                   if duty == StaffDutyStateName.ON_SHIFT and not kitchen_demand_due
                   else set())
    else:
        allowed = set()
    return [(places[code], place_facts[code]) for code in sorted(allowed)]


def interrupt_staff_recreation_for_work(run, person, choice, *, task_code: str, task_id: str):
    """End one staff recreation episode only after the task acceptance is valid."""
    if person.role != Person.Role.STAFF:
        return None
    episode = V3RecreationEpisode.objects.select_for_update().filter(
        run=run, person=person, status__in=ACTIVE_RECREATION_STATUSES,
    ).first()
    if episode is None:
        return None
    episode.status = V3RecreationEpisode.Status.INTERRUPTED
    episode.active_person = None
    episode.save(update_fields=["status", "active_person"])
    from world.v3.events import append_event

    append_event(
        run, "v3.staff.recreation_interrupted", at=run.simulation_time,
        person_id=person.pk, actors=(person.code,), location_id=person.location_id,
        payload={"episode_id": episode.pk, "choice_request_id": choice.pk,
                 "activity_code": episode.activity_code,
                 "reason": "accepted_demand_work", "task_code": task_code,
                 "task_id": task_id},
    )
    return episode

"""Housekeeper task selection within the caller's Run transaction."""

from world.codex import (
    STAFF_WORK_DEFINITIONS,
    StaffWorkCommitmentName,
    StaffWorkName,
)
from world.models import Person, StaffTask, StaffTaskResponse


def select_room_cleaning_task(
    run,
    person,
    candidate_codes,
    graph,
    commitment,
    *,
    route_between,
    staff_work_fits_task_window,
    schedule_for,
):
    """Select the highest-priority eligible cleaning task without claiming it."""
    definition = STAFF_WORK_DEFINITIONS[StaffWorkName.GUEST_ROOM_CLEANING]
    if StaffTask.objects.filter(owner=person).exists():
        return None, None
    if not 21_600 <= run.simulation_time % 86_400 < 64_800:
        return None, None
    candidates = list(
        StaffTask.objects.select_for_update().filter(
            run=run,
            code__in=candidate_codes,
            template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status=StaffTask.Status.AVAILABLE,
            owner__isnull=True,
            available_at__lte=run.simulation_time,
            expires_at__gt=run.simulation_time,
        )
        .select_related("target")
        .order_by("target__code", "code")
    )

    def priority(task):
        completed = (
            StaffTask.objects.filter(
                run=run,
                target=task.target,
                template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
                status=StaffTask.Status.COMPLETE,
            )
            .order_by("-completed_at")
            .first()
        )
        overdue = completed is None or completed.completed_at < task.available_at - 86_400
        return (0 if overdue else 1, task.target.code, task.code)

    candidates.sort(key=priority)
    for task in candidates:
        if (
            person.job_code not in {job.value for job in definition.eligible_jobs}
            or task.target.code not in person.known_location_codes
            or Person.Role.STAFF
            not in (task.target.access_roles or [Person.Role.GUEST, Person.Role.STAFF])
            or StaffTaskResponse.objects.filter(
                task=task,
                person=person,
                deferred_until__gt=run.simulation_time,
            ).exists()
        ):
            continue
        route = route_between(graph, person.location.code, task.target.code)
        if route is None:
            continue
        if commitment == StaffWorkCommitmentName.VOLUNTARY:
            if not definition.allow_off_shift_volunteer:
                continue
        if not staff_work_fits_task_window(
            person.staff_schedule_code,
            run.simulation_time,
            sum(leg["seconds"] for leg in route),
            run.guest_room_cleaning_seconds,
            StaffWorkName.GUEST_ROOM_CLEANING,
            schedule_for(run).staff_breaks,
        ):
            continue
        return task, route
    return None, None

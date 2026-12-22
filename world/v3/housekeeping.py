"""Durable room demand selection for v3 housekeeping."""

from heapq import heappop, heappush

from django.db import transaction

from world.codex import STAFF_SCHEDULE_DEFINITIONS, StaffJobName, StaffScheduleName
from world.models import Person, Run, V3HousekeepingObligation


class HousekeepingRuleError(ValueError):
    pass


def housekeeper_is_available(schedule_code: str, at: int) -> bool:
    schedule = STAFF_SCHEDULE_DEFINITIONS[StaffScheduleName(schedule_code)]
    if schedule.job_code != StaffJobName.HOUSEKEEPER:
        return False
    second = at % 86_400
    on_shift = (6 * 3600 <= second < 18 * 3600 if schedule.shift.value == "day"
                else second >= 18 * 3600 or second < 6 * 3600)
    return on_shift and not (schedule.break_start_seconds <= second < schedule.break_end_seconds)


def select_room_obligation(run_id: int, housekeeper_id: int, at: int) -> V3HousekeepingObligation:
    """Choose most overdue accessible empty room, then nearest, then room code."""
    run = Run.objects.get(pk=run_id)
    if run.execution_version != Run.ExecutionVersion.V3:
        raise HousekeepingRuleError("housekeeping v3 rules require a v3 Run")
    housekeeper = Person.objects.select_related("location").filter(
        pk=housekeeper_id, run=run, role=Person.Role.STAFF,
        job_code=StaffJobName.HOUSEKEEPER.value,
    ).first()
    if housekeeper is None or not housekeeper_is_available(housekeeper.staff_schedule_code, at):
        raise HousekeepingRuleError("an on-duty housekeeper is required")
    occupied_room_ids = Person.objects.filter(run=run).values_list("location_id", flat=True)
    candidates = list(V3HousekeepingObligation.objects.filter(
        run=run, status=V3HousekeepingObligation.Status.AVAILABLE,
        due_at__lte=at,
    ).exclude(room_id__in=occupied_room_ids).select_related("room").order_by("due_at", "room__code"))
    if not candidates:
        raise HousekeepingRuleError("there is no due unoccupied guest room")
    distances = _reachable_distances(run, housekeeper.location_id)
    reachable = [task for task in candidates if task.room_id in distances]
    if not reachable:
        raise HousekeepingRuleError("no due room is reachable by this housekeeper")
    return min(reachable, key=lambda task: (task.due_at, distances[task.room_id], task.room.code))


@transaction.atomic
def claim_room_obligation(run_id: int, housekeeper_id: int, at: int) -> V3HousekeepingObligation:
    """Durably claim the highest-priority room obligation after work selection."""
    run = Run.objects.select_for_update().get(pk=run_id)
    if at < run.simulation_time:
        raise HousekeepingRuleError("claim time cannot precede the Run clock")
    task = select_room_obligation(run.pk, housekeeper_id, at)
    task = V3HousekeepingObligation.objects.select_for_update().get(pk=task.pk)
    if task.status != V3HousekeepingObligation.Status.AVAILABLE:
        raise HousekeepingRuleError("room obligation was claimed by another worker")
    task.status = V3HousekeepingObligation.Status.CLAIMED
    task.owner_id = housekeeper_id
    task.claimed_at = at
    task.save(update_fields=["status", "owner", "claimed_at"])
    return task


def _reachable_distances(run: Run, origin_id: int) -> dict[int, int]:
    graph = {}
    for start_id, end_id, seconds in run.connections.filter(is_locked=False).values_list(
            "origin_id", "destination_id", "travel_seconds"):
        graph.setdefault(start_id, []).append((end_id, seconds))
    distances = {origin_id: 0}
    frontier = [(0, origin_id)]
    while frontier:
        distance, location_id = heappop(frontier)
        if distance != distances[location_id]:
            continue
        for destination_id, seconds in graph.get(location_id, ()):
            candidate = distance + seconds
            if candidate < distances.get(destination_id, float("inf")):
                distances[destination_id] = candidate
                heappush(frontier, (candidate, destination_id))
    return distances

"""Housekeeping activity mechanics within the Run-owned SimPy environment."""

from collections.abc import Callable, MutableMapping
from dataclasses import dataclass
from typing import Any, Generator

import simpy

from world.codex import (
    ActivityStageName,
    ActivityStatusName,
    RoomVisitEventName,
    StaffWorkEventName,
    StaffWorkName,
    StaffWorkStatusName,
)


RuntimeRecord = MutableMapping[str, Any]


@dataclass(frozen=True)
class HousekeepingActivityBindings:
    """Explicit shared-engine state and callbacks used by one cleaning process."""

    environment: simpy.Environment
    events: list[dict[str, Any]]
    record_activity_change: Callable[..., None]
    queue_person_location: Callable[..., None]
    completed_activities: list[RuntimeRecord]


class HousekeepingActivityRuntime:
    """Run room-arrival and timed-cleaning mechanics in the shared Run environment."""

    def __init__(self, bindings: HousekeepingActivityBindings):
        self.bindings = bindings

    @staticmethod
    def stage_after_arrival(task: RuntimeRecord | None, target: RuntimeRecord) -> str:
        if (task is not None
                and task.get("template_code") == StaffWorkName.GUEST_ROOM_CLEANING.value
                and target.get("party_code")):
            return ActivityStageName.ACCESS_CHECK.value
        return ActivityStageName.SERVICE.value

    def record_room_visit_arrival(
        self,
        person: RuntimeRecord,
        activity: RuntimeRecord,
        task: RuntimeRecord | None,
    ) -> bool:
        if (task is None
                or task.get("template_code") != StaffWorkName.GUEST_ROOM_CLEANING.value
                or activity.get("stage") != ActivityStageName.ACCESS_CHECK.value):
            return False
        self.bindings.record_activity_change(
            activity, status=ActivityStatusName.WAITING_ACCESS.value,
        )
        activity["remaining_seconds"] = activity["duration_seconds"]
        self.bindings.events.append({
            "kind": RoomVisitEventName.ARRIVED.value,
            "time": self.bindings.environment.now,
            "person_id": person["id"],
            "activity_id": activity["id"],
            "task_id": task["id"],
            "location_id": activity["target_location_id"],
        })
        return True

    def run_cleaning_service(
        self,
        person: RuntimeRecord,
        activity: RuntimeRecord,
        task: RuntimeRecord,
        completion_outcome: str,
        *,
        process_current_deadlines: bool,
    ) -> Generator[simpy.Event, Any, None]:
        """Yield the cleaning timer and project its existing terminal outcome."""
        environment = self.bindings.environment
        record_activity_change = self.bindings.record_activity_change
        record_activity_change(activity, status=ActivityStatusName.RUNNING.value)
        record_activity_change(activity, wait_reason="")

        remaining = activity.get("remaining_seconds")
        duration = (remaining if remaining is not None
                    and (remaining > 0 or process_current_deadlines)
                    else activity["duration_seconds"])
        activity["remaining_seconds"] = duration
        activity["_stage_started_at"] = environment.now
        activity["_stage_due_at"] = environment.now + duration
        yield environment.timeout(duration)

        record_activity_change(activity, status=ActivityStatusName.COMPLETE.value)
        activity["remaining_seconds"] = 0
        activity["completed_at"] = environment.now
        activity["resource_requested_at"] = None
        record_activity_change(activity, wait_reason="")
        self.bindings.queue_person_location(
            person, activity["target_location_id"], activity,
        )
        self.bindings.completed_activities.append(activity)

        task["status"] = StaffWorkStatusName.COMPLETE.value
        task["owner_person_id"] = None
        task["completed_at"] = environment.now
        task["review_at"] = None
        task["review_decision_id"] = None
        event = {
            "kind": StaffWorkEventName.COMPLETED.value,
            "time": environment.now,
            "person_id": person["id"],
            "activity_id": activity["id"],
            "task_id": task["id"],
            "task_code": task["template_code"],
            "outcome": completion_outcome,
            "location_id": activity["target_location_id"],
        }
        if task.get("communication_intent") is not None:
            event["communication_intent"] = task["communication_intent"]
        self.bindings.events.append(event)

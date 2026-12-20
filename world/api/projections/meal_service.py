"""Run meal-service API projection and its read-only query ownership."""

from django.db.models import Count

from world.codex import ActivityName, MealPreparationStatusName, MealRequestStatusName


def _meal_service_projection(*, run, locations, occupants_by_location):
    order_counts = {
        row["status"]: row["count"]
        for row in run.meal_requests.values("status").annotate(count=Count("pk"))
    }
    active_request_statuses = (
        MealRequestStatusName.PENDING.value,
        MealRequestStatusName.PREPARING.value,
        MealRequestStatusName.READY.value,
    )
    seats_in_use = {
        row["service_location_id"]: row["count"]
        for row in run.meal_requests.filter(
            status__in=active_request_statuses,
        )
        .values("service_location_id")
        .annotate(count=Count("pk"))
    }
    active_preparations = list(
        run.meal_preparations.filter(
            status__in=(
                MealPreparationStatusName.PREPARING.value,
                MealPreparationStatusName.PAUSED.value,
            ),
        )
        .select_related(
            "request__service_location", "task", "slot__cook", "occupied_slot__cook"
        )
        .order_by("sequence")
    )
    preparation_counts = {
        row["status"]: row["count"]
        for row in run.meal_preparations.values("status").annotate(
            count=Count("pk"),
        )
    }
    return {
        "orders": {
            status.value: order_counts.get(status.value, 0)
            for status in MealRequestStatusName
        },
        "unresolved_orders": sum(
            order_counts.get(status, 0) for status in active_request_statuses
        ),
        "preparations": {
            status.value: preparation_counts.get(status.value, 0)
            for status in MealPreparationStatusName
        },
        "seats": [
            {
                "location_code": location.code,
                "location_name": location.name,
                "occupants": occupants_by_location.get(location.code, 0),
                "in_use": seats_in_use.get(location.pk, 0),
                "capacity": location.capacities.get(ActivityName.EAT.value, 0),
            }
            for location in locations
            if ActivityName.EAT.value in location.activities
        ],
        "active_preparations": [
            {
                "code": item.code,
                "status": item.status,
                "location": item.request.service_location.name,
                "task_status": item.task.status,
                "cook_name": (
                    item.occupied_slot.cook.name
                    if hasattr(item, "occupied_slot")
                    else None
                ),
                "cook_person_id": (
                    item.occupied_slot.cook.code
                    if hasattr(item, "occupied_slot")
                    else None
                ),
                "slot_number": (
                    item.occupied_slot.slot_number
                    if hasattr(item, "occupied_slot")
                    else None
                ),
                "remaining_seconds": item.remaining_seconds,
            }
            for item in active_preparations
        ],
    }

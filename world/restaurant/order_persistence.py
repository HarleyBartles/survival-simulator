"""Persist engine-assigned restaurant orders inside the caller-owned Run boundary."""

from django.db.models import Max

from world.codex import (ActivityEventName, ActivityName, MealRequestStatusName,
                         MealServiceEventName, MealWindowName)
from world.decision import DecisionError
from world.models import MealRequest, Person, RestaurantTable, RestaurantTableClaim


def persist_restaurant_order_events(
    *, run, result, event_rows, activities, people_by_code, locations_by_code,
    meal_occurrence_bounds,
):
    """Persist table-release and order state from one ordered engine result."""
    completed_meal_activity_ids = {
        item.get("activity_id") for item in result["events"]
        if item["kind"] == ActivityEventName.COMPLETED.value
        and activities.get(item.get("activity_id")) is not None
        and activities[item["activity_id"]].activity_code == ActivityName.EAT.value
    }
    if completed_meal_activity_ids:
        completed_requests = list(MealRequest.objects.select_for_update().filter(
            activity_id__in=completed_meal_activity_ids,
            status=MealRequestStatusName.READY.value,
            table_claim__isnull=False,
        ).select_related("table_claim"))
        completed_cohort_codes = {item.table_claim.cohort_code for item in completed_requests}
        for cohort_code in sorted(completed_cohort_codes):
            claims = list(RestaurantTableClaim.objects.select_for_update().filter(
                run=run, cohort_code=cohort_code, released_at__isnull=True,
            ))
            remaining = MealRequest.objects.filter(table_claim__in=claims).exclude(
                activity_id__in=completed_meal_activity_ids,
            ).exclude(status=MealRequestStatusName.SERVED.value).exists()
            if claims and not remaining:
                completed_event = next(item for item in result["events"]
                                       if item.get("activity_id") in completed_meal_activity_ids
                                       and item["kind"] == ActivityEventName.COMPLETED.value)
                for claim in claims:
                    claim.released_at = completed_event["time"]
                    claim.active_table_code = None
                    claim.save(update_fields=["released_at", "active_table_code"])

    meal_order_items = [item for item in result["events"]
                        if item["kind"] == MealServiceEventName.ORDER_PLACED.value]
    meal_events = {}
    if meal_order_items:
        meal_event_sequences = [event.sequence for event in event_rows
                                if event.kind == MealServiceEventName.ORDER_PLACED.value]
        meal_events = {str(event.payload["activity_id"]): event for event in run.events.filter(
            sequence__in=meal_event_sequences,
        )}
        next_request_sequence = (run.meal_requests.aggregate(value=Max("sequence"))["value"] or 0) + 1
        for item in meal_order_items:
            activity = activities[item["activity_id"]]
            person = people_by_code[item["person_id"]]
            service_location = locations_by_code[item["service_location_code"]]
            service_window = MealWindowName(item["service_window"])
            if (activity.run_id != run.pk or activity.person_id != person.pk
                    or service_location.run_id != run.pk
                    or activity.activity_code != ActivityName.EAT.value
                    or activity.target_id != service_location.pk
                    or activity.service_window_code != service_window.value
                    or person.location_id != service_location.pk
                    or (person.role == Person.Role.GUEST) != (service_window != MealWindowName.STAFF_BREAK)):
                raise DecisionError("invalid_meal_request", "Meal demand must match its accepted activity and owner")
            causal_event = meal_events.get(str(activity.pk))
            if causal_event is None:
                raise ValueError("A meal request must have its persisted service-entry event")
            occurrence_open_at, occurrence_close_at = meal_occurrence_bounds(
                run, item["seat_claimed_at"], service_window, person,
            )
            request, created_request = MealRequest.objects.get_or_create(
                activity=activity,
                defaults={
                    "run": run, "person": person,
                    "service_location": service_location,
                    "service_window": service_window.value,
                    "requested_at": item["seat_claimed_at"], "sequence": next_request_sequence,
                    "occurrence_open_at": occurrence_open_at,
                    "occurrence_close_at": occurrence_close_at,
                    "status": MealRequestStatusName.PENDING.value,
                    "causal_decision": activity.causal_decision,
                    "causal_event": causal_event,
                },
            )
            if created_request:
                next_request_sequence += 1
            elif (request.run_id != run.pk or request.person_id != person.pk
                  or request.service_location_id != service_location.pk
                  or request.service_window != service_window.value):
                raise DecisionError("meal_request_conflict",
                                    "A service-entry retry conflicts with its saved request")
            table_code = item.get("table_code")
            cohort_code = item.get("cohort_code")
            if table_code is not None:
                table = RestaurantTable.objects.select_for_update().filter(
                    run=run, code=table_code,
                ).first()
                if (table is None or table.seat_capacity < 1
                        or service_location.code != "restaurant"
                        or not isinstance(cohort_code, str) or not cohort_code):
                    raise DecisionError("invalid_restaurant_table_claim",
                                        "A restaurant order must identify a configured table and cohort")
                claim, _ = RestaurantTableClaim.objects.get_or_create(
                    run=run, cohort_code=cohort_code, table=table,
                    defaults={"table": table, "active_table_code": table.code,
                              "claimed_at": item["seat_claimed_at"]},
                )
                if (claim.table_id != table.pk or claim.active_table_code != table.code
                        or claim.released_at is not None
                        or claim.claimed_at != item["seat_claimed_at"]):
                    raise DecisionError("restaurant_table_claim_conflict",
                                        "The saved table cohort claim conflicts with the order")
                if request.table_claim_id not in (None, claim.pk):
                    raise DecisionError("restaurant_table_claim_conflict",
                                        "A meal request cannot change its table cohort claim")
                if request.table_claim_id is None:
                    request.table_claim = claim
                    request.save(update_fields=["table_claim"])
    return meal_order_items, meal_events

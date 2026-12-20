"""Persist restaurant service completion inside the caller-owned Run boundary."""

from django.db.models import Max

from world.codex import (ActivityEventName, ActivityName, MealPreparationStatusName,
                         MealRequestStatusName, MealServiceEventName)
from world.models import MealPreparation, MealRequest, RestaurantTableClaim, WorldEvent


def apply_meal_service_completions(run, result, activities, persisted_boundary_events):
    """Serve ready requests whose eating activity completed in this boundary."""
    for item in result["events"]:
        if item["kind"] == ActivityEventName.COMPLETED.value:
            activity = activities.get(item.get("activity_id"))
            if activity is not None and activity.activity_code == ActivityName.EAT.value:
                meal_request = MealRequest.objects.select_for_update().filter(activity=activity).first()
                if meal_request is not None and meal_request.status == MealRequestStatusName.READY.value:
                    meal_request.status = MealRequestStatusName.SERVED.value
                    meal_request.served_at = item["time"]
                    meal_request.save(update_fields=["status", "served_at"])
                    table_claim = meal_request.table_claim
                    if table_claim is not None:
                        cohort_claims = list(RestaurantTableClaim.objects.select_for_update().filter(
                            run=run, cohort_code=table_claim.cohort_code,
                            released_at__isnull=True,
                        ))
                        if (cohort_claims and not MealRequest.objects.filter(
                                table_claim__in=cohort_claims,
                        ).exclude(status=MealRequestStatusName.SERVED.value).exists()):
                            for cohort_claim in cohort_claims:
                                cohort_claim.released_at = item["time"]
                                cohort_claim.active_table_code = None
                                cohort_claim.save(update_fields=["released_at", "active_table_code"])
                    source = next((event for event in persisted_boundary_events.values()
                                   if event.kind == ActivityEventName.COMPLETED.value
                                   and str(event.payload.get("activity_id")) == str(activity.pk)), None)
                    if source is None:
                        raise ValueError("A served meal must link to its persisted eating completion")
                    preparation = MealPreparation.objects.filter(
                        request=meal_request, status=MealPreparationStatusName.COMPLETE.value,
                    ).order_by("-sequence").first()
                    served_event = WorldEvent.objects.create(
                        run=run,
                        sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
                        simulation_time=item["time"], kind=MealServiceEventName.SERVED.value,
                        actors=[meal_request.person.code], location=meal_request.service_location,
                        causal_event_sequence=source.sequence, causal_decision=activity.causal_decision,
                        payload={"request_id": meal_request.pk,
                                 "preparation_id": preparation.code if preparation else None,
                                 "cook_id": preparation.slot.cook.code if preparation else None,
                                 "preparation_seconds": preparation.duration_seconds
                                 if preparation else None},
                    )
                    persisted_boundary_events[served_event.sequence] = served_event

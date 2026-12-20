"""Persist Activity start and lifecycle events for an applied decision boundary."""

from django.db.models import Q

from world.codex import ActivityEventName, StaffWorkEventName
from world.models import Activity, WorldEvent


def record_boundary_activity_history(
        run, first_new_activity_sequence, next_event_sequence, activity_state_before,
        activity_history_causes, applied_decision_ids):
    """Record Activity events after choices are applied, inside the caller transaction."""
    for activity in run.activities.select_related("person").filter(
            created_sequence__gte=first_new_activity_sequence).order_by("created_sequence", "id"):
        WorldEvent.objects.create(
            run=run, person=activity.person, activity_pk=activity.pk,
            sequence=next_event_sequence, simulation_time=run.simulation_time,
            kind=ActivityEventName.STARTED.value, actors=[activity.person.code],
            location=activity.person.location, causal_decision=activity.causal_decision,
            payload={"activity_id": activity.pk, "to_status": activity.status,
                     "to_stage": activity.stage, "to_wait_reason": activity.wait_reason,
                     "activity_code": activity.activity_code, "activity_kind": activity.kind},
        )
        next_event_sequence += 1
    direct_offer_sequences = run.events.filter(
        kind=StaffWorkEventName.OFFER_CREATED.value,
        causal_decision_id__in=applied_decision_ids,
    ).values("sequence")
    directly_interrupted_activity_ids = set(run.events.filter(
        simulation_time=run.simulation_time,
        kind=ActivityEventName.INTERRUPTED.value,
        activity_pk__in=activity_state_before.keys(),
    ).filter(
        Q(causal_decision_id__in=applied_decision_ids)
        | Q(causal_event_sequence__in=direct_offer_sequences),
    ).values_list("activity_pk", flat=True))
    for activity in run.activities.select_related("person").filter(
            pk__in=activity_state_before.keys()).order_by("created_sequence", "id"):
        before = activity_state_before[activity.pk]
        after = {"status": activity.status, "stage": activity.stage,
                 "wait_reason": activity.wait_reason}
        if before == after:
            continue
        if (after["status"] == Activity.Status.INTERRUPTED
                and activity.pk in directly_interrupted_activity_ids):
            # Direct decision interruptions and source-linked offer wakes
            # persist their typed event at the point of the transition. Do
            # not emit the same transition again from this snapshot diff.
            continue
        if after["status"] == Activity.Status.COMPLETE:
            event_kind = ActivityEventName.COMPLETED.value
        elif after["status"] == Activity.Status.FAILED:
            event_kind = ActivityEventName.FAILED.value
        elif after["status"] == Activity.Status.CANCELLED:
            event_kind = ActivityEventName.CANCELLED.value
        elif after["status"] == Activity.Status.INTERRUPTED:
            event_kind = ActivityEventName.INTERRUPTED.value
        elif (before["status"] != Activity.Status.RUNNING
              and after["status"] == Activity.Status.RUNNING):
            event_kind = ActivityEventName.RESUMED.value
        else:
            event_kind = ActivityEventName.STATE_CHANGED.value
        history_cause = activity_history_causes.get(activity.pk)
        history_payload = {
            "activity_id": activity.pk,
            "from_status": before["status"], "to_status": after["status"],
            "from_stage": before["stage"], "to_stage": after["stage"],
            "from_wait_reason": before["wait_reason"],
            "to_wait_reason": after["wait_reason"],
            "activity_code": activity.activity_code, "activity_kind": activity.kind,
        }
        if history_cause is not None and history_cause[2]:
            history_payload["reason_code"] = history_cause[2]
        WorldEvent.objects.create(
            run=run, person=activity.person, activity_pk=activity.pk,
            sequence=next_event_sequence, simulation_time=run.simulation_time,
            kind=event_kind, actors=[activity.person.code], location=activity.person.location,
            causal_decision=(history_cause[0] if history_cause is not None
                             else activity.causal_decision),
            causal_event_sequence=(history_cause[1] if history_cause is not None else None),
            payload=history_payload,
        )
        next_event_sequence += 1
    return next_event_sequence

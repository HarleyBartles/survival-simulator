"""Persist owner-scoped evidence for terminal activity outcomes."""

from world.codex import ActivityEventName, ActivityKindName, MealServiceEventName, StaffWorkEventName
from world.knowledge import (
    ActivityExperienceOutcome, EvidenceKind, EvidencePredicate, EvidenceSubjectKind,
)


ACTIVITY_EXPERIENCE_OUTCOME_BY_EVENT = {
    ActivityEventName.COMPLETED.value: ActivityExperienceOutcome.COMPLETED,
    ActivityEventName.FAILED.value: ActivityExperienceOutcome.FAILED,
    ActivityEventName.INTERRUPTED.value: ActivityExperienceOutcome.INTERRUPTED,
    MealServiceEventName.SEAT_WAIT_EXPIRED.value: ActivityExperienceOutcome.INTERRUPTED,
    StaffWorkEventName.COMPLETED.value: ActivityExperienceOutcome.COMPLETED,
}


def record_activity_experiences(
    *, run, events, activities_by_id, people_by_id, evidence_model, outcome_by_event,
):
    """Append one owner-only, source-linked fact for each terminal activity event."""
    pending = {}
    for event in events:
        outcome = outcome_by_event[event.kind]
        activity_id = str(event.payload.get("activity_id", ""))
        activity = activities_by_id.get(activity_id)
        if activity is None:
            raise ValueError("A terminal activity event must reference a persisted activity")
        owner = people_by_id.get(activity.person_id)
        if owner is None or owner.run_id != run.pk or owner.code not in event.actors:
            raise ValueError("A terminal activity event must identify its activity owner")
        activity_code = (event.payload.get("activity_code") or event.payload.get("task_code")
                         or activity.activity_code
                         or (activity.staff_task.template_code if activity.staff_task_id else None)
                         or (activity.kind if activity.kind == ActivityKindName.RECEPTION_INQUIRY.value
                             else None))
        if not activity_code:
            raise ValueError("A terminal activity event must identify the activity its owner experienced")
        value = {
            "activity_code": activity_code,
            "outcome": outcome.value,
            "target_location_code": activity.target.code,
        }
        if event.payload.get("reason_code"):
            value["reason_code"] = event.payload["reason_code"]
        if event.kind == MealServiceEventName.SEAT_WAIT_EXPIRED.value:
            requested_at = event.payload.get("requested_at")
            if requested_at is None or requested_at > event.simulation_time:
                raise ValueError("A seat-wait expiry must record its request time")
            value["wait_duration_seconds"] = event.simulation_time - requested_at
            service_window_code = event.payload.get("service_window_code")
            if service_window_code:
                value["service_window_code"] = service_window_code
        identity = (event.pk, owner.pk, EvidenceSubjectKind.EVENT.value,
                    str(activity.pk), EvidencePredicate.ACTIVITY_OUTCOME.value)
        expected = {
            "run": run,
            "owner": owner,
            "subject_kind": EvidenceSubjectKind.EVENT.value,
            "subject_code": str(activity.pk),
            "predicate": EvidencePredicate.ACTIVITY_OUTCOME.value,
            "value": value,
            "kind": EvidenceKind.EXPERIENCED.value,
            "source": event.kind,
            "learned_at": event.simulation_time,
            "effective_at": event.simulation_time,
            "event": event,
        }
        prior = pending.get(identity)
        if prior is not None:
            if any(prior[field] != expected[field] for field in
                   ("value", "kind", "source", "learned_at", "effective_at")):
                raise ValueError("Conflicting experiences were derived from one source event")
            continue
        pending[identity] = expected

    if not pending:
        return
    existing_by_identity = {
        (item.event_id, item.owner_id, item.subject_kind, item.subject_code, item.predicate): item
        for item in evidence_model.objects.filter(event_id__in={key[0] for key in pending})
    }
    to_create = []
    for identity, expected in pending.items():
        existing = existing_by_identity.get(identity)
        if existing is None:
            to_create.append(evidence_model(**expected))
            continue
        if any(getattr(existing, field) != expected[field] for field in
               ("value", "kind", "source", "learned_at", "effective_at")):
            raise ValueError("Conflicting personal experience already exists for its source event")
    if to_create:
        evidence_model.objects.bulk_create(to_create)

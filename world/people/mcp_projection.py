"""Small local MCP person projections with bounded open activities."""

from world.activity_status import OPEN_ACTIVITY_STATUSES
from world.codex import INTENTION_DEFINITIONS, NEED_MODEL_FIELDS
from world.models import (
    Activity, Person, Run, V3ChoiceRequest, V3HousekeepingConsent,
    V3HousekeepingVisit, V3SleepEpisode,
)
from world.v3.choices import next_choice_available


def mcp_person_summary(run: Run, person_code: str) -> dict | None:
    person = run.people.select_related("location").filter(code=person_code).first()
    if person is None:
        return None
    activities = list(
        Activity.objects.filter(run=run, person=person, status__in=OPEN_ACTIVITY_STATUSES)
        .select_related("origin", "target")
        .order_by("-id")[:10]
    )
    choice = V3ChoiceRequest.objects.filter(
        run=run,
        person=person,
        source_revision=run.revision,
        status=V3ChoiceRequest.Status.FROZEN,
    ).first() if run.execution_version == Run.ExecutionVersion.V3 else None
    decisions = [] if choice is None else [{
        "id": option.get("id"),
        "kind": option.get("kind"),
        "label": option.get("label"),
        "reason": option.get("reason"),
    } for option in choice.packet.get("options", [])]
    sleep = V3SleepEpisode.objects.filter(
        run=run, person=person,
        status__in=(V3SleepEpisode.Status.TRAVELLING, V3SleepEpisode.Status.SLEEPING),
    ).order_by("-selected_at", "-pk").first()
    room_consent = V3HousekeepingConsent.objects.filter(
        occupant=person,
        visit__run=run,
        visit__status=V3HousekeepingVisit.Status.ACCESS_PENDING,
        status__in=(V3HousekeepingConsent.Status.PENDING,
                    V3HousekeepingConsent.Status.IGNORED),
    ).select_related("visit__obligation__room", "visit__housekeeper").order_by(
        "-visit_id",
    ).first()
    intention = person.intention or None
    definition = INTENTION_DEFINITIONS.get(intention) if intention else None
    result = {
        "run_id": run.pk,
        "revision": run.revision,
        "run_choice_boundary_available": next_choice_available(run),
        "id": person.code,
        "name": person.name,
        "role": person.role,
        "location": person.location.name,
        "conditions": person.conditions,
        "intention": intention,
        "intention_label": definition.label if definition else None,
        "needs": {
            pressure: float(getattr(person, field))
            for field, pressure in NEED_MODEL_FIELDS.items()
        },
        "activities": [{
            "id": activity.pk,
            "kind": activity.kind,
            "activity_code": activity.activity_code,
            "status": activity.status,
            "origin": activity.origin.name if activity.origin_id else None,
            "target": activity.target.name if activity.target_id else None,
            "stage": activity.stage,
            "started_at": activity.started_at,
            "due_at": activity.due_at,
        } for activity in reversed(activities)],
        "available_decisions": decisions,
        "decision_options_status": "frozen" if choice is not None else "none_frozen",
        "active_sleep": None if sleep is None else {
            "kind": sleep.kind,
            "status": sleep.status,
            "selected_at": sleep.selected_at,
            "wake_due_at": sleep.wake_due_at,
            "wake_at": sleep.wake_at,
            "wake_reason": sleep.wake_reason,
        },
    }
    if room_consent is not None:
        visit = room_consent.visit
        result["room_visit"] = {
            "visit_id": visit.pk,
            "person_id": person.pk,
            "role": "occupant",
            "room_id": visit.obligation.room.code,
            "room": visit.obligation.room.name,
            "status": visit.status,
            "response": room_consent.status,
            "requested_at": visit.arrived_at,
            "deadline_at": visit.access_deadline_at,
            "requester_name": visit.housekeeper.name,
        }
    return result

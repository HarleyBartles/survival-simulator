"""Person-detail API projections and their ORM query ownership."""

from django.db.models import Prefetch

from world.codex import (
    INTENTION_DEFINITIONS,
    NEED_MODEL_FIELDS,
)
from world.knowledge.projections import project_understanding
from world.history.person_history import PERSON_HISTORY_PREVIEW_LIMIT as PERSON_HISTORY_PREVIEW_LIMIT
from world.models import (
    Person, Run, StaffTask, V3ChoiceRequest, V3GuestRoomAssignment,
    V3MealServiceWait,
)
from world.people.knowledge_reads import (
    _current_evidence_for_people,
    _knowledge,
)
from world.people.history_projections import person_detail_history_fields
from world.people.room_visit_projection import active_room_visit_for_person
from world.reception.projections import guest_check_in_state_for_person
from world.people.staff_profile_projections import (
    _staff_profile_payload,
    _staff_schedule_projection,
)
from world.staff_work.projections import (
    _staff_task_payload,
    received_staff_work_offers_for_person,
)

def serialize_person(run, code, *, bounded_history=False):
    person = (
        run.people.select_related("location", "supervisor")
        .prefetch_related(
            Prefetch(
                "owned_staff_task",
                queryset=StaffTask.objects.select_related(
                    "target",
                    "meal_service_location",
                    "owner",
                    "offered_by",
                    "offered_to",
                ),
            ),
        )
        .filter(code=code)
        .first()
    )
    if person is None:
        return None
    evidence = _knowledge(person, run.simulation_time)
    understanding_evidence = _current_evidence_for_people(
        run, [person], run.simulation_time
    )[person.code]
    try:
        owned_task = _staff_task_payload(person.owned_staff_task)
    except StaffTask.DoesNotExist:
        owned_task = None
    received_offers = received_staff_work_offers_for_person(
        run, person, as_of=run.simulation_time
    )
    person_history_fields, history_projection = person_detail_history_fields(
        run,
        person,
        bounded_history=bounded_history,
    )
    result = {
        "id": person.code,
        "name": person.name,
        "role": person.role,
        "staff_profile": _staff_profile_payload(person),
        "staff_schedule": _staff_schedule_projection(person, run.simulation_time, run),
        "party_code": person.party_code,
        "age": person.age,
        "gender": person.gender,
        "conditions": person.conditions,
        "location": person.location.name,
        "guest_check_in": guest_check_in_state_for_person(run, person),
        **person_history_fields,
        "intention": person.intention or None,
        "intention_label": (
            INTENTION_DEFINITIONS[person.intention].label if person.intention else None
        ),
        "staff_task": owned_task,
        "staff_task_offers": received_offers,
        "pressure_deferrals": person.pressure_deferrals,
        "available_decisions": _available_decisions_for_person(run, person),
        "needs": {
            pressure: float(getattr(person, field))
            for field, pressure in NEED_MODEL_FIELDS.items()
        },
        **_v3_sleep_projection(run, person),
        "traits": person.traits,
        "known_evidence": [item.model_dump(mode="json") for item in evidence],
        "known_understanding": [
            item.model_dump(mode="json")
            for item in project_understanding(
                person.code, understanding_evidence, as_of=run.simulation_time
            )
        ],
    }
    result.update(history_projection)
    if run.execution_version == Run.ExecutionVersion.V3:
        room_visit = active_room_visit_for_person(run, person)
        if room_visit is not None:
            result["room_visit"] = room_visit
        wait = V3MealServiceWait.objects.filter(
            run=run, person=person,
            status__in=(V3MealServiceWait.Status.TRAVELLING,
                        V3MealServiceWait.Status.WAITING),
        ).order_by("-started_at", "-pk").first()
        if wait is not None:
            deadline = (wait.arrival_due_at
                        if wait.status == V3MealServiceWait.Status.TRAVELLING
                        else wait.service_open_due_at)
            result["meal_service_wait"] = {
                "id": wait.pk,
                "status": wait.status,
                "started_at": wait.started_at,
                "deadline_at": deadline,
                "service_open_at": wait.service_open_due_at,
                "remaining_seconds": max(0, deadline - run.simulation_time),
            }
    return result


def _available_decisions_for_person(run, person):
    if run.execution_version != Run.ExecutionVersion.V3:
        return []
    choice = V3ChoiceRequest.objects.filter(
        run=run,
        person=person,
        source_revision=run.revision,
        status=V3ChoiceRequest.Status.FROZEN,
    ).first()
    if choice is None:
        return []
    return [{
        "id": option.get("id"),
        "kind": option.get("kind"),
        "label": option.get("label"),
        "reason": option.get("reason"),
    } for option in choice.packet.get("options", [])]


def _v3_sleep_projection(run, person):
    if run.execution_version != Run.ExecutionVersion.V3 or person.role != Person.Role.GUEST:
        return {}
    episode = person.v3_sleep_episodes.order_by("-selected_at", "-pk").first()
    profile = None
    if (person.fatigue_growth_per_hour is not None
            and person.fatigue_tolerance is not None
            and person.fatigue_recovery_seconds is not None):
        profile = {
            "growth_per_hour": float(person.fatigue_growth_per_hour),
            "tolerance": float(person.fatigue_tolerance),
            "recovery_seconds": person.fatigue_recovery_seconds,
        }
    assignment = V3GuestRoomAssignment.objects.filter(run=run, person=person).first()
    sleep = None if episode is None else {
        "kind": episode.kind,
        "status": episode.status,
        "selected_at": episode.selected_at,
        "predicted_wake_at": episode.wake_due_at,
        "wake_at": episode.wake_at,
        "wake_reason": episode.wake_reason,
        "door_dnd": bool(assignment and assignment.do_not_disturb),
    }
    return {"fatigue_profile": profile, "sleep": sleep}

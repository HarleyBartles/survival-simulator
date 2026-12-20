"""Person-detail API projections and their ORM query ownership."""

from django.db.models import Prefetch

from world.codex import (
    ActivityWaitReasonName,
    INTENTION_DEFINITIONS,
    MealServiceEventName,
    NEED_MODEL_FIELDS,
    StaffWorkOfferStatusName,
    TraitName,
    meal_seat_wait_seconds,
)
from world.knowledge_projection import project_understanding
from world.history.person_history import (
    PERSON_HISTORY_PREVIEW_LIMIT as PERSON_HISTORY_PREVIEW_LIMIT,
    _person_detail_history_projection,
)
from world.models import Activity, StaffTask
from world.reception.projections import reception_service_history_for_person
from world.history.person_payloads import (
    _person_meal_history_payload,
)
from world.people.knowledge_reads import (
    _current_evidence_for_people,
    _knowledge,
)
from world.housekeeping.visit_projections import (
    _room_visit_occupant_payload,
    _room_visit_requester_payload,
)
from world.people.staff_profile_projections import (
    _staff_profile_payload,
    _staff_schedule_projection,
)
from world.staff_work.projections import _staff_task_payload, _staff_work_offer_payload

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
    received_offers = [
        _staff_task_payload(task)
        for task in run.staff_tasks.filter(
            status=StaffTask.Status.OFFERED,
            offered_to=person,
            offer_expires_at__gt=run.simulation_time,
        )
        .select_related(
            "target", "meal_service_location", "owner", "offered_by", "offered_to"
        )
        .order_by("offer_expires_at", "code")
    ]
    received_offers.extend(
        _staff_work_offer_payload(offer)
        for offer in run.staff_work_offers.filter(
            status=StaffWorkOfferStatusName.PENDING.value,
            offered_to=person,
            expires_at__gt=run.simulation_time,
        )
        .select_related("offered_by", "offered_to")
        .order_by("expires_at", "code")
    )
    sent_room_visits = list(
        person.sent_room_visit_requests.select_related(
            "target",
            "requester",
            "causal_event",
        ).order_by("-requested_at", "-id")[:8]
    )
    received_room_visits = list(
        person.room_visit_responses.select_related(
            "request",
            "request__target",
            "request__requester",
        ).order_by("-request__requested_at", "-id")[:8]
    )
    room_visit_history = [
        _room_visit_requester_payload(visit) | {"requested_at": visit.requested_at}
        for visit in sent_room_visits
    ] + [_room_visit_occupant_payload(response) for response in received_room_visits]
    room_visit_history.sort(key=lambda item: (item["requested_at"], item["id"]))
    recent_meal_requests = list(
        person.meal_requests.select_related(
            "activity",
            "service_location",
            "causal_event",
        ).order_by("-sequence")[:12]
    )
    recent_meal_requests.reverse()
    meal_history = [
        _person_meal_history_payload(request) for request in recent_meal_requests
    ]
    seat_activity = (
        person.activities.filter(
            status=Activity.Status.WAITING_RESOURCE,
            wait_reason=ActivityWaitReasonName.SEATING.value,
        )
        .order_by("-created_sequence")
        .first()
    )
    meal_seat_wait = None
    if seat_activity is not None and seat_activity.resource_requested_at is not None:
        queue_event = (
            run.events.filter(
                kind=MealServiceEventName.SEAT_QUEUE_JOINED.value,
                actors=[person.code],
                payload__activity_id=seat_activity.pk,
            )
            .order_by("-sequence")
            .first()
        )
        if queue_event is not None:
            deadline_at = seat_activity.resource_requested_at + meal_seat_wait_seconds(
                person.traits[TraitName.PATIENCE.value]
            )
            meal_seat_wait = {
                "activity_id": str(seat_activity.pk),
                "people_ahead": queue_event.payload["people_ahead"],
                "requested_at": seat_activity.resource_requested_at,
                "deadline_at": deadline_at,
                "remaining_seconds": max(0, deadline_at - run.simulation_time),
                "source_event_sequence": queue_event.sequence,
            }
    reception_history = reception_service_history_for_person(run, person)
    history_projection = _person_detail_history_projection(
        run=run,
        person=person,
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
        "meal_history": meal_history,
        "meal_seat_wait": meal_seat_wait,
        "reception_service_history": reception_history,
        "room_visits": room_visit_history,
        "intention": person.intention or None,
        "intention_label": (
            INTENTION_DEFINITIONS[person.intention].label if person.intention else None
        ),
        "staff_task": owned_task,
        "staff_task_offers": received_offers,
        "pressure_deferrals": person.pressure_deferrals,
        "needs": {
            pressure: float(getattr(person, field))
            for field, pressure in NEED_MODEL_FIELDS.items()
        },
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
    return result

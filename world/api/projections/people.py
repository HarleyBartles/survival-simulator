"""Person-detail API projections and their ORM query ownership."""

from django.db.models import Prefetch, Q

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
from world.models import Activity, Person, ReceptionServiceRequest, StaffTask, WorldEvent
from world.person_history_payloads import (
    _person_activity_history_payload,
    _person_decision_history_payload,
    _person_event_history_payload,
    _person_meal_history_payload,
)
from world.service_domains.person_knowledge_reads import (
    _current_evidence_for_people,
    _knowledge,
)
from world.service_domains.room_visit_projections import (
    _room_visit_occupant_payload,
    _room_visit_requester_payload,
)
from world.service_domains.staff_profile_projections import (
    _staff_profile_payload,
    _staff_schedule_projection,
)
from world.staff_work_payloads import _staff_task_payload, _staff_work_offer_payload

PERSON_HISTORY_PREVIEW_LIMIT = 50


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
    reception_requests = list(
        ReceptionServiceRequest.objects.filter(
            run=run,
            inquiry__requester=person,
        )
        .select_related(
            "inquiry", "causal_event", "source_evidence__event", "response_event"
        )
        .order_by("-sequence")[:12]
    )
    reception_requests.reverse()
    reception_history = [
        {
            "id": item.code,
            "question_code": item.inquiry.question_code,
            "status": item.status,
            "queued_at": item.queued_at,
            "deadline_at": item.deadline_at,
            "remaining_seconds": (
                max(0, item.deadline_at - run.simulation_time)
                if item.status == ReceptionServiceRequest.Status.QUEUED
                else None
            ),
            "observed_busy": item.observed_busy,
            "observed_queue_ahead": item.observed_queue_ahead,
            "service_started_at": item.service_started_at,
            "response_delivered_at": item.response_delivered_at,
            "closed_at": item.closed_at,
            "response": item.response
            if item.status == ReceptionServiceRequest.Status.DELIVERED
            else None,
            "source_event_sequence": (
                item.source_evidence.event.sequence
                if item.source_evidence_id and item.source_evidence.event_id
                else None
            ),
            "causal_event_sequence": item.causal_event.sequence,
            "response_event_sequence": item.response_event.sequence
            if item.response_event_id
            else None,
        }
        for item in reception_requests
    ]
    history_has_older = None
    if bounded_history:
        decision_rows = list(
            person.decisions.filter(boundary__run_id=run.pk)
            .select_related("boundary")
            .order_by("-id")[: PERSON_HISTORY_PREVIEW_LIMIT + 1]
        )
        activity_rows = list(
            person.activities.filter(run_id=run.pk)
            .select_related("causal_decision")
            .order_by("-created_sequence", "-id")[: PERSON_HISTORY_PREVIEW_LIMIT + 1]
        )
        event_rows = list(
            run.events.filter(actors__contains=[person.code])
            .defer("payload")
            .order_by("-sequence")[: PERSON_HISTORY_PREVIEW_LIMIT + 1]
        )
        history_has_older = {
            "decision_history": len(decision_rows) > PERSON_HISTORY_PREVIEW_LIMIT,
            "activities": len(activity_rows) > PERSON_HISTORY_PREVIEW_LIMIT,
            "events": len(event_rows) > PERSON_HISTORY_PREVIEW_LIMIT,
        }
        decision_rows = list(reversed(decision_rows[:PERSON_HISTORY_PREVIEW_LIMIT]))
        activity_rows = list(reversed(activity_rows[:PERSON_HISTORY_PREVIEW_LIMIT]))
        event_rows = list(reversed(event_rows[:PERSON_HISTORY_PREVIEW_LIMIT]))
        decision_history = [
            _person_decision_history_payload(item, include_id=True)
            for item in decision_rows
        ]
        activity_history = [
            _person_activity_history_payload(item, include_id=True)
            for item in activity_rows
        ]
        event_history = [
            _person_event_history_payload(item, include_payload=False)
            for item in event_rows
        ]
    else:
        decision_history = [
            _person_decision_history_payload(item)
            for item in person.decisions.select_related("boundary").order_by("id")
        ]
        activity_history = [
            _person_activity_history_payload(item)
            for item in person.activities.select_related("causal_decision").order_by(
                "created_sequence"
            )
        ]
        event_history = [
            _person_event_history_payload(event)
            for event in run.events.filter(actors__contains=[person.code]).order_by(
                "sequence"
            )
        ]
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
        "decision_history": decision_history,
        "activities": activity_history,
        "events": event_history,
    }
    if history_has_older is not None:
        result["history_has_older"] = history_has_older
    return result


def _person_history_page(*, run_id, person_code, stream, limit, cursor):
    person = Person.objects.filter(run_id=run_id, code=person_code).only("id").first()
    if person is None:
        return None
    person_id = person.pk

    if stream == "decisions":
        records = person.decisions.select_related(
            "boundary",
        ).filter(boundary__run_id=run_id).order_by("-id")
        if cursor is not None:
            records = records.filter(id__lt=cursor)
        page_plus_one = list(records[:limit + 1])
        has_older = len(page_plus_one) > limit
        page = list(reversed(page_plus_one[:limit]))
        items = [_person_decision_history_payload(item, include_id=True) for item in page]
        next_cursor = page[0].pk if page and has_older else None
    elif stream == "activities":
        records = Activity.objects.filter(run_id=run_id, person_id=person_id).select_related(
            "causal_decision",
        ).order_by("-created_sequence", "-id")
        if cursor is not None:
            records = records.filter(
                Q(created_sequence__lt=cursor[0])
                | Q(created_sequence=cursor[0], id__lt=cursor[1])
            )
        page_plus_one = list(records[:limit + 1])
        has_older = len(page_plus_one) > limit
        page = list(reversed(page_plus_one[:limit]))
        items = [_person_activity_history_payload(item, include_id=True) for item in page]
        next_cursor = ({"created_sequence": page[0].created_sequence, "id": page[0].pk}
                       if page and has_older else None)
    else:
        records = WorldEvent.objects.filter(
            run_id=run_id, actors__contains=[person_code],
        ).defer("payload").order_by("-sequence")
        if cursor is not None:
            records = records.filter(sequence__lt=cursor)
        page_plus_one = list(records[:limit + 1])
        has_older = len(page_plus_one) > limit
        page = list(reversed(page_plus_one[:limit]))
        items = [_person_event_history_payload(event, include_payload=False) for event in page]
        next_cursor = page[0].sequence if page and has_older else None

    return {
        "stream": stream,
        "records": items,
        "has_older": has_older,
        "next_cursor": next_cursor,
        "limit": limit,
    }

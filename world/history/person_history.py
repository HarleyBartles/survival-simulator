"""Historical person API projections and their ORM query ownership."""

from django.db.models import Q

from world.models import Activity, Person, WorldEvent
from world.history.person_payloads import (
    _person_activity_history_payload,
    _person_decision_history_payload,
    _person_event_history_payload,
    _person_meal_history_payload,
)

PERSON_HISTORY_PREVIEW_LIMIT = 50


def person_meal_history_projection(person):
    """Return the person's newest meal requests in chronological order."""
    meal_requests = list(
        person.meal_requests.select_related(
            "activity",
            "service_location",
            "causal_event",
        ).order_by("-sequence")[:12]
    )
    meal_requests.reverse()
    return [_person_meal_history_payload(request) for request in meal_requests]


def _person_detail_history_projection(*, run, person, bounded_history):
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

    projection = {
        "decision_history": decision_history,
        "activities": activity_history,
        "events": event_history,
    }
    if history_has_older is not None:
        projection["history_has_older"] = history_has_older
    return projection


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
        next_cursor = (
            {"created_sequence": page[0].created_sequence, "id": page[0].pk}
            if page and has_older
            else None
        )
    else:
        records = (
            WorldEvent.objects.filter(run_id=run_id, actors__contains=[person_code])
            .defer("payload")
            .order_by("-sequence")
        )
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

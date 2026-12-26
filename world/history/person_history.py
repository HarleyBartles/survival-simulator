"""Historical person API projections and their ORM query ownership."""

from django.db.models import Count, F, OuterRef, Q, Subquery, Window
from django.db.models.functions import RowNumber

from world.history.event_history import PERSON_SCOPED_EVENT_FILTER
from world.models import Activity, Person, WorldEvent
from world.history.person_payloads import (
    _person_activity_history_payload,
    _person_decision_history_payload,
    _person_event_history_payload,
    _person_meal_history_payload,
)

PERSON_HISTORY_PREVIEW_LIMIT = 50


def _person_event_scope(*, run_id, person_code, person_id):
    return (WorldEvent.objects.filter(run_id=run_id, actors__contains=[person_code])
            .filter(~PERSON_SCOPED_EVENT_FILTER
                    | (PERSON_SCOPED_EVENT_FILTER & Q(person_id=person_id))))


def _person_event_records(*, run_id, person_code, person_id):
    return _person_event_scope(
        run_id=run_id, person_code=person_code, person_id=person_id,
    ).annotate(person_sequence=Window(RowNumber(), order_by=F("sequence").asc()))


def _person_event_payloads(events, *, run_id, person_code, person_id, include_payload):
    events = list(events)
    if not events:
        return []
    causal_sequences = {
        event.causal_event_sequence for event in events
        if event.causal_event_sequence is not None
    }
    if causal_sequences:
        visible_events = _person_event_scope(
            run_id=run_id, person_code=person_code, person_id=person_id,
        )
        parent_positions = visible_events.filter(sequence__in=causal_sequences).annotate(
            person_sequence=Subquery(
                visible_events.filter(sequence__lte=OuterRef("sequence"))
                .order_by().values("run_id")
                .annotate(position=Count("pk")).values("position")[:1]
            ),
        )
        causal_map = dict(parent_positions.values_list("sequence", "person_sequence"))
    else:
        causal_map = {}
    return [
        _person_event_history_payload(
            event,
            include_payload=include_payload,
            sequence=event.person_sequence,
            causal_event_sequence=causal_map.get(event.causal_event_sequence),
        )
        for event in events
    ]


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
        event_records = _person_event_records(
            run_id=run.pk, person_code=person.code, person_id=person.pk,
        )
        event_rows = list(event_records.defer("payload").order_by(
            "-person_sequence",
        )[: PERSON_HISTORY_PREVIEW_LIMIT + 1])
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
        event_history = _person_event_payloads(
            event_rows, run_id=run.pk, person_code=person.code, person_id=person.pk,
            include_payload=False,
        )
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
        event_records = _person_event_records(
            run_id=run.pk, person_code=person.code, person_id=person.pk,
        )
        event_history = _person_event_payloads(
            event_records.order_by("person_sequence"), run_id=run.pk,
            person_code=person.code, person_id=person.pk,
            include_payload=True,
        )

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
        records = _person_event_records(
            run_id=run_id, person_code=person_code, person_id=person_id,
        ).defer("payload")
        if cursor is not None:
            records = records.filter(person_sequence__lt=cursor)
        page_plus_one = list(records.order_by("-person_sequence")[:limit + 1])
        has_older = len(page_plus_one) > limit
        page = list(reversed(page_plus_one[:limit]))
        items = _person_event_payloads(
            page, run_id=run_id, person_code=person_code, person_id=person_id,
            include_payload=False,
        )
        next_cursor = page[0].person_sequence if page and has_older else None

    return {
        "stream": stream,
        "records": items,
        "has_older": has_older,
        "next_cursor": next_cursor,
        "limit": limit,
    }

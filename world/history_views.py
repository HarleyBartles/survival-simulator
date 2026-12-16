from django.db.models import Q
from django.http import JsonResponse
from django.views.decorators.http import require_GET

from world.codex import ActivityEventName, MealServiceEventName, PersonHistoryEventName
from world.models import Activity, Person, Run, WorldEvent
from world.services import (
    _person_activity_history_payload,
    _person_decision_history_payload,
    _person_event_history_payload,
    clock_label,
)


DEFAULT_EVENT_PAGE_SIZE = 50
MAX_EVENT_PAGE_SIZE = 100
DEFAULT_PERSON_HISTORY_PAGE_SIZE = 50
MAX_PERSON_HISTORY_PAGE_SIZE = 100


def reduce_person_state_events(events):
    """Reduce only normalized source events; never consult current Person/Activity rows."""
    location = {"state": "unknown", "value": None}
    activity = {"state": "unknown", "value": None}
    initialized = False
    active_activity_id = None
    last_terminal_activity_id = None
    paused_activity = None

    for event in events:
        payload = event.payload or {}
        if event.kind == PersonHistoryEventName.INITIALIZED.value:
            if initialized or event.person_id is None or event.location is None:
                return None, None, "invalid_or_duplicate_baseline"
            if payload.get("activity_state") != "none":
                return None, None, "unsupported_baseline_activity"
            initialized = True
            location = {"state": "at_location", "value": event.location.code}
            activity = {"state": "none", "value": None}
            continue

        if not initialized:
            return None, None, "missing_baseline"

        if event.kind == PersonHistoryEventName.DEPARTED.value:
            origin = payload.get("from_location_code")
            destination = payload.get("to_location_code")
            if (location["state"] != "at_location" or not origin or not destination
                    or origin != location["value"] or event.location is None
                    or event.location.code != origin):
                return None, None, "invalid_departure"
            location = {"state": "in_transit", "value": {"from": origin, "to": destination}}
            continue

        if event.kind == PersonHistoryEventName.ARRIVED.value:
            destination = event.location.code if event.location is not None else None
            expected_destination = (location["value"].get("to")
                                    if location["state"] == "in_transit" else None)
            if not destination or destination != expected_destination:
                return None, None, "invalid_arrival"
            location = {"state": "at_location", "value": destination}
            continue

        if event.kind == ActivityEventName.INTERRUPTED.value:
            if event.person_id is None or event.activity_pk is None:
                return None, None, "missing_interrupted_activity_identity"
            if active_activity_id == event.activity_pk:
                current = activity["value"]
                paused_activity = {**current, "status": "interrupted"}
                active_activity_id = None
                activity = {"state": "none", "value": None}
                if location["state"] == "in_transit":
                    location = {"state": "unknown", "value": None}
            elif not (active_activity_id is None and paused_activity is not None
                      and paused_activity["id"] == event.activity_pk):
                return None, None, "interrupted_activity_identity_mismatch"
            continue

        if event.kind in {ActivityEventName.COMPLETED.value,
                          ActivityEventName.FAILED.value,
                          ActivityEventName.CANCELLED.value}:
            if event.person_id is None or event.activity_pk is None:
                return None, None, "missing_terminal_activity_identity"
            if active_activity_id == event.activity_pk:
                active_activity_id = None
                last_terminal_activity_id = event.activity_pk
                activity = {"state": "none", "value": None}
                if location["state"] == "in_transit":
                    location = {"state": "unknown", "value": None}
            elif paused_activity is not None and paused_activity["id"] == event.activity_pk:
                paused_activity = None
                last_terminal_activity_id = event.activity_pk
            elif last_terminal_activity_id != event.activity_pk:
                return None, None, "terminal_activity_identity_mismatch"
            continue

        if event.kind not in {
                ActivityEventName.STARTED.value,
                ActivityEventName.RESUMED.value,
                ActivityEventName.STATE_CHANGED.value,
        }:
            continue

        if event.person_id is None or event.activity_pk is None:
            return None, None, "missing_activity_identity"
        if event.kind == ActivityEventName.STARTED.value:
            if active_activity_id is not None:
                return None, None, "overlapping_activity_starts"
            code = payload.get("activity_code")
            status = payload.get("to_status")
            if not code or not status:
                return None, None, "incomplete_activity_start"
            active_activity_id = event.activity_pk
            last_terminal_activity_id = None
            paused_activity = None
            activity = {"state": "active", "value": {
                "id": event.activity_pk,
                "kind": payload.get("activity_kind"),
                "code": code,
                "status": status,
                "stage": payload.get("to_stage"),
                "wait_reason": payload.get("to_wait_reason", ""),
            }}
            continue

        current = activity.get("value") if activity.get("state") == "active" else None
        is_resuming_paused = (
            current is None and event.kind == ActivityEventName.RESUMED.value
            and paused_activity is not None and paused_activity["id"] == event.activity_pk
            and payload.get("from_status") == paused_activity.get("status")
        )
        if is_resuming_paused:
            current = paused_activity
            paused_activity = None
        elif (current is None or active_activity_id != event.activity_pk
              or payload.get("from_status") != current.get("status")):
            return None, None, "activity_transition_identity_or_status_mismatch"
        next_status = payload.get("to_status")
        if not next_status:
            return None, None, "incomplete_activity_transition"
        next_state = {
            "id": event.activity_pk,
            "kind": payload.get("activity_kind", current.get("kind")),
            "code": payload.get("activity_code", current.get("code")),
            "status": next_status,
            "stage": payload.get("to_stage", current.get("stage")),
            "wait_reason": payload.get("to_wait_reason", current.get("wait_reason", "")),
        }
        if next_status == "interrupted":
            paused_activity = {**next_state}
            active_activity_id = None
            last_terminal_activity_id = None
            activity = {"state": "none", "value": None}
            if location["state"] == "in_transit":
                location = {"state": "unknown", "value": None}
        elif next_status in {"complete", "failed", "cancelled"}:
            active_activity_id = None
            last_terminal_activity_id = event.activity_pk
            paused_activity = None
            activity = {"state": "none", "value": None}
            if location["state"] == "in_transit":
                location = {"state": "unknown", "value": None}
        else:
            active_activity_id = event.activity_pk
            activity = {"state": "active", "value": next_state}

    if not initialized:
        return None, None, "missing_baseline"
    return location, activity, None


@require_GET
def person_state_at(request, run_id, person_code):
    try:
        at_time = _query_integer(request, "at", minimum=0)
        through_sequence = _query_integer(request, "through_sequence", minimum=1)
        if at_time is None:
            raise ValueError("at is required")
        if any(name not in {"at", "through_sequence"} for name in request.GET):
            raise ValueError("query contains an unsupported cursor")
    except ValueError as error:
        return JsonResponse({"error": "invalid_request", "message": str(error)}, status=400)

    run = Run.objects.filter(pk=run_id).first()
    if run is None:
        return JsonResponse({"error": "not_found"}, status=404)
    person = Person.objects.filter(run=run, code=person_code).only("id").first()
    if person is None:
        return JsonResponse({"error": "not_found"}, status=404)

    coverage = {
        "contract_version": run.history_contract_version,
        "from": run.history_coverage_from,
        "through": run.history_coverage_through,
        "through_sequence": run.history_coverage_through_sequence,
    }
    def unknown(reason):
        return JsonResponse({"person": person_code, "at": at_time,
                             "location": {"state": "unknown", "value": None},
                             "activity": {"state": "unknown", "value": None},
                             "known": False, "reason": reason, "coverage": coverage})

    if run.history_contract_version != 1 or any(value is None for value in coverage.values()):
        return unknown("legacy_or_unsupported_contract")
    if at_time < run.history_coverage_from or at_time > run.history_coverage_through:
        return unknown("outside_declared_coverage")
    if through_sequence is not None:
        cursor_event = WorldEvent.objects.filter(run=run, sequence=through_sequence).only(
            "simulation_time",
        ).first()
        if cursor_event is None or cursor_event.simulation_time != at_time:
            return JsonResponse({"error": "invalid_request",
                                 "message": "through_sequence must identify an event at at"}, status=400)
        if (at_time == run.history_coverage_through
                and through_sequence > run.history_coverage_through_sequence):
            return unknown("cursor_beyond_declared_coverage")
    else:
        through_sequence = (run.history_coverage_through_sequence
                            if at_time == run.history_coverage_through else None)

    events = list(WorldEvent.objects.filter(
        run=run, person_id=person.pk,
        simulation_time__gte=run.history_coverage_from,
        simulation_time__lte=at_time,
    ).select_related("location").order_by("simulation_time", "sequence"))
    if through_sequence is not None:
        events = [event for event in events
                  if event.simulation_time < at_time or event.sequence <= through_sequence]
    location, activity, error = reduce_person_state_events(events)
    if error:
        return unknown(error)
    return JsonResponse({"person": person_code, "at": at_time,
                         "location": location, "activity": activity,
                         "known": True, "reason": None, "coverage": coverage})


def _query_integer(request, name, *, default=None, minimum, maximum=None):
    values = request.GET.getlist(name)
    if len(values) > 1:
        raise ValueError(f"{name} must be supplied once")
    if not values:
        if default is not None:
            return default
        return None
    raw = values[0]
    if not raw or not raw.isascii() or not raw.isdigit():
        raise ValueError(f"{name} must be a positive integer")
    value = int(raw)
    if value < minimum or (maximum is not None and value > maximum):
        if maximum is None:
            raise ValueError(f"{name} must be at least {minimum}")
        raise ValueError(f"{name} must be between {minimum} and {maximum}")
    return value


def _event_payload(event):
    payload = event.payload
    if event.kind == MealServiceEventName.SEAT_QUEUE_JOINED.value:
        payload = {key: value for key, value in payload.items() if key != "people_ahead"}
    return {
        "sequence": event.sequence,
        "time": event.simulation_time,
        "clock": clock_label(event.simulation_time),
        "kind": event.kind,
        "actors": event.actors,
        "location": event.location.name if event.location else None,
        "causal_event_sequence": event.causal_event_sequence,
        "causal_decision_id": event.causal_decision_id,
        "payload": payload,
    }


@require_GET
def run_event_history(request, run_id):
    try:
        limit = _query_integer(request, "limit", default=DEFAULT_EVENT_PAGE_SIZE,
                               minimum=1, maximum=MAX_EVENT_PAGE_SIZE)
        before_sequence = _query_integer(request, "before_sequence", minimum=1)
    except ValueError as error:
        return JsonResponse({"error": "invalid_request", "message": str(error)}, status=400)

    if not Run.objects.filter(pk=run_id).exists():
        return JsonResponse({"error": "not_found"}, status=404)

    events = WorldEvent.objects.filter(run_id=run_id).select_related("location")
    if before_sequence is not None:
        events = events.filter(sequence__lt=before_sequence)
    page_plus_one = list(events.order_by("-sequence")[:limit + 1])
    has_older = len(page_plus_one) > limit
    page = page_plus_one[:limit]
    page.reverse()
    next_before_sequence = page[0].sequence if page and has_older else None
    return JsonResponse({
        "events": [_event_payload(event) for event in page],
        "has_older": has_older,
        "next_before_sequence": next_before_sequence,
        "limit": limit,
    })


@require_GET
def person_history(request, run_id, person_code, stream):
    if stream not in {"decisions", "activities", "events"}:
        return JsonResponse({"error": "invalid_request", "message": "Unknown person history stream"},
                            status=400)
    try:
        limit = _query_integer(request, "limit", default=DEFAULT_PERSON_HISTORY_PAGE_SIZE,
                               minimum=1, maximum=MAX_PERSON_HISTORY_PAGE_SIZE)
        if stream == "decisions":
            before_id = _query_integer(request, "before_id", minimum=1)
            cursor = before_id
        elif stream == "activities":
            before_created_sequence = _query_integer(request, "before_created_sequence", minimum=1)
            before_id = _query_integer(request, "before_id", minimum=1)
            if (before_created_sequence is None) != (before_id is None):
                raise ValueError("activity cursors require both before_created_sequence and before_id")
            cursor = (before_created_sequence, before_id) if before_id is not None else None
        else:
            before_sequence = _query_integer(request, "before_sequence", minimum=1)
            cursor = before_sequence
        expected_cursor_names = {
            "decisions": {"before_id"},
            "activities": {"before_created_sequence", "before_id"},
            "events": {"before_sequence"},
        }[stream]
        allowed_names = expected_cursor_names | {"limit"}
        if any(name not in allowed_names for name in request.GET):
            raise ValueError("query contains a cursor that does not apply to this stream")
    except ValueError as error:
        return JsonResponse({"error": "invalid_request", "message": str(error)}, status=400)

    person = Person.objects.filter(run_id=run_id, code=person_code).only("id").first()
    if person is None:
        return JsonResponse({"error": "not_found"}, status=404)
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

    return JsonResponse({
        "stream": stream,
        "records": items,
        "has_older": has_older,
        "next_cursor": next_cursor,
        "limit": limit,
    })

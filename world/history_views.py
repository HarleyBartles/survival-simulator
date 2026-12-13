from django.http import JsonResponse
from django.views.decorators.http import require_GET

from world.codex import MealServiceEventName
from world.models import Run, WorldEvent
from world.services import clock_label


DEFAULT_EVENT_PAGE_SIZE = 50
MAX_EVENT_PAGE_SIZE = 100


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

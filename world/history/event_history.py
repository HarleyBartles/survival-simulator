from world.codex import MealServiceEventName
from world.models import WorldEvent
from world.time_format import clock_label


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

def _run_event_history_page(*, run_id, limit, before_sequence):
    events = WorldEvent.objects.filter(run_id=run_id).select_related("location")
    if before_sequence is not None:
        events = events.filter(sequence__lt=before_sequence)
    page_plus_one = list(events.order_by("-sequence")[:limit + 1])
    has_older = len(page_plus_one) > limit
    page = page_plus_one[:limit]
    page.reverse()
    next_before_sequence = page[0].sequence if page and has_older else None
    return {
        "events": [_event_payload(event) for event in page],
        "has_older": has_older,
        "next_before_sequence": next_before_sequence,
        "limit": limit,
    }

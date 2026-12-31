from django.db.models import Count, F, OuterRef, Q, Subquery, Window
from django.db.models.functions import RowNumber

from world.codex import MealServiceEventName
from world.models import WorldEvent
from world.time_format import clock_label


PERSON_SCOPED_EVENT_KINDS = frozenset({
    "v3.housekeeping.access_prompt_delivered",
    "v3.housekeeping.access_responded",
    "v3.housekeeping.key_entry_observed",
    "v3.housekeeping.entry_permission_responded",
    "v3.housekeeping.cleaning_started_observed",
    "v3.guest.checkin_service_observed",
    "v3.guest.checkin_service_observation_batch_completed",
    "v3.guest.arrival_observed",
    "v3.guest.arrival_observation_batch_completed",
    "v3.guest.meal_schedule_question_asked",
    "v3.guest.meal_schedule_communicated",
    "v3.guest.recreation_pressure_reached",
    "v3.guest.recreation_travel_started",
    "v3.guest.recreation_started",
    "v3.guest.recreation_completed",
    "v3.guest.recreation_interrupted",
    "v3.staff.reading_places_known",
    "v3.staff_work.offer_created",
    "v3.staff_work.offer_response",
    "v3.staff.recreation_pressure_reached",
    "v3.staff.recreation_travel_started",
    "v3.staff.recreation_started",
    "v3.staff.recreation_completed",
    "v3.staff.recreation_interrupted",
    "v3.kitchen.work_accepted",
    "v3.kitchen.cook_return_started",
    "v3.kitchen.cook_return_completed",
    "v3.kitchen.cook_return_unavailable",
    "v3.guest.activity_observed",
})

PERSON_SCOPED_EVENT_FILTER = (
    Q(kind__in=PERSON_SCOPED_EVENT_KINDS)
    | (Q(kind__in={"v3.intention.selected", "v3.intention.completed",
                   "v3.intention.abandoned"})
       & Q(payload__intention_code="handle_room_visit"))
)
PUBLIC_EVENT_KIND_OVERRIDES = {
    "v3.housekeeping.permission_exit_requested": "v3.housekeeping.exit_requested",
    "v3.housekeeping.dnd_exit_requested": "v3.housekeeping.exit_requested",
    "v3.housekeeping.permission_exit_completed": "v3.housekeeping.exit_completed",
    "v3.housekeeping.dnd_exit_completed": "v3.housekeeping.exit_completed",
}


def _event_payload(event, *, causal_event_sequence=None):
    payload = _history_event_payload(event)
    return {
        "sequence": event.public_sequence,
        "time": event.simulation_time,
        "clock": clock_label(event.simulation_time),
        "kind": public_event_kind(event),
        "actors": event.actors,
        "location": event.location.name if event.location else None,
        "causal_event_sequence": causal_event_sequence,
        "causal_decision_id": event.causal_decision_id,
        "payload": payload,
    }


def _history_event_payload(event):
    payload = event.payload
    if event.kind == "v3.guest.arrived" and "noticed_observer_codes" in payload:
        payload = {key: value for key, value in payload.items()
                   if key != "noticed_observer_codes"}
    if event.kind == MealServiceEventName.SEAT_QUEUE_JOINED.value:
        payload = {key: value for key, value in payload.items() if key != "people_ahead"}
    elif event.kind in {
        "v3.housekeeping.permission_exit_requested",
        "v3.housekeeping.dnd_exit_requested",
    }:
        payload = {key: value for key, value in payload.items()
                   if key not in {"reason", "choice_request_id"}}
    return payload


def public_event_kind(event):
    return PUBLIC_EVENT_KIND_OVERRIDES.get(event.kind, event.kind)


def public_run_events(run_or_id):
    run_id = run_or_id.pk if hasattr(run_or_id, "pk") else run_or_id
    return WorldEvent.objects.filter(run_id=run_id).exclude(
        PERSON_SCOPED_EVENT_FILTER,
    ).annotate(
        public_sequence=Window(RowNumber(), order_by=F("sequence").asc()),
    )


def public_event_payloads(events):
    events = list(events)
    if not events:
        return []
    causal_sequences = {
        event.causal_event_sequence for event in events
        if event.causal_event_sequence is not None
    }
    if causal_sequences:
        visible_events = WorldEvent.objects.filter(run_id=events[0].run_id).exclude(
            PERSON_SCOPED_EVENT_FILTER,
        )
        parent_positions = visible_events.filter(sequence__in=causal_sequences).annotate(
            public_sequence=Subquery(
                visible_events.filter(sequence__lte=OuterRef("sequence"))
                .order_by().values("run_id")
                .annotate(position=Count("pk")).values("position")[:1]
            ),
        )
        causal_map = dict(parent_positions.values_list("sequence", "public_sequence"))
    else:
        causal_map = {}
    return [
        _event_payload(
            event,
            causal_event_sequence=causal_map.get(event.causal_event_sequence),
        )
        for event in events
    ]


def _run_event_history_page(*, run_id, limit, before_sequence):
    events = public_run_events(run_id).select_related("location")
    if before_sequence is not None:
        events = events.filter(public_sequence__lt=before_sequence)
    page_plus_one = list(events.order_by("-public_sequence")[:limit + 1])
    has_older = len(page_plus_one) > limit
    page = page_plus_one[:limit]
    page.reverse()
    next_before_sequence = page[0].public_sequence if page and has_older else None
    return {
        "events": public_event_payloads(page),
        "has_older": has_older,
        "next_before_sequence": next_before_sequence,
        "limit": limit,
    }

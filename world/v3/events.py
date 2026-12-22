"""Append causal, person-scoped v3 events in the current Run transaction."""

from django.db import transaction
from django.db.models import Max

from world.models import Run, WorldEvent


@transaction.atomic
def append_event(run: Run, kind: str, *, at: int | None = None,
                 person_id: int | None = None, actors: tuple[str, ...] = (),
                 location_id: int | None = None, payload: dict | None = None,
                 causal_event_sequence: int | None = None) -> WorldEvent:
    """Persist one event under the Run lock so per-Run order remains unique.

    Callers pass state-change facts from the same transaction as the event. By
    default, an event for a person links to that person's latest recorded event.
    """
    locked_run = Run.objects.select_for_update().get(pk=run.pk)
    if at is None:
        at = locked_run.simulation_time
    if causal_event_sequence is None and person_id is not None:
        causal_event_sequence = WorldEvent.objects.filter(
            run=locked_run, person_id=person_id,
        ).order_by("-sequence").values_list("sequence", flat=True).first()
    sequence = (WorldEvent.objects.filter(run=locked_run).aggregate(
        value=Max("sequence"),
    )["value"] or 0) + 1
    return WorldEvent.objects.create(
        run=locked_run, person_id=person_id, sequence=sequence,
        simulation_time=at, kind=kind, actors=list(actors),
        location_id=location_id, causal_event_sequence=causal_event_sequence,
        payload=payload or {},
    )

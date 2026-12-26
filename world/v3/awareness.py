"""Owner-scoped observations of public v3 check-in service events."""

from django.db import transaction

from world.knowledge import EvidenceKind, EvidencePredicate, EvidenceSubjectKind
from world.models import (
    Evidence,
    Person,
    Run,
    V3GuestCheckIn,
    V3HousekeepingVisit,
    V3MealServiceWait,
    V3RestaurantOrder,
    V3SleepEpisode,
    V3WaterJourney,
    WorldEvent,
)
from world.v3.events import append_event


CHECKIN_SERVICE_OBSERVED_EVENT = "v3.guest.checkin_service_observed"
CHECKIN_SERVICE_OBSERVATION_BATCH_EVENT = (
    "v3.guest.checkin_service_observation_batch_completed"
)


@transaction.atomic
def record_checkin_service_observations(run: Run, source_event: WorldEvent) -> None:
    """Persist the lobby observers for one service-start event exactly once.

    The batch marker freezes even an empty observer set. Observation candidates
    are read while the Run is locked, in the same transaction as the source
    service event and the check-in state transition.
    """
    locked_run = Run.objects.select_for_update().get(pk=run.pk)
    source = WorldEvent.objects.get(
        pk=source_event.pk,
        run=locked_run,
        kind="v3.guest.checkin_service_started",
    )
    if WorldEvent.objects.filter(
        run=locked_run,
        kind=CHECKIN_SERVICE_OBSERVATION_BATCH_EVENT,
        payload__source_event_sequence=source.sequence,
    ).exists():
        return
    if source.location_id is None:
        raise ValueError("check-in service start must have a public location")

    participants = tuple(source.actors)
    travelling_person_ids = _travelling_person_ids(locked_run)
    observers = Person.objects.filter(
        run=locked_run,
        location_id=source.location_id,
    ).exclude(code__in=participants).exclude(
        pk__in=travelling_person_ids,
    ).order_by("code")
    location_code = source.location.code
    for observer in observers:
        value = {
            "event_kind": source.kind,
            "participants": list(participants),
            "location_code": location_code,
        }
        _, created = Evidence.objects.get_or_create(
            run=locked_run,
            owner=observer,
            subject_kind=EvidenceSubjectKind.EVENT.value,
            subject_code=f"world-event:{source.sequence}",
            predicate=EvidencePredicate.CHECKIN_SERVICE_OBSERVED.value,
            event=source,
            defaults={
                "value": value,
                "kind": EvidenceKind.OBSERVED.value,
                "source": "v3.guest.checkin_service_started",
                "learned_at": source.simulation_time,
                "effective_at": source.simulation_time,
            },
        )
        if not created:
            continue
        append_event(
            locked_run,
            CHECKIN_SERVICE_OBSERVED_EVENT,
            at=source.simulation_time,
            person_id=observer.pk,
            actors=(observer.code,),
            location_id=source.location_id,
            payload={
                "source_event_sequence": source.sequence,
                "event_kind": source.kind,
                "participants": list(participants),
                "location_code": location_code,
            },
            causal_event_sequence=source.sequence,
        )

    append_event(
        locked_run,
        CHECKIN_SERVICE_OBSERVATION_BATCH_EVENT,
        at=source.simulation_time,
        location_id=source.location_id,
        payload={"source_event_sequence": source.sequence},
        causal_event_sequence=source.sequence,
    )


def _travelling_person_ids(run: Run) -> set[int]:
    """Return people whose persisted journeys still have an origin location."""
    travelling_ids = set(V3GuestCheckIn.objects.filter(
        run=run,
        status=V3GuestCheckIn.Status.TRAVELLING,
    ).values_list("guest_id", flat=True))
    travelling_ids.update(V3RestaurantOrder.objects.filter(
        run=run,
        status__in=(V3RestaurantOrder.Status.TRAVELLING,
                    V3RestaurantOrder.Status.RETURNING),
    ).values_list("person_id", flat=True))
    travelling_ids.update(V3MealServiceWait.objects.filter(
        run=run,
        status=V3MealServiceWait.Status.TRAVELLING,
    ).values_list("person_id", flat=True))
    travelling_ids.update(V3WaterJourney.objects.filter(
        run=run,
        status=V3WaterJourney.Status.TRAVELLING,
    ).values_list("active_person_id", flat=True))
    travelling_ids.update(V3SleepEpisode.objects.filter(
        run=run,
        status=V3SleepEpisode.Status.TRAVELLING,
    ).values_list("person_id", flat=True))
    travelling_ids.update(V3HousekeepingVisit.objects.filter(
        run=run,
        status__in=(V3HousekeepingVisit.Status.TRAVELLING,
                    V3HousekeepingVisit.Status.EXITING,
                    V3HousekeepingVisit.Status.DND_EXITING),
    ).values_list("housekeeper_id", flat=True))
    travelling_ids.discard(None)
    return travelling_ids

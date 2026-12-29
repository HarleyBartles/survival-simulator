"""Owner-scoped observations of public v3 events."""

from hashlib import sha256

from django.db import transaction

from world.knowledge import EvidenceKind, EvidencePredicate, EvidenceSubjectKind
from world.models import (
    Activity,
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
GUEST_ARRIVAL_OBSERVED_EVENT = "v3.guest.arrival_observed"
GUEST_ARRIVAL_OBSERVATION_BATCH_EVENT = "v3.guest.arrival_observation_batch_completed"
GUEST_ARRIVAL_ATTENTION_PURPOSE = "guest-arrival-attention-v1"
GUEST_ARRIVAL_ATTENTION_SPAN = 10_000


@transaction.atomic
def record_shared_activity_observations(run: Run, source_event: WorldEvent) -> None:
    """Record owner-scoped passive observations of a public activity event."""
    locked_run = Run.objects.select_for_update().get(pk=run.pk)
    source = WorldEvent.objects.get(pk=source_event.pk, run=locked_run)
    if (source.kind not in {"v3.guest.recreation_started", "v3.guest.recreation_completed"}
            or source.location_id is None or source.location.code not in {"lobby", "lounge"}
            or not source.actors):
        raise ValueError("shared activity observation requires a public recreation event")
    travelling_ids = _travelling_person_ids(locked_run)
    observers = Person.objects.filter(
        run=locked_run, location_id=source.location_id,
    ).exclude(code__in=source.actors).exclude(pk__in=travelling_ids).order_by("code")
    for observer in observers:
        value = {
            "event_kind": source.kind,
            "participants": list(source.actors),
            "activity_code": source.payload.get("activity_code"),
            "location_code": source.location.code,
        }
        _, created = Evidence.objects.get_or_create(
            run=locked_run, owner=observer,
            subject_kind=EvidenceSubjectKind.EVENT.value,
            subject_code=f"world-event:{source.sequence}",
            predicate=EvidencePredicate.ACTIVITY_OBSERVED.value,
            event=source,
            defaults={
                "value": value, "kind": EvidenceKind.OBSERVED.value,
                "source": source.kind,
                "learned_at": source.simulation_time,
                "effective_at": source.simulation_time,
            },
        )
        if created:
            append_event(
                locked_run, "v3.guest.activity_observed", at=source.simulation_time,
                person_id=observer.pk, actors=(observer.code,),
                location_id=source.location_id,
                payload={"source_event_sequence": source.sequence,
                         "event_kind": source.kind,
                         "participants": list(source.actors),
                         "activity_code": source.payload.get("activity_code"),
                         "location_code": source.location.code},
                causal_event_sequence=source.sequence,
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


def snapshot_guest_arrival_observers(run: Run) -> tuple[tuple[int, str, bool], ...]:
    """Freeze lobby presence and engaged attention before a boundary mutates state."""
    from world.models import V3GuestCheckIn

    travelling_ids = _travelling_person_ids(run)
    running_activity_ids = set(Activity.objects.filter(
        run=run,
        status=Activity.Status.RUNNING,
    ).values_list("person_id", flat=True))
    servicing_person_ids = set()
    for guest_id, receptionist_id in V3GuestCheckIn.objects.filter(
            run=run,
            status=V3GuestCheckIn.Status.SERVICING,
    ).values_list("guest_id", "receptionist_id"):
        servicing_person_ids.add(guest_id)
        if receptionist_id is not None:
            servicing_person_ids.add(receptionist_id)
    engaged_ids = running_activity_ids | servicing_person_ids
    return tuple(
        (person_id, code, person_id in engaged_ids)
        for person_id, code in Person.objects.filter(
            run=run,
            location__code="lobby",
        ).exclude(pk__in=travelling_ids).order_by("code").values_list("pk", "code")
    )


def _guest_arrival_draw(seed: int, source_sequence: int, observer_code: str) -> int:
    """Return a stable, unbiased per-source/per-person attention draw."""
    if not observer_code.isascii() or not observer_code.replace("-", "").replace("_", "").isalnum():
        raise ValueError("guest-arrival attention identity must use safe ASCII characters")
    limit = (1 << 64) - ((1 << 64) % GUEST_ARRIVAL_ATTENTION_SPAN)
    for attempt in range(1_000):
        key = (
            f"survival-simulator|v3|draw|{GUEST_ARRIVAL_ATTENTION_PURPOSE}|"
            f"{seed}|{source_sequence}|{observer_code}|{attempt}"
        )
        sample = int.from_bytes(sha256(key.encode("ascii")).digest()[:8], "big")
        if sample < limit:
            return sample % GUEST_ARRIVAL_ATTENTION_SPAN
    raise RuntimeError("guest-arrival attention rejection limit exceeded")


@transaction.atomic
def record_guest_arrival_observations(run: Run, source_event: WorldEvent,
                                      observers: tuple[tuple[int, str, bool], ...]) -> None:
    """Record the frozen, selected witnesses for one scheduled arrival exactly once."""
    from world.scenarios.manifest import run_supports_first_hotel_arrival_awareness

    locked_run = Run.objects.select_for_update().get(pk=run.pk)
    source = WorldEvent.objects.get(
        pk=source_event.pk,
        run=locked_run,
        kind="v3.guest.arrived",
    )
    if not run_supports_first_hotel_arrival_awareness(locked_run):
        return
    if WorldEvent.objects.filter(
        run=locked_run,
        kind=GUEST_ARRIVAL_OBSERVATION_BATCH_EVENT,
        payload__source_event_sequence=source.sequence,
    ).exists():
        return
    if source.location_id is None or len(source.actors) != 1:
        raise ValueError("guest arrival must identify one public location and guest")
    settings = (locked_run.v3_configuration or {}).get("effective_settings", {}).get(
        "guest_arrival_attention", {},
    )
    salience = settings.get("salience_basis_points")
    engaged_attention = settings.get("engaged_attention_basis_points")
    if (type(salience) is not int or not 0 <= salience <= GUEST_ARRIVAL_ATTENTION_SPAN
            or type(engaged_attention) is not int
            or not 0 <= engaged_attention <= GUEST_ARRIVAL_ATTENTION_SPAN):
        raise ValueError("saved guest-arrival attention settings are invalid")
    crowd = len(observers)
    selected = []
    for person_id, observer_code, engaged in observers:
        if observer_code in source.actors:
            continue
        attention = engaged_attention if engaged else GUEST_ARRIVAL_ATTENTION_SPAN
        threshold = min(
            GUEST_ARRIVAL_ATTENTION_SPAN,
            salience * attention // (GUEST_ARRIVAL_ATTENTION_SPAN * max(1, crowd)),
        )
        if _guest_arrival_draw(locked_run.seed, source.sequence, observer_code) >= threshold:
            continue
        selected.append((person_id, observer_code))

    source.payload = {**source.payload, "noticed_observer_codes": [code for _, code in selected]}
    source.save(update_fields=["payload"])
    location_code = source.location.code
    guest_code = source.actors[0]
    for person_id, observer_code in selected:
        value = {"person_code": guest_code, "location_code": location_code}
        _, created = Evidence.objects.get_or_create(
            run=locked_run,
            owner_id=person_id,
            subject_kind=EvidenceSubjectKind.EVENT.value,
            subject_code=f"world-event:{source.sequence}",
            predicate=EvidencePredicate.GUEST_ARRIVAL_OBSERVED.value,
            event=source,
            defaults={
                "value": value,
                "kind": EvidenceKind.OBSERVED.value,
                "source": source.kind,
                "learned_at": source.simulation_time,
                "effective_at": source.simulation_time,
            },
        )
        if created:
            append_event(
                locked_run,
                GUEST_ARRIVAL_OBSERVED_EVENT,
                at=source.simulation_time,
                person_id=person_id,
                actors=(observer_code,),
                location_id=source.location_id,
                payload={
                    "source_event_sequence": source.sequence,
                    "event_kind": source.kind,
                    "person_code": guest_code,
                    "location_code": location_code,
                },
                causal_event_sequence=source.sequence,
            )

    append_event(
        locked_run,
        GUEST_ARRIVAL_OBSERVATION_BATCH_EVENT,
        at=source.simulation_time,
        location_id=source.location_id,
        payload={"source_event_sequence": source.sequence},
        causal_event_sequence=source.sequence,
    )

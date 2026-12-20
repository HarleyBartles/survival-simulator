"""Immutable SQL projection for post-commit kitchen runtime delivery."""

from dataclasses import dataclass

from world.models import MealPreparation


@dataclass(frozen=True)
class CommittedMealPreparation:
    preparation_id: str
    sequence: int
    task_id: str
    request_id: int
    activity_id: str
    person_id: str
    cook_person_id: str
    location_id: str
    status: str
    slot_number: int
    due_at: int
    remaining_seconds: int
    duration_seconds: int
    causal_event_sequence: int
    request_status: str


@dataclass(frozen=True)
class CommittedKitchenPreparationProjection:
    run_id: int
    revision: int
    owner_id: str | None
    fencing_generation: int | None
    preparations: tuple[CommittedMealPreparation, ...]


def project_committed_kitchen_preparations(
    run, *, revision, owner_id=None, fencing_generation=None,
):
    """Read active SQL-owned preparation facts inside the caller's transaction."""
    preparations = MealPreparation.objects.filter(
        run=run, status=MealPreparation.Status.PREPARING,
        occupied_slot__isnull=False,
    ).select_related(
        "request__person", "request__activity", "request__service_location",
        "task", "occupied_slot__cook", "causal_event",
    ).order_by("due_at", "sequence", "id")
    facts = tuple(
        CommittedMealPreparation(
            preparation_id=item.code,
            sequence=item.sequence,
            task_id=item.task.code,
            request_id=item.request_id,
            activity_id=str(item.request.activity_id),
            person_id=item.request.person.code,
            cook_person_id=item.occupied_slot.cook.code,
            location_id=item.request.service_location.code,
            status=item.status,
            slot_number=item.occupied_slot.slot_number,
            due_at=(item.due_at if item.due_at is not None
                    else run.simulation_time + item.remaining_seconds),
            remaining_seconds=item.remaining_seconds,
            duration_seconds=item.duration_seconds,
            causal_event_sequence=item.causal_event.sequence,
            request_status=item.request.status,
        )
        for item in preparations
    )
    return CommittedKitchenPreparationProjection(
        run_id=run.pk,
        revision=revision,
        owner_id=owner_id,
        fencing_generation=fencing_generation,
        preparations=facts,
    )

"""V3 actor command handling for one Run owner."""

from world.decision import DecisionError
from world.models import Run, V3RestaurantOrder
from world.v3.persistence import commit_preparation_boundary
from world.v3.restaurant_runtime import restore_preparations
from world.v3.runtime import RunIdentity, RunRuntime


def advance_one(run: Run, *, runtime: RunRuntime | None, owner_id, fencing_generation,
                command_id: int):
    """Advance one v3 Run to its next durable preparation boundary."""
    if runtime is None or runtime.invalidated or runtime.identity.revision != run.revision:
        runtime = RunRuntime(
            RunIdentity(run.pk, run.revision, str(owner_id), fencing_generation),
            run.simulation_time,
        )
        restore_preparations(runtime, run)
    next_due = V3RestaurantOrder.objects.filter(
        run=run, status=V3RestaurantOrder.Status.PREPARING,
        preparation_due_at__gte=run.simulation_time,
    ).order_by("preparation_due_at", "arrival_order").values_list(
        "preparation_due_at", flat=True,
    ).first()
    if next_due is None:
        raise DecisionError("no_v3_timed_work", "The v3 Run has no scheduled preparation boundary")
    runtime.advance_to(next_due)
    attended = V3RestaurantOrder.objects.filter(
        run=run, status=V3RestaurantOrder.Status.PREPARING,
        preparation_due_at=next_due, cook__location__code="kitchen",
        person__location__code="restaurant",
    ).values_list("pk", flat=True)
    result = commit_preparation_boundary(
        run.pk, runtime, next_due, owner_id=owner_id,
        fencing_generation=fencing_generation, command_id=command_id,
        attended_order_ids=attended,
    )
    return runtime, result

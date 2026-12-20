"""Deliver committed boundary projections to an existing Run runtime."""

from world.kitchen.runtime_projection import CommittedKitchenPreparationProjection
from world.models import Run
from world.run_runtime import RunRuntime


def reconcile_committed_advance_runtime(
    run: Run,
    runtime: RunRuntime | None,
    *,
    source_revision: int,
    new_decision_count: int,
    meal_preparation_started: bool,
    committed_kitchen_projection: CommittedKitchenPreparationProjection | None,
    runtime_owner_id: str | None,
    fencing_generation: int | None,
) -> None:
    """Keep the warm runtime only when its committed state can be reconciled."""
    if runtime is None:
        return
    if new_decision_count or meal_preparation_started:
        runtime.invalidate()
        return

    run.refresh_from_db(fields=["revision"])
    if run.revision != source_revision + 1:
        runtime.invalidate()
        return

    try:
        runtime.reconcile_committed_meal_preparations(
            committed_kitchen_projection,
            source_revision=source_revision,
            owner_id=runtime_owner_id,
            fencing_generation=fencing_generation,
        )
    except Exception:
        runtime.invalidate()

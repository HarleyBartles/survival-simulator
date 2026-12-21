"""Coordinate the commit and runtime-recovery phases of one prepared Run advance."""

from dataclasses import dataclass
from collections.abc import Callable
from typing import Any
from uuid import UUID

from world.decision import DecisionError
from world.kitchen.runtime_projection import CommittedKitchenPreparationProjection
from world.models import Run
from world.run_runtime import RunRuntime
from world.runtime.advance import AdvanceBoundaryOutcome
from world.runtime.advance_delivery import reconcile_committed_advance_runtime
from world.runtime.unit_of_work import RunOperationContext, run_unit_of_work


@dataclass(frozen=True)
class AdvanceCommitOutcome:
    """Domain persistence facts required after its Run transaction commits."""

    response: dict[str, Any]
    new_decision_count: int
    meal_preparation_started: bool
    committed_kitchen_projection: CommittedKitchenPreparationProjection | None = None
    invalidate_runtime: bool = False


def coordinate_prepared_advance(
    run: Run,
    outcome: AdvanceBoundaryOutcome,
    *,
    runtime: RunRuntime | None,
    owner_id: UUID | None,
    fencing_generation: int | None,
    command_id: int | None,
    persist_boundary: Callable[[Run], AdvanceCommitOutcome],
    complete_no_future_work: Callable[[], dict[str, Any]],
) -> dict[str, Any]:
    """Commit a prepared boundary and reconcile its process-local runtime.

    `persist_boundary` applies the current service-owned SQL and domain projection
    sequence to the locked Run. This coordinator owns the transaction, revision
    and fence check, atomic command receipt, and post-commit runtime disposition.
    """
    if outcome.disposition == "replayed":
        return outcome.replay_response

    if outcome.result.get("no_future_work"):
        try:
            response = complete_no_future_work()
        except Exception:
            if runtime is not None:
                runtime.invalidate()
            raise
        if runtime is not None:
            runtime.invalidate()
        return response

    context = RunOperationContext(
        run_id=run.pk,
        operation="advance",
        expected_revision=outcome.source_revision,
        owner_id=owner_id,
        fencing_generation=fencing_generation,
        command_id=command_id,
    )
    try:
        with run_unit_of_work(context) as operation:
            current_run = operation.run
            if not operation.revision_matches:
                raise DecisionError("stale_state", "The run changed while SimPy was advancing")
            if owner_id is not None:
                from world.run_runtime_commands import assert_run_lease_locked

                assert_run_lease_locked(run.pk, owner_id, fencing_generation)
            committed = persist_boundary(current_run)
            if command_id is not None:
                from world.run_runtime_commands import complete_run_command_locked

                complete_run_command_locked(
                    current_run, command_id, owner_id, fencing_generation,
                    committed.response,
                )
    except Exception:
        if runtime is not None:
            runtime.invalidate()
        raise

    if committed.invalidate_runtime:
        if runtime is not None:
            runtime.invalidate()
        return committed.response

    reconcile_committed_advance_runtime(
        current_run,
        runtime,
        source_revision=outcome.source_revision,
        new_decision_count=committed.new_decision_count,
        meal_preparation_started=committed.meal_preparation_started,
        committed_kitchen_projection=committed.committed_kitchen_projection,
        runtime_owner_id=owner_id,
        fencing_generation=fencing_generation,
    )
    return committed.response

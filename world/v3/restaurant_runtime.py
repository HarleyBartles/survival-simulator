"""Reconstruct durable restaurant timers into the Run's shared environment."""

from world.models import Run, V3RestaurantOrder
from world.v3.runtime import RunRuntime


def restore_preparations(runtime: RunRuntime, run: Run) -> None:
    """Rebuild outstanding timers using their original absolute due times."""
    if run.execution_version != Run.ExecutionVersion.V3:
        raise ValueError("v3 restaurant timers require a v3 Run")
    for order_id, due_at in V3RestaurantOrder.objects.filter(
        run=run, status=V3RestaurantOrder.Status.PREPARING,
    ).order_by("preparation_due_at", "arrival_order").values_list("pk", "preparation_due_at"):
        if due_at < runtime.env.now:
            raise ValueError("overdue preparation must settle before runtime recovery advances")
        runtime.schedule_order(order_id, due_at)

"""Reconstruct durable restaurant timers into the Run's shared environment."""

from world.models import Run, V3RestaurantOrder
from world.v3.runtime import RunRuntime


def restore_restaurant_timers(runtime: RunRuntime, run: Run) -> None:
    """Rebuild travel and preparation timers using their original due times."""
    if run.execution_version != Run.ExecutionVersion.V3:
        raise ValueError("v3 restaurant timers require a v3 Run")
    timers = list(V3RestaurantOrder.objects.filter(
        run=run, status=V3RestaurantOrder.Status.PREPARING,
    ).values_list("pk", "preparation_due_at"))
    timers.extend(V3RestaurantOrder.objects.filter(
        run=run, status=V3RestaurantOrder.Status.TRAVELLING,
    ).values_list("pk", "arrival_due_at"))
    for order_id, due_at in sorted(timers, key=lambda item: (item[1], item[0])):
        if due_at < runtime.env.now:
            raise ValueError("overdue preparation must settle before runtime recovery advances")
        runtime.schedule_order(order_id, due_at)

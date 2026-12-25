"""Reconstruct durable restaurant timers into the Run's shared environment."""

from world.models import Run, V3RestaurantOrder
from world.v3.runtime import RunRuntime


def restaurant_timers(run: Run) -> dict[int, int]:
    """Project every active restaurant deadline from durable order state."""
    timers = {}
    for order_id, status, arrival_due_at, preparation_due_at, eating_due_at, patience_deadline in (
            V3RestaurantOrder.objects.filter(
                run=run,
                status__in=(V3RestaurantOrder.Status.PREPARING,
                            V3RestaurantOrder.Status.EATING,
                            V3RestaurantOrder.Status.TRAVELLING,
                            V3RestaurantOrder.Status.RETURNING,
                            V3RestaurantOrder.Status.WAITING),
            ).values_list("pk", "status", "arrival_due_at", "preparation_due_at", "eating_due_at",
                          "patience_deadline")):
        if status in (V3RestaurantOrder.Status.TRAVELLING,
                      V3RestaurantOrder.Status.RETURNING):
            due_at = arrival_due_at
        elif status == V3RestaurantOrder.Status.WAITING:
            due_at = patience_deadline
        elif status == V3RestaurantOrder.Status.EATING:
            due_at = eating_due_at
        else:
            due_at = preparation_due_at
        if due_at is None:
            raise ValueError("active restaurant order is missing its durable deadline")
        timers[order_id] = due_at
    return timers


def sync_restaurant_timers(runtime: RunRuntime, run: Run) -> None:
    """Replace environment restaurant timers from the committed SQL projection."""
    if run.execution_version != Run.ExecutionVersion.V3:
        raise ValueError("v3 restaurant timers require a v3 Run")
    timers = restaurant_timers(run)
    for order_id, due_at in sorted(timers.items(), key=lambda item: (item[1], item[0])):
        if due_at < runtime.env.now:
            raise ValueError("overdue restaurant work must settle before runtime recovery advances")
    runtime.replace_order_timers(timers)


def restore_restaurant_timers(runtime: RunRuntime, run: Run) -> None:
    """Rebuild every active restaurant deadline using its original due time."""
    sync_restaurant_timers(runtime, run)

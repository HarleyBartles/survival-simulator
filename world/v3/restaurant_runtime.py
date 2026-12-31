"""Reconstruct durable restaurant timers into the Run's shared environment."""

from world.models import Person, Run, V3RestaurantOrder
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
    sync_restaurant_slots(runtime, run)


def sync_restaurant_slots(runtime: RunRuntime, run: Run) -> None:
    """Rebuild occupied SimPy cook slots from current durable preparations."""
    if run.execution_version != Run.ExecutionVersion.V3:
        raise ValueError("v3 restaurant slots require a v3 Run")
    from world.v3.restaurant import effective_cook_slot_capacity
    cooks = tuple(Person.objects.filter(
        run=run, role=Person.Role.STAFF, job_code="cook",
    ).order_by("code").values_list("pk", flat=True))
    preparing = tuple(V3RestaurantOrder.objects.filter(
        run=run, status=V3RestaurantOrder.Status.PREPARING,
    ).select_related("cook").order_by(
        "cook_id", "ordered_at", "arrival_order", "pk",
    ).values_list("pk", "cook_id"))
    if any(cook_id is None for _, cook_id in preparing):
        raise ValueError("a preparing meal must reserve a cook slot")
    runtime.replace_restaurant_slots(
        cooks, effective_cook_slot_capacity(run), preparing,
    )


def restore_restaurant_timers(runtime: RunRuntime, run: Run) -> None:
    """Rebuild every active restaurant deadline using its original due time."""
    sync_restaurant_timers(runtime, run)

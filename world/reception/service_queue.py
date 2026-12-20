"""Persistence operations for demand-backed reception service work."""

from django.db.models import Max

from world.codex import STAFF_WORK_DEFINITIONS, StaffWorkEventName, StaffWorkName
from world.models import ReceptionServiceRequest, StaffTask, WorldEvent


def ensure_front_reception_service_task(run, reception, *, eligible_staff_codes):
    """Expose FIFO demand-backed tasks only for currently available service slots."""
    active_services = run.reception_service_requests.filter(
        status=ReceptionServiceRequest.Status.IN_SERVICE,
    ).count()
    available_slots = max(0, run.reception_service_capacity - active_services)
    if available_slots == 0:
        return set()

    requests = list(run.reception_service_requests.filter(
        status=ReceptionServiceRequest.Status.QUEUED,
    ).select_related("causal_event", "service_task").order_by("queued_at", "sequence"))
    if not requests:
        return set()

    definition = STAFF_WORK_DEFINITIONS[StaffWorkName.RECEPTION_SERVICE]
    eligible_codes = eligible_staff_codes(run, definition)
    created = False
    open_task_statuses = (
        StaffTask.Status.AVAILABLE, StaffTask.Status.OFFERED,
        StaffTask.Status.CLAIMED, StaffTask.Status.PAUSED,
    )
    for request in requests:
        if available_slots == 0:
            break
        if request.service_task_id and request.service_task.status in open_task_statuses:
            available_slots -= 1
            continue

        task_code = f"reception:{request.sequence:06}"
        available_at = run.simulation_time
        available_event = WorldEvent.objects.create(
            run=run,
            sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
            simulation_time=available_at, kind=StaffWorkEventName.AVAILABLE.value,
            actors=eligible_codes, location=reception,
            causal_event_sequence=request.causal_event.sequence,
            payload={"task_id": task_code,
                     "task_code": StaffWorkName.RECEPTION_SERVICE.value,
                     "request_id": request.code, "available_at": available_at},
        )
        task, _ = StaffTask.objects.update_or_create(
            run=run, code=task_code,
            defaults={
                "template_code": StaffWorkName.RECEPTION_SERVICE.value,
                "status": StaffTask.Status.AVAILABLE, "target": reception,
                "available_at": available_at,
                "expires_at": max(request.deadline_at, available_at + definition.demand_expiry_seconds),
                "causal_event": available_event, "owner": None, "offered_by": None,
                "offered_to": None, "offer_expires_at": None,
            },
        )
        request.service_task = task
        request.save(update_fields=["service_task"])
        created = True
        available_slots -= 1
    return set(eligible_codes) if created else set()


def reception_request_has_open_slot(run, request):
    """Allow acceptance only for queued requests inside the current FIFO slot prefix."""
    active_services = run.reception_service_requests.filter(
        status=ReceptionServiceRequest.Status.IN_SERVICE,
    ).count()
    available_slots = max(0, run.reception_service_capacity - active_services)
    if available_slots == 0:
        return False
    eligible_codes = list(run.reception_service_requests.filter(
        status=ReceptionServiceRequest.Status.QUEUED,
    ).order_by("queued_at", "sequence").values_list("code", flat=True)[:available_slots])
    return request.code in eligible_codes

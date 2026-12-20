"""Supporting lifecycle operations for staff-room co-allocation."""

from world.models import (
    Location,
    Person,
    StaffRoomAllocation,
    StaffRoomCoallocationRecipient,
    StaffRoomCoallocationRequest,
    StaffRoomCoallocationUpdate,
)


def coallocation_holders_match(request):
    if (request.room.run_id != request.run_id
            or request.requester.run_id != request.run_id):
        return False
    captured_rows = list(request.recipients.values_list(
        "holder__code", "allocation_event_sequence", "run_id", "holder__run_id",
    ))
    if any(recipient_run_id != request.run_id or holder_run_id != request.run_id
           for _code, _sequence, recipient_run_id, holder_run_id in captured_rows):
        return False
    captured = sorted((code, sequence) for code, sequence, _run_id, _holder_run_id in captured_rows)
    current_rows = list(StaffRoomAllocation.objects.filter(
        run=request.run, room=request.room,
    ).values_list("person__code", "causal_event__sequence", "causal_event__run_id", "person__run_id"))
    if any(event_run_id != request.run_id or person_run_id != request.run_id
           for _code, _sequence, event_run_id, person_run_id in current_rows):
        return False
    current = sorted((code, sequence) for code, sequence, _event_run_id, _person_run_id in current_rows)
    return bool(captured) and captured == current


def coallocation_requester_is_eligible(request):
    return (
        request.requester.role == Person.Role.STAFF
        and request.requester.run_id == request.run_id
        and request.run.staff_room_count == 6
        and not StaffRoomAllocation.objects.filter(
            run=request.run, person=request.requester,
        ).exists()
    )


def record_staff_room_coallocation_update(request, owner, audience, status, changed_at, room=None):
    defaults = {
        "changed_at": changed_at,
        "room": room if audience == StaffRoomCoallocationUpdate.Audience.REQUESTER
        and status == StaffRoomCoallocationUpdate.Status.APPROVED else None,
        "sleeping_entitlements": 1 if audience == StaffRoomCoallocationUpdate.Audience.REQUESTER
        and status == StaffRoomCoallocationUpdate.Status.APPROVED else None,
    }
    return StaffRoomCoallocationUpdate.objects.get_or_create(
        run=request.run, request=request, owner=owner, audience=audience, status=status,
        defaults=defaults,
    )[0]


def finish_staff_room_coallocation(request, status, changed_at, record_update, room=None, stale=False):
    request = StaffRoomCoallocationRequest.objects.select_for_update().select_related(
        "requester", "room",
    ).get(pk=request.pk)
    if request.status != StaffRoomCoallocationRequest.Status.PENDING:
        return False
    recipients = list(request.recipients.select_for_update().select_related("holder").order_by("id"))
    delivered_holders = [item.holder for item in recipients if item.delivered_at is not None]
    for recipient in recipients:
        if recipient.status not in (StaffRoomCoallocationRecipient.Status.PENDING,
                                    StaffRoomCoallocationRecipient.Status.DELIVERED):
            continue
        recipient.status = (StaffRoomCoallocationRecipient.Status.STALE if stale
                            else StaffRoomCoallocationRecipient.Status.CANCELLED)
        recipient.save(update_fields=["status"])
    request.status = status
    request.resolved_at = changed_at
    request.save(update_fields=["status", "resolved_at"])
    record_update(
        request, request.requester, StaffRoomCoallocationUpdate.Audience.REQUESTER,
        status, changed_at, room=room,
    )
    for holder in delivered_holders:
        record_update(
            request, holder, StaffRoomCoallocationUpdate.Audience.HOLDER,
            status, changed_at,
        )
    return True


def queue_staff_room_coallocation(run, requester, service_request, completion_event, *, record_update):
    if (not run.staff_room_count or requester.role != Person.Role.STAFF
            or run.staff_room_allocations.filter(person=requester).exists()
            or run.staff_room_coallocation_requests.filter(
                requester=requester, status=StaffRoomCoallocationRequest.Status.PENDING,
            ).exists()):
        return

    rooms = run.locations.select_for_update().filter(
        designated_staff_bedroom=True, sleeping_capacity__gte=2,
    ).order_by("code")
    candidates = []
    for room in rooms:
        holders = list(run.staff_room_allocations.filter(room=room)
                       .select_related("causal_event", "person").order_by("person__code"))
        if len(holders) != 1 or holders[0].person.role != Person.Role.STAFF:
            continue
        pending_proposals = StaffRoomCoallocationRequest.objects.filter(
            run=run, room=room, status=StaffRoomCoallocationRequest.Status.PENDING,
        ).count()
        candidates.append((pending_proposals, room.code, room, holders[0]))
    if not candidates:
        return
    _pending_count, _room_code, room, holder = min(candidates, key=lambda item: (item[0], item[1]))
    proposal = StaffRoomCoallocationRequest.objects.create(
        run=run, code=f"room-share:{service_request.code}", requester=requester, room=room,
        requested_at=completion_event.simulation_time,
        source_event_sequence=completion_event.sequence,
    )
    StaffRoomCoallocationRecipient.objects.create(
        run=run, request=proposal, holder=holder.person,
        allocation_event_sequence=holder.causal_event.sequence,
    )
    record_update(
        proposal, requester, StaffRoomCoallocationUpdate.Audience.REQUESTER,
        StaffRoomCoallocationUpdate.Status.PENDING, completion_event.simulation_time,
    )

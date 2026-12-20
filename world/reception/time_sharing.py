"""Supporting lifecycle operations for staff-room time-sharing."""

from world.codex import (
    ActivityKindName,
    ActivityName,
    PRESSURE_DEFINITIONS,
    PressureName,
    ReceptionQuestionName,
    StaffDutyStateName,
    next_staff_shift_start,
    staff_duty_context,
)
from world.knowledge import EvidencePredicate, EvidenceSubjectKind
from world.models import (
    Activity,
    Evidence,
    Person,
    ReceptionServiceRequest,
    StaffRoomAllocation,
    StaffRoomSleepingPlace,
    StaffRoomTimeShareConsent,
    StaffRoomTimeShareRequest,
    StaffRoomTimeShareReservation,
    StaffRoomTimeShareTransfer,
)
from world.pressures import pressure_decimal


def staff_room_time_sharing_contexts(run, people, *, finish_time_share):
    """Build private owner relay context and close stale proposals on observed mismatch."""
    if not run.staff_room_time_sharing_enabled:
        return {}
    people_by_id = {person.pk: person for person in people}
    asleep = set(Activity.objects.filter(
        run=run, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
        activity_code=ActivityName.SLEEP.value, status=Activity.Status.RUNNING,
    ).values_list("person_id", flat=True))
    contexts = {person_id: [] for person_id in people_by_id}
    requests = StaffRoomTimeShareRequest.objects.filter(
        run=run, status__in=[StaffRoomTimeShareRequest.Status.PENDING_HOLDER,
                             StaffRoomTimeShareRequest.Status.PENDING_REQUESTER,
                             StaffRoomTimeShareRequest.Status.APPROVED],
    ).select_related("requester", "holder", "sleeping_place__room").order_by("requested_at", "id")
    for request in requests:
        allocation = StaffRoomAllocation.objects.filter(
            run=run, sleeping_place=request.sleeping_place, person=request.holder,
        ).select_related("room", "causal_event").first()
        if (allocation is None
                or request.sleeping_place.generation != request.sleeping_place_generation
                or allocation.causal_event.sequence != request.holder_allocation_event_sequence):
            finish_time_share(
                request, StaffRoomTimeShareRequest.Status.STALE, run.simulation_time,
            )
            continue
        base = {
            "request_id": request.code,
            "interval_start_at": request.requested_at,
            "interval_end_at": request.interval_end_at,
            "generation": request.sleeping_place_generation,
            "allocation_event_sequence": request.holder_allocation_event_sequence,
        }
        holder_consent = request.consents.filter(role=StaffRoomTimeShareConsent.Role.HOLDER).first()
        requester_consent = request.consents.filter(role=StaffRoomTimeShareConsent.Role.REQUESTER).first()
        if request.status == StaffRoomTimeShareRequest.Status.PENDING_HOLDER and holder_consent:
            owner = people_by_id.get(request.holder_id)
            if (owner is not None and holder_consent.status in (
                    StaffRoomTimeShareConsent.Status.PENDING,
                    StaffRoomTimeShareConsent.Status.DELIVERED)):
                contexts[owner.pk].append({**base, "owner_id": owner.code,
                    "phase": "holder_consent", "requester_name": request.requester.name,
                    "response_deadline_at": holder_consent.response_deadline_at})
            owner = people_by_id.get(request.requester_id)
            if owner is not None:
                contexts[owner.pk].append({**base, "owner_id": owner.code, "phase": "requester_waiting"})
        elif request.status == StaffRoomTimeShareRequest.Status.PENDING_REQUESTER and requester_consent:
            owner = people_by_id.get(request.requester_id)
            if (owner is not None and requester_consent.status in (
                    StaffRoomTimeShareConsent.Status.PENDING,
                    StaffRoomTimeShareConsent.Status.DELIVERED)):
                contexts[owner.pk].append({**base, "owner_id": owner.code,
                    "phase": "requester_consent", "response_deadline_at": requester_consent.response_deadline_at})
            owner = people_by_id.get(request.holder_id)
            if owner is not None:
                contexts[owner.pk].append({**base, "owner_id": owner.code, "phase": "holder_waiting"})
        elif request.status == StaffRoomTimeShareRequest.Status.APPROVED:
            owner = people_by_id.get(request.requester_id)
            if owner is not None:
                contexts[owner.pk].append({**base, "owner_id": owner.code,
                    "phase": "requester_handover", "room_code": allocation.room.code,
                    "sleeping_place_ordinal": request.sleeping_place.ordinal})
            owner = people_by_id.get(request.holder_id)
            if owner is not None:
                ready = (run.simulation_time < request.interval_end_at
                         and owner.location_id != allocation.room_id and owner.pk not in asleep)
                contexts[owner.pk].append({**base, "owner_id": owner.code,
                    "phase": "holder_handover" if ready else "holder_waiting",
                    "requester_name": request.requester.name})
    for allocation in StaffRoomAllocation.objects.filter(
            run=run, sleeping_place__isnull=False,
    ).select_related("person", "room", "causal_event", "sleeping_place"):
        owner = people_by_id.get(allocation.person_id)
        if owner is None:
            continue
        transfer = StaffRoomTimeShareTransfer.objects.filter(
            run=run, sleeping_place=allocation.sleeping_place,
            successor=allocation.person, transfer_event=allocation.causal_event,
        ).select_related("request").first()
        if transfer is None:
            continue
        contexts[owner.pk].append({
            "request_id": transfer.request.code, "owner_id": owner.code,
            "phase": "successor_release", "interval_start_at": transfer.request.requested_at,
            "interval_end_at": transfer.request.interval_end_at,
            "generation": allocation.sleeping_place.generation,
            "allocation_event_sequence": allocation.causal_event.sequence,
            "room_code": allocation.room.code,
            "sleeping_place_ordinal": allocation.sleeping_place.ordinal,
        })
    return contexts


def assign_staff_room_sleeping_place(run, room):
    if not run.staff_room_time_sharing_enabled:
        return None
    return StaffRoomSleepingPlace.objects.select_for_update().filter(
        run=run, room=room,
    ).exclude(allocations__run=run).order_by("ordinal").first()


def time_share_requester_is_eligible(run, requester, requested_at, interval_end_at):
    policy_known = Evidence.objects.filter(
        run=run, owner=requester, subject_kind=EvidenceSubjectKind.WORLD.value,
        subject_code="hotel", predicate=EvidencePredicate.STAFF_ACCOMMODATION_POLICY.value,
        learned_at__lte=run.simulation_time,
    ).exists()
    return (requester.run_id == run.pk and requester.role == Person.Role.STAFF
            and requester.staff_schedule_code is not None
            and staff_duty_context(requester.staff_schedule_code, requested_at)[1]
            == StaffDutyStateName.OFF_SHIFT
            and interval_end_at == next_staff_shift_start(requester.staff_schedule_code, requested_at)
            and run.simulation_time < interval_end_at
            and pressure_decimal(requester.fatigue)
            >= pressure_decimal(PRESSURE_DEFINITIONS[PressureName.FATIGUE].offers_at)
            and not StaffRoomAllocation.objects.filter(run=run, person=requester).exists()
            and policy_known)


def queue_staff_room_time_share(run, requester, service_request, *, requester_is_eligible):
    """Create a holder consent only after the persisted reception response is delivered."""
    if (not run.staff_room_time_sharing_enabled
            or service_request.status != ReceptionServiceRequest.Status.DELIVERED
            or service_request.response_event_id is None
            or service_request.response_event.run_id != run.pk
            or service_request.inquiry.question_code != ReceptionQuestionName.STAFF_ROOM_TIME_SHARING.value):
        return None
    requested_at = service_request.inquiry.created_at
    interval_end_at = next_staff_shift_start(requester.staff_schedule_code, requested_at)
    if not requester_is_eligible(run, requester, requested_at, interval_end_at):
        return None
    candidates = []
    slots = StaffRoomSleepingPlace.objects.select_for_update().filter(
        run=run, room__designated_staff_bedroom=True,
        room__sleeping_capacity__gte=1,
    ).select_related("room").order_by("room__code", "ordinal")
    for slot in slots:
        if StaffRoomTimeShareReservation.objects.filter(sleeping_place=slot).exists():
            continue
        allocation = StaffRoomAllocation.objects.select_for_update().select_related(
            "person", "causal_event",
        ).filter(run=run, sleeping_place=slot).first()
        if (allocation is None or allocation.person_id == requester.pk
                or allocation.person.role != Person.Role.STAFF
                or allocation.causal_event.run_id != run.pk
                or slot.ordinal > (slot.room.sleeping_capacity or 0)):
            continue
        proposals = StaffRoomTimeShareRequest.objects.filter(sleeping_place=slot).count()
        candidates.append((proposals, slot.room.code, slot.ordinal, slot, allocation))
    if not candidates:
        return None
    _, _, _, slot, allocation = min(candidates, key=lambda item: item[:3])
    if (service_request.status != ReceptionServiceRequest.Status.DELIVERED
            or service_request.response_event_id is None
            or service_request.response_event.simulation_time != service_request.response_delivered_at):
        return None
    proposal = StaffRoomTimeShareRequest.objects.create(
        run=run, code=f"staff-time-share:{service_request.code}",
        sleeping_place=slot, reception_request=service_request,
        requester=requester, holder=allocation.person,
        requested_at=requested_at, interval_end_at=interval_end_at,
        sleeping_place_generation=slot.generation,
        holder_allocation_event_sequence=allocation.causal_event.sequence,
        status=StaffRoomTimeShareRequest.Status.PENDING_HOLDER,
        reception_response_event=service_request.response_event,
    )
    StaffRoomTimeShareReservation.objects.create(sleeping_place=slot, request=proposal)
    StaffRoomTimeShareConsent.objects.create(
        request=proposal, person=allocation.person, role=StaffRoomTimeShareConsent.Role.HOLDER,
    )
    return proposal


def finish_staff_room_time_share(request, status, at):
    request.status = status
    request.resolved_at = at
    request.save(update_fields=["status", "resolved_at"])
    StaffRoomTimeShareReservation.objects.filter(request=request).delete()
    request.consents.exclude(status__in=[StaffRoomTimeShareConsent.Status.EXPIRED,
                                         StaffRoomTimeShareConsent.Status.DECLINED,
                                         StaffRoomTimeShareConsent.Status.ACCEPTED]).update(
        status=StaffRoomTimeShareConsent.Status.CANCELLED,
    )


def time_share_holder_matches(request):
    allocation = StaffRoomAllocation.objects.filter(
        run=request.run, sleeping_place=request.sleeping_place, person=request.holder,
    ).select_related("causal_event").first()
    return bool(allocation is not None
                and request.sleeping_place.run_id == request.run_id
                and request.sleeping_place.generation == request.sleeping_place_generation
                and allocation.causal_event.run_id == request.run_id
                and allocation.causal_event.sequence == request.holder_allocation_event_sequence)

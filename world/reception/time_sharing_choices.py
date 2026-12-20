"""Persist staff room time-sharing choices inside the caller's Run transaction."""

from dataclasses import dataclass
from typing import Callable

from world.codex import (ActivityKindName, ActivityName, DecisionEventName,
                         StaffAccommodationEventName, StaffRoomTimeSharingOption)
from world.decision import DecisionError
from world.knowledge import (EvidenceKind, EvidencePredicate, EvidenceSubjectKind)
from world.models import (Activity, DecisionRequest, Evidence, Person, Run,
                          StaffRoomAllocation, StaffRoomSleepingPlace,
                          StaffRoomTimeShareConsent, StaffRoomTimeShareRequest,
                          StaffRoomTimeShareReservation, StaffRoomTimeShareTransfer,
                          WorldEvent)


@dataclass(frozen=True)
class PendingConsentResponse:
    proposal: StaffRoomTimeShareRequest
    consent: StaffRoomTimeShareConsent
    action: str


@dataclass(frozen=True)
class PendingHandover:
    proposal: StaffRoomTimeShareRequest
    allocation: StaffRoomAllocation


@dataclass(frozen=True)
class StaffRoomTimeSharingChoiceResult:
    event_kind: str
    option_payload: dict[str, object]
    next_event_sequence: int
    pending_consent_response: PendingConsentResponse | None
    pending_handover: PendingHandover | None


def apply_staff_room_time_sharing_choice(*, run: Run, person: Person,
                                         request: DecisionRequest,
                                         selected: StaffRoomTimeSharingOption,
                                         option_payload: dict[str, object],
                                         next_event_sequence: int,
                                         finish_staff_room_time_share: Callable,
                                         time_share_holder_matches: Callable
                                         ) -> StaffRoomTimeSharingChoiceResult:
    """Apply one frozen time-sharing action within the caller-owned transaction."""
    proposal = StaffRoomTimeShareRequest.objects.select_for_update().select_related(
        "requester", "holder", "sleeping_place__room", "reception_request",
        "reception_response_event",
    ).filter(run=run, code=selected.request_id).first()
    release_transfer = (StaffRoomTimeShareTransfer.objects.select_for_update().filter(
        request=proposal, run=run, successor=person,
        sleeping_place__generation=selected.sleeping_place_generation,
        transfer_event__sequence=selected.allocation_event_sequence,
    ).select_related("sleeping_place__room", "transfer_event").first()
        if proposal is not None and selected.action == "release" else None)
    if (proposal is None or not run.staff_room_time_sharing_enabled
            or (selected.action != "release" and (
                proposal.sleeping_place_generation != selected.sleeping_place_generation
                or proposal.holder_allocation_event_sequence != selected.allocation_event_sequence))
            or (selected.action == "release" and release_transfer is None)
            or (selected.action != "release" and (
                proposal.interval_end_at <= run.simulation_time
                or not time_share_holder_matches(proposal)))):
        raise DecisionError("stale_staff_room_time_share", "This private time-sharing choice is stale")

    private_payload = {"option_id": "private-staff-room-time-share",
                       "label": "Private accommodation choice",
                       "reason": "Your private accommodation choice was recorded."}
    pending_consent_response = None
    pending_handover = None
    event_kind = DecisionEventName.APPLIED.value

    if selected.action == "release":
        grant = StaffRoomAllocation.objects.select_for_update().select_related(
            "room", "causal_event",
        ).filter(run=run, sleeping_place=release_transfer.sleeping_place,
                 person=person, causal_event=release_transfer.transfer_event).first()
        active_sleep = Activity.objects.select_for_update().filter(
            run=run, person=person, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.SLEEP.value, status=Activity.Status.RUNNING,
        ).exists()
        if grant is None or active_sleep or person.location_id == grant.room_id:
            raise DecisionError("stale_staff_room_time_share_release",
                                "The temporary grant can be released only while awake and outside")
        option_payload.update({"room_code": grant.room.code, "outcome": "room_released"})
        release_event = WorldEvent.objects.create(
            run=run, sequence=next_event_sequence, simulation_time=run.simulation_time,
            kind=StaffAccommodationEventName.ROOM_RELEASED.value,
            actors=[person.code], location=person.location,
            causal_event_sequence=grant.causal_event.sequence,
            causal_decision=request, payload=option_payload.copy(),
        )
        next_event_sequence += 1
        Evidence.objects.create(
            run=run, owner=person, event=release_event,
            subject_kind=EvidenceSubjectKind.EVENT.value,
            subject_code=grant.room.code,
            predicate=EvidencePredicate.STAFF_ACCOMMODATION_OUTCOME.value,
            value={"outcome": "room_released", "room_code": grant.room.code},
            kind=EvidenceKind.EXPERIENCED.value,
            source=StaffAccommodationEventName.ROOM_RELEASED.value,
            learned_at=run.simulation_time, effective_at=run.simulation_time,
        )
        slot = StaffRoomSleepingPlace.objects.select_for_update().get(
            pk=grant.sleeping_place_id, run=run,
        )
        for pending in StaffRoomTimeShareRequest.objects.select_for_update().filter(
                sleeping_place=slot, holder=person,
                status__in=[StaffRoomTimeShareRequest.Status.PENDING_HOLDER,
                            StaffRoomTimeShareRequest.Status.PENDING_REQUESTER,
                            StaffRoomTimeShareRequest.Status.APPROVED]):
            finish_staff_room_time_share(
                pending, StaffRoomTimeShareRequest.Status.CANCELLED, run.simulation_time,
            )
        slot.generation += 1
        slot.save(update_fields=["generation"])
        grant.delete()
        event_kind = StaffAccommodationEventName.ROOM_RELEASED.value
    elif selected.action in ("holder_accept", "holder_decline", "requester_accept", "requester_decline"):
        role = (StaffRoomTimeShareConsent.Role.HOLDER
                if selected.action.startswith("holder_")
                else StaffRoomTimeShareConsent.Role.REQUESTER)
        expected_status = (StaffRoomTimeShareRequest.Status.PENDING_HOLDER
                           if role == StaffRoomTimeShareConsent.Role.HOLDER
                           else StaffRoomTimeShareRequest.Status.PENDING_REQUESTER)
        consent = StaffRoomTimeShareConsent.objects.select_for_update().filter(
            request=proposal, person=person, role=role,
            status=StaffRoomTimeShareConsent.Status.DELIVERED,
            response_deadline_at__gt=run.simulation_time,
        ).first()
        if (proposal.status != expected_status or consent is None
                or consent.delivered_at is None
                or run.simulation_time < consent.delivered_at):
            raise DecisionError("stale_staff_room_time_share_consent",
                                "This private consent request is no longer current")
        accepted = selected.action.endswith("accept")
        consent.status = (StaffRoomTimeShareConsent.Status.ACCEPTED if accepted
                          else StaffRoomTimeShareConsent.Status.DECLINED)
        consent.responded_at = run.simulation_time
        pending_consent_response = PendingConsentResponse(proposal, consent, selected.action)
        option_payload = private_payload
    elif selected.action == "cancel":
        if (person.pk not in (proposal.requester_id, proposal.holder_id)
                or proposal.status not in (StaffRoomTimeShareRequest.Status.PENDING_HOLDER,
                                           StaffRoomTimeShareRequest.Status.PENDING_REQUESTER,
                                           StaffRoomTimeShareRequest.Status.APPROVED)):
            raise DecisionError("stale_staff_room_time_share_cancel",
                                "This agreement can no longer be cancelled")
        finish_staff_room_time_share(
            proposal, StaffRoomTimeShareRequest.Status.CANCELLED, run.simulation_time,
        )
        option_payload = private_payload
    elif selected.action == "handover":
        allocation = StaffRoomAllocation.objects.select_for_update().select_related(
            "room", "causal_event",
        ).filter(run=run, sleeping_place=proposal.sleeping_place,
                 person=proposal.holder).first()
        active_sleep = Activity.objects.select_for_update().filter(
            run=run, person=person, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.SLEEP.value, status=Activity.Status.RUNNING,
        ).exists()
        consents = {item.role: item.status for item in proposal.consents.select_for_update()}
        if (proposal.status != StaffRoomTimeShareRequest.Status.APPROVED
                or person.pk != proposal.holder_id or allocation is None or active_sleep
                or person.location_id == proposal.sleeping_place.room_id
                or run.simulation_time >= proposal.interval_end_at
                or consents.get(StaffRoomTimeShareConsent.Role.HOLDER)
                != StaffRoomTimeShareConsent.Status.ACCEPTED
                or consents.get(StaffRoomTimeShareConsent.Role.REQUESTER)
                != StaffRoomTimeShareConsent.Status.ACCEPTED
                or StaffRoomAllocation.objects.filter(run=run, person=proposal.requester).exists()
                or proposal.sleeping_place.ordinal > (proposal.sleeping_place.room.sleeping_capacity or 0)):
            raise DecisionError("stale_staff_room_time_share_handover",
                                "The awake, outside handover conditions no longer hold")
        pending_handover = PendingHandover(proposal, allocation)
        option_payload = private_payload
    else:
        raise DecisionError("invalid_staff_room_time_share_action",
                            "This private time-sharing choice is not supported")

    return StaffRoomTimeSharingChoiceResult(
        event_kind=event_kind, option_payload=option_payload,
        next_event_sequence=next_event_sequence,
        pending_consent_response=pending_consent_response,
        pending_handover=pending_handover,
    )


def finalize_staff_room_time_sharing_choice(*, run: Run, request: DecisionRequest,
                                             applied_event: WorldEvent,
                                             result: StaffRoomTimeSharingChoiceResult,
                                             next_event_sequence: int,
                                             finish_staff_room_time_share: Callable) -> int:
    """Persist consent linkage or transfer after the coordinator's applied event."""
    pending_consent = result.pending_consent_response
    if pending_consent is not None:
        proposal, consent, action = pending_consent.proposal, pending_consent.consent, pending_consent.action
        consent.response_event = applied_event
        consent.save(update_fields=["status", "responded_at", "response_event"])
        if action == "holder_accept":
            proposal.status = StaffRoomTimeShareRequest.Status.PENDING_REQUESTER
            proposal.save(update_fields=["status"])
            StaffRoomTimeShareConsent.objects.create(
                request=proposal, person=proposal.requester,
                role=StaffRoomTimeShareConsent.Role.REQUESTER,
            )
        elif action == "requester_accept":
            proposal.status = StaffRoomTimeShareRequest.Status.APPROVED
            proposal.save(update_fields=["status"])
        else:
            finish_staff_room_time_share(
                proposal, StaffRoomTimeShareRequest.Status.DECLINED, run.simulation_time,
            )

    pending_handover = result.pending_handover
    if pending_handover is not None:
        proposal, allocation = pending_handover.proposal, pending_handover.allocation
        source_allocation_event = allocation.causal_event
        transfer_event = WorldEvent.objects.create(
            run=run, sequence=next_event_sequence, simulation_time=run.simulation_time,
            kind=StaffAccommodationEventName.ROOM_TRANSFERRED.value,
            actors=sorted([proposal.holder.code, proposal.requester.code]),
            location=allocation.room,
            causal_event_sequence=source_allocation_event.sequence,
            causal_decision=request,
            payload={"room_code": allocation.room.code,
                     "sleeping_place_ordinal": proposal.sleeping_place.ordinal,
                     "previous_holder_id": proposal.holder.code,
                     "successor_id": proposal.requester.code},
        )
        next_event_sequence += 1
        allocation.person = proposal.requester
        allocation.allocated_at = run.simulation_time
        allocation.causal_event = transfer_event
        allocation.save(update_fields=["person", "allocated_at", "causal_event"])
        StaffRoomTimeShareTransfer.objects.create(
            request=proposal, run=run, sleeping_place=proposal.sleeping_place,
            previous_holder=proposal.holder, successor=proposal.requester,
            transferred_at=run.simulation_time,
            source_allocation_event=source_allocation_event,
            transfer_event=transfer_event,
        )
        slot = StaffRoomSleepingPlace.objects.select_for_update().get(
            pk=proposal.sleeping_place_id, run=run,
        )
        slot.generation += 1
        slot.save(update_fields=["generation"])
        proposal.status = StaffRoomTimeShareRequest.Status.TRANSFERRED
        proposal.resolved_at = run.simulation_time
        proposal.save(update_fields=["status", "resolved_at"])
        StaffRoomTimeShareReservation.objects.filter(request=proposal).delete()
    return next_event_sequence

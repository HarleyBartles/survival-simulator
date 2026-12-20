"""Persist staff-room co-allocation choices within the caller's Run transaction."""

from dataclasses import dataclass
from typing import Callable

from world.codex import StaffRoomCoallocationOption
from world.decision import DecisionError
from world.models import (Location, Person, Run, StaffRoomAllocation,
                          StaffRoomCoallocationRecipient, StaffRoomCoallocationRequest,
                          WorldEvent)


@dataclass(frozen=True)
class PendingCoallocationApproval:
    proposal: StaffRoomCoallocationRequest
    room: Location


@dataclass(frozen=True)
class StaffRoomCoallocationChoiceResult:
    option_payload: dict[str, object]
    pending_approval: PendingCoallocationApproval | None


def apply_staff_room_coallocation_choice(
        *, run: Run, person: Person, selected: StaffRoomCoallocationOption,
        finish_staff_room_coallocation: Callable,
        coallocation_holders_match: Callable,
        coallocation_requester_is_eligible: Callable,
) -> StaffRoomCoallocationChoiceResult:
    """Apply one private holder response inside the coordinator's transaction."""
    recipient = StaffRoomCoallocationRecipient.objects.select_for_update().select_related(
        "request__requester", "request__room", "holder",
    ).filter(run=run, request__code=selected.request_id, holder=person).first()
    if (recipient is None
            or recipient.status != StaffRoomCoallocationRecipient.Status.DELIVERED
            or recipient.request.status != StaffRoomCoallocationRequest.Status.PENDING
            or recipient.delivered_at is None
            or recipient.response_deadline_at is None
            or recipient.response_deadline_at <= run.simulation_time):
        raise DecisionError("stale_staff_room_coallocation_response",
                            "This private room proposal is no longer awaiting your response")
    proposal = StaffRoomCoallocationRequest.objects.select_for_update().select_related(
        "requester", "room",
    ).get(pk=recipient.request_id)
    # Keep the standard applied-decision event for causality, but do not write
    # the private response, request ID, or selected action into its payload.
    option_payload = {
        "option_id": "private-staff-room-response",
        "label": "Private accommodation response",
        "reason": "Your response was recorded privately.",
    }
    pending_approval = None
    if not coallocation_holders_match(proposal):
        finish_staff_room_coallocation(
            proposal, StaffRoomCoallocationRequest.Status.CANCELLED,
            run.simulation_time, stale=True,
        )
    elif not coallocation_requester_is_eligible(proposal):
        finish_staff_room_coallocation(
            proposal, StaffRoomCoallocationRequest.Status.NOT_COMPLETED,
            run.simulation_time,
        )
    elif selected.action == "decline":
        recipient.status = StaffRoomCoallocationRecipient.Status.DECLINED
        recipient.responded_at = run.simulation_time
        recipient.save(update_fields=["status", "responded_at"])
        finish_staff_room_coallocation(
            proposal, StaffRoomCoallocationRequest.Status.NOT_APPROVED,
            run.simulation_time,
        )
    else:
        recipient.status = StaffRoomCoallocationRecipient.Status.ACCEPTED
        recipient.responded_at = run.simulation_time
        recipient.save(update_fields=["status", "responded_at"])
        all_recipients = list(proposal.recipients.select_for_update().order_by("id"))
        if all(item.status == StaffRoomCoallocationRecipient.Status.ACCEPTED
               for item in all_recipients):
            requester_eligible = coallocation_requester_is_eligible(proposal)
            room = Location.objects.select_for_update().filter(
                pk=proposal.room_id, run=run, designated_staff_bedroom=True,
                sleeping_capacity__gte=1,
            ).first()
            active_grants = (StaffRoomAllocation.objects.select_for_update().filter(
                run=run, room=proposal.room,
            ).count() if room is not None else 0)
            room_limit = min(2, room.sleeping_capacity) if room is not None else 0
            if not requester_eligible or room is None or active_grants >= room_limit:
                finish_staff_room_coallocation(
                    proposal, StaffRoomCoallocationRequest.Status.NOT_COMPLETED,
                    run.simulation_time,
                )
            elif not coallocation_holders_match(proposal):
                finish_staff_room_coallocation(
                    proposal, StaffRoomCoallocationRequest.Status.CANCELLED,
                    run.simulation_time, stale=True,
                )
            else:
                pending_approval = PendingCoallocationApproval(proposal, room)
    return StaffRoomCoallocationChoiceResult(option_payload, pending_approval)


def finalize_staff_room_coallocation_choice(
        *, run: Run, result: StaffRoomCoallocationChoiceResult,
        applied_event: WorldEvent, finish_staff_room_coallocation: Callable,
        assign_staff_room_sleeping_place: Callable) -> None:
    """Create an approved grant only after its generic causal event exists."""
    if result.pending_approval is None:
        return
    proposal = result.pending_approval.proposal
    room = result.pending_approval.room
    StaffRoomAllocation.objects.create(
        run=run, person=proposal.requester, room=room,
        allocated_at=run.simulation_time, causal_event=applied_event,
        sleeping_place=assign_staff_room_sleeping_place(run, room),
    )
    finish_staff_room_coallocation(
        proposal, StaffRoomCoallocationRequest.Status.APPROVED,
        run.simulation_time, room=room,
    )

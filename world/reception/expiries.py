"""Apply persisted expiry events for staff sleeping arrangements."""

from world.codex import StaffAccommodationEventName
from world.decision import DecisionError
from world.knowledge import EvidenceKind, EvidencePredicate, EvidenceSubjectKind
from world.models import (
    Evidence,
    StaffRoomCoallocationRecipient,
    StaffRoomCoallocationRequest,
    StaffRoomOffer,
    StaffRoomTimeShareConsent,
    StaffRoomTimeShareRequest,
)


def apply_staff_room_expiries(
        *, run, result, room_offer_expiry_sequences,
        finish_staff_room_coallocation, finish_staff_room_time_share):
    """Apply the staff-room expiry events in their existing phase order.

    The caller retains the Run transaction, event persistence, and runtime
    ownership. Finish callbacks are resolved by the service coordinator.
    """
    for item in result["events"]:
        if item["kind"] != "staff_room_coallocation_expired":
            continue
        recipient = StaffRoomCoallocationRecipient.objects.select_for_update().select_related(
            "request",
        ).filter(
            run=run, pk=item["recipient_id"], request__code=item["request_id"],
            status=StaffRoomCoallocationRecipient.Status.DELIVERED,
            response_deadline_at=item["time"],
        ).first()
        if recipient is None or item["time"] != run.simulation_time:
            raise DecisionError("stale_staff_room_coallocation_expiry",
                                "The delivered holder proposal is no longer pending at its deadline")
        recipient.status = StaffRoomCoallocationRecipient.Status.EXPIRED
        recipient.save(update_fields=["status"])
        finish_staff_room_coallocation(
            recipient.request, StaffRoomCoallocationRequest.Status.NOT_APPROVED,
            item["time"],
        )
    for item in result["events"]:
        if item["kind"] == "staff_room_time_share_consent_expired":
            consent = StaffRoomTimeShareConsent.objects.select_for_update().select_related(
                "request",
            ).filter(
                request__run=run, request__code=item["request_id"],
                pk=item["consent_id"], status=StaffRoomTimeShareConsent.Status.DELIVERED,
                response_deadline_at=item["time"],
            ).first()
            if consent is None or item["time"] != run.simulation_time:
                raise DecisionError("stale_staff_room_time_share_expiry",
                                    "The consent is no longer pending at its recorded deadline")
            consent.status = StaffRoomTimeShareConsent.Status.EXPIRED
            consent.save(update_fields=["status"])
            finish_staff_room_time_share(
                consent.request, StaffRoomTimeShareRequest.Status.EXPIRED, item["time"],
            )
        elif item["kind"] == "staff_room_time_share_interval_expired":
            proposal = StaffRoomTimeShareRequest.objects.select_for_update().filter(
                run=run, code=item["request_id"],
                status__in=[StaffRoomTimeShareRequest.Status.PENDING_HOLDER,
                            StaffRoomTimeShareRequest.Status.PENDING_REQUESTER,
                            StaffRoomTimeShareRequest.Status.APPROVED],
                interval_end_at=item["time"],
            ).first()
            if proposal is None or item["time"] != run.simulation_time:
                raise DecisionError("stale_staff_room_time_share_interval_expiry",
                                    "The proposed interval is no longer active at its endpoint")
            finish_staff_room_time_share(
                proposal, StaffRoomTimeShareRequest.Status.EXPIRED, item["time"],
            )
    for item in result["events"]:
        if item["kind"] != StaffAccommodationEventName.ROOM_EXPIRED.value:
            continue
        source_sequence = item["causal_event_sequence"]
        expiry_sequence = room_offer_expiry_sequences.get(source_sequence)
        if expiry_sequence is None:
            raise DecisionError("staff_room_expiry_event_missing",
                                "A room expiry event was not persisted")
        offer = StaffRoomOffer.objects.select_for_update().select_related("owner").filter(
            run=run, causal_event__sequence=source_sequence,
            status=StaffRoomOffer.Status.PENDING, expires_at=item["time"],
        ).first()
        if offer is None or item["time"] != run.simulation_time:
            raise DecisionError("stale_staff_room_expiry",
                                "The staff room offer is no longer pending at its deadline")
        offer.status = StaffRoomOffer.Status.EXPIRED
        offer.save(update_fields=["status"])
        expiry_event = run.events.get(sequence=expiry_sequence)
        Evidence.objects.get_or_create(
            run=run, owner=offer.owner, event=expiry_event,
            subject_kind=EvidenceSubjectKind.EVENT.value, subject_code=offer.code,
            predicate=EvidencePredicate.STAFF_ACCOMMODATION_OUTCOME.value,
            defaults={
                "value": {"offer_id": offer.code, "outcome": "no_response"},
                "kind": EvidenceKind.EXPERIENCED.value,
                "source": StaffAccommodationEventName.ROOM_EXPIRED.value,
                "learned_at": item["time"], "effective_at": item["time"],
            },
        )

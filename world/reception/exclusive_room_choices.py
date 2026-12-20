"""Persist exclusive staff-room allocation and voluntary release choices."""

from dataclasses import dataclass
from typing import Callable

from world.codex import (ActivityKindName, ActivityName, ReceptionQuestionName,
                         StaffAccommodationEventName, StaffRoomOfferActionName,
                         StaffRoomOfferOption, StaffRoomReleaseOption)
from world.decision import DecisionError
from world.knowledge import EvidenceKind, EvidencePredicate, EvidenceSubjectKind
from world.models import (Activity, DecisionRequest, Evidence, Location, Person, Run,
                          StaffRoomAllocation, StaffRoomOffer,
                          StaffRoomSleepingPlace, StaffRoomTimeShareRequest, WorldEvent)
from world.pressures import pressure_decimal


@dataclass(frozen=True)
class ExclusiveRoomChoiceResult:
    next_event_sequence: int
    option_payload: dict[str, object]
    event_kind: str | None
    retry_person_codes: frozenset[str]


def apply_exclusive_room_choice(
        *, run: Run, person: Person, request: DecisionRequest,
        selected: StaffRoomOfferOption | StaffRoomReleaseOption,
        option_payload: dict[str, object], next_event_sequence: int,
        assign_staff_room_sleeping_place: Callable,
        finish_staff_room_time_share: Callable,
        fatigue_offer_at: float,
) -> ExclusiveRoomChoiceResult:
    """Apply one exclusive offer/release response inside the coordinator transaction."""
    retry_person_codes: set[str] = set()
    event_kind = None

    if isinstance(selected, StaffRoomOfferOption):
        offer = StaffRoomOffer.objects.select_for_update().select_related(
            "owner", "room", "causal_event", "request__inquiry",
        ).filter(run=run, code=selected.offer_id).first()
        if (offer is None or offer.owner_id != person.pk
                or offer.request.inquiry.question_code
                != ReceptionQuestionName.STAFF_ACCOMMODATION.value
                or offer.status != StaffRoomOffer.Status.PENDING
                or offer.expires_at <= run.simulation_time
                or offer.room.code != selected.room_code):
            raise DecisionError("stale_staff_room_offer",
                                "The staff room offer is no longer available to this person")
        if selected.action == StaffRoomOfferActionName.ACCEPT:
            current_room_code = StaffRoomAllocation.objects.filter(
                run=run, person=person,
            ).values_list("room__code", flat=True).first()
            room = Location.objects.select_for_update().filter(
                pk=offer.room_id, run=run, party_code="", sleeping_capacity__isnull=False,
                designated_staff_bedroom=bool(run.staff_room_count),
            ).exclude(occupants__run=run).first()
            already_allocated = StaffRoomAllocation.objects.filter(
                run=run, room_id=offer.room_id,
            ).exists()
            if current_room_code is not None:
                raise DecisionError("staff_room_already_allocated",
                                    "This staff member already has a personal room")
            if room is None or already_allocated:
                offer.status = StaffRoomOffer.Status.UNAVAILABLE
                event_kind = StaffAccommodationEventName.ROOM_UNAVAILABLE.value
                outcome = "room_no_longer_available"
            else:
                offer.status = StaffRoomOffer.Status.ACCEPTED
                event_kind = StaffAccommodationEventName.ROOM_ACCEPTED.value
                outcome = "allocated"
        else:
            room = offer.room
            offer.status = StaffRoomOffer.Status.DECLINED
            event_kind = StaffAccommodationEventName.ROOM_DECLINED.value
            outcome = "declined"
        offer.responded_at = run.simulation_time
        offer.save(update_fields=["status", "responded_at"])
        outcome_event = WorldEvent.objects.create(
            run=run, sequence=next_event_sequence, simulation_time=run.simulation_time,
            kind=event_kind, actors=[person.code], location=person.location,
            causal_event_sequence=offer.causal_event.sequence,
            causal_decision=request,
            payload={"offer_id": offer.code, "room_code": offer.room.code,
                     "outcome": outcome},
        )
        next_event_sequence += 1
        if offer.status == StaffRoomOffer.Status.ACCEPTED:
            StaffRoomAllocation.objects.create(
                run=run, person=person, room=room, allocated_at=run.simulation_time,
                causal_event=outcome_event,
                sleeping_place=assign_staff_room_sleeping_place(run, room),
            )
            retry_person_codes.add(person.code)
        Evidence.objects.create(
            run=run, owner=person, event=outcome_event,
            subject_kind=EvidenceSubjectKind.EVENT.value, subject_code=offer.code,
            predicate=EvidencePredicate.STAFF_ACCOMMODATION_OUTCOME.value,
            value={"offer_id": offer.code, "outcome": outcome,
                   "room_code": (offer.room.code if offer.status == StaffRoomOffer.Status.ACCEPTED
                                 else None)},
            kind=EvidenceKind.EXPERIENCED.value, source=event_kind,
            learned_at=run.simulation_time, effective_at=run.simulation_time,
        )
        option_payload.update({"offer_id": offer.code,
                               "staff_room_action": selected.action.value,
                               "outcome": outcome})
    else:
        owner = Person.objects.select_for_update().select_related("location").get(
            pk=person.pk, run=run,
        )
        grant = StaffRoomAllocation.objects.select_for_update().select_related(
            "room", "causal_event",
        ).filter(run=run, person=owner).first()
        active_sleep = Activity.objects.select_for_update().filter(
            run=run, person=owner, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.SLEEP.value, status=Activity.Status.RUNNING,
        ).exists()
        if (owner.role != Person.Role.STAFF or grant is None
                or grant.causal_event.run_id != run.pk
                or grant.room.code != selected.room_code
                or grant.causal_event.sequence != selected.allocation_event_sequence
                or owner.location.code == grant.room.code or active_sleep
                or pressure_decimal(owner.fatigue) >= pressure_decimal(fatigue_offer_at)):
            raise DecisionError("stale_staff_room_release",
                                "The owner's rested, awake room grant is no longer releasable")
        option_payload.update({"room_code": grant.room.code, "outcome": "room_released"})
        release_event = WorldEvent.objects.create(
            run=run, sequence=next_event_sequence, simulation_time=run.simulation_time,
            kind=StaffAccommodationEventName.ROOM_RELEASED.value,
            actors=[owner.code], location=owner.location,
            causal_event_sequence=grant.causal_event.sequence,
            causal_decision=request, payload=option_payload.copy(),
        )
        next_event_sequence += 1
        Evidence.objects.create(
            run=run, owner=owner, event=release_event,
            subject_kind=EvidenceSubjectKind.EVENT.value,
            subject_code=grant.room.code,
            predicate=EvidencePredicate.STAFF_ACCOMMODATION_OUTCOME.value,
            value={"outcome": "room_released", "room_code": grant.room.code},
            kind=EvidenceKind.EXPERIENCED.value,
            source=StaffAccommodationEventName.ROOM_RELEASED.value,
            learned_at=run.simulation_time, effective_at=run.simulation_time,
        )
        if grant.sleeping_place_id is not None:
            slot = StaffRoomSleepingPlace.objects.select_for_update().get(
                pk=grant.sleeping_place_id, run=run,
            )
            for proposal in StaffRoomTimeShareRequest.objects.select_for_update().filter(
                    sleeping_place=slot, holder=owner,
                    status__in=[StaffRoomTimeShareRequest.Status.PENDING_HOLDER,
                                StaffRoomTimeShareRequest.Status.PENDING_REQUESTER,
                                StaffRoomTimeShareRequest.Status.APPROVED]):
                finish_staff_room_time_share(
                    proposal, StaffRoomTimeShareRequest.Status.CANCELLED, run.simulation_time,
                )
            slot.generation += 1
            slot.save(update_fields=["generation"])
        grant.delete()

    return ExclusiveRoomChoiceResult(
        next_event_sequence=next_event_sequence,
        option_payload=option_payload,
        event_kind=event_kind,
        retry_person_codes=frozenset(retry_person_codes),
    )

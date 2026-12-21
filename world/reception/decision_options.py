"""Pure D1 option construction for reception inquiries and service waits."""

from collections.abc import Mapping, Set
from dataclasses import dataclass
from typing import Any

from world.codex import (
    PRESSURE_DEFINITIONS,
    ActivityInterruptionContext,
    PersonState,
    PressureName,
    ReceptionInquiryNeedContext,
    ReceptionInquiryOption,
    ReceptionQuestionName,
    ReceptionServiceWaitContext,
    ReceptionServiceWaitOption,
    ReceptionServiceWaitActionName,
    ReceptionInquiryStatusName,
    StaffAccommodationRequestOption,
    StaffDutyStateName,
    StaffRoomCoallocationOption,
    StaffRoomOfferActionName,
    StaffRoomOfferContext,
    StaffRoomOfferOption,
    StaffRoomReleaseOption,
    StaffRoomTimeSharingContext,
    StaffRoomTimeSharingOption,
    StaffRoomTimeSharingRequestOption,
    next_staff_shift_start,
)


ReceptionDecisionOption = ReceptionInquiryOption | ReceptionServiceWaitOption


@dataclass(frozen=True)
class ReceptionDecisionOptionSet:
    """Ordered reception options and the valid queue pair that takes priority."""

    options: tuple[ReceptionDecisionOption, ...]
    priority_wait_options: tuple[ReceptionServiceWaitOption, ...]


ReceptionAccommodationOption = (
    StaffRoomTimeSharingRequestOption
    | StaffAccommodationRequestOption
    | StaffRoomOfferOption
    | StaffRoomCoallocationOption
    | StaffRoomTimeSharingOption
    | StaffRoomReleaseOption
)


@dataclass(frozen=True)
class ReceptionAccommodationOptionSet:
    """Ordered owner-scoped staff accommodation alternatives."""

    options: tuple[ReceptionAccommodationOption, ...]


def build_reception_accommodation_options(
    *,
    person: PersonState,
    simulation_time: int,
    reception_location: Mapping[str, Any] | None,
    reachable_location_codes: Set[str],
    interruption: ActivityInterruptionContext | None,
    can_start_request: bool,
    staff_accommodation_policy_known: bool,
    staff_room_time_sharing_enabled: bool,
    staff_room_coallocation_enabled: bool,
    staff_room_offer: Mapping[str, Any] | None,
    staff_room_coallocation: Mapping[str, Any] | None,
    staff_room_time_sharing: list[Mapping[str, Any]] | None,
) -> ReceptionAccommodationOptionSet:
    """Build owner-scoped staff accommodation choices from resolved boundary facts."""
    options: list[ReceptionAccommodationOption] = []

    if (staff_room_time_sharing_enabled and person.role == "staff"
            and person.staff_profile is not None
            and person.staff_profile.duty_state == StaffDutyStateName.OFF_SHIFT
            and person.needs.get(PressureName.FATIGUE.value, 0)
            >= PRESSURE_DEFINITIONS[PressureName.FATIGUE].offers_at
            and person.personal_room_code is None and staff_accommodation_policy_known
            and "reception" in person.known_location_codes
            and "reception" in reachable_location_codes and reception_location is not None
            and "staff" in reception_location.get("access_roles", []) and can_start_request):
        interval_end = next_staff_shift_start(person.staff_profile.schedule_code, simulation_time)
        if interval_end > simulation_time:
            options.append(StaffRoomTimeSharingRequestOption(
                id=f"staff-room-time-share-request:{person.id}:{simulation_time}",
                kind="staff_room_time_sharing_request", target_location_name=reception_location["name"],
                interval_start_at=simulation_time, interval_end_at=interval_end,
                interrupts_activity=interruption,
                reason=("You are off shift, meet the sleep threshold, have no personal staff room, know "
                        "the accommodation policy, and can reach reception. Reception will ask an existing "
                        "holder privately; agreeing only permits a later explicit handover, and the requested "
                        "window ends when your next shift begins."),
                label="Ask reception about time-sharing a staff sleeping place",
            ))

    if (person.role == "staff" and person.staff_profile is not None
            and person.staff_profile.duty_state == StaffDutyStateName.OFF_SHIFT
            and person.needs.get(PressureName.FATIGUE.value, 0)
            >= PRESSURE_DEFINITIONS[PressureName.FATIGUE].offers_at
            and person.personal_room_code is None and staff_accommodation_policy_known
            and staff_room_offer is None
            and "reception" in person.known_location_codes
            and "reception" in reachable_location_codes and reception_location is not None
            and "staff" in reception_location.get("access_roles", []) and can_start_request):
        options.append(StaffAccommodationRequestOption(
            id=f"staff-accommodation-request:{person.id}:{simulation_time}",
            kind="staff_accommodation_request", target_location_name=reception_location["name"],
            interrupts_activity=interruption,
            reason=("You are off shift, your fatigue meets the sleep threshold, you have no personal room, "
                    "you know reception arranges staff accommodation, and you can reach the desk. "
                    + ("If no private designated room is available, reception may ask each current holder "
                       "privately; sharing requires unanimous consent, lasts for the run, and each holder can "
                       "release only their own grant."
                       if staff_room_coallocation_enabled else "")),
            label=("Ask reception about a private staff room or possible shared place"
                   if staff_room_coallocation_enabled else "Ask reception about staff accommodation"),
            estimated_duration_seconds=0,
        ))

    offer_context = (StaffRoomOfferContext.model_validate(staff_room_offer)
                     if staff_room_offer is not None else None)
    if (offer_context is not None and person.role == "staff"
            and offer_context.owner_id == person.id):
        options.extend((
            StaffRoomOfferOption(
                id=f"staff-room-offer:{offer_context.offer_id}:accept", kind="staff_room_offer",
                offer_id=offer_context.offer_id, action=StaffRoomOfferActionName.ACCEPT,
                room_code=offer_context.room_code,
                reason="Reception offered this room to you. Accepting grants your personal use only if it remains available.",
                label="Accept the offered staff room", estimated_duration_seconds=0,
            ),
            StaffRoomOfferOption(
                id=f"staff-room-offer:{offer_context.offer_id}:decline", kind="staff_room_offer",
                offer_id=offer_context.offer_id, action=StaffRoomOfferActionName.DECLINE,
                room_code=offer_context.room_code,
                reason="You may decline this room and keep your current accommodation.",
                label="Decline the offered staff room", estimated_duration_seconds=0,
            ),
        ))

    if staff_room_coallocation is not None and staff_room_coallocation.get("owner_id") == person.id:
        options.extend((
            StaffRoomCoallocationOption(
                id=f"room-share:{staff_room_coallocation['request_id']}:accept",
                kind="staff_room_coallocation", request_id=staff_room_coallocation["request_id"],
                action="accept", reason=(f"{staff_room_coallocation['requester_name']} asks to join your own "
                                         "allocated staff bedroom. Your grant lasts for the run, and you may "
                                         "release only your own."),
                label="Accept the shared staff room",
            ),
            StaffRoomCoallocationOption(
                id=f"room-share:{staff_room_coallocation['request_id']}:decline",
                kind="staff_room_coallocation", request_id=staff_room_coallocation["request_id"],
                action="decline", reason=("You may decline without changing your allocation; your response "
                                           "stays private from the requester."),
                label="Decline the shared staff room",
            ),
        ))

    for time_share in staff_room_time_sharing or []:
        if time_share.get("owner_id") != person.id:
            continue
        context = StaffRoomTimeSharingContext.model_validate(time_share)
        if context.phase == "holder_consent":
            options.extend((
                StaffRoomTimeSharingOption(
                    id=f"time-share:{context.request_id}:holder-accept", kind="staff_room_time_sharing",
                    request_id=context.request_id, action="holder_accept",
                    sleeping_place_generation=time_share["generation"],
                    allocation_event_sequence=time_share["allocation_event_sequence"],
                    reason=(f"{context.requester_name} asks to use your sleeping place during the "
                            f"off-duty interval ending at {context.interval_end_at}. Accepting only "
                            "allows them to consider the terms; it does not transfer your room."),
                    label="Consider the private time-sharing request"),
                StaffRoomTimeSharingOption(
                    id=f"time-share:{context.request_id}:holder-decline", kind="staff_room_time_sharing",
                    request_id=context.request_id, action="holder_decline",
                    sleeping_place_generation=time_share["generation"],
                    allocation_event_sequence=time_share["allocation_event_sequence"],
                    reason="Declining keeps your existing room permission unchanged.",
                    label="Decline the private time-sharing request"),
            ))
        elif context.phase == "requester_consent":
            options.extend((
                StaffRoomTimeSharingOption(
                    id=f"time-share:{context.request_id}:requester-accept", kind="staff_room_time_sharing",
                    request_id=context.request_id, action="requester_accept",
                    sleeping_place_generation=time_share["generation"],
                    allocation_event_sequence=time_share["allocation_event_sequence"],
                    reason="These anonymous terms describe a possible future handover, not current room access.",
                    label="Accept the anonymous time-sharing terms"),
                StaffRoomTimeSharingOption(
                    id=f"time-share:{context.request_id}:requester-decline", kind="staff_room_time_sharing",
                    request_id=context.request_id, action="requester_decline",
                    sleeping_place_generation=time_share["generation"],
                    allocation_event_sequence=time_share["allocation_event_sequence"],
                    reason="Declining ends this proposal without changing the holder's room permission.",
                    label="Decline the anonymous time-sharing terms"),
            ))
        elif context.phase == "holder_handover":
            options.append(StaffRoomTimeSharingOption(
                id=f"time-share:{context.request_id}:handover", kind="staff_room_time_sharing",
                request_id=context.request_id, action="handover",
                sleeping_place_generation=time_share["generation"],
                allocation_event_sequence=time_share["allocation_event_sequence"],
                reason="Both people agreed. You are awake and outside; handing over now changes room permission.",
                label="Hand over the staff sleeping place"))
        elif context.phase == "successor_release":
            options.append(StaffRoomTimeSharingOption(
                id=f"time-share:{context.request_id}:release", kind="staff_room_time_sharing",
                request_id=context.request_id, action="release",
                sleeping_place_generation=time_share["generation"],
                allocation_event_sequence=time_share["allocation_event_sequence"],
                reason="You are the current successor, awake and outside. Release the temporary room grant now.",
                label="Release the temporary staff sleeping place"))
        if context.phase in {"holder_consent", "requester_consent", "holder_handover",
                             "holder_waiting", "requester_waiting", "requester_handover"}:
            options.append(StaffRoomTimeSharingOption(
                id=f"time-share:{context.request_id}:cancel", kind="staff_room_time_sharing",
                request_id=context.request_id, action="cancel",
                sleeping_place_generation=time_share["generation"],
                allocation_event_sequence=time_share["allocation_event_sequence"],
                reason="Cancel the pending agreement without transferring room permission.",
                label="Cancel the time-sharing proposal"))

    has_temporary_room_release = any(item.get("owner_id") == person.id
                                     and item.get("phase") == "successor_release"
                                     for item in staff_room_time_sharing or [])
    if (not has_temporary_room_release
            and person.role == "staff" and person.staff_profile is not None
            and person.personal_room_code is not None
            and person.personal_room_allocation_event_sequence is not None
            and not person.is_asleep
            and person.location_id != person.personal_room_code
            and person.needs.get(PressureName.FATIGUE.value, 0)
            < PRESSURE_DEFINITIONS[PressureName.FATIGUE].offers_at):
        options.append(StaffRoomReleaseOption(
            id=f"staff-room-release:{person.id}:{simulation_time}",
            kind="staff_room_release", room_code=person.personal_room_code,
            allocation_event_sequence=person.personal_room_allocation_event_sequence,
            reason=("You are awake and outside your personal staff room, and your fatigue is below the sleep "
                    "threshold. You can keep it reserved or release it; getting a room again later requires "
                    "another reception request."),
            label="Release your staff room", estimated_duration_seconds=0,
        ))

    return ReceptionAccommodationOptionSet(options=tuple(options))


def build_reception_decision_options(
    *,
    person: PersonState,
    reception_location: Mapping[str, Any] | None,
    reachable_location_codes: Set[str],
    simulation_time: int,
    inquiry_need: ReceptionInquiryNeedContext | None,
    service_wait: ReceptionServiceWaitContext | None,
    interruption: ActivityInterruptionContext | None,
    can_start_inquiry: bool,
) -> ReceptionDecisionOptionSet:
    """Build owner-scoped inquiry/wait alternatives from resolved boundary facts."""
    options: list[ReceptionDecisionOption] = []
    priority_wait_options: tuple[ReceptionServiceWaitOption, ...] = ()

    if (inquiry_need is not None and person.role == "guest"
            and inquiry_need.owner_id == person.id
            and inquiry_need.status == ReceptionInquiryStatusName.OPEN
            and "reception" in person.known_location_codes
            and "reception" in reachable_location_codes
            and reception_location is not None
            and "guest" in reception_location.get("access_roles", [])
            and can_start_inquiry):
        question = ReceptionQuestionName(inquiry_need.question_code)
        question_labels = {
            ReceptionQuestionName.ROAD_STATUS: "the latest road report",
        }
        options.append(ReceptionInquiryOption(
            id=f"reception-inquiry:{inquiry_need.id}", kind="reception_inquiry",
            inquiry_id=inquiry_need.id, question_code=question,
            target_location_name=reception_location["name"], reason=inquiry_need.reason,
            interrupts_activity=interruption,
            label=f"Ask at reception for {question_labels[question]}",
            estimated_duration_seconds=0,
        ))

    if service_wait is not None:
        wait_for_role = ((person.role == "guest"
                          and service_wait.question_code == ReceptionQuestionName.ROAD_STATUS)
                         or (person.role == "staff"
                             and service_wait.question_code in (
                                 ReceptionQuestionName.STAFF_ACCOMMODATION,
                                 ReceptionQuestionName.STAFF_ROOM_TIME_SHARING,
                             )))
        if (wait_for_role and service_wait.owner_id == person.id
                and service_wait.deadline_at > simulation_time
                and "reception" in person.known_location_codes
                and "reception" in reachable_location_codes):
            busy_text = ("The desk appeared busy or unattended when you arrived. "
                         if service_wait.observed_busy
                         else "The desk appeared available when you arrived. ")
            reason = (f"{busy_text}{service_wait.observed_queue_ahead} people were ahead at arrival; "
                      f"your wait deadline is simulated second {service_wait.deadline_at}.")
            priority_wait_options = (
                ReceptionServiceWaitOption(
                    id=f"reception-service:{service_wait.request_id}:wait",
                    kind="reception_service_wait", request_id=service_wait.request_id,
                    action=ReceptionServiceWaitActionName.WAIT, reason=reason,
                    label="Wait for the receptionist", estimated_duration_seconds=0,
                ),
                ReceptionServiceWaitOption(
                    id=f"reception-service:{service_wait.request_id}:leave",
                    kind="reception_service_wait", request_id=service_wait.request_id,
                    action=ReceptionServiceWaitActionName.LEAVE, reason=reason,
                    label="Leave the reception queue", estimated_duration_seconds=0,
                ),
            )
            options.extend(priority_wait_options)

    return ReceptionDecisionOptionSet(
        options=tuple(options), priority_wait_options=priority_wait_options,
    )

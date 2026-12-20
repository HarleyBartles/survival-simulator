"""Persistence operations for reception inquiry start and travel choices."""

from dataclasses import dataclass
from typing import Callable

from world.codex import (ActivityKindName, ActivityStageName, ReceptionInquiryOption,
                         ReceptionQuestionName, ReceptionServiceEventName,
                         StaffAccommodationRequestOption, StaffDutyStateName,
                         StaffRoomTimeSharingRequestOption)
from world.decision import DecisionError
from world.knowledge import EvidencePredicate, EvidenceSubjectKind
from world.models import (Activity, DecisionRequest, Evidence, Location, Person,
                          ReceptionInquiryNeed, ReceptionServiceRequest, Run,
                          StaffRoomAllocation, StaffRoomOffer, WorldEvent)
from world.pressures import pressure_decimal


@dataclass(frozen=True)
class ReceptionInquiryChoiceResult:
    next_event_sequence: int
    next_activity_sequence: int
    created_activity_count: int
    option_payload: dict[str, object]


def _interrupt_if_selected(*, run: Run, person: Person, request: DecisionRequest,
                           selected, sequence: int, interrupt_for_decision: Callable) -> int:
    if selected.interrupts_activity is None:
        return sequence
    interrupt_for_decision(run=run, person=person, request=request,
                           context=selected.interrupts_activity, sequence=sequence)
    return sequence + 1


def _create_staff_inquiry_trip(*, run: Run, person: Person, request: DecisionRequest,
                               route: list[dict[str, object]], reception: Location,
                               question_code: ReceptionQuestionName, inquiry_code_prefix: str,
                               selected, next_event_sequence: int,
                               next_activity_sequence: int, option_payload: dict[str, object],
                               interrupt_for_decision: Callable) -> ReceptionInquiryChoiceResult:
    next_event_sequence = _interrupt_if_selected(
        run=run, person=person, request=request, selected=selected,
        sequence=next_event_sequence, interrupt_for_decision=interrupt_for_decision,
    )
    trigger_event = WorldEvent.objects.create(
        run=run, sequence=next_event_sequence, simulation_time=run.simulation_time,
        kind=ReceptionServiceEventName.INQUIRY_CREATED.value,
        actors=[person.code], location=person.location, causal_decision=request,
        payload={"question_code": question_code.value, "source": "staff_choice",
                 "target_location_id": reception.code},
    )
    next_event_sequence += 1
    inquiry = ReceptionInquiryNeed.objects.create(
        run=run, requester=person,
        code=f"{inquiry_code_prefix}:{person.code}:{trigger_event.sequence}",
        question_code=question_code.value, trigger_event=trigger_event,
        created_at=run.simulation_time,
    )
    remaining = route[0]["seconds"] if route else 0
    activity = Activity.objects.create(
        run=run, person=person, kind=ActivityKindName.RECEPTION_INQUIRY.value,
        activity_code="", reception_inquiry=inquiry, status=Activity.Status.RUNNING,
        origin=person.location, target=reception, route=route, route_index=0,
        stage=ActivityStageName.TRAVEL.value if route else ActivityStageName.SERVICE.value,
        created_sequence=next_activity_sequence, started_at=run.simulation_time,
        due_at=run.simulation_time + remaining, duration_seconds=0,
        remaining_seconds=remaining, open_token=person.code, causal_decision=request,
    )
    next_activity_sequence += 1
    option_payload.update({"inquiry_id": inquiry.code, "question_code": inquiry.question_code,
                           "activity_id": str(activity.pk)})
    return ReceptionInquiryChoiceResult(
        next_event_sequence=next_event_sequence,
        next_activity_sequence=next_activity_sequence,
        created_activity_count=1,
        option_payload=option_payload,
    )


def _apply_staff_accommodation_request(*, run: Run, person: Person, request: DecisionRequest,
                                       selected: StaffAccommodationRequestOption, graph,
                                       staff_break_windows, next_event_sequence: int,
                                       next_activity_sequence: int,
                                       option_payload: dict[str, object],
                                       route_between: Callable,
                                       staff_duty_context: Callable,
                                       interrupt_for_decision: Callable,
                                       fatigue_offer_at: float) -> ReceptionInquiryChoiceResult:
    reception = Location.objects.filter(run=run, code="reception").first()
    route = route_between(graph, person.location.code, "reception")
    allocation_exists = StaffRoomAllocation.objects.filter(run=run, person=person).exists()
    policy_known = Evidence.objects.filter(
        run=run, owner=person, subject_kind=EvidenceSubjectKind.WORLD.value,
        subject_code="hotel", predicate=EvidencePredicate.STAFF_ACCOMMODATION_POLICY.value,
        learned_at__lte=run.simulation_time,
    ).exists()
    pending_room_offer = StaffRoomOffer.objects.filter(
        run=run, owner=person, status=StaffRoomOffer.Status.PENDING,
    ).exists()
    if (person.role != Person.Role.STAFF or person.staff_schedule_code is None
            or staff_duty_context(person.staff_schedule_code, run.simulation_time,
                                  staff_break_windows)[1] != StaffDutyStateName.OFF_SHIFT
            or float(person.fatigue) < fatigue_offer_at
            or allocation_exists or pending_room_offer or not policy_known
            or reception is None or route is None
            or "reception" not in person.known_location_codes
            or Person.Role.STAFF not in reception.access_roles):
        raise DecisionError("stale_staff_accommodation_request",
                            "The staff accommodation request is no longer eligible")
    return _create_staff_inquiry_trip(
        run=run, person=person, request=request, route=route, reception=reception,
        question_code=ReceptionQuestionName.STAFF_ACCOMMODATION,
        inquiry_code_prefix="staff-accommodation", selected=selected,
        next_event_sequence=next_event_sequence, next_activity_sequence=next_activity_sequence,
        option_payload=option_payload, interrupt_for_decision=interrupt_for_decision,
    )


def _apply_time_sharing_request(*, run: Run, person: Person, request: DecisionRequest,
                                selected: StaffRoomTimeSharingRequestOption, graph,
                                staff_break_windows, next_event_sequence: int,
                                next_activity_sequence: int,
                                option_payload: dict[str, object], route_between: Callable,
                                staff_duty_context: Callable, next_staff_shift_start: Callable,
                                interrupt_for_decision: Callable,
                                fatigue_offer_at) -> ReceptionInquiryChoiceResult:
    reception = Location.objects.filter(run=run, code="reception").first()
    route = route_between(graph, person.location.code, "reception")
    policy_known = Evidence.objects.filter(
        run=run, owner=person, subject_kind=EvidenceSubjectKind.WORLD.value,
        subject_code="hotel", predicate=EvidencePredicate.STAFF_ACCOMMODATION_POLICY.value,
        learned_at__lte=run.simulation_time,
    ).exists()
    expected_end = (next_staff_shift_start(person.staff_schedule_code, run.simulation_time)
                    if person.staff_schedule_code else None)
    if (not run.staff_room_time_sharing_enabled
            or person.role != Person.Role.STAFF or person.staff_schedule_code is None
            or staff_duty_context(person.staff_schedule_code, run.simulation_time,
                                  staff_break_windows)[1] != StaffDutyStateName.OFF_SHIFT
            or pressure_decimal(person.fatigue) < pressure_decimal(fatigue_offer_at)
            or StaffRoomAllocation.objects.filter(run=run, person=person).exists()
            or not policy_known or reception is None or route is None
            or "reception" not in person.known_location_codes
            or Person.Role.STAFF not in reception.access_roles
            or selected.interval_start_at != run.simulation_time
            or selected.interval_end_at != expected_end):
        raise DecisionError("stale_staff_room_time_share_request",
                            "The time-sharing request is no longer eligible")
    return _create_staff_inquiry_trip(
        run=run, person=person, request=request, route=route, reception=reception,
        question_code=ReceptionQuestionName.STAFF_ROOM_TIME_SHARING,
        inquiry_code_prefix="staff-time-share-inquiry", selected=selected,
        next_event_sequence=next_event_sequence, next_activity_sequence=next_activity_sequence,
        option_payload=option_payload, interrupt_for_decision=interrupt_for_decision,
    )


def _apply_guest_inquiry_trip(*, run: Run, person: Person, request: DecisionRequest,
                              selected: ReceptionInquiryOption, graph,
                              next_event_sequence: int, next_activity_sequence: int,
                              option_payload: dict[str, object], route_between: Callable,
                              interrupt_for_decision: Callable) -> ReceptionInquiryChoiceResult:
    inquiry = ReceptionInquiryNeed.objects.select_for_update().select_related(
        "requester", "trigger_event",
    ).filter(run=run, code=selected.inquiry_id).first()
    board = Location.objects.filter(run=run, code="reception").first()
    route = route_between(graph, person.location.code, "reception")
    active_attempt = (inquiry.service_requests.filter(status__in=(
        ReceptionServiceRequest.Status.QUEUED,
        ReceptionServiceRequest.Status.IN_SERVICE,
    )).exists() if inquiry else False)
    if (inquiry is None or inquiry.requester_id != person.pk
            or inquiry.status != ReceptionInquiryNeed.Status.OPEN or active_attempt
            or selected.question_code.value != inquiry.question_code
            or person.role != Person.Role.GUEST or board is None or route is None
            or "reception" not in person.known_location_codes
            or Person.Role.GUEST not in board.access_roles):
        raise DecisionError("stale_reception_inquiry",
                            "The frozen reception inquiry is no longer available")
    next_event_sequence = _interrupt_if_selected(
        run=run, person=person, request=request, selected=selected,
        sequence=next_event_sequence, interrupt_for_decision=interrupt_for_decision,
    )
    remaining = route[0]["seconds"] if route else 0
    activity = Activity.objects.create(
        run=run, person=person, kind=ActivityKindName.RECEPTION_INQUIRY.value,
        activity_code="", reception_inquiry=inquiry, status=Activity.Status.RUNNING,
        origin=person.location, target=board, route=route, route_index=0,
        stage=ActivityStageName.TRAVEL.value if route else ActivityStageName.SERVICE.value,
        created_sequence=next_activity_sequence, started_at=run.simulation_time,
        due_at=run.simulation_time + remaining, duration_seconds=0,
        remaining_seconds=remaining, open_token=person.code, causal_decision=request,
    )
    option_payload.update({"inquiry_id": inquiry.code, "question_code": inquiry.question_code,
                           "activity_id": str(activity.pk)})
    return ReceptionInquiryChoiceResult(
        next_event_sequence=next_event_sequence,
        next_activity_sequence=next_activity_sequence + 1,
        created_activity_count=1,
        option_payload=option_payload,
    )


def apply_reception_inquiry_choice(*, run: Run, person: Person, request: DecisionRequest,
                                   selected, graph, staff_break_windows,
                                   next_event_sequence: int, next_activity_sequence: int,
                                   option_payload: dict[str, object], route_between: Callable,
                                   staff_duty_context: Callable,
                                   next_staff_shift_start: Callable,
                                   interrupt_for_decision: Callable,
                                   fatigue_offer_at) -> ReceptionInquiryChoiceResult:
    """Apply one frozen reception inquiry/travel choice inside the Run boundary."""
    common = {
        "run": run, "person": person, "request": request, "graph": graph,
        "next_event_sequence": next_event_sequence,
        "next_activity_sequence": next_activity_sequence,
        "option_payload": option_payload, "route_between": route_between,
        "interrupt_for_decision": interrupt_for_decision,
    }
    if isinstance(selected, StaffAccommodationRequestOption):
        return _apply_staff_accommodation_request(
            **common, selected=selected, staff_break_windows=staff_break_windows,
            staff_duty_context=staff_duty_context, fatigue_offer_at=fatigue_offer_at,
        )
    if isinstance(selected, StaffRoomTimeSharingRequestOption):
        return _apply_time_sharing_request(
            **common, selected=selected, staff_break_windows=staff_break_windows,
            staff_duty_context=staff_duty_context,
            next_staff_shift_start=next_staff_shift_start, fatigue_offer_at=fatigue_offer_at,
        )
    if isinstance(selected, ReceptionInquiryOption):
        return _apply_guest_inquiry_trip(**common, selected=selected)
    raise TypeError("selected option is not a reception inquiry start choice")

"""Apply frozen guest and staff notice-reading choices inside a Run boundary."""

from dataclasses import dataclass
from typing import Any, Callable

from world.codex import (ActivityKindName, ActivityName, ActivityStageName,
                         NoticeBoardId, NoticeReadOption, NOTICE_READING_SECONDS,
                         StaffNoticeCheckOption)
from world.decision import DecisionError
from world.knowledge import EvidencePredicate, EvidenceSubjectKind
from world.models import Activity, Evidence, Location, NoticeBoardPost, Person


@dataclass(frozen=True)
class NoticeReadChoiceResult:
    next_event_sequence: int
    next_activity_sequence: int
    created_activity_count: int
    option_payload: dict[str, Any]


def apply_guest_notice_read_choice(
        *, run, person, request, selected: NoticeReadOption, graph,
        next_event_sequence: int, next_activity_sequence: int,
        created_activity_count: int, option_payload: dict[str, Any],
        route_between: Callable, interrupt_for_decision: Callable,
        latest_reception_notice_event: Callable,
        reception_notice_event: Callable,
        guest_notice_read_reason: Callable) -> NoticeReadChoiceResult:
    board = Location.objects.filter(run=run, code="reception").first()
    selected_notice = reception_notice_event(run, selected.posted_event_sequence)
    route = route_between(graph, person.location.code, "reception")
    current_reason = guest_notice_read_reason(
        run, person, latest_reception_notice_event(run),
    )
    if (person.role != Person.Role.GUEST or board is None or route is None
            or "reception" not in person.known_location_codes
            or selected.reason_code.value != current_reason
            or selected_notice is None
            or selected.target_location_id != board.code):
        raise DecisionError("stale_notice_read", "The board-reading opportunity has changed")
    if selected.interrupts_activity is not None:
        interrupt_for_decision(
            run=run, person=person, request=request,
            context=selected.interrupts_activity, sequence=next_event_sequence,
        )
        next_event_sequence += 1
    remaining = route[0]["seconds"] if route else NOTICE_READING_SECONDS
    activity = Activity.objects.create(
        run=run, person=person, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
        activity_code=ActivityName.READ.value, status=Activity.Status.RUNNING,
        origin=person.location, target=board, route=route, route_index=0,
        stage=ActivityStageName.TRAVEL.value if route else ActivityStageName.SERVICE.value,
        created_sequence=next_activity_sequence, started_at=run.simulation_time,
        due_at=run.simulation_time + remaining, duration_seconds=NOTICE_READING_SECONDS,
        remaining_seconds=remaining, open_token=person.code, causal_decision=request,
    )
    option_payload.update({
        "board_id": selected.board_id,
        "activity_id": str(activity.pk),
        "posted_event_sequence": selected.posted_event_sequence,
        "reason_code": selected.reason_code.value,
    })
    return NoticeReadChoiceResult(
        next_event_sequence=next_event_sequence,
        next_activity_sequence=next_activity_sequence + 1,
        created_activity_count=created_activity_count + 1,
        option_payload=option_payload,
    )


def apply_staff_notice_check_choice(
        *, run, person, request, selected: StaffNoticeCheckOption, graph,
        next_event_sequence: int, next_activity_sequence: int,
        created_activity_count: int, option_payload: dict[str, Any],
        open_activity_statuses, route_between: Callable,
        interrupt_for_decision: Callable) -> NoticeReadChoiceResult:
    target = Location.objects.filter(run=run, code="staff-room").first()
    latest_staff_post = NoticeBoardPost.objects.filter(
        run=run, board_id=NoticeBoardId.STAFFROOM.value,
    ).select_related("posted_event").order_by("-posted_event__sequence").first()
    already_observed = (latest_staff_post is not None and Evidence.objects.filter(
        run=run, owner=person, predicate=EvidencePredicate.NOTICE_OBSERVATION.value,
        subject_kind=EvidenceSubjectKind.EVENT.value,
        subject_code=str(latest_staff_post.pk),
    ).exists())
    active_sleep = Activity.objects.filter(
        run=run, person=person, status__in=open_activity_statuses,
        activity_code=ActivityName.SLEEP.value,
    ).exists()
    open_activity = Activity.objects.filter(
        run=run, person=person, status__in=open_activity_statuses,
    ).first()
    route = (route_between(graph, person.location.code, target.code)
             if target is not None else None)
    if (person.role != Person.Role.STAFF or target is None or route is None
            or latest_staff_post is None or already_observed
            or active_sleep or selected.target_location_id != target.code
            or ((open_activity is not None) != (selected.interrupts_activity is not None))):
        raise DecisionError(
            "stale_staff_notice_check", "The staff noticeboard check is no longer eligible",
        )
    if selected.interrupts_activity is not None:
        interrupt_for_decision(
            run=run, person=person, request=request,
            context=selected.interrupts_activity, sequence=next_event_sequence,
        )
        next_event_sequence += 1
    remaining = route[0]["seconds"] if route else 1
    activity = Activity.objects.create(
        run=run, person=person, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
        activity_code=ActivityName.CHECK_NOTICE.value, status=Activity.Status.RUNNING,
        origin=person.location, target=target, route=route, route_index=0,
        stage=ActivityStageName.TRAVEL.value if route else ActivityStageName.SERVICE.value,
        created_sequence=next_activity_sequence, started_at=run.simulation_time,
        due_at=run.simulation_time + remaining, duration_seconds=1,
        remaining_seconds=remaining, open_token=person.code, causal_decision=request,
    )
    option_payload.update({
        "activity_id": str(activity.pk),
        "board_id": NoticeBoardId.STAFFROOM.value,
    })
    return NoticeReadChoiceResult(
        next_event_sequence=next_event_sequence,
        next_activity_sequence=next_activity_sequence + 1,
        created_activity_count=created_activity_count + 1,
        option_payload=option_payload,
    )

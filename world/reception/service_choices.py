"""Persistence operations for owner-directed reception queue choices."""

from dataclasses import dataclass

from world.codex import (ReceptionQuestionName, ReceptionServiceEventName,
                         DecisionPacket, ReceptionServiceWaitActionName,
                         ReceptionServiceWaitOption)
from world.decision import DecisionError
from world.knowledge import EvidenceKind, EvidenceSubjectKind
from world.models import (Activity, DecisionRequest, Evidence, Person,
                          ReceptionServiceRequest, Run, StaffTask, WorldEvent)


@dataclass(frozen=True)
class ReceptionServiceWaitChoiceResult:
    event: WorldEvent
    next_event_sequence: int
    option_payload: dict[str, object]
    cancelled_activity_history: tuple[Activity, DecisionRequest, int, str] | None
    queue_changed: bool


def apply_service_wait_choice(*, run: Run, person: Person, decision: DecisionRequest,
                              selected: ReceptionServiceWaitOption, packet: DecisionPacket,
                              open_activity_statuses: tuple[str, ...], next_event_sequence: int):
    """Apply the requester's frozen wait/leave choice inside the caller's Run transaction."""
    request_record = ReceptionServiceRequest.objects.select_for_update().select_related(
        "inquiry__requester", "causal_event", "service_task",
    ).filter(run=run, code=selected.request_id).first()
    wait_context = packet.reception_service_wait
    if (request_record is None or wait_context is None
            or request_record.inquiry.requester_id != person.pk
            or request_record.inquiry.question_code != wait_context.question_code.value
            or not ((person.role == Person.Role.GUEST
                     and wait_context.question_code == ReceptionQuestionName.ROAD_STATUS)
                    or (person.role == Person.Role.STAFF
                        and wait_context.question_code in (
                            ReceptionQuestionName.STAFF_ACCOMMODATION,
                            ReceptionQuestionName.STAFF_ROOM_TIME_SHARING)))
            or request_record.status != ReceptionServiceRequest.Status.QUEUED
            or person.location.code != "reception"
            or request_record.deadline_at <= run.simulation_time
            or wait_context.owner_id != person.code
            or wait_context.deadline_at != request_record.deadline_at
            or wait_context.observed_busy != request_record.observed_busy
            or wait_context.observed_queue_ahead != request_record.observed_queue_ahead):
        raise DecisionError("stale_reception_wait", "The reception queue choice is no longer current")

    event_kind = (ReceptionServiceEventName.WAIT_SELECTED.value
                  if selected.action == ReceptionServiceWaitActionName.WAIT
                  else ReceptionServiceEventName.REQUEST_ABANDONED.value)
    cancelled_activity_for_choice = None
    queue_changed = False
    if selected.action == ReceptionServiceWaitActionName.LEAVE:
        if request_record.service_task_id:
            service_task = StaffTask.objects.select_for_update().get(pk=request_record.service_task_id)
            if service_task.status in (StaffTask.Status.AVAILABLE, StaffTask.Status.OFFERED,
                                       StaffTask.Status.CLAIMED, StaffTask.Status.PAUSED):
                if service_task.status in (StaffTask.Status.CLAIMED, StaffTask.Status.PAUSED):
                    active_staff_activity = Activity.objects.select_for_update().filter(
                        staff_task=service_task, status__in=open_activity_statuses,
                    ).order_by("-created_sequence").first()
                    if active_staff_activity is not None:
                        active_staff_activity.status = Activity.Status.CANCELLED
                        active_staff_activity.remaining_seconds = 0
                        active_staff_activity.open_token = None
                        active_staff_activity.save(update_fields=["status", "remaining_seconds",
                                                                  "open_token"])
                        cancelled_activity_for_choice = active_staff_activity
                service_task.status = StaffTask.Status.EXPIRED
                service_task.owner = None
                service_task.offered_by = None
                service_task.offered_to = None
                service_task.offer_expires_at = None
                service_task.review_at = None
                service_task.review_decision = None
                service_task.save(update_fields=["status", "owner", "offered_by", "offered_to",
                                                 "offer_expires_at", "review_at",
                                                 "review_decision"])
        request_record.status = ReceptionServiceRequest.Status.ABANDONED
        request_record.closed_at = run.simulation_time
        request_record.save(update_fields=["status", "closed_at"])
        queue_changed = True

    event = WorldEvent.objects.create(
        run=run, sequence=next_event_sequence, simulation_time=run.simulation_time,
        kind=event_kind, actors=[person.code], location=person.location,
        causal_event_sequence=request_record.causal_event.sequence,
        causal_decision=decision,
        payload={"request_id": request_record.code, "action": selected.action.value,
                 "deadline_at": request_record.deadline_at},
    )
    if selected.action == ReceptionServiceWaitActionName.LEAVE:
        Evidence.objects.create(
            run=run, owner=person, event=event,
            subject_kind=EvidenceSubjectKind.EVENT.value,
            subject_code=request_record.code, predicate="reception_service_outcome",
            value={"request_id": request_record.code, "outcome": "abandoned"},
            kind=EvidenceKind.EXPERIENCED.value,
            source=event.kind,
            learned_at=run.simulation_time, effective_at=run.simulation_time,
        )

    cancelled_activity_history = (
        (cancelled_activity_for_choice, decision, event.sequence, "reception_service_abandoned")
        if cancelled_activity_for_choice is not None else None
    )
    return ReceptionServiceWaitChoiceResult(
        event=event,
        next_event_sequence=next_event_sequence + 1,
        option_payload={"request_id": request_record.code,
                        "reception_service_action": selected.action.value},
        cancelled_activity_history=cancelled_activity_history,
        queue_changed=queue_changed,
    )

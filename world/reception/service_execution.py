"""Persist reception service-start and queued-request timeout transitions."""

from dataclasses import dataclass

from django.db.models import Max

from world.codex import (
    ActivityEventName,
    ReceptionServiceEventName,
    StaffDutyStateName,
    StaffJobName,
    StaffWorkName,
)
from world.decision import DecisionError
from world.knowledge import EvidenceKind, EvidenceSubjectKind
from world.models import Activity, Evidence, ReceptionServiceRequest, StaffTask, WorldEvent


@dataclass(frozen=True)
class ReceptionServiceTransitionResult:
    affected_person_codes: frozenset[str]
    independently_affected_person_codes: frozenset[str]
    had_timeout_events: bool


def apply_reception_service_transitions(
        *, run, result, event_rows, people_by_code, tasks, reception, staff_break_windows,
        open_activity_statuses, staff_duty_context):
    """Apply queued service start and timeout events in the caller's Run transaction."""
    affected_person_codes = set()
    independently_affected_person_codes = set()

    reception_service_starts = sorted(
        (item for item in result["events"]
         if item["kind"] == ReceptionServiceEventName.SERVICE_STARTED.value),
        key=lambda item: (item["time"], item["request_id"] or ""),
    )
    for item in reception_service_starts:
        request = ReceptionServiceRequest.objects.select_for_update().select_related(
            "inquiry__requester", "service_task",
        ).get(run=run, code=item["request_id"])
        worker = people_by_code[item["person_id"]]
        task = tasks.get(item["task_id"])
        queue_front = run.reception_service_requests.filter(
            status=ReceptionServiceRequest.Status.QUEUED,
        ).order_by("queued_at", "sequence").values_list("code", flat=True).first()
        in_service_count = run.reception_service_requests.filter(
            status=ReceptionServiceRequest.Status.IN_SERVICE,
        ).count()
        if (request.status != ReceptionServiceRequest.Status.QUEUED
                or request.service_task_id is None or request.service_task.code != item["task_id"]
                or task is None or task.template_code != StaffWorkName.RECEPTION_SERVICE.value
                or task.status != StaffTask.Status.CLAIMED or task.owner_id != worker.pk
                or queue_front != request.code or in_service_count >= run.reception_service_capacity
                or worker.job_code != StaffJobName.RECEPTIONIST.value
                or not worker.staff_schedule_code
                or staff_duty_context(worker.staff_schedule_code, item["time"],
                                      staff_break_windows)[1] != StaffDutyStateName.ON_SHIFT
                or worker.location_id != reception.pk
                or request.deadline_at <= item["time"]):
            raise DecisionError("stale_reception_service_start",
                                "Reception service is no longer eligible to start: "
                                f"request={request.status}/{request.deadline_at}@{item['time']}, "
                                f"task={getattr(task, 'status', None)}/{getattr(task, 'owner_id', None)}, "
                                f"service_task={request.service_task.code if request.service_task_id else None}, "
                                f"item_task={item['task_id']}, front={queue_front}, "
                                f"in_service={in_service_count}, worker={worker.code}/"
                                f"{worker.job_code}/{worker.location.code}")
        request.status = ReceptionServiceRequest.Status.IN_SERVICE
        request.service_started_at = item["time"]
        request.save(update_fields=["status", "service_started_at"])
        affected_person_codes.add(worker.code)
        independently_affected_person_codes.add(worker.code)

    reception_timeouts = sorted(
        (item for item in result["events"]
         if item["kind"] == ReceptionServiceEventName.REQUEST_TIMED_OUT.value),
        key=lambda item: (item["time"], item["request_id"]),
    )
    for item in reception_timeouts:
        request = ReceptionServiceRequest.objects.select_for_update().select_related(
            "inquiry__requester", "service_task",
        ).get(run=run, code=item["request_id"])
        if (request.status != ReceptionServiceRequest.Status.QUEUED
                or request.deadline_at > item["time"]):
            continue
        timeout_row = next((event for event in event_rows
                            if event.kind == ReceptionServiceEventName.REQUEST_TIMED_OUT.value
                            and event.payload.get("request_id") == request.code), None)
        timeout_event = (run.events.filter(sequence=timeout_row.sequence).first()
                         if timeout_row is not None else None)
        if timeout_event is None:
            raise ValueError("A reception timeout must have a persisted source event")
        request.status = ReceptionServiceRequest.Status.TIMED_OUT
        request.closed_at = item["time"]
        request.save(update_fields=["status", "closed_at"])
        if request.service_task_id:
            timed_out_task = tasks.get(request.service_task.code)
            if timed_out_task is not None:
                travelling_activity = Activity.objects.select_for_update().select_related(
                    "person", "person__location",
                ).filter(
                    run=run, staff_task=timed_out_task,
                    status__in=open_activity_statuses,
                ).order_by("-created_sequence").first()
                if travelling_activity is not None:
                    prior_status = travelling_activity.status
                    prior_stage = travelling_activity.stage
                    prior_wait_reason = travelling_activity.wait_reason
                    travelling_activity.status = Activity.Status.CANCELLED
                    travelling_activity.remaining_seconds = 0
                    travelling_activity.open_token = None
                    travelling_activity.save(update_fields=["status", "remaining_seconds",
                                                            "open_token"])
                    history_sequence = (run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1
                    WorldEvent.objects.create(
                        run=run, person=travelling_activity.person,
                        activity_pk=travelling_activity.pk, sequence=history_sequence,
                        simulation_time=item["time"],
                        kind=ActivityEventName.CANCELLED.value,
                        actors=[travelling_activity.person.code],
                        location=travelling_activity.person.location,
                        causal_event_sequence=timeout_event.sequence,
                        payload={"activity_id": travelling_activity.pk,
                                 "from_status": prior_status,
                                 "to_status": Activity.Status.CANCELLED,
                                 "from_stage": prior_stage,
                                 "to_stage": travelling_activity.stage,
                                 "from_wait_reason": prior_wait_reason,
                                 "to_wait_reason": travelling_activity.wait_reason,
                                 "activity_code": travelling_activity.activity_code,
                                 "activity_kind": travelling_activity.kind,
                                 "reason_code": "reception_service_deadline"},
                    )
                timed_out_task.status = StaffTask.Status.EXPIRED
                timed_out_task.owner = None
                timed_out_task.offered_by = None
                timed_out_task.offered_to = None
                timed_out_task.offer_expires_at = None
                timed_out_task.completed_at = None
        owner = request.inquiry.requester
        Evidence.objects.get_or_create(
            run=run, owner=owner, event=timeout_event,
            subject_kind=EvidenceSubjectKind.EVENT.value, subject_code=request.code,
            predicate="reception_service_outcome",
            defaults={"value": {"request_id": request.code, "outcome": "timed_out"},
                      "kind": EvidenceKind.EXPERIENCED.value,
                      "source": timeout_event.kind, "learned_at": item["time"],
                      "effective_at": item["time"]},
        )
        affected_person_codes.add(owner.code)
        independently_affected_person_codes.add(owner.code)

    return ReceptionServiceTransitionResult(
        affected_person_codes=frozenset(affected_person_codes),
        independently_affected_person_codes=frozenset(independently_affected_person_codes),
        had_timeout_events=bool(reception_timeouts),
    )

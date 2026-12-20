"""Persist physical reception arrivals as demand-backed service requests."""

from dataclasses import dataclass

from django.db.models import Max

from world.codex import (
    ReceptionQuestionName,
    ReceptionServiceEventName,
    ReceptionWaitPolicy,
    TraitName,
)
from world.decision import DecisionError
from world.models import (
    Person,
    ReceptionInquiryNeed,
    ReceptionServiceRequest,
    WorldEvent,
)


@dataclass(frozen=True)
class ReceptionArrivalResult:
    affected_person_codes: frozenset[str]
    independently_affected_person_codes: frozenset[str]
    work_review_person_codes: frozenset[str]


def persist_reception_arrivals(
        *, run, result, event_rows, activities, people_by_code, reception,
        reception_wait_seconds, desk_appears_unavailable,
        ensure_front_reception_service_task):
    """Persist arrivals and queue tasks inside the caller's Run transaction."""
    reception_arrivals = sorted(
        (item for item in result["events"]
         if item["kind"] == ReceptionServiceEventName.REQUEST_ARRIVED.value),
        key=lambda item: (item["time"], activities[item["activity_id"]].created_sequence,
                          str(item["activity_id"])),
    )
    next_reception_sequence = (
        run.reception_service_requests.aggregate(value=Max("sequence"))["value"] or 0
    ) + 1
    affected_person_codes = set()
    independently_affected_person_codes = set()
    work_review_person_codes = set()
    for item in reception_arrivals:
        activity = activities[item["activity_id"]]
        person = people_by_code[item["person_id"]]
        inquiry = ReceptionInquiryNeed.objects.select_for_update().get(
            run=run, code=item["inquiry_id"], requester=person,
            status=ReceptionInquiryNeed.Status.OPEN,
        )
        if person.location_id != reception.pk:
            raise DecisionError("invalid_reception_arrival",
                                "A reception request can queue only after its owner arrives")
        expected_role = (Person.Role.GUEST
                         if inquiry.question_code == ReceptionQuestionName.ROAD_STATUS.value
                         else Person.Role.STAFF
                         if inquiry.question_code in (ReceptionQuestionName.STAFF_ACCOMMODATION.value,
                                                      ReceptionQuestionName.STAFF_ROOM_TIME_SHARING.value)
                         else None)
        if expected_role is None or person.role != expected_role:
            raise DecisionError("invalid_reception_request_owner",
                                "The reception question is not valid for this requester role")
        if inquiry.service_requests.filter(status__in=(
                ReceptionServiceRequest.Status.QUEUED,
                ReceptionServiceRequest.Status.IN_SERVICE,
        )).exists():
            raise DecisionError("duplicate_reception_attempt",
                                "The guest already has an active attempt for this question")
        arrival_event_row = next((event for event in event_rows
                                  if event.kind == ReceptionServiceEventName.REQUEST_ARRIVED.value
                                  and str(event.payload.get("activity_id")) == str(activity.pk)), None)
        arrival_event = (run.events.filter(sequence=arrival_event_row.sequence).first()
                         if arrival_event_row is not None else None)
        if arrival_event is None:
            raise ValueError("A reception request must link to its persisted arrival event")
        active_requests = list(run.reception_service_requests.filter(
            status__in=(ReceptionServiceRequest.Status.QUEUED,
                        ReceptionServiceRequest.Status.IN_SERVICE),
        ).order_by("queued_at", "sequence"))
        observed_in_service = sum(
            request.status == ReceptionServiceRequest.Status.IN_SERVICE
            for request in active_requests
        )
        wait_seconds = reception_wait_seconds(
            float(person.traits[TraitName.PATIENCE.value]),
            ReceptionWaitPolicy(minimum_seconds=run.reception_wait_min_seconds,
                                maximum_seconds=run.reception_wait_max_seconds),
        )
        request_sequence = next_reception_sequence
        request = ReceptionServiceRequest.objects.create(
            run=run, inquiry=inquiry,
            code=f"reception:{request_sequence:06}",
            sequence=request_sequence, queued_at=item["time"],
            deadline_at=item["time"] + wait_seconds,
            observed_busy=(observed_in_service >= run.reception_service_capacity
                           or desk_appears_unavailable(run, item["time"])),
            observed_queue_ahead=len(active_requests),
            causal_event=arrival_event,
        )
        next_reception_sequence += 1
        WorldEvent.objects.create(
            run=run,
            sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
            simulation_time=item["time"],
            kind=ReceptionServiceEventName.REQUEST_QUEUED.value,
            actors=[person.code], location=reception,
            causal_event_sequence=arrival_event.sequence,
            causal_decision=activity.causal_decision,
            payload={"request_id": request.code, "inquiry_id": inquiry.code,
                     "request_sequence": request.sequence,
                     "observed_busy": request.observed_busy,
                     "observed_queue_ahead": request.observed_queue_ahead,
                     "deadline_at": request.deadline_at},
        )
        arrival_event.payload = {**arrival_event.payload, "request_id": request.code}
        arrival_event.save(update_fields=["payload"])
        affected_person_codes.add(person.code)
        independently_affected_person_codes.add(person.code)
    if reception_arrivals:
        eligible_codes = ensure_front_reception_service_task(run, reception)
        affected_person_codes.update(eligible_codes)
        independently_affected_person_codes.update(eligible_codes)
        work_review_person_codes.update(eligible_codes)
    return ReceptionArrivalResult(
        affected_person_codes=frozenset(affected_person_codes),
        independently_affected_person_codes=frozenset(independently_affected_person_codes),
        work_review_person_codes=frozenset(work_review_person_codes),
    )

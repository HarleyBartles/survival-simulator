from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from django.db.models import Max

from world.codex import ReceptionQuestionName, ReceptionServiceEventName
from world.decision import DecisionError
from world.knowledge import (
    ClaimPredicate,
    EvidenceKind,
    EvidenceRecord,
    EvidenceSubjectKind,
)
from world.models import (
    Evidence,
    Location,
    Person,
    ReceptionInquiryNeed,
    ReceptionServiceRequest,
    Run,
    StaffRoomOffer,
    StaffRoomTimeShareRequest,
    StaffTask,
    WorldEvent,
)


@dataclass(frozen=True)
class ReceptionServiceDeliveryResult:
    processed_completion_count: int
    affected_person_codes: frozenset[str]


def deliver_completed_reception_services(
    run: Run,
    result_events: Sequence[Mapping[str, Any]],
    event_rows: Sequence[WorldEvent],
    people_by_code: Mapping[str, Person],
    locations_by_code: Mapping[str, Location],
    tasks: Mapping[str, StaffTask],
    *,
    current_evidence_for_people: Callable[
        [Run, Sequence[Person], int], Mapping[str, Sequence[EvidenceRecord]]
    ],
    queue_staff_room_coallocation: Callable[
        [Run, Person, ReceptionServiceRequest, WorldEvent], None
    ],
    queue_staff_room_time_share: Callable[
        [Run, Person, ReceptionServiceRequest], StaffRoomTimeShareRequest | None
    ],
    management_coverage_scenarios: Collection[str],
) -> ReceptionServiceDeliveryResult:
    affected_person_codes: set[str] = set()
    reception_service_completions = [
        item for item in result_events
        if item["kind"] == ReceptionServiceEventName.SERVICE_COMPLETED.value
    ]
    completion_requesters = dict(run.reception_service_requests.filter(
        code__in=[item["request_id"] for item in reception_service_completions],
    ).values_list("code", "inquiry__requester_id"))
    reception_service_completions.sort(
        key=lambda item: (item["time"], completion_requesters.get(item["request_id"]),
                          item["request_id"] or ""),
    )
    for item in reception_service_completions:
        request = ReceptionServiceRequest.objects.select_for_update().select_related(
            "inquiry__requester", "service_task", "causal_event",
        ).get(run=run, code=item["request_id"])
        worker = people_by_code[item["person_id"]]
        completion_event = next((event for event in event_rows
                                 if event.kind == ReceptionServiceEventName.SERVICE_COMPLETED.value
                                 and event.payload.get("request_id") == request.code), None)
        if (request.status != ReceptionServiceRequest.Status.IN_SERVICE
                or request.service_task_id is None or request.service_task.code != item["task_id"]
                or completion_event is None):
            raise DecisionError("stale_reception_service_completion",
                                "Reception service completion no longer matches its request")
        requester = request.inquiry.requester
        if requester.location_id != locations_by_code["reception"].pk:
            WorldEvent.objects.create(
                run=run,
                sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
                simulation_time=item["time"],
                kind=ReceptionServiceEventName.REQUEST_ABANDONED.value,
                actors=[worker.code], location=locations_by_code["reception"],
                causal_event_sequence=completion_event.sequence,
                causal_decision_id=completion_event.causal_decision_id,
                payload={"request_id": request.code, "inquiry_id": request.inquiry.code,
                         "reason": "requester_not_present_at_delivery"},
            )
            request.status = ReceptionServiceRequest.Status.ABANDONED
            request.closed_at = item["time"]
            request.save(update_fields=["status", "closed_at"])
            task = tasks.get(request.service_task.code, request.service_task)
            task.status = StaffTask.Status.EXPIRED
            task.owner = None
            task.offered_by = None
            task.offered_to = None
            task.offer_expires_at = None
            task.completed_at = None
            task.save(update_fields=["status", "owner", "offered_by", "offered_to",
                                     "offer_expires_at", "completed_at"])
            affected_person_codes.add(worker.code)
            continue
        source_record = None
        offered_room = None
        if request.inquiry.question_code == ReceptionQuestionName.STAFF_ACCOMMODATION.value:
            offered_room = Location.objects.select_for_update().filter(
                run=run, sleeping_capacity__isnull=False, party_code="",
                designated_staff_bedroom=bool(run.staff_room_count),
            ).exclude(staff_allocations__run=run).exclude(occupants__run=run)
            offered_room = offered_room.order_by("code").first()
            response = ({"result": "room_offered", "offer_id": f"room-offer:{request.code}",
                         "room_code": offered_room.code}
                        if offered_room is not None else
                        {"result": "no_room_available",
                         "message": "Reception has no unallocated staff room available now."})
        elif request.inquiry.question_code == ReceptionQuestionName.STAFF_ROOM_TIME_SHARING.value:
            source_evidence = None
            response = {"result": "request_received",
                        "message": "Reception will contact a room holder privately if a suitable place is available."}
        else:
            current_staff_evidence = current_evidence_for_people(
                run, [worker], item["time"],
            )[worker.code]
            source_record = max(
                (record for record in current_staff_evidence
                 if record.subject_id == "road" and record.predicate == ClaimPredicate.STATUS.value),
                key=lambda record: (record.effective_at, record.learned_at, record.evidence_id or 0),
                default=None,
            )
            if source_record is None:
                response = {"result": "no_current_update",
                            "message": "The receptionist has no road report to share."}
            else:
                response = {
                    "result": "reported_status", "status": source_record.value,
                    "framing": "latest report the receptionist knows",
                    "effective_at": source_record.effective_at,
                    "source": source_record.source,
                    "source_event_sequence": source_record.source_event_sequence,
                }
            source_evidence = (Evidence.objects.get(run=run, owner=worker,
                                                    pk=source_record.evidence_id)
                               if source_record is not None else None)
        if request.inquiry.question_code == ReceptionQuestionName.STAFF_ACCOMMODATION.value:
            source_evidence = None
        response_event = WorldEvent.objects.create(
            run=run,
            sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
            simulation_time=item["time"],
            kind=ReceptionServiceEventName.RESPONSE_DELIVERED.value,
            actors=sorted({request.inquiry.requester.code, worker.code}),
            location=locations_by_code["reception"],
            causal_event_sequence=completion_event.sequence,
            causal_decision_id=completion_event.causal_decision_id,
            payload={"request_id": request.code, "inquiry_id": request.inquiry.code,
                     "response": response,
                     "source_evidence_id": source_evidence.pk if source_evidence else None},
        )
        if (request.inquiry.question_code == ReceptionQuestionName.STAFF_ACCOMMODATION.value
                and run.scenario in management_coverage_scenarios
                and offered_room is None):
            queue_staff_room_coallocation(
                run, requester, request, response_event,
            )
        if offered_room is not None:
            StaffRoomOffer.objects.create(
                run=run, code=response["offer_id"], request=request,
                owner=requester, room=offered_room, offered_at=item["time"],
                expires_at=item["time"] + run.staff_room_offer_response_seconds,
                causal_event=response_event,
            )
        request.status = ReceptionServiceRequest.Status.DELIVERED
        request.response_delivered_at = item["time"]
        request.closed_at = item["time"]
        request.source_evidence = source_evidence
        request.response = response
        request.response_event = response_event
        request.save(update_fields=["status", "response_delivered_at", "closed_at",
                                    "source_evidence", "response", "response_event"])
        inquiry = request.inquiry
        inquiry.status = ReceptionInquiryNeed.Status.ANSWERED
        inquiry.answered_at = item["time"]
        inquiry.resolved_by_request = request
        inquiry.save(update_fields=["status", "answered_at", "resolved_by_request"])
        if request.inquiry.question_code == ReceptionQuestionName.STAFF_ROOM_TIME_SHARING.value:
            proposal = queue_staff_room_time_share(run, requester, request)
            if proposal is None:
                response = {
                    "result": "not_completed",
                    "message": "No eligible sleeping place could be arranged during this off-duty interval.",
                }
                response_event.payload = {**response_event.payload, "response": response}
                response_event.save(update_fields=["payload"])
            else:
                response = {**response, "result": "request_received"}
            request.response = response
            request.save(update_fields=["response"])
        Evidence.objects.get_or_create(
            run=run, owner=inquiry.requester, event=response_event,
            subject_kind=EvidenceSubjectKind.EVENT.value, subject_code=request.code,
            predicate="reception_service_response",
            defaults={"value": response, "kind": EvidenceKind.REPORTED.value,
                      "source": "reception_service_delivery", "learned_at": item["time"],
                      "effective_at": (source_record.effective_at if source_record else item["time"])},
        )
        if source_record is not None:
            Evidence.objects.get_or_create(
                run=run, owner=inquiry.requester, event=response_event,
                subject_kind=EvidenceSubjectKind.WORLD.value, subject_code="road",
                predicate=ClaimPredicate.STATUS.value,
                defaults={"value": source_record.value, "kind": EvidenceKind.REPORTED.value,
                          "source": source_record.source, "learned_at": item["time"],
                          "effective_at": source_record.effective_at},
            )
        affected_person_codes.add(inquiry.requester.code)

    return ReceptionServiceDeliveryResult(
        processed_completion_count=len(reception_service_completions),
        affected_person_codes=frozenset(affected_person_codes),
    )

"""Private room-visit response and access choice operations."""

from dataclasses import dataclass

from world.codex import (
    ActivityStageName,
    RoomVisitAccessActionName,
    RoomVisitAccessOption,
    RoomVisitEventName,
    RoomVisitResponseActionName,
    RoomVisitResponseOption,
)
from world.decision import DecisionError
from world.knowledge import (
    EvidenceKind,
    EvidencePredicate,
    EvidenceSubjectKind,
    RoomVisitExperienceOutcome,
)
from world.models import (
    Activity,
    DecisionRequest,
    Evidence,
    Person,
    RoomVisitRequest,
    RoomVisitResponse,
    StaffTask,
    WorldEvent,
)


@dataclass(frozen=True)
class RoomVisitAccessChoiceResult:
    next_event_sequence: int
    event_kind: str
    option_payload: dict[str, object]
    retry_person_codes: frozenset[str]
    activity_history_cause: tuple[Activity, DecisionRequest, int, str] | None


@dataclass(frozen=True)
class RoomVisitResponseChoiceResult:
    next_event_sequence: int
    event_kind: str
    option_payload: dict[str, object]
    touched_room_visit_code: str


@dataclass(frozen=True)
class RoomVisitResolutionResult:
    next_event_sequence: int
    retry_person_codes: frozenset[str]
    activity_history_causes: dict[int, tuple[DecisionRequest | None, int, str]]


def apply_room_visit_access_choice(
        *, run, person, selected: RoomVisitAccessOption, decision,
        next_event_sequence, activity_state_before,
        release_room_visit_task):
    """Apply the expired-visit owner's key-entry or leave choice in the caller transaction."""
    visit = RoomVisitRequest.objects.select_for_update().select_related(
        "requester", "task", "activity", "target", "causal_event",
    ).get(run=run, code=selected.request_id, requester=person)
    if (visit.status != RoomVisitRequest.Status.EXPIRED
            or visit.deadline_at > run.simulation_time
            or visit.task.status != StaffTask.Status.PAUSED
            or visit.task.owner_id != person.pk
            or visit.activity.status != Activity.Status.INTERRUPTED):
        raise DecisionError("stale_room_visit", "The timed-out room visit is no longer available")

    occupancy_observed = False
    retry_person_codes = set()
    if (selected.action == RoomVisitAccessActionName.USE_KEY
            and Person.objects.filter(run=run, location=visit.target,
                                      role=Person.Role.GUEST).exists()):
        visit.status = RoomVisitRequest.Status.CANCELLED
        visit.save(update_fields=["status"])
        visit.activity.status = Activity.Status.CANCELLED
        visit.activity.remaining_seconds = 0
        visit.activity.resource_requested_at = None
        visit.activity.open_token = None
        visit.activity.save(update_fields=["status", "remaining_seconds", "resource_requested_at",
                                           "open_token"])
        release_room_visit_task(run, visit, decision)
        event_kind = RoomVisitEventName.ACCESS_BLOCKED.value
        event_payload = {"request_id": visit.code, "task_id": visit.task.code,
                         "observation": "room_occupied", "outcome": "cleaning_not_started"}
        occupancy_observed = True
        retry_person_codes.add(person.code)
    elif selected.action == RoomVisitAccessActionName.USE_KEY:
        visit.status = RoomVisitRequest.Status.RESOLVED
        visit.save(update_fields=["status"])
        visit.task.status = StaffTask.Status.CLAIMED
        visit.task.save(update_fields=["status"])
        visit.activity.status = Activity.Status.RUNNING
        visit.activity.stage = ActivityStageName.SERVICE.value
        visit.activity.remaining_seconds = visit.activity.duration_seconds
        visit.activity.due_at = run.simulation_time + visit.activity.duration_seconds
        visit.activity.interrupted_at = None
        visit.activity.open_token = person.code
        visit.activity.save(update_fields=["status", "stage", "remaining_seconds", "due_at",
                                           "interrupted_at", "open_token"])
        event_kind = RoomVisitEventName.KEY_USED.value
        event_payload = {"request_id": visit.code, "task_id": visit.task.code,
                         "activity_id": str(visit.activity_id), "outcome": "empty_room_entered"}
    else:
        visit.status = RoomVisitRequest.Status.CANCELLED
        visit.save(update_fields=["status"])
        visit.activity.status = Activity.Status.CANCELLED
        visit.activity.remaining_seconds = 0
        visit.activity.resource_requested_at = None
        visit.activity.open_token = None
        visit.activity.save(update_fields=["status", "remaining_seconds", "resource_requested_at",
                                           "open_token"])
        release_room_visit_task(run, visit, decision)
        event_kind = RoomVisitEventName.SKIPPED.value
        event_payload = {"request_id": visit.code, "task_id": visit.task.code,
                         "outcome": "housekeeper_left_room"}
        retry_person_codes.add(person.code)

    outcome_event = WorldEvent.objects.create(
        run=run, sequence=next_event_sequence, simulation_time=run.simulation_time,
        kind=event_kind, actors=[person.code], location=visit.target,
        causal_event_sequence=visit.causal_event.sequence, causal_decision=decision,
        payload=event_payload,
    )
    before_access_activity = activity_state_before.get(visit.activity.pk)
    after_access_activity = {
        "status": visit.activity.status, "stage": visit.activity.stage,
        "wait_reason": visit.activity.wait_reason,
    }
    activity_history_cause = None
    if before_access_activity is not None and before_access_activity != after_access_activity:
        activity_history_cause = (
            visit.activity, decision, outcome_event.sequence,
            event_payload.get("outcome", event_kind),
        )
    if occupancy_observed:
        Evidence.objects.create(
            run=run, owner=person, subject_kind=EvidenceSubjectKind.WORLD.value,
            subject_code=visit.target.code, predicate="occupancy", value="occupied",
            kind=EvidenceKind.OBSERVED.value, source="housekeeping_work_key_entry",
            learned_at=run.simulation_time, effective_at=run.simulation_time,
            event=outcome_event,
        )
    return RoomVisitAccessChoiceResult(
        next_event_sequence=next_event_sequence + 1,
        event_kind=event_kind,
        option_payload={"room_visit_id": visit.code,
                        "room_visit_action": selected.action.value},
        retry_person_codes=frozenset(retry_person_codes),
        activity_history_cause=activity_history_cause,
    )


def apply_room_visit_response_choice(
        *, run, person, selected: RoomVisitResponseOption, decision,
        next_event_sequence, option_payload, record_room_visit_experience):
    """Persist one private guest response and its causal event in the caller transaction."""
    response = RoomVisitResponse.objects.select_for_update().select_related(
        "request", "request__causal_event", "request__target",
    ).get(request__run=run, request__code=selected.request_id, person=person)
    if (response.status != RoomVisitResponse.Status.PENDING
            or response.request.status != RoomVisitRequest.Status.PENDING
            or response.request.deadline_at <= run.simulation_time):
        raise DecisionError("stale_room_visit", "The room visit request is no longer awaiting this response")
    response.status = {
        RoomVisitResponseActionName.ALLOW: RoomVisitResponse.Status.ALLOWED,
        RoomVisitResponseActionName.REFUSE: RoomVisitResponse.Status.REFUSED,
        RoomVisitResponseActionName.IGNORE: RoomVisitResponse.Status.IGNORED,
    }[selected.action]
    response.responded_at = run.simulation_time
    response.causal_decision = decision
    response.save(update_fields=["status", "responded_at", "causal_decision"])
    applied_payload = {
        **option_payload,
        "room_visit_id": response.request.code,
        "room_visit_response": selected.action.value,
    }
    event = WorldEvent.objects.create(
        run=run, sequence=next_event_sequence, simulation_time=run.simulation_time,
        kind=RoomVisitEventName.RESPONSE_RECORDED.value, actors=[person.code],
        location=response.request.target,
        causal_event_sequence=response.request.causal_event.sequence,
        causal_decision=decision, payload=applied_payload,
    )
    record_room_visit_experience(
        event=event, owner=person, visit=response.request,
        predicate=EvidencePredicate.ROOM_VISIT_RESPONSE,
        value={"request_id": response.request.code,
               "purpose": response.request.purpose,
               "target_location_code": response.request.target.code,
               "action": selected.action.value},
    )
    return RoomVisitResponseChoiceResult(
        next_event_sequence=next_event_sequence + 1,
        event_kind=RoomVisitEventName.RESPONSE_RECORDED.value,
        option_payload=applied_payload,
        touched_room_visit_code=response.request.code,
    )


def resolve_touched_room_visits(
        *, run, visit_codes, next_event_sequence, cleaning_window_open,
        record_cleaning_window_skip, record_room_visit_experience,
        release_room_visit_task):
    """Resolve requests touched by this boundary's responses in stable request-code order."""
    retry_person_codes = set()
    activity_history_causes = {}
    for visit_code in sorted(visit_codes):
        visit = RoomVisitRequest.objects.select_for_update().select_related(
            "requester", "task", "activity", "target", "causal_event",
        ).get(run=run, code=visit_code)
        responses = list(visit.responses.select_for_update().select_related(
            "person", "causal_decision",
        ).order_by("person_id"))
        refused_responses = [item for item in responses
                             if item.status == RoomVisitResponse.Status.REFUSED]
        if refused_responses:
            refusing_decision = refused_responses[0].causal_decision
            visit.status = RoomVisitRequest.Status.RESOLVED
            visit.active_task = None
            visit.save(update_fields=["status", "active_task"])
            visit.activity.status = Activity.Status.CANCELLED
            visit.activity.remaining_seconds = 0
            visit.activity.resource_requested_at = None
            visit.activity.open_token = None
            visit.activity.save(update_fields=["status", "remaining_seconds", "resource_requested_at",
                                               "open_token"])
            release_room_visit_task(run, visit, refusing_decision)
            event_actors = sorted({visit.requester.code,
                                   *(item.person.code for item in refused_responses)})
            outcome_event = WorldEvent.objects.create(
                run=run, sequence=next_event_sequence, simulation_time=run.simulation_time,
                kind=RoomVisitEventName.REFUSED.value, actors=event_actors, location=visit.target,
                causal_event_sequence=visit.causal_event.sequence,
                causal_decision=refusing_decision,
                payload={"request_id": visit.code, "task_id": visit.task.code,
                         "outcome": "access_refused"},
            )
            record_room_visit_experience(
                event=outcome_event, owner=visit.requester, visit=visit,
                predicate=EvidencePredicate.ROOM_VISIT_RESULT,
                value={"request_id": visit.code,
                       "outcome": RoomVisitExperienceOutcome.PERMISSION_NOT_GRANTED.value},
            )
            activity_history_causes[visit.activity.pk] = (
                refusing_decision, outcome_event.sequence, "access_refused",
            )
            next_event_sequence += 1
            retry_person_codes.add(visit.requester.code)
        elif responses and all(item.status == RoomVisitResponse.Status.ALLOWED for item in responses):
            consent_decision = next((item.causal_decision for item in responses), None)
            if not cleaning_window_open(run.simulation_time):
                outcome_event = record_cleaning_window_skip(
                    run, requester=visit.requester, task=visit.task, activity=visit.activity,
                    causal_event=visit.causal_event, causal_decision=consent_decision, visit=visit,
                    record_activity_transition=False,
                )
                activity_history_causes[visit.activity.pk] = (
                    consent_decision, outcome_event.sequence, "cleaning_window_closed",
                )
                retry_person_codes.add(visit.requester.code)
                next_event_sequence = outcome_event.sequence + 1
            else:
                visit.status = RoomVisitRequest.Status.RESOLVED
                visit.active_task = None
                visit.save(update_fields=["status", "active_task"])
                visit.activity.status = Activity.Status.RUNNING
                visit.activity.stage = ActivityStageName.SERVICE.value
                visit.activity.remaining_seconds = visit.activity.duration_seconds
                visit.activity.due_at = run.simulation_time + visit.activity.duration_seconds
                visit.activity.interrupted_at = None
                visit.activity.open_token = visit.requester.code
                visit.activity.save(update_fields=["status", "stage", "remaining_seconds", "due_at",
                                                   "interrupted_at", "open_token"])
                outcome_event = WorldEvent.objects.create(
                    run=run, sequence=next_event_sequence, simulation_time=run.simulation_time,
                    kind=RoomVisitEventName.CLEANING_STARTED.value, actors=[visit.requester.code],
                    location=visit.target, causal_event_sequence=visit.causal_event.sequence,
                    causal_decision=consent_decision,
                    payload={"request_id": visit.code, "task_id": visit.task.code,
                             "activity_id": str(visit.activity_id), "outcome": "all_occupants_allowed"},
                )
                record_room_visit_experience(
                    event=outcome_event, owner=visit.requester, visit=visit,
                    predicate=EvidencePredicate.ROOM_VISIT_RESULT,
                    value={"request_id": visit.code,
                           "outcome": RoomVisitExperienceOutcome.ALL_OCCUPANTS_ALLOWED.value},
                )
                activity_history_causes[visit.activity.pk] = (
                    outcome_event.causal_decision, outcome_event.sequence, "all_occupants_allowed",
                )
                next_event_sequence += 1
    return RoomVisitResolutionResult(
        next_event_sequence=next_event_sequence,
        retry_person_codes=frozenset(retry_person_codes),
        activity_history_causes=activity_history_causes,
    )

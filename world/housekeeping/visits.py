"""Persistence helpers for housekeeping room visits and cleaning transitions."""

from dataclasses import dataclass

from django.db.models import Max

from world.codex import (
    ActivityEventName, ActivityKindName, ActivityStageName,
    RoomVisitAccessActionName, RoomVisitAccessOption, RoomVisitEventName,
    RoomVisitResponseActionName, RoomVisitResponseOption, StaffJobName,
    StaffWorkName, STAFF_WORK_DEFINITIONS,
)
from world.decision import DecisionError
from world.knowledge import EvidenceKind, EvidencePredicate, EvidenceSubjectKind, RoomVisitExperienceOutcome
from world.models import (
    Activity, DecisionRequest, Evidence, Person, RoomVisitRequest, RoomVisitResponse,
    Run, StaffTask, StaffTaskResponse, WorldEvent,
)
from world.scenario_contract import ROOM_VISIT_RESPONSE_WINDOW_SECONDS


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


@dataclass(frozen=True)
class RoomVisitBoundaryResult:
    affected_person_codes: frozenset[str]


def apply_room_visit_boundary_events(
        *, run: Run, result: dict[str, object], event_rows: list[WorldEvent],
        persisted_boundary_events: dict[int, WorldEvent], activities: dict[int, Activity],
        tasks: dict[str, StaffTask], people_by_code: dict[str, Person],
        create_room_visit_request, record_room_visit_experience,
) -> RoomVisitBoundaryResult:
    """Apply persisted room arrival/deadline events inside the caller's Run transaction."""
    arrival_events = {str(event.payload["activity_id"]): event for event in event_rows
                      if event.kind == RoomVisitEventName.ARRIVED.value}
    deadline_events = {
        event.payload["request_id"]: event
        for event in persisted_boundary_events.values()
        if event.kind == RoomVisitEventName.DEADLINE_REACHED.value
    }
    affected_person_codes = set()
    for item in result["events"]:
        if item["kind"] == RoomVisitEventName.ARRIVED.value:
            activity = activities[item["activity_id"]]
            task = tasks[item["task_id"]]
            visit = create_room_visit_request(
                run=run, requester=people_by_code[item["person_id"]], task=task,
                activity=activity, requested_at=item["time"],
                arrival_event=arrival_events[str(activity.pk)],
            )
            task.refresh_from_db()
            if visit is not None:
                affected_person_codes.update(
                    visit.responses.values_list("person__code", flat=True),
                )
        elif item["kind"] == RoomVisitEventName.DEADLINE_REACHED.value:
            visit = RoomVisitRequest.objects.select_for_update().select_related(
                "requester", "task", "activity",
            ).get(run=run, code=item["request_id"])
            if (visit.status != RoomVisitRequest.Status.PENDING
                    or visit.deadline_at != run.simulation_time):
                continue
            visit.status = RoomVisitRequest.Status.EXPIRED
            visit.active_task = None
            visit.save(update_fields=["status", "active_task"])
            visit.activity.status = Activity.Status.INTERRUPTED
            visit.activity.interrupted_at = run.simulation_time
            visit.activity.open_token = None
            visit.activity.due_at = run.simulation_time
            visit.activity.save(update_fields=["status", "interrupted_at", "open_token", "due_at"])
            visit.task.status = StaffTask.Status.PAUSED
            visit.task.save(update_fields=["status"])
            tasks[visit.task.code].status = StaffTask.Status.PAUSED
            deadline_event = deadline_events.get(visit.code)
            if deadline_event is None:
                raise ValueError("A room-visit deadline must have its persisted source event")
            history_sequence = (run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1
            WorldEvent.objects.create(
                run=run, person=visit.requester, activity_pk=visit.activity.pk,
                sequence=history_sequence, simulation_time=run.simulation_time,
                kind=ActivityEventName.INTERRUPTED.value,
                actors=[visit.requester.code], location=visit.requester.location,
                causal_event_sequence=deadline_event.sequence,
                payload={"activity_id": visit.activity.pk,
                         "from_status": Activity.Status.WAITING_ACCESS,
                         "to_status": Activity.Status.INTERRUPTED,
                         "from_stage": visit.activity.stage, "to_stage": visit.activity.stage,
                         "from_wait_reason": visit.activity.wait_reason,
                         "to_wait_reason": visit.activity.wait_reason,
                         "activity_code": visit.activity.activity_code,
                         "activity_kind": visit.activity.kind},
            )
            record_room_visit_experience(
                event=deadline_event, owner=visit.requester, visit=visit,
                predicate=EvidencePredicate.ROOM_VISIT_RESULT,
                value={"request_id": visit.code,
                       "outcome": RoomVisitExperienceOutcome.PERMISSION_NOT_GRANTED.value},
            )
            affected_person_codes.add(visit.requester.code)
    return RoomVisitBoundaryResult(frozenset(affected_person_codes))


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


def _record_room_visit_experience(*, event, owner, visit, predicate, value):
    """Append one participant-scoped room-visit fact from its delivered event."""
    if event.run_id != visit.run_id or owner.run_id != visit.run_id:
        raise ValueError("Room-visit evidence must remain within one run")
    if owner.code not in event.actors:
        raise ValueError("A room-visit evidence owner must be an event participant")
    expected = {
        "run_id": visit.run_id,
        "owner_id": owner.pk,
        "subject_kind": EvidenceSubjectKind.EVENT.value,
        "subject_code": visit.code,
        "predicate": predicate.value,
        "value": value,
        "kind": EvidenceKind.EXPERIENCED.value,
        "source": event.kind,
        "learned_at": event.simulation_time,
        "effective_at": event.simulation_time,
        "event": event,
    }
    identity = {
        "event": event,
        "owner": owner,
        "subject_kind": expected["subject_kind"],
        "subject_code": expected["subject_code"],
        "predicate": expected["predicate"],
    }
    existing = Evidence.objects.filter(**identity).first()
    if existing is not None:
        if any(getattr(existing, field) != expected[field] for field in
               ("value", "kind", "source", "learned_at", "effective_at")):
            raise ValueError("Conflicting room-visit experience already exists for its source event")
        return existing
    return Evidence.objects.create(**expected)


def _create_room_visit_request(*, run, requester, task, activity, requested_at,
                               arrival_event, open_activity_statuses):
    """Persist one observed housekeeping knock and interrupt present guests' ordinary service activities."""
    run = Run.objects.select_for_update().get(pk=run.pk)
    requester = Person.objects.select_for_update().select_related("location").get(pk=requester.pk, run=run)
    task = StaffTask.objects.select_for_update().select_related("target", "owner").get(pk=task.pk, run=run)
    activity = Activity.objects.select_for_update().select_related("person", "origin", "target").get(
        pk=activity.pk, run=run,
    )
    if requester.role != Person.Role.STAFF or requester.job_code != StaffJobName.HOUSEKEEPER.value:
        raise ValueError("only a housekeeper can request a guest-room cleaning visit")
    if (task.template_code != StaffWorkName.GUEST_ROOM_CLEANING.value
            or task.status != StaffTask.Status.CLAIMED or task.owner_id != requester.pk):
        raise ValueError("a room visit request requires the requester's claimed cleaning task")
    if (activity.person_id != requester.pk or activity.staff_task_id != task.pk
            or activity.target_id != task.target_id
            or activity.status not in open_activity_statuses):
        raise ValueError("a room visit request must belong to the active task activity at its target")
    if (requested_at != run.simulation_time
            or activity.stage != ActivityStageName.ACCESS_CHECK.value
            or activity.status != Activity.Status.WAITING_ACCESS):
        raise ValueError("a room visit requires a current-time request after the housekeeper reaches the room")
    if not task.target.party_code:
        raise ValueError("a housekeeping visit target must be a generated guest room")
    if task.room_visit_requests.filter(active_task=task).exists():
        raise ValueError("this housekeeping task already has a pending room visit")

    if not _cleaning_window_open(requested_at):
        _record_cleaning_window_skip(
            run, requester=requester, task=task, activity=activity,
            causal_event=arrival_event,
        )
        return None

    occupants = list(Person.objects.select_for_update().filter(
        run=run, location=task.target, role=Person.Role.GUEST,
    ).order_by("code"))
    if not occupants:
        activity.status = Activity.Status.RUNNING
        activity.stage = ActivityStageName.SERVICE.value
        activity.remaining_seconds = activity.duration_seconds
        activity.due_at = requested_at + activity.duration_seconds
        activity.save(update_fields=["status", "stage", "remaining_seconds", "due_at"])
        WorldEvent.objects.create(
            run=run,
            person=requester, activity_pk=activity.pk,
            sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
            simulation_time=requested_at, kind=ActivityEventName.RESUMED.value,
            actors=[requester.code], location=task.target,
            causal_event_sequence=arrival_event.sequence, causal_decision=activity.causal_decision,
            payload={"activity_id": activity.pk, "from_status": Activity.Status.WAITING_ACCESS,
                     "to_status": Activity.Status.RUNNING,
                     "from_stage": ActivityStageName.ACCESS_CHECK.value,
                     "to_stage": ActivityStageName.SERVICE.value,
                     "from_wait_reason": "", "to_wait_reason": "",
                     "activity_code": activity.activity_code, "activity_kind": activity.kind},
        )
        WorldEvent.objects.create(
            run=run,
            person=requester, activity_pk=activity.pk,
            sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
            simulation_time=requested_at, kind=RoomVisitEventName.CLEANING_STARTED.value,
            actors=[requester.code], location=task.target,
            causal_event_sequence=arrival_event.sequence, causal_decision=activity.causal_decision,
            payload={"task_id": task.code, "activity_id": str(activity.pk),
                     "outcome": "room_empty_at_arrival"},
        )
        return None
    deadline_at = requested_at + ROOM_VISIT_RESPONSE_WINDOW_SECONDS
    visit_number = task.room_visit_requests.count() + 1
    visit_code = f"room-visit:{task.code}:{visit_number:03}"
    next_sequence = (run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1
    event = WorldEvent.objects.create(
        run=run, sequence=next_sequence, simulation_time=requested_at,
        kind=RoomVisitEventName.REQUESTED.value,
        actors=sorted({requester.code, *(person.code for person in occupants)}),
        location=task.target,
        causal_event_sequence=arrival_event.sequence,
        causal_decision=activity.causal_decision,
        payload={"request_id": visit_code, "purpose": task.template_code,
                 "requested_at": requested_at, "deadline_at": deadline_at,
                 "task_id": task.code, "activity_id": str(activity.pk)},
    )
    visit = RoomVisitRequest.objects.create(
        run=run, code=visit_code, task=task, active_task=task, activity=activity, requester=requester,
        target=task.target, purpose=task.template_code, requested_at=requested_at,
        deadline_at=deadline_at, causal_event=event,
    )
    activity.due_at = deadline_at
    activity.save(update_fields=["due_at"])
    RoomVisitResponse.objects.bulk_create([
        RoomVisitResponse(request=visit, person=person)
        for person in occupants
    ])
    request_value = {"request_id": visit.code, "purpose": visit.purpose,
                     "target_location_code": visit.target.code,
                     "deadline_at": visit.deadline_at}
    for response in visit.responses.select_related("person").order_by("person_id"):
        _record_room_visit_experience(
            event=event, owner=response.person, visit=visit,
            predicate=EvidencePredicate.ROOM_VISIT_REQUEST, value=request_value,
        )
    _record_room_visit_experience(
        event=event, owner=requester, visit=visit,
        predicate=EvidencePredicate.ROOM_VISIT_REQUEST, value=request_value,
    )
    active_activities = list(Activity.objects.select_for_update().filter(
        run=run, person__in=occupants, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
        status__in=open_activity_statuses, stage=ActivityStageName.SERVICE.value,
        origin=task.target, target=task.target,
    ).select_related("causal_decision", "person").order_by("created_sequence", "id"))
    interruption_events = []
    for item in active_activities:
        item.remaining_seconds = max(0, item.due_at - requested_at)
        item.status = Activity.Status.INTERRUPTED
        item.interrupted_at = requested_at
        item.open_token = None
        interruption_events.append(WorldEvent(
            run=run, person=item.person, activity_pk=item.pk,
            sequence=next_sequence + len(interruption_events) + 1,
            simulation_time=requested_at, kind=ActivityEventName.INTERRUPTED.value,
            actors=[item.person.code], location=task.target,
            causal_event_sequence=event.sequence, causal_decision=item.causal_decision,
            payload={"activity_id": str(item.pk), "reason": RoomVisitEventName.REQUESTED.value,
                     "request_id": visit_code, "remaining_seconds": item.remaining_seconds},
        ))
    if active_activities:
        Activity.objects.bulk_update(active_activities,
                                     ["remaining_seconds", "status", "interrupted_at", "open_token"])
        WorldEvent.objects.bulk_create(interruption_events)
    run.revision += 1
    run.save(update_fields=["revision"])
    return visit


def _release_room_visit_task(run, visit, causal_decision):
    _release_cleaning_task(run, visit.task, visit.requester, causal_decision)


def _cleaning_window_open(simulation_time):
    return 21_600 <= simulation_time % 86_400 < 64_800


def _release_cleaning_task(run, task, requester, causal_decision):
    definition = STAFF_WORK_DEFINITIONS[StaffWorkName(task.template_code)]
    task.status = StaffTask.Status.EXPIRED if task.expires_at <= run.simulation_time else StaffTask.Status.AVAILABLE
    task.owner = None
    task.review_at = None
    task.review_decision = None
    task.save(update_fields=["status", "owner", "review_at", "review_decision"])
    if task.status == StaffTask.Status.AVAILABLE:
        review_at = min(run.simulation_time + definition.review_interval_seconds, task.expires_at)
        StaffTaskResponse.objects.update_or_create(
            task=task, person=requester,
            defaults={"deferred_until": review_at, "causal_decision": causal_decision},
        )


def _record_cleaning_window_skip(run, *, requester, task, activity, causal_event, visit=None,
                                 causal_decision=None, record_activity_transition=True):
    """Close a housekeeping approach that can no longer start during the work window."""
    if visit is not None:
        visit.status = RoomVisitRequest.Status.RESOLVED
        visit.active_task = None
        visit.save(update_fields=["status", "active_task"])
    activity.status = Activity.Status.CANCELLED
    activity.remaining_seconds = 0
    activity.resource_requested_at = None
    activity.open_token = None
    activity.save(update_fields=["status", "remaining_seconds", "resource_requested_at", "open_token"])
    _release_cleaning_task(run, task, requester, causal_decision)
    sequence = (run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1
    skipped = WorldEvent.objects.create(
        run=run, sequence=sequence, simulation_time=run.simulation_time,
        kind=RoomVisitEventName.SKIPPED.value, actors=[requester.code], location=task.target,
        causal_event_sequence=causal_event.sequence, causal_decision=causal_decision,
        payload={"request_id": visit.code if visit is not None else None,
                 "task_id": task.code, "activity_id": str(activity.pk),
                 "reason": "cleaning_window_closed", "outcome": "cleaning_window_closed"},
    )
    if record_activity_transition:
        WorldEvent.objects.create(
            run=run, person=requester, activity_pk=activity.pk, sequence=sequence + 1,
            simulation_time=run.simulation_time, kind=ActivityEventName.CANCELLED.value,
            actors=[requester.code], location=requester.location,
            causal_event_sequence=skipped.sequence, causal_decision=causal_decision,
            payload={"activity_id": activity.pk, "from_status": Activity.Status.WAITING_ACCESS,
                     "to_status": Activity.Status.CANCELLED,
                     "reason_code": "cleaning_window_closed"},
        )
    return skipped

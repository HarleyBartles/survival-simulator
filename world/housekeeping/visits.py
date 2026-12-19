"""Persistence helpers for housekeeping room visits and cleaning transitions."""

from django.db.models import Max

from world.codex import (ActivityEventName, ActivityKindName, ActivityStageName,
                         RoomVisitEventName, StaffJobName, StaffWorkName,
                         STAFF_WORK_DEFINITIONS)
from world.knowledge import EvidenceKind, EvidencePredicate, EvidenceSubjectKind
from world.models import (Activity, Evidence, Person, RoomVisitRequest,
                          RoomVisitResponse, Run, StaffTask, StaffTaskResponse,
                          WorldEvent)
from world.scenario_contract import ROOM_VISIT_RESPONSE_WINDOW_SECONDS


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

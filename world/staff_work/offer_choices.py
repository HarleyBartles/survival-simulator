"""Persisted choices for direct staff-task offers and responses."""

from dataclasses import dataclass
from typing import Callable

from world.codex import (
    ActivityKindName, ActivityStageName, MealRequestStatusName,
    StaffDutyStateName, StaffScheduleName, StaffTaskOfferActionName,
    StaffTaskOfferConflictName, StaffWorkCommitmentName, StaffWorkEventName,
    StaffWorkName,
)
from world.models import (
    Activity, DecisionRequest, MealPreparation, MealRequest, Person,
    ReceptionServiceRequest, Run, StaffTask, StaffTaskResponse, WorldEvent,
)


@dataclass(frozen=True)
class StaffTaskOfferCollaborators:
    validate_staff_task_scope: Callable
    staff_task_service_seconds: Callable
    staff_task_shift_conflict: Callable
    route_arrives_before_deadline: Callable
    frozen_offer_commitment: Callable
    rostered_for_meal_task: Callable
    reception_request_has_open_slot: Callable
    record_staff_task_offer_conflict: Callable
    eligible_staff_codes: Callable
    interrupt_sleep_for_direct_offer: Callable
    route_between: Callable
    staff_duty_context: Callable
    staff_work_definitions: dict
    open_activity_statuses: tuple[str, ...]


@dataclass(frozen=True)
class StaffTaskOfferChoiceResult:
    next_event_sequence: int
    next_activity_sequence: int
    created_activity_count: int
    retry_person_codes: frozenset[str]
    event_kind: str
    event_actors: list[str]
    option_payload: dict[str, object]


def apply_staff_task_offer_choice(
    *, run: Run, person: Person, decision: DecisionRequest, selected, graph,
    staff_break_windows, next_event_sequence: int, next_activity_sequence: int,
    option_payload: dict[str, object], collaborators: StaffTaskOfferCollaborators,
) -> StaffTaskOfferChoiceResult:
    """Persist the selected task offer response within the caller-owned Run transaction."""
    retry_person_codes: set[str] = set()
    created_activity_count = 0
    event_kind = ""
    event_actors: list[str] = []
    task = StaffTask.objects.select_for_update().select_related(
        "target", "owner", "offered_by", "offered_to", "causal_event",
    ).get(run=run, code=selected.task_id)
    collaborators.validate_staff_task_scope(run, person, task)
    task_code = StaffWorkName(task.template_code)
    definition = collaborators.staff_work_definitions[task_code]
    service_seconds = collaborators.staff_task_service_seconds(run, task.template_code, definition)
    task_action = selected.action
    if task_action == StaffTaskOfferActionName.OFFER:
        recipient = Person.objects.select_for_update().select_related(
            "supervisor", "location",
        ).filter(run=run, code=selected.target_person_id).first()
        conflict = None
        if (recipient is None or recipient.role != Person.Role.STAFF
                or recipient.supervisor_id != person.pk):
            conflict = StaffTaskOfferConflictName.RECIPIENT_NOT_DIRECT_REPORT
        elif recipient.job_code not in {job.value for job in definition.eligible_jobs}:
            conflict = StaffTaskOfferConflictName.RECIPIENT_JOB_INELIGIBLE
        elif (person.staff_schedule_code and
              collaborators.staff_duty_context(person.staff_schedule_code, run.simulation_time,
                                 staff_break_windows)[1]
              == StaffDutyStateName.OFF_SHIFT):
            conflict = StaffTaskOfferConflictName.OFFERER_OFF_SHIFT
        elif (selected.task_code != task_code
              or task.status != StaffTask.Status.AVAILABLE or task.owner_id is not None
              or task.available_at > run.simulation_time or task.expires_at <= run.simulation_time):
            conflict = StaffTaskOfferConflictName.TASK_UNAVAILABLE
        elif recipient is not None:
            reception_deadline = None
            if task.template_code == StaffWorkName.RECEPTION_SERVICE.value:
                reception_request = ReceptionServiceRequest.objects.select_for_update().filter(
                    run=run, service_task=task,
                    status=ReceptionServiceRequest.Status.QUEUED,
                ).first()
                if (reception_request is None
                        or not collaborators.reception_request_has_open_slot(run, reception_request)
                        or reception_request.deadline_at <= run.simulation_time):
                    conflict = StaffTaskOfferConflictName.TASK_UNAVAILABLE
                elif reception_request is not None:
                    reception_deadline = reception_request.deadline_at
            recipient_route = collaborators.route_between(graph, recipient.location.code, task.target.code)
            if (conflict is None and (recipient_route is None
                    or task.target.code not in recipient.known_location_codes
                    or Person.Role.STAFF not in (task.target.access_roles or
                                                 [Person.Role.GUEST, Person.Role.STAFF]))):
                conflict = StaffTaskOfferConflictName.TASK_UNREACHABLE
            elif (conflict is None and not collaborators.route_arrives_before_deadline(
                    recipient_route, run.simulation_time, reception_deadline)):
                conflict = StaffTaskOfferConflictName.TASK_UNAVAILABLE
            elif conflict is None:
                conflict = collaborators.staff_task_shift_conflict(
                    recipient, run.simulation_time, recipient_route, service_seconds,
                    task.template_code, staff_break_windows,
                )
        offer_expires_at = min(run.simulation_time + definition.review_interval_seconds,
                               task.expires_at)
        if conflict is None and offer_expires_at <= run.simulation_time:
            conflict = StaffTaskOfferConflictName.TASK_UNAVAILABLE
        if conflict is not None:
            actors = [person.code]
            if recipient is not None:
                actors.append(recipient.code)
            collaborators.record_staff_task_offer_conflict(
                run, task, person, decision, next_event_sequence, selected, conflict, actors,
            )
            next_event_sequence += 1
            retry_person_codes.add(person.code)
            event_kind = StaffWorkEventName.CLAIM_CONFLICT.value
            event_actors = sorted(set(actors))
            option_payload.update({"task_id": task.code, "task_code": task.template_code,
                                   "task_action": task_action.value,
                                   "conflict_reason": conflict.value})
        else:
            task.status = StaffTask.Status.OFFERED
            task.offered_by = person
            task.offered_to = recipient
            task.offer_expires_at = offer_expires_at
            task.save(update_fields=["status", "offered_by", "offered_to", "offer_expires_at"])
            option_payload.update({"task_id": task.code, "task_code": task.template_code,
                                   "task_action": task_action.value,
                                   "task_status": task.status,
                                   "target_person_id": recipient.code,
                                   "offer_expires_at": offer_expires_at})
            created_event = WorldEvent.objects.create(
                run=run, sequence=next_event_sequence, simulation_time=run.simulation_time,
                kind=StaffWorkEventName.OFFER_CREATED.value,
                actors=sorted({person.code, recipient.code}), location=task.target,
                causal_event_sequence=(task.causal_event.sequence if task.causal_event_id else None),
                causal_decision=decision, payload=option_payload.copy(),
            )
            task.causal_event = created_event
            task.save(update_fields=["causal_event"])
            next_event_sequence += 1
            wake_event = collaborators.interrupt_sleep_for_direct_offer(
                run=run, recipient=recipient, offer_event=created_event,
                sequence=next_event_sequence,
            )
            if wake_event is not None:
                next_event_sequence += 1
            event_kind = StaffWorkEventName.OFFER_CREATED.value
            event_actors = sorted({person.code, recipient.code})
            retry_person_codes.add(recipient.code)
    else:
        offerer = task.offered_by
        actors = [person.code]
        if offerer is not None:
            actors.append(offerer.code)
        offer_is_current = (
            task_action in (StaffTaskOfferActionName.ACCEPT, StaffTaskOfferActionName.DECLINE)
            and task.template_code == selected.task_code.value
            and task.status == StaffTask.Status.OFFERED and task.owner_id is None
            and task.offered_to_id == person.pk
            and task.offered_by_id is not None
            and person.supervisor_id == task.offered_by_id
            and selected.offered_by_person_id == task.offered_by.code
            and selected.offer_expires_at == task.offer_expires_at
            and task.offer_expires_at is not None
            and task.offer_expires_at > run.simulation_time
            and task.expires_at > run.simulation_time
            and person.job_code in {job.value for job in definition.eligible_jobs}
        )
        conflict = None
        if not offer_is_current:
            conflict = StaffTaskOfferConflictName.OFFER_NOT_PENDING
        elif task_action == StaffTaskOfferActionName.ACCEPT:
            already_owns_task = StaffTask.objects.filter(owner_id=person.pk).exclude(pk=task.pk).exists()
            has_open_activity = Activity.objects.filter(
                run=run, person=person, status__in=collaborators.open_activity_statuses,
            ).exists()
            route = collaborators.route_between(graph, person.location.code, task.target.code)
            if already_owns_task:
                conflict = StaffTaskOfferConflictName.RECIPIENT_ALREADY_OWNS_WORK
            elif task.template_code == StaffWorkName.RECEPTION_SERVICE.value and (
                    not ReceptionServiceRequest.objects.filter(
                        run=run, service_task=task,
                        status=ReceptionServiceRequest.Status.QUEUED,
                    ).exists()
                    or task.reception_service_request.deadline_at <= run.simulation_time):
                conflict = StaffTaskOfferConflictName.TASK_UNAVAILABLE
            elif has_open_activity:
                conflict = StaffTaskOfferConflictName.RECIPIENT_BUSY
            elif (route is None or task.target.code not in person.known_location_codes
                  or person.role not in task.target.access_roles):
                conflict = StaffTaskOfferConflictName.TASK_UNREACHABLE
            elif (task.template_code == StaffWorkName.RECEPTION_SERVICE.value
                  and not collaborators.route_arrives_before_deadline(
                      route, run.simulation_time,
                      task.reception_service_request.deadline_at,
                  )):
                conflict = StaffTaskOfferConflictName.TASK_UNAVAILABLE
            else:
                _, duty_state, _ = collaborators.staff_duty_context(
                    StaffScheduleName(person.staff_schedule_code), run.simulation_time,
                    staff_break_windows,
                )
                frozen_commitment = collaborators.frozen_offer_commitment(decision, selected, definition)
                rostered_meal_duty = collaborators.rostered_for_meal_task(person, task, staff_break_windows)
                current_commitment = (
                    StaffWorkCommitmentName.SHIFT_DUTY
                    if duty_state == StaffDutyStateName.ON_SHIFT or rostered_meal_duty else
                    StaffWorkCommitmentName.VOLUNTARY
                    if duty_state == StaffDutyStateName.OFF_SHIFT
                    and definition.allow_off_shift_volunteer else None
                )
                option_payload["commitment"] = (
                    frozen_commitment.value if frozen_commitment else None
                )
                if current_commitment is None:
                    conflict = (
                        StaffTaskOfferConflictName.STAFF_OFF_SHIFT
                        if duty_state == StaffDutyStateName.OFF_SHIFT else
                        StaffTaskOfferConflictName.WORK_COMMITMENT_CHANGED
                    )
                elif frozen_commitment != current_commitment:
                    conflict = (
                        StaffTaskOfferConflictName.STAFF_OFF_SHIFT
                        if frozen_commitment == StaffWorkCommitmentName.SHIFT_DUTY
                        and duty_state == StaffDutyStateName.OFF_SHIFT else
                        StaffTaskOfferConflictName.WORK_COMMITMENT_CHANGED
                    )
                elif current_commitment == StaffWorkCommitmentName.SHIFT_DUTY:
                    conflict = (None if rostered_meal_duty else collaborators.staff_task_shift_conflict(
                        person, run.simulation_time, route, service_seconds,
                        task.template_code, staff_break_windows,
                    ))
            if (conflict is None and task.meal_service_location_id is not None
                    and not MealPreparation.objects.filter(task=task).exists()
                    and not MealRequest.objects.filter(
                        run=run, service_location_id=task.meal_service_location_id,
                        status=MealRequestStatusName.PENDING.value,
                        **({"service_window": task.meal_service_window,
                            "occurrence_open_at": task.meal_window_open_at,
                            "occurrence_close_at": task.meal_window_close_at}
                           if task.meal_service_window else {}),
                    ).exists()):
                task.status = StaffTask.Status.EXPIRED
                task.offered_by = None
                task.offered_to = None
                task.offer_expires_at = None
                task.save(update_fields=["status", "offered_by", "offered_to", "offer_expires_at"])
                conflict = StaffTaskOfferConflictName.TASK_UNAVAILABLE
        if conflict is not None:
            collaborators.record_staff_task_offer_conflict(
                run, task, person, decision, next_event_sequence, selected, conflict, actors,
            )
            next_event_sequence += 1
            retry_person_codes.add(person.code)
            event_kind = StaffWorkEventName.CLAIM_CONFLICT.value
            event_actors = sorted(set(actors))
            option_payload.update({"task_id": task.code, "task_code": task.template_code,
                                   "task_action": task_action.value,
                                   "conflict_reason": conflict.value})
        elif task_action == StaffTaskOfferActionName.ACCEPT:
            offer_event_sequence = task.causal_event.sequence if task.causal_event_id else None
            task.status = StaffTask.Status.CLAIMED
            task.owner = person
            task.offered_by = None
            task.offered_to = None
            task.offer_expires_at = None
            task.causal_decision = decision
            task.save(update_fields=["status", "owner", "offered_by", "offered_to",
                                     "offer_expires_at", "causal_decision"])
            target = task.target
            route = collaborators.route_between(graph, person.location.code, target.code)
            stage = (ActivityStageName.TRAVEL.value if route else
                     ActivityStageName.ACCESS_CHECK.value
                     if task.template_code == StaffWorkName.GUEST_ROOM_CLEANING.value
                     else ActivityStageName.SERVICE.value)
            remaining = route[0]["seconds"] if route else service_seconds
            activity = Activity.objects.create(
                run=run, person=person, kind=ActivityKindName.STAFF_WORK.value,
                activity_code=task.template_code, staff_task=task,
                status=Activity.Status.RUNNING, origin=person.location, target=target,
                route=route, route_index=0, stage=stage, created_sequence=next_activity_sequence,
                started_at=run.simulation_time, due_at=run.simulation_time + remaining,
                duration_seconds=service_seconds, remaining_seconds=remaining,
                open_token=person.code, causal_decision=decision,
            )
            next_activity_sequence += 1
            created_activity_count += 1
            option_payload.update({"task_id": task.code, "task_code": task.template_code,
                                   "task_action": task_action.value,
                                   "task_status": task.status,
                                   "activity_id": str(activity.pk)})
            accepted_event = WorldEvent.objects.create(
                run=run, sequence=next_event_sequence, simulation_time=run.simulation_time,
                kind=StaffWorkEventName.OFFER_ACCEPTED.value,
                actors=sorted(set(actors)), location=task.target,
                causal_event_sequence=offer_event_sequence,
                causal_decision=decision, payload=option_payload.copy(),
            )
            task.causal_event = accepted_event
            task.save(update_fields=["causal_event"])
            next_event_sequence += 1
            event_kind = StaffWorkEventName.OFFER_ACCEPTED.value
            event_actors = sorted(set(actors))
        else:
            offer_event_sequence = task.causal_event.sequence if task.causal_event_id else None
            task.status = (StaffTask.Status.EXPIRED if task.expires_at <= run.simulation_time
                           else StaffTask.Status.AVAILABLE)
            task.offered_by = None
            task.offered_to = None
            task.offer_expires_at = None
            task.save(update_fields=["status", "offered_by", "offered_to", "offer_expires_at"])
            option_payload.update({"task_id": task.code, "task_code": task.template_code,
                                   "task_action": task_action.value,
                                   "task_status": task.status})
            declined_event = WorldEvent.objects.create(
                run=run, sequence=next_event_sequence, simulation_time=run.simulation_time,
                kind=StaffWorkEventName.OFFER_DECLINED.value,
                actors=sorted(set(actors)), location=task.target,
                causal_event_sequence=offer_event_sequence,
                causal_decision=decision, payload=option_payload.copy(),
            )
            task.causal_event = declined_event
            task.save(update_fields=["causal_event"])
            next_event_sequence += 1
            event_kind = StaffWorkEventName.OFFER_DECLINED.value
            event_actors = sorted(set(actors))
            if task.status == StaffTask.Status.AVAILABLE:
                review_at = min(run.simulation_time + definition.review_interval_seconds,
                                task.expires_at)
                for participant in (offerer, person):
                    if participant is not None and review_at > run.simulation_time:
                        StaffTaskResponse.objects.update_or_create(
                            task=task, person=participant,
                            defaults={"deferred_until": review_at, "causal_decision": decision},
                        )
                deferred_codes = set(task.responses.filter(
                    deferred_until__gt=run.simulation_time,
                ).values_list("person__code", flat=True))
                eligible_codes = [code for code in collaborators.eligible_staff_codes(run, definition)
                                  if code not in deferred_codes]
                retry_person_codes.update(eligible_codes)
                reopened_event = WorldEvent.objects.create(
                    run=run, sequence=next_event_sequence,
                    simulation_time=run.simulation_time,
                    kind=StaffWorkEventName.AVAILABLE.value,
                    actors=eligible_codes, location=task.target,
                    causal_event_sequence=declined_event.sequence,
                    causal_decision=decision,
                    payload={"task_id": task.code, "task_code": task.template_code,
                             "released_after_offer_decline": True},
                )
                task.causal_event = reopened_event
                task.save(update_fields=["causal_event"])
                next_event_sequence += 1
    return StaffTaskOfferChoiceResult(
        next_event_sequence=next_event_sequence,
        next_activity_sequence=next_activity_sequence,
        created_activity_count=created_activity_count,
        retry_person_codes=frozenset(retry_person_codes),
        event_kind=event_kind,
        event_actors=event_actors,
        option_payload=option_payload,
    )

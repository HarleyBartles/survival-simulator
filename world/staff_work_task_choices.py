"""Persisted choices for concrete staff work tasks."""

from dataclasses import dataclass
from typing import Callable

from world.codex import (
    ActivityKindName, ActivityStageName, MealPreparationStatusName, MealRequestStatusName,
    ScenarioEventName, StaffDutyStateName, StaffJobName, StaffTaskOfferConflictName,
    StaffWorkActionName, StaffWorkCommitmentName, StaffWorkEventName, StaffWorkName,
    StaffWorkOption,
)
from world.decision import DecisionError
from world.models import (
    Activity, DecisionRequest, Evidence, MealCookSlot, MealPreparation, MealRequest,
    Person, ReceptionServiceRequest, Run, StaffTask, StaffTaskResponse, WorldEvent,
)


@dataclass(frozen=True)
class StaffWorkTaskChoiceCollaborators:
    validate_staff_task_scope: Callable
    staff_task_service_seconds: Callable
    staff_task_shift_conflict: Callable
    paused_task_service_seconds: Callable
    rostered_for_meal_task: Callable
    reception_request_has_open_slot: Callable
    eligible_staff_codes: Callable
    interrupt_for_decision: Callable
    route_between: Callable
    staff_duty_context: Callable
    staff_work_definitions: dict
    notice_claim_bundles: dict


@dataclass(frozen=True)
class StaffWorkTaskChoiceResult:
    next_event_sequence: int
    next_activity_sequence: int
    created_activity_count: int
    retry_person_codes: frozenset[str]
    event_kind: str
    event_actors: list[str]
    option_payload: dict[str, object]


def apply_staff_work_task_choice(
    *, run: Run, person: Person, decision: DecisionRequest, selected: StaffWorkOption,
    graph, staff_break_windows, next_event_sequence: int, next_activity_sequence: int,
    created: int, retry_person_codes: set[str], event_kind: str, event_actors: list[str],
    option_payload: dict[str, object], collaborators: StaffWorkTaskChoiceCollaborators,
) -> StaffWorkTaskChoiceResult:
    """Apply a concrete task action inside the caller-owned Run boundary transaction."""
    created_before = created
    retry_person_codes = set(retry_person_codes)
    task = StaffTask.objects.select_for_update().select_related("target", "owner").get(
        run=run, code=selected.task_id)
    collaborators.validate_staff_task_scope(run, person, task)
    definition = collaborators.staff_work_definitions[selected.task_code]
    if selected.action == StaffWorkActionName.ACCEPT:
        reception_conflict = None
        if task.template_code == StaffWorkName.RECEPTION_SERVICE.value:
            reception_request = ReceptionServiceRequest.objects.select_for_update().filter(
                run=run, service_task=task,
                status=ReceptionServiceRequest.Status.QUEUED,
            ).select_related("inquiry").first()
            reception_route = collaborators.route_between(graph, person.location.code, task.target.code)
            if (reception_request is None
                    or not collaborators.reception_request_has_open_slot(run, reception_request)
                    or reception_request.deadline_at <= run.simulation_time
                    or reception_route is None
                    or run.simulation_time + sum(leg["seconds"] for leg in reception_route)
                    >= reception_request.deadline_at):
                reception_conflict = StaffTaskOfferConflictName.TASK_UNAVAILABLE
            elif person.job_code != StaffJobName.RECEPTIONIST.value:
                reception_conflict = StaffTaskOfferConflictName.RECIPIENT_JOB_INELIGIBLE
        service_seconds = collaborators.staff_task_service_seconds(run, task.template_code, definition)
        already_owns_task = StaffTask.objects.filter(
            owner_id=person.pk).exclude(pk=task.pk).exists()
        conflict = reception_conflict
        _, current_duty_state, _ = collaborators.staff_duty_context(
            person.staff_schedule_code, run.simulation_time,
            staff_break_windows,
        ) if person.staff_schedule_code else (None, None, 0)
        rostered_meal_window_duty = collaborators.rostered_for_meal_task(
            person, task, staff_break_windows,
        )
        expected_commitment = (
            StaffWorkCommitmentName.SHIFT_DUTY
            if current_duty_state == StaffDutyStateName.ON_SHIFT
            or rostered_meal_window_duty else
            StaffWorkCommitmentName.VOLUNTARY
            if current_duty_state == StaffDutyStateName.OFF_SHIFT else None
        )
        route = collaborators.route_between(graph, person.location.code, task.target.code)
        if (task.template_code == StaffWorkName.RECEPTION_SERVICE.value
                and route is not None):
            deadline = ReceptionServiceRequest.objects.filter(
                run=run, service_task=task,
                status=ReceptionServiceRequest.Status.QUEUED,
            ).values_list("deadline_at", flat=True).first()
            if (deadline is not None and run.simulation_time
                    + sum(leg["seconds"] for leg in route) >= deadline):
                reception_conflict = StaffTaskOfferConflictName.TASK_UNAVAILABLE
        if conflict is not None:
            pass
        elif reception_conflict is not None:
            conflict = reception_conflict
        elif task.status != StaffTask.Status.AVAILABLE or task.owner_id is not None:
            conflict = StaffTaskOfferConflictName.TASK_UNAVAILABLE
        elif already_owns_task:
            conflict = StaffTaskOfferConflictName.RECIPIENT_ALREADY_OWNS_WORK
        elif selected.rostered_meal_window_duty != rostered_meal_window_duty:
            conflict = StaffTaskOfferConflictName.WORK_COMMITMENT_CHANGED
        elif (route is None or task.target.code not in person.known_location_codes
              or Person.Role.STAFF not in (task.target.access_roles or
                                           [Person.Role.GUEST, Person.Role.STAFF])):
            conflict = StaffTaskOfferConflictName.TASK_UNREACHABLE
        elif selected.commitment != expected_commitment or expected_commitment is None:
            conflict = (StaffTaskOfferConflictName.STAFF_OFF_SHIFT
                        if selected.commitment == StaffWorkCommitmentName.SHIFT_DUTY
                        and current_duty_state == StaffDutyStateName.OFF_SHIFT
                        else StaffTaskOfferConflictName.WORK_COMMITMENT_CHANGED)
        else:
            conflict = (None if (selected.commitment == StaffWorkCommitmentName.VOLUNTARY
                                 or rostered_meal_window_duty)
                        else collaborators.staff_task_shift_conflict(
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
            task.save(update_fields=["status"])
            conflict = StaffTaskOfferConflictName.TASK_UNAVAILABLE
        if conflict is not None:
            option_payload.update({"task_id": task.code, "task_code": task.template_code,
                                   "task_action": selected.action.value,
                                   "conflict_reason": conflict.value})
            event_kind = StaffWorkEventName.CLAIM_CONFLICT.value
            retry_person_codes.add(person.code)
        else:
            if selected.interrupts_activity is not None:
                collaborators.interrupt_for_decision(
                    run=run, person=person, request=decision,
                    context=selected.interrupts_activity, sequence=next_event_sequence,
                )
                next_event_sequence += 1
                person.intention = ""
                person.save(update_fields=["intention"])
            task.status = StaffTask.Status.CLAIMED
            task.owner = person
            task.causal_decision = decision
            if selected.task_code == StaffWorkName.GUEST_NOTICE_POSTING:
                intent = selected.communication_intent
                if intent is None:
                    raise DecisionError("notice_intent_missing",
                                        "Accepting guest notice work requires a selected claim bundle")
                source_evidence = Evidence.objects.filter(
                    run=run, owner=person, subject_kind="world", subject_code="restaurant",
                    predicate="restaurant_meal_service_report",
                    event__kind=ScenarioEventName.HEAD_CHEF_REPORTED_FOOD_STOCKOUT.value,
                ).order_by("-learned_at", "-id").first()
                if source_evidence is None or not all(
                        source_evidence.value.get(claim.value) is True
                        for claim in collaborators.notice_claim_bundles[intent]):
                    raise DecisionError("notice_source_evidence_missing",
                                        "The selected notice claims are not in the manager's report")
                option_payload.update({
                    "communication_intent": intent.value,
                    "claim_ids": [claim.value for claim in collaborators.notice_claim_bundles[intent]],
                    "board_id": "reception-information-board",
                    "audience": "guests", "word_limit": 24,
                    "source_event_sequence": source_evidence.event.sequence,
                })
            task.save(update_fields=["status", "owner", "causal_decision"])
            target = task.target
            stage = (ActivityStageName.TRAVEL.value if route else
                     ActivityStageName.ACCESS_CHECK.value
                     if task.template_code == StaffWorkName.GUEST_ROOM_CLEANING.value
                     else ActivityStageName.SERVICE.value)
            remaining = route[0]["seconds"] if route else service_seconds
            Activity.objects.create(
                run=run, person=person, kind=ActivityKindName.STAFF_WORK.value,
                activity_code=task.template_code,
                staff_task=task, status=Activity.Status.RUNNING, origin=person.location, target=target,
                route=route, route_index=0, stage=stage, created_sequence=next_activity_sequence,
                started_at=run.simulation_time, due_at=run.simulation_time + remaining,
                duration_seconds=service_seconds, remaining_seconds=remaining,
                open_token=person.code, causal_decision=decision,
            )
            next_activity_sequence += 1
            created += 1
            event_kind = StaffWorkEventName.ACCEPTED.value
    elif selected.action == StaffWorkActionName.RESUME:
        if task.status != StaffTask.Status.PAUSED or task.owner_id != person.pk:
            raise DecisionError("stale_task", "The paused task is no longer owned by this person")
        activity = task.activities.filter(status=Activity.Status.INTERRUPTED).order_by("-id").first()
        if activity is None:
            raise DecisionError("missing_task_activity", "The paused task has no interrupted activity to resume")
        route = collaborators.route_between(graph, person.location.code, task.target.code)
        conflict = (StaffTaskOfferConflictName.TASK_UNREACHABLE if route is None else
                    collaborators.staff_task_shift_conflict(
                        person, run.simulation_time, route,
                        collaborators.paused_task_service_seconds(task, definition),
                        task.template_code, staff_break_windows,
                    ))
        if conflict is not None:
            option_payload.update({"task_id": task.code, "task_code": task.template_code,
                                   "task_action": selected.action.value,
                                   "conflict_reason": conflict.value})
            event_kind = StaffWorkEventName.CLAIM_CONFLICT.value
            retry_person_codes.add(person.code)
        else:
            activity.status = Activity.Status.RUNNING
            activity.open_token = person.code
            activity.interrupted_at = None
            activity.due_at = run.simulation_time + activity.remaining_seconds
            activity.save(update_fields=["status", "open_token", "interrupted_at", "due_at"])
            task.status = StaffTask.Status.CLAIMED
            task.review_at = None
            task.review_decision = None
            task.save(update_fields=["status", "review_at", "review_decision"])
            created += 1
            event_kind = StaffWorkEventName.RESUMED.value
    elif selected.action == StaffWorkActionName.RELEASE:
        if task.status != StaffTask.Status.PAUSED or task.owner_id != person.pk:
            raise DecisionError("stale_task", "The paused task is no longer owned by this person")
        if task.template_code == StaffWorkName.KITCHEN_PREPARATION.value:
            abandoned_activity = task.activities.filter(
                person=person, status=Activity.Status.INTERRUPTED,
            ).order_by("-id").first()
            if abandoned_activity is not None:
                abandoned_activity.status = Activity.Status.CANCELLED
                abandoned_activity.completed_at = run.simulation_time
                abandoned_activity.remaining_seconds = 0
                abandoned_activity.open_token = None
                abandoned_activity.save(update_fields=[
                    "status", "completed_at", "remaining_seconds", "open_token",
                ])
                option_payload["abandoned_activity_id"] = abandoned_activity.pk
            slot_ids = list(MealCookSlot.objects.select_for_update().filter(
                run=run, cook_id=person.pk,
                current_preparation__task=task,
                current_preparation__status=MealPreparationStatusName.PREPARING.value,
            ).values_list("pk", flat=True))
            MealCookSlot.objects.filter(pk__in=slot_ids).update(current_preparation=None)
        task.status = (StaffTask.Status.EXPIRED if task.expires_at <= run.simulation_time
                       else StaffTask.Status.AVAILABLE)
        task.owner = None
        task.review_at = None
        task.review_decision = None
        task.save(update_fields=["status", "owner", "review_at", "review_decision"])
        review_at = min(run.simulation_time + definition.review_interval_seconds,
                        task.expires_at)
        StaffTaskResponse.objects.update_or_create(
            task=task, person=person,
            defaults={"deferred_until": review_at, "causal_decision": decision},
        )
        eligible_staff = collaborators.eligible_staff_codes(run, definition)
        retry_person_codes.update(eligible_staff)
        event_actors = sorted(set(eligible_staff) | {person.code})
        event_kind = StaffWorkEventName.RELEASED.value
    elif selected.action == StaffWorkActionName.DEFER:
        if task.status != StaffTask.Status.PAUSED or task.owner_id != person.pk:
            raise DecisionError("stale_task", "The paused task is no longer owned by this person")
        task.review_at = run.simulation_time + definition.review_interval_seconds
        task.review_decision = decision
        task.save(update_fields=["review_at", "review_decision"])
        event_kind = StaffWorkEventName.DEFERRED.value
    option_payload.update({"task_id": task.code, "task_code": task.template_code,
                           "task_action": selected.action.value,
                           "task_status": task.status})
    if selected.commitment is not None:
        option_payload["commitment"] = selected.commitment.value
    task_event = WorldEvent.objects.create(
        run=run, sequence=next_event_sequence, simulation_time=run.simulation_time,
        kind=event_kind, actors=event_actors, location=task.target,
        causal_event_sequence=(task.causal_event.sequence if task.causal_event_id else None),
        causal_decision=decision, payload=option_payload.copy(),
    )
    if (selected.action == StaffWorkActionName.RELEASE
            or (selected.action == StaffWorkActionName.ACCEPT
                and selected.task_code == StaffWorkName.GUEST_NOTICE_POSTING)):
        task.causal_event = task_event
        task.save(update_fields=["causal_event"])
    next_event_sequence += 1
    return StaffWorkTaskChoiceResult(
        next_event_sequence=next_event_sequence,
        next_activity_sequence=next_activity_sequence,
        created_activity_count=created - created_before,
        retry_person_codes=frozenset(retry_person_codes),
        event_kind=event_kind,
        event_actors=event_actors,
        option_payload=option_payload,
    )

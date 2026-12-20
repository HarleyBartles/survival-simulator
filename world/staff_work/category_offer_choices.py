"""Persisted choices for shared staff task category offers."""

from dataclasses import dataclass
from typing import Callable

from world.codex import (
    ActivityKindName, ActivityStageName, StaffDutyStateName, StaffTaskOfferActionName,
    StaffTaskOfferConflictName, StaffWorkCommitmentName, StaffWorkEventName,
    StaffWorkOfferStatusName,
)
from world.decision import DecisionError
from world.models import Activity, DecisionRequest, Person, Run, StaffTask, StaffWorkOffer, WorldEvent


@dataclass(frozen=True)
class StaffCategoryOfferChoiceCollaborators:
    select_room_cleaning_task: Callable
    staff_task_service_seconds: Callable
    interrupt_sleep_for_direct_offer: Callable
    staff_duty_context: Callable
    resolve_category_offer: Callable
    staff_work_definitions: dict
    open_activity_statuses: tuple[str, ...]


@dataclass(frozen=True)
class StaffCategoryOfferChoiceResult:
    next_event_sequence: int
    next_activity_sequence: int
    created_activity_count: int
    retry_person_codes: frozenset[str]
    event_kind: str
    event_actors: list[str]
    option_payload: dict[str, object]


def apply_staff_category_offer_choice(
    *, run: Run, person: Person, decision: DecisionRequest, selected, graph,
    staff_break_windows, next_event_sequence: int, next_activity_sequence: int,
    created_activity_count: int, retry_person_codes, event_kind: str, event_actors: list[str],
    option_payload: dict[str, object], collaborators: StaffCategoryOfferChoiceCollaborators,
) -> StaffCategoryOfferChoiceResult:
    """Apply one task-less StaffTaskOfferOption inside the caller-owned transaction."""
    retry_person_codes = set(retry_person_codes)
    option_payload = dict(option_payload)
    created = created_activity_count
    if selected.action == StaffTaskOfferActionName.OFFER:
        recipient = Person.objects.select_for_update().select_related(
            "supervisor", "location",
        ).filter(run=run, code=selected.target_person_id).first()
        conflict = None
        if (recipient is None or recipient.role != Person.Role.STAFF
                or recipient.supervisor_id != person.pk):
            conflict = StaffTaskOfferConflictName.RECIPIENT_NOT_DIRECT_REPORT
        elif recipient.job_code not in {job.value for job in
                                        collaborators.staff_work_definitions[selected.task_code].eligible_jobs}:
            conflict = StaffTaskOfferConflictName.RECIPIENT_JOB_INELIGIBLE
        elif not person.staff_schedule_code or collaborators.staff_duty_context(
                person.staff_schedule_code, run.simulation_time,
                staff_break_windows)[1] == StaffDutyStateName.OFF_SHIFT:
            conflict = StaffTaskOfferConflictName.OFFERER_OFF_SHIFT
        elif StaffTask.objects.filter(owner=recipient).exists():
            conflict = StaffTaskOfferConflictName.RECIPIENT_ALREADY_OWNS_WORK
        elif StaffWorkOffer.objects.filter(
                run=run, offered_to=recipient, template_code=selected.task_code.value,
                status=StaffWorkOfferStatusName.PENDING.value,
                expires_at__gt=run.simulation_time,
        ).exists():
            conflict = StaffTaskOfferConflictName.OFFER_NOT_PENDING
        else:
            definition = collaborators.staff_work_definitions[selected.task_code]
            recipient_duty = (collaborators.staff_duty_context(recipient.staff_schedule_code,
                                                run.simulation_time, staff_break_windows)[1]
                              if recipient.staff_schedule_code else None)
            commitment = (StaffWorkCommitmentName.SHIFT_DUTY
                          if recipient_duty != StaffDutyStateName.OFF_SHIFT else
                          StaffWorkCommitmentName.VOLUNTARY
                          if recipient_duty == StaffDutyStateName.OFF_SHIFT
                          and definition.allow_off_shift_volunteer else None)
            candidate, _ = collaborators.select_room_cleaning_task(
                run, recipient, selected.candidate_task_ids, graph, commitment,
            ) if commitment is not None else (None, None)
            if candidate is None:
                conflict = StaffTaskOfferConflictName.TASK_UNAVAILABLE
        if conflict is not None:
            option_payload.update({"task_code": selected.task_code.value,
                                   "task_action": selected.action.value,
                                   "target_person_id": selected.target_person_id,
                                   "conflict_reason": conflict.value,
                                   "candidate_count": len(selected.candidate_task_ids)})
            event_kind = StaffWorkEventName.CLAIM_CONFLICT.value
            event_actors = sorted({person.code, selected.target_person_id})
        else:
            code = f"room-work:{decision.pk}:{recipient.code}"
            expires_at = min(
                run.simulation_time + definition.review_interval_seconds,
                max(task.expires_at for task in StaffTask.objects.filter(
                    run=run, code__in=selected.candidate_task_ids,
                )),
            )
            if expires_at <= run.simulation_time:
                raise DecisionError("invalid_category_offer_expiry",
                                    "Room-cleaning offer must have a future expiry")
            offer = StaffWorkOffer.objects.create(
                run=run, code=code, template_code=selected.task_code.value,
                offered_by=person, offered_to=recipient,
                candidate_task_codes=selected.candidate_task_ids,
                created_at=run.simulation_time, expires_at=expires_at,
                status=StaffWorkOfferStatusName.PENDING.value,
                active_key=f"{recipient.code}:{selected.task_code.value}",
                causal_decision=decision,
            )
            offer_event = WorldEvent.objects.create(
                run=run, sequence=next_event_sequence,
                simulation_time=run.simulation_time,
                kind=StaffWorkEventName.OFFER_CREATED.value,
                actors=sorted({person.code, recipient.code}),
                causal_decision=decision,
                payload={"category_offer_id": offer.code,
                         "task_code": offer.template_code,
                         "target_person_id": recipient.code,
                         "offer_expires_at": offer.expires_at,
                         "candidate_count": len(offer.candidate_task_codes)},
            )
            next_event_sequence += 1
            offer.causal_event = offer_event
            offer.save(update_fields=["causal_event"])
            wake_event = collaborators.interrupt_sleep_for_direct_offer(
                run=run, recipient=recipient, offer_event=offer_event,
                sequence=next_event_sequence,
            )
            if wake_event is not None:
                next_event_sequence += 1
            option_payload.update({"category_offer_id": offer.code,
                                   "task_code": offer.template_code,
                                   "task_action": selected.action.value,
                                   "target_person_id": recipient.code,
                                   "offer_expires_at": offer.expires_at,
                                   "candidate_count": len(offer.candidate_task_codes)})
            event_kind = StaffWorkEventName.OFFER_CREATED.value
            event_actors = sorted({person.code, recipient.code})
            retry_person_codes.add(recipient.code)
    else:
        offer = StaffWorkOffer.objects.select_for_update().select_related(
            "offered_by", "offered_to", "causal_event",
        ).filter(run=run, code=selected.offer_id, offered_to=person).first()
        offer_is_current = (
            offer is not None
            and offer.status == StaffWorkOfferStatusName.PENDING.value
            and offer.template_code == selected.task_code.value
            and offer.offered_by_id == person.supervisor_id
            and selected.offered_by_person_id == offer.offered_by.code
            and selected.offer_expires_at == offer.expires_at
            and offer.expires_at > run.simulation_time
        )
        if not offer_is_current:
            option_payload.update({"category_offer_id": selected.offer_id,
                                   "task_code": selected.task_code.value,
                                   "task_action": selected.action.value,
                                   "outcome": "offer_unavailable"})
            event_kind = StaffWorkEventName.CLAIM_CONFLICT.value
        elif selected.action == StaffTaskOfferActionName.DECLINE:
            decline_event = WorldEvent.objects.create(
                run=run, sequence=next_event_sequence,
                simulation_time=run.simulation_time,
                kind=StaffWorkEventName.OFFER_DECLINED.value,
                actors=sorted({person.code, offer.offered_by.code}),
                causal_event_sequence=(offer.causal_event.sequence
                                       if offer.causal_event_id else None),
                causal_decision=decision,
                payload={"category_offer_id": offer.code,
                         "task_code": offer.template_code,
                         "outcome": StaffWorkOfferStatusName.DECLINED.value},
            )
            next_event_sequence += 1
            collaborators.resolve_category_offer(
                offer, StaffWorkOfferStatusName.DECLINED.value, decision, decline_event,
            )
            option_payload.update({"category_offer_id": offer.code,
                                   "task_code": offer.template_code,
                                   "task_action": selected.action.value})
            event_kind = StaffWorkEventName.OFFER_DECLINED.value
            event_actors = sorted({person.code, offer.offered_by.code})
        else:
            _, duty_state, _ = collaborators.staff_duty_context(
                person.staff_schedule_code, run.simulation_time,
                staff_break_windows,
            ) if person.staff_schedule_code else (None, None, 0)
            current_commitment = (StaffWorkCommitmentName.SHIFT_DUTY
                                  if duty_state == StaffDutyStateName.ON_SHIFT else
                                  StaffWorkCommitmentName.VOLUNTARY
                                  if duty_state == StaffDutyStateName.OFF_SHIFT
                                  and collaborators.staff_work_definitions[selected.task_code].allow_off_shift_volunteer
                                  else None)
            commitment = selected.commitment or current_commitment
            has_activity = Activity.objects.filter(
                run=run, person=person, status__in=collaborators.open_activity_statuses,
            ).exists()
            task, route = (None, None) if has_activity or commitment != current_commitment else (
                collaborators.select_room_cleaning_task(
                    run, person, offer.candidate_task_codes, graph, commitment,
                )
            )
            if task is None:
                unavailable_event = WorldEvent.objects.create(
                    run=run, sequence=next_event_sequence,
                    simulation_time=run.simulation_time,
                    kind=StaffWorkEventName.CLAIM_CONFLICT.value,
                    actors=sorted({person.code, offer.offered_by.code}),
                    causal_event_sequence=(offer.causal_event.sequence
                                           if offer.causal_event_id else None),
                    causal_decision=decision,
                    payload={"category_offer_id": offer.code,
                             "task_code": offer.template_code,
                             "conflict_reason": StaffTaskOfferConflictName.TASK_UNAVAILABLE.value,
                             "outcome": StaffWorkOfferStatusName.UNAVAILABLE.value},
                )
                next_event_sequence += 1
                collaborators.resolve_category_offer(
                    offer, StaffWorkOfferStatusName.UNAVAILABLE.value,
                    decision, unavailable_event,
                )
                option_payload.update({"category_offer_id": offer.code,
                                       "task_code": offer.template_code,
                                       "task_action": selected.action.value,
                                       "outcome": StaffWorkOfferStatusName.UNAVAILABLE.value})
                event_kind = StaffWorkEventName.CLAIM_CONFLICT.value
                event_actors = sorted({person.code, offer.offered_by.code})
            else:
                offer_event = WorldEvent.objects.create(
                    run=run, sequence=next_event_sequence,
                    simulation_time=run.simulation_time,
                    kind=StaffWorkEventName.OFFER_ACCEPTED.value,
                    actors=sorted({person.code, offer.offered_by.code}),
                    location=task.target,
                    causal_event_sequence=(offer.causal_event.sequence
                                           if offer.causal_event_id else None),
                    causal_decision=decision,
                    payload={"category_offer_id": offer.code,
                             "task_id": task.code, "task_code": task.template_code,
                             "outcome": StaffWorkOfferStatusName.ACCEPTED.value},
                )
                next_event_sequence += 1
                collaborators.resolve_category_offer(
                    offer, StaffWorkOfferStatusName.ACCEPTED.value, decision, offer_event,
                )
                task.status = StaffTask.Status.CLAIMED
                task.owner = person
                task.causal_decision = decision
                task.causal_event = offer_event
                task.save(update_fields=["status", "owner", "causal_decision", "causal_event"])
                definition = collaborators.staff_work_definitions[selected.task_code]
                service_seconds = collaborators.staff_task_service_seconds(run, task.template_code, definition)
                stage = (ActivityStageName.TRAVEL.value if route else
                         ActivityStageName.ACCESS_CHECK.value)
                remaining = route[0]["seconds"] if route else service_seconds
                Activity.objects.create(
                    run=run, person=person, kind=ActivityKindName.STAFF_WORK.value,
                    activity_code=task.template_code, staff_task=task, status=Activity.Status.RUNNING,
                    origin=person.location, target=task.target, route=route,
                    route_index=0, stage=stage, created_sequence=next_activity_sequence,
                    started_at=run.simulation_time, due_at=run.simulation_time + remaining,
                    duration_seconds=service_seconds, remaining_seconds=remaining,
                    open_token=person.code, causal_decision=decision,
                )
                next_activity_sequence += 1
                created += 1
                option_payload.update({"category_offer_id": offer.code,
                                       "task_id": task.code, "task_code": task.template_code,
                                       "task_action": selected.action.value,
                                       "target_location_id": task.target.code})
                event_kind = StaffWorkEventName.OFFER_ACCEPTED.value
                event_actors = sorted({person.code, offer.offered_by.code})
    return StaffCategoryOfferChoiceResult(
        next_event_sequence=next_event_sequence,
        next_activity_sequence=next_activity_sequence,
        created_activity_count=created,
        retry_person_codes=frozenset(retry_person_codes),
        event_kind=event_kind,
        event_actors=event_actors,
        option_payload=option_payload,
    )

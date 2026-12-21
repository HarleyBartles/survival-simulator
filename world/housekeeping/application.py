"""Apply one housekeeping decision inside the caller-owned Run boundary."""

from dataclasses import dataclass
from typing import Callable

from world.codex import (
    RoomVisitAccessOption,
    RoomVisitResponseOption,
    StaffWorkActionName,
    StaffWorkEventName,
    StaffWorkName,
    StaffWorkOption,
)
from world.activity_status import OPEN_ACTIVITY_STATUSES
from world.housekeeping.rollover import (
    available_event_actors,
    close_housekeeping_task,
    history_coverage_complete,
    room_demand_state,
    task_has_recorded_outcome,
)
from world.models import DecisionRequest, Person, Run, StaffTask, WorldEvent
from world.staff_work.task_choices import StaffWorkTaskChoiceCollaborators


@dataclass(frozen=True)
class HousekeepingBoundaryCollaborators:
    """Existing caller-owned policy and persistence collaborators for one choice."""

    release_room_visit_task: Callable
    record_room_visit_experience: Callable
    select_room_cleaning_task: Callable
    apply_room_visit_access_choice: Callable
    apply_room_visit_response_choice: Callable
    apply_staff_work_task_choice: Callable
    staff_work_task_choice: StaffWorkTaskChoiceCollaborators


@dataclass(frozen=True)
class HousekeepingBoundaryChoice:
    """One frozen housekeeping choice and its current caller-owned accumulators."""

    run: Run
    person: Person
    decision: DecisionRequest
    selected: RoomVisitAccessOption | RoomVisitResponseOption | StaffWorkOption
    graph: dict[str, list[tuple[str, int]]]
    next_event_sequence: int
    next_activity_sequence: int
    created_activity_count: int
    retry_person_codes: frozenset[str]
    event_kind: str
    event_actors: list[str]
    option_payload: dict[str, object]
    activity_state_before: dict
    staff_break_windows: list
    collaborators: HousekeepingBoundaryCollaborators


@dataclass(frozen=True)
class HousekeepingBoundaryResult:
    """Updated boundary accumulators, with a special stale-choice disposition."""

    next_event_sequence: int
    next_activity_sequence: int
    created_activity_count: int
    retry_person_codes: frozenset[str]
    event_kind: str
    event_actors: list[str]
    option_payload: dict[str, object]
    activity_history_causes: dict
    touched_room_visit_codes: frozenset[str]
    stale_choice_applied: bool = False


def apply_housekeeping_boundary_choice(
    choice: HousekeepingBoundaryChoice,
) -> HousekeepingBoundaryResult:
    """Apply visit/access or direct cleaning-task choice without owning the Run transaction."""
    run = choice.run
    person = choice.person
    selected = choice.selected
    next_event_sequence = choice.next_event_sequence
    activity_history_causes = {}
    touched_room_visit_codes = frozenset()
    retries = set(choice.retry_person_codes)

    if isinstance(selected, RoomVisitAccessOption):
        result = choice.collaborators.apply_room_visit_access_choice(
            run=run, person=person, selected=selected, decision=choice.decision,
            next_event_sequence=next_event_sequence,
            activity_state_before=choice.activity_state_before,
            release_room_visit_task=choice.collaborators.release_room_visit_task,
        )
        if result.activity_history_cause is not None:
            activity, cause_decision, event_sequence, cause = result.activity_history_cause
            activity_history_causes[activity.pk] = (cause_decision, event_sequence, cause)
        return HousekeepingBoundaryResult(
            next_event_sequence=result.next_event_sequence,
            next_activity_sequence=choice.next_activity_sequence,
            created_activity_count=choice.created_activity_count,
            retry_person_codes=frozenset(retries | set(result.retry_person_codes)),
            event_kind=result.event_kind, event_actors=choice.event_actors,
            option_payload={**choice.option_payload, **result.option_payload},
            activity_history_causes=activity_history_causes,
            touched_room_visit_codes=touched_room_visit_codes,
        )

    if isinstance(selected, RoomVisitResponseOption):
        result = choice.collaborators.apply_room_visit_response_choice(
            run=run, person=person, selected=selected, decision=choice.decision,
            next_event_sequence=next_event_sequence, option_payload=choice.option_payload,
            record_room_visit_experience=choice.collaborators.record_room_visit_experience,
        )
        return HousekeepingBoundaryResult(
            next_event_sequence=result.next_event_sequence,
            next_activity_sequence=choice.next_activity_sequence,
            created_activity_count=choice.created_activity_count,
            retry_person_codes=frozenset(retries),
            event_kind=result.event_kind, event_actors=choice.event_actors,
            option_payload=result.option_payload,
            activity_history_causes=activity_history_causes,
            touched_room_visit_codes=frozenset({result.touched_room_visit_code}),
        )

    if (not isinstance(selected, StaffWorkOption)
            or selected.task_code != StaffWorkName.GUEST_ROOM_CLEANING):
        raise ValueError(
            "Housekeeping boundary accepts only room-visit or guest-room-cleaning choices"
        )

    if selected.task_id is None:
        task, _route = choice.collaborators.select_room_cleaning_task(
            run, person, selected.candidate_task_ids, choice.graph, selected.commitment,
        )
        if task is None:
            WorldEvent.objects.create(
                run=run, sequence=next_event_sequence, simulation_time=run.simulation_time,
                kind=StaffWorkEventName.CLAIM_CONFLICT.value, actors=[person.code],
                causal_decision=choice.decision,
                payload={
                    "task_code": selected.task_code.value,
                    "task_action": selected.action.value,
                    "candidate_count": len(selected.candidate_task_ids),
                    "outcome": "no_eligible_work",
                },
            )
            choice.decision.status = DecisionRequest.Status.APPLIED
            choice.decision.save(update_fields=["status"])
            return HousekeepingBoundaryResult(
                next_event_sequence=next_event_sequence + 1,
                next_activity_sequence=choice.next_activity_sequence,
                created_activity_count=choice.created_activity_count,
                retry_person_codes=frozenset(retries),
                event_kind=choice.event_kind, event_actors=choice.event_actors,
                option_payload=choice.option_payload,
                activity_history_causes=activity_history_causes,
                touched_room_visit_codes=touched_room_visit_codes,
                stale_choice_applied=True,
            )
        selected = selected.model_copy(update={"task_id": task.code})

    result = choice.collaborators.apply_staff_work_task_choice(
        run=run, person=person, decision=choice.decision, selected=selected,
        graph=choice.graph, staff_break_windows=choice.staff_break_windows,
        next_event_sequence=next_event_sequence,
        next_activity_sequence=choice.next_activity_sequence,
        created=choice.created_activity_count,
        retry_person_codes=retries, event_kind=choice.event_kind,
        event_actors=choice.event_actors, option_payload=choice.option_payload,
        collaborators=choice.collaborators.staff_work_task_choice,
    )
    next_event_sequence = result.next_event_sequence
    if selected.action == StaffWorkActionName.RELEASE:
        task = StaffTask.objects.select_for_update().select_related("owner", "target").get(
            run=run, code=selected.task_id,
        )
        demand_state = room_demand_state(
            run, task.target, run.simulation_time,
            history_complete=history_coverage_complete(run, run.simulation_time),
        )
        if (not task_has_recorded_outcome(run, task)
                and task.status in (StaffTask.Status.AVAILABLE, StaffTask.Status.EXPIRED)
                and demand_state is False):
            release_event = WorldEvent.objects.filter(
                run=run,
                sequence=result.next_event_sequence - 1,
                kind=StaffWorkEventName.RELEASED.value,
                causal_decision=choice.decision,
                payload__task_id=task.code,
            ).first()
            if release_event is None:
                raise ValueError("housekeeping release did not persist its causal event")

            sequence = result.next_event_sequence

            def next_sequence(_run):
                nonlocal sequence
                allocated = sequence
                sequence += 1
                return allocated

            closed = close_housekeeping_task(
                run,
                task,
                at=run.simulation_time,
                next_event_sequence=next_sequence,
                replacement_task_code=None,
                open_activity_statuses=OPEN_ACTIVITY_STATUSES,
                closure_reason="voluntary_release_no_demand",
                causal_event=release_event,
                closure_actors=[person.code],
            )
            if closed is not None:
                next_event_sequence = sequence
        elif (not task_has_recorded_outcome(run, task)
              and task.status == StaffTask.Status.EXPIRED and demand_state is None):
            release_event = WorldEvent.objects.filter(
                run=run,
                sequence=result.next_event_sequence - 1,
                kind=StaffWorkEventName.RELEASED.value,
                causal_decision=choice.decision,
                payload__task_id=task.code,
            ).first()
            if release_event is None:
                raise ValueError("housekeeping release did not persist its causal event")
            event = WorldEvent.objects.create(
                run=run,
                sequence=result.next_event_sequence,
                simulation_time=run.simulation_time,
                kind=StaffWorkEventName.AVAILABLE.value,
                actors=sorted(set(available_event_actors(
                    run, run.simulation_time, OPEN_ACTIVITY_STATUSES,
                )) | {person.code}),
                location=task.target,
                causal_event_sequence=release_event.sequence,
                payload={"task_id": task.code,
                         "task_code": StaffWorkName.GUEST_ROOM_CLEANING.value,
                         "available_at": run.simulation_time,
                         "reason": "released_obligation_carried_forward",
                         "outcome": "unfinished_obligation_retained"},
            )
            task.status = StaffTask.Status.AVAILABLE
            task.expires_at = run.simulation_time + 86_400
            task.causal_event = event
            task.save(update_fields=["status", "expires_at", "causal_event"])
            next_event_sequence = result.next_event_sequence + 1
    return HousekeepingBoundaryResult(
        next_event_sequence=next_event_sequence,
        next_activity_sequence=result.next_activity_sequence,
        created_activity_count=result.created_activity_count,
        retry_person_codes=frozenset(result.retry_person_codes),
        event_kind=result.event_kind, event_actors=result.event_actors,
        option_payload=result.option_payload,
        activity_history_causes=activity_history_causes,
        touched_room_visit_codes=touched_room_visit_codes,
    )

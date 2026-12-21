"""Durable SQL projection for one prepared Run advance boundary."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol
from uuid import UUID

from django.db.models import Max

from world.activity_experiences import ACTIVITY_EXPERIENCE_OUTCOME_BY_EVENT
from world.activity_status import OPEN_ACTIVITY_STATUSES
from world.codex import (
    ActivityEventName, ActivityFailureReason, ActivityStageName,
    MealServiceEventName, NEED_MODEL_FIELDS, NOTICE_BOARD_ID, NoticeEventName,
    ReceptionQuestionName, ScenarioEventName, STAFF_WORK_DEFINITIONS, StaffJobName,
    StaffWorkEventName, StaffWorkName, reception_wait_seconds, staff_duty_context,
)
from world.connection_projections import _connection_door_identity
from world.decision import DecisionError
from world.decision_composition import DomainCatalog
from world.housekeeping_visits import _record_room_visit_experience
from world.kitchen.preparations import (
    apply_meal_preparation_started as _apply_meal_preparation_started,
    assign_meal_preparations as _assign_meal_preparations,
    meal_task_start_event as _meal_task_start_event,
)
from world.kitchen.runtime_projection import CommittedKitchenPreparationProjection
from world.knowledge import EvidenceKind
from world.map_layout import doorway_between
from world.models import (
    Activity, Connection, Evidence, MealRequest, Person, ReceptionInquiryNeed, Run,
    StaffTask, StaffTaskResponse, StaffWorkOfferCooldown, WorldEvent,
)
from world.people.knowledge_reads import _current_evidence_for_people
from world.pressures import pressure_decimal
from world.reception.arrivals import persist_reception_arrivals
from world.reception.expiries import apply_staff_room_expiries
from world.reception.service_delivery import deliver_completed_reception_services
from world.reception.service_execution import apply_reception_service_transitions
from world.run_schedule import run_schedule_for
from world.runtime.advance import AdvanceBoundaryOutcome
from world.runtime.advance_connections import reconcile_connection_door_state
from world.runtime.advance_events import materialize_advance_events
from world.runtime.advance_persistence import persist_advance_snapshot_state
from world.scenario import MANAGEMENT_COVERAGE_SCENARIOS


@dataclass(frozen=True)
class AdvancePersistenceContext:
    """Prepared and fenced values needed to persist one engine boundary."""

    outcome: AdvanceBoundaryOutcome
    domain_catalog: DomainCatalog
    pre_advance_simulation_time: int
    has_retained_runtime: bool
    owner_id: UUID | None
    fencing_generation: int | None


@dataclass(frozen=True)
class AdvancePersistenceResult:
    """Projection facts needed by the Run coordinator after persistence."""

    response: dict[str, Any]
    new_decision_count: int
    meal_preparation_started: bool
    committed_kitchen_projection: CommittedKitchenPreparationProjection | None = None
    invalidate_runtime: bool = False


class AdvancePersistenceServiceHooks(Protocol):
    """Explicit service collaborators resolved at advance-call time."""

    _advance_person_history_watermark: Callable[..., Any]
    _apply_meal_preparation_boundary: Callable[..., Any]
    _eligible_staff_codes: Callable[..., Any]
    _ensure_front_reception_service_task: Callable[..., Any]
    _ensure_housekeeping_work: Callable[..., Any]
    _ensure_meal_work: Callable[..., Any]
    _finalize_physical_candidate_coverage_cursor: Callable[..., Any]
    _finish_staff_room_coallocation: Callable[..., Any]
    _finish_staff_room_time_share: Callable[..., Any]
    _latest_restaurant_entrance_sign_event: Callable[..., Any]
    _meal_occurrence_bounds: Callable[..., Any]
    _persist_manager_notice_distributions: Callable[..., Any]
    _persist_physical_exposure_candidates: Callable[..., Any]
    _queue_staff_room_coallocation: Callable[..., Any]
    _queue_staff_room_time_share: Callable[..., Any]
    _reception_desk_appears_unavailable: Callable[..., Any]
    _record_activity_experiences: Callable[..., Any]
    _record_guest_notice_read_history: Callable[..., Any]
    _record_notice_exposure_candidates: Callable[..., Any]
    _record_typed_notice_observations: Callable[..., Any]
    create_room_visit_request: Callable[..., Any]
    freeze_decisions: Callable[..., Any]


def persist_advance_projection(
    current_run: Run,
    context: AdvancePersistenceContext,
    hooks: AdvancePersistenceServiceHooks,
) -> AdvancePersistenceResult:
    """Persist snapshot, ordered events, domain facts, and next boundary."""
    committed_kitchen_projection = None
    snapshot_state = persist_advance_snapshot_state(
        current_run,
        context.outcome.result,
        context.outcome.engine_snapshot,
        person_model=Person,
        activity_model=Activity,
        run_schedule_for=run_schedule_for,
        pressure_decimal=pressure_decimal,
        need_model_fields=NEED_MODEL_FIELDS,
    )
    source_simulation_time = snapshot_state.source_simulation_time
    source_sequence_cursor = snapshot_state.source_sequence_cursor
    staff_break_windows = snapshot_state.staff_break_windows
    people_by_code = snapshot_state.people_by_code
    people_by_id = snapshot_state.people_by_id
    locations_by_code = snapshot_state.locations_by_code
    activities = snapshot_state.activities
    activity_states_before_advance = snapshot_state.activity_states_before_advance
    tasks = snapshot_state.tasks
    work_offers = snapshot_state.work_offers

    reception_work_review_codes = set()
    event_projection = materialize_advance_events(
        current_run,
        context.outcome.result,
        people_by_code=people_by_code,
        locations_by_code=locations_by_code,
        activities=activities,
        activity_states_before_advance=activity_states_before_advance,
        tasks=tasks,
        work_offers=work_offers,
        activity_model=Activity,
        staff_task_response_model=StaffTaskResponse,
        offer_cooldown_model=StaffWorkOfferCooldown,
        event_model=WorldEvent,
        eligible_staff_codes=hooks._eligible_staff_codes,
        latest_restaurant_entrance_sign_event=hooks._latest_restaurant_entrance_sign_event,
    )
    next_event_sequence = event_projection.next_event_sequence
    boundary_first_event_sequence = event_projection.boundary_first_event_sequence
    affected = event_projection.affected
    independently_affected = event_projection.independently_affected
    break_opened = event_projection.break_opened
    break_closed = event_projection.break_closed
    open_activity_meal_wait_reviews = event_projection.open_activity_meal_wait_reviews
    event_rows = event_projection.event_rows
    available_event_sequences = event_projection.available_event_sequences
    task_causal_event_sequences = event_projection.task_causal_event_sequences
    category_offer_event_sequences = event_projection.category_offer_event_sequences
    room_offer_expiry_sequences = event_projection.room_offer_expiry_sequences
    candidate_source_sequences = event_projection.candidate_source_sequences
    scenario_event_sequences = event_projection.scenario_event_sequences
    blocked_attempt_sources = event_projection.blocked_attempt_sources
    meal_close_rows_by_window = {}
    for event_row in event_rows:
        if event_row.kind != MealServiceEventName.WINDOW_CLOSED.value:
            continue
        window = event_row.payload.get("service_window")
        meal_close_rows_by_window.setdefault((event_row.simulation_time, window), []).append(event_row)
    for event_row in event_rows:
        if (event_row.kind != ActivityEventName.FAILED.value
                or event_row.payload.get("reason_code")
                != ActivityFailureReason.MEAL_WINDOW_CLOSED.value):
            continue
        activity = activities.get(event_row.payload.get("activity_id"))
        owner = people_by_id.get(activity.person_id) if activity is not None else None
        if (activity is None or activity.run_id != current_run.pk
                or owner is None or owner.run_id != current_run.pk
                or owner.code not in event_row.actors or not activity.service_window_code):
            raise DecisionError(
                "meal_close_causal_event_invalid_activity",
                "A meal-window failure must identify its persisted activity owner and service window",
            )
        close_rows = meal_close_rows_by_window.get(
            (event_row.simulation_time, activity.service_window_code),
            [],
        )
        if len(close_rows) != 1 or owner.code not in close_rows[0].actors:
            raise DecisionError(
                "meal_close_causal_event_missing",
                "A meal-window failure must match exactly one shared close event for its owner",
            )
        close_row = close_rows[0]
        if (close_row.run_id != current_run.pk
                or close_row.kind != MealServiceEventName.WINDOW_CLOSED.value
                or close_row.simulation_time != event_row.simulation_time
                or close_row.payload.get("service_window") != activity.service_window_code
                or (event_row.causal_event_sequence is not None
                    and event_row.causal_event_sequence != close_row.sequence)):
            raise DecisionError(
                "meal_close_causal_event_mismatch",
                "A meal-window failure has a conflicting shared close event reference",
            )
        event_row.causal_event_sequence = close_row.sequence

    for event_row in event_rows:
        source_spec = blocked_attempt_sources.get(event_row.sequence)
        if source_spec is None:
            continue
        activity = activities.get(event_row.activity_pk)
        owner = people_by_id.get(activity.person_id) if activity is not None else None
        source_sequence = (source_spec["source_sequence"] or
                           scenario_event_sequences.get(source_spec["source_event_key"]))
        source_event = next((row for row in event_rows if row.sequence == source_sequence), None)
        if source_event is None and source_sequence is not None:
            source_event = current_run.events.filter(sequence=source_sequence).first()
        expected_door = _connection_door_identity(
            source_spec["from_location_code"], source_spec["to_location_code"],
        )
        lock_source_kinds = {
            ScenarioEventName.RESTAURANT_ENTRANCE_SECURED.value,
            ScenarioEventName.CONNECTION_DOOR_SECURED.value,
        }
        if (activity is None or owner is None or activity.run_id != current_run.pk
                or owner.run_id != current_run.pk or owner.code not in event_row.actors
                or source_spec["door_id"] != expected_door
                or source_event is None or source_event.run_id != current_run.pk
                or source_event.kind not in lock_source_kinds
                or source_event.payload.get("door_id") != expected_door
                or {source_event.payload.get("origin_code"),
                    source_event.payload.get("destination_code")}
                != {source_spec["from_location_code"], source_spec["to_location_code"]}
                or (source_spec["source_event_key"] is not None
                    and source_event.payload.get("event_key") != source_spec["source_event_key"])
                or (source_event.simulation_time, source_event.sequence)
                >= (event_row.simulation_time, event_row.sequence)):
            raise DecisionError("invalid_locked_door_activity_failure",
                                "A blocked crossing must identify its same-run locked doorway source")
        event_row.causal_event_sequence = source_event.sequence

    reconcile_connection_door_state(
        current_run,
        event_rows,
        context.outcome.result,
        locations_by_code,
        connection_model=Connection,
        door_identity=_connection_door_identity,
        doorway_geometry=doorway_between,
    )

    WorldEvent.objects.bulk_create(event_rows)
    hooks._persist_physical_exposure_candidates(
        current_run, context.outcome.result, candidate_source_sequences, people_by_code, locations_by_code,
        source_simulation_time, source_sequence_cursor,
    )
    created_notice_posts = hooks._persist_manager_notice_distributions(
        current_run, context.outcome.result.get("_manager_notice_distributions", []), locations_by_code,
    )
    hooks._record_typed_notice_observations(
        current_run, context.outcome.result, event_rows, context.outcome.typed_notice_posts_before, created_notice_posts,
    )
    if context.outcome.notices_by_board:
        reception = locations_by_code.get("reception")
        arrival_sequences = [row.sequence for row in event_rows
                             if row.kind == "person_arrived"
                             and row.location_id == getattr(reception, "id", None)]
        arrivals = current_run.events.filter(
            sequence__in=arrival_sequences,
        ).order_by("sequence") if arrival_sequences else []
        hooks._record_notice_exposure_candidates(
            current_run, context.outcome.notice_watermark, context.outcome.notices_by_board, arrivals,
            people_by_code, {NOTICE_BOARD_ID: reception} if reception is not None else {},
        )
    apply_staff_room_expiries(
        run=current_run, result=context.outcome.result,
        room_offer_expiry_sequences=room_offer_expiry_sequences,
        finish_staff_room_coallocation=hooks._finish_staff_room_coallocation,
        finish_staff_room_time_share=hooks._finish_staff_room_time_share,
    )
    if context.outcome.result.get("observation_window_ended"):
        current_run.status = Run.Status.PAUSED
        current_run.save(update_fields=["status"])
        hooks._advance_person_history_watermark(current_run)
        hooks._finalize_physical_candidate_coverage_cursor(current_run, context.outcome.result)
        persisted_engine_event_count = sum(not item.get("_skip_persist") for item in context.outcome.result["events"])
        command_result = {"simulation_time": context.outcome.result["simulation_time"],
                          "event_count": persisted_engine_event_count,
                          "new_decisions": 0, "no_future_work": False,
                          "observation_window_ended": True}
        return AdvancePersistenceResult(
            response=command_result,
            new_decision_count=0,
            meal_preparation_started=False,
            invalidate_runtime=True,
        )
    for offer_code, sequence in category_offer_event_sequences.items():
        offer = work_offers[offer_code]
        offer.causal_event = WorldEvent.objects.get(run=current_run, sequence=sequence)
        offer.save(update_fields=["status", "active_key", "causal_event"])
    from world.restaurant.party_meal_lifecycle import apply_party_meal_lifecycle_events

    apply_party_meal_lifecycle_events(
        run=current_run, result=context.outcome.result, event_rows=event_rows,
        source_activity_arrivals=context.outcome.source_activity_arrivals,
        source_activity_snapshots=context.outcome.source_activity_snapshots,
        source_person_locations=context.outcome.source_person_locations,
        pre_advance_simulation_time=context.pre_advance_simulation_time,
    )
    for item in context.outcome.result["events"]:
        if item["kind"] != ScenarioEventName.RECEPTION_INQUIRY_PROMPT.value:
            continue
        requester = people_by_code.get(item.get("requester_code"))
        event_row = next((event for event in event_rows
                          if event.kind == ScenarioEventName.RECEPTION_INQUIRY_PROMPT.value
                          and event.simulation_time == item["time"]), None)
        event = (current_run.events.filter(sequence=event_row.sequence).first()
                 if event_row is not None else None)
        try:
            question_code = ReceptionQuestionName(item.get("question_code"))
        except ValueError as error:
            raise DecisionError("invalid_reception_inquiry_prompt",
                                "The scenario supplied an unsupported reception question") from error
        if (requester is None or requester.role != Person.Role.GUEST
                or requester.code not in (event.actors if event else [])
                or item.get("source") != "scenario_injection"
                or event is None or event.simulation_time != item["time"]):
            raise DecisionError("invalid_reception_inquiry_prompt",
                                "The scenario inquiry must identify its guest and injected source")
        need_code = f"scenario:road-status:{requester.code}"
        need, created_need = ReceptionInquiryNeed.objects.get_or_create(
            run=current_run, requester=requester,
            trigger_event=event, question_code=question_code.value,
            defaults={"code": need_code, "created_at": item["time"]},
        )
        if (need.code != need_code or need.status != ReceptionInquiryNeed.Status.OPEN
                or need.created_at != item["time"]):
            raise DecisionError("reception_inquiry_conflict",
                                "The injected owner inquiry conflicts with its persisted trigger")
        if created_need:
            affected.add(requester.code)
            independently_affected.add(requester.code)
    reception_arrival = persist_reception_arrivals(
        run=current_run, result=context.outcome.result, event_rows=event_rows, activities=activities,
        people_by_code=people_by_code, reception=locations_by_code.get("reception"),
        reception_wait_seconds=reception_wait_seconds,
        desk_appears_unavailable=hooks._reception_desk_appears_unavailable,
        ensure_front_reception_service_task=hooks._ensure_front_reception_service_task,
    )
    affected.update(reception_arrival.affected_person_codes)
    independently_affected.update(reception_arrival.independently_affected_person_codes)
    reception_work_review_codes.update(reception_arrival.work_review_person_codes)
    reception_service_transitions = apply_reception_service_transitions(
        run=current_run, result=context.outcome.result, event_rows=event_rows,
        people_by_code=people_by_code, tasks=tasks,
        reception=locations_by_code.get("reception"),
        staff_break_windows=staff_break_windows,
        open_activity_statuses=OPEN_ACTIVITY_STATUSES,
        staff_duty_context=staff_duty_context,
    )
    affected.update(reception_service_transitions.affected_person_codes)
    independently_affected.update(
        reception_service_transitions.independently_affected_person_codes,
    )
    reception_service_delivery = deliver_completed_reception_services(
        current_run,
        context.outcome.result["events"],
        event_rows,
        people_by_code,
        locations_by_code,
        tasks,
        current_evidence_for_people=_current_evidence_for_people,
        queue_staff_room_coallocation=hooks._queue_staff_room_coallocation,
        queue_staff_room_time_share=hooks._queue_staff_room_time_share,
        management_coverage_scenarios=MANAGEMENT_COVERAGE_SCENARIOS,
    )
    reception_service_completions = (
        reception_service_delivery.processed_completion_count
    )
    affected.update(reception_service_delivery.affected_person_codes)
    independently_affected.update(reception_service_delivery.affected_person_codes)
    if reception_service_completions or reception_service_transitions.had_timeout_events:
        eligible_codes = hooks._ensure_front_reception_service_task(
            current_run, locations_by_code["reception"],
        )
        affected.update(eligible_codes)
        independently_affected.update(eligible_codes)
        reception_work_review_codes.update(eligible_codes)
    for item in context.outcome.result["events"]:
        read = item.get("notice_read_result")
        if read is not None:
            hooks._record_guest_notice_read_history(
                current_run, item, read, boundary_first_event_sequence,
                people_by_code, locations_by_code,
            )
    for item in context.outcome.result["events"]:
        generation = item.get("notice_result")
        if generation is None:
            continue
        completion = current_run.events.filter(
            sequence__gte=boundary_first_event_sequence,
            kind=StaffWorkEventName.COMPLETED.value,
            payload__task_id=item["task_id"],
        ).order_by("sequence").first()
        if completion is None:
            raise ValueError("A posted notice requires its persisted task completion event")
        task = current_run.staff_tasks.select_related("causal_event").get(code=item["task_id"])
        WorldEvent.objects.create(
            run=current_run,
            sequence=(current_run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
            simulation_time=item["time"], kind=NoticeEventName.POSTED.value,
            actors=[item["person_id"]], location=locations_by_code["reception"],
            causal_event_sequence=completion.sequence,
            causal_decision=completion.causal_decision,
            payload={
                "notice_id": f"{task.code}:posted",
                "task_id": task.code,
                "board_id": "reception-information-board",
                "audience": "guests",
                "text": generation["text"],
                "claim_ids": list(task.causal_event.payload.get("claim_ids", []))
                if task.causal_event_id else [],
                "source_event_sequence": task.causal_event.payload.get("source_event_sequence")
                if task.causal_event_id else None,
                "generation": generation,
            },
        )
    for item in context.outcome.result["events"]:
        if item["kind"] != ScenarioEventName.HEAD_CHEF_REPORTED_FOOD_STOCKOUT.value:
            continue
        manager = people_by_code.get(item.get("recipient_code"))
        reporter = people_by_code.get(item.get("reporter_code"))
        pending_report_event = next((event for event in event_rows
                                     if event.kind == ScenarioEventName.HEAD_CHEF_REPORTED_FOOD_STOCKOUT.value
                                     and event.simulation_time == item["time"]
                                     and manager is not None and manager.code in event.actors), None)
        report_event = (WorldEvent.objects.get(run=current_run, sequence=pending_report_event.sequence)
                        if pending_report_event is not None else None)
        if (manager is None or manager.role != Person.Role.STAFF
                or manager.job_code != StaffJobName.HOTEL_MANAGER.value
                or reporter is None or reporter.job_code != StaffJobName.HEAD_CHEF.value
                or report_event is None):
            raise ValueError("The injected Head Chef report must name its manager recipient and source")
        claims = item.get("claims")
        expected_claims = {
            "restaurant_meal_service_unavailable": True,
            "head_chef_reported_food_shortage": True,
            "reopening_time_unknown": True,
        }
        if claims != expected_claims or item.get("effective_at") >= item["time"]:
            raise ValueError("The injected Head Chef report has invalid claims or effective time")
        evidence, _ = Evidence.objects.get_or_create(
            run=current_run, owner=manager, event=report_event,
            subject_kind="world", subject_code="restaurant",
            predicate="restaurant_meal_service_report",
            defaults={"value": claims, "kind": EvidenceKind.REPORTED.value,
                      "source": "head_chef_report", "learned_at": item["time"],
                      "effective_at": item["effective_at"]},
        )
        if evidence.value != claims or evidence.event_id != report_event.pk:
            raise DecisionError("report_evidence_conflict", "The manager's saved report evidence conflicts")
        affected.add(manager.code)
        independently_affected.add(manager.code)
    from world.restaurant.order_persistence import persist_restaurant_order_events

    meal_order_items, meal_events = persist_restaurant_order_events(
        run=current_run, result=context.outcome.result, event_rows=event_rows,
        activities=activities, people_by_code=people_by_code,
        locations_by_code=locations_by_code,
        meal_occurrence_bounds=hooks._meal_occurrence_bounds,
    )

    persisted_boundary_events = {event.sequence: event for event in current_run.events.filter(
        sequence__gte=boundary_first_event_sequence,
    )}
    for item in context.outcome.result["events"]:
        if item["kind"] != MealServiceEventName.PREPARATION_STARTED.value:
            continue
        task = current_run.staff_tasks.filter(code=item.get("task_id")).first()
        source_event = next((event for event in persisted_boundary_events.values()
                             if event.kind == MealServiceEventName.PREPARATION_STARTED.value
                             and event.payload.get("task_id") == item.get("task_id")), None)
        if task is None or source_event is None:
            raise ValueError("Meal preparation must start from a persisted cook task event")
        _apply_meal_preparation_started(current_run, task, source_event)
    if meal_order_items:
        active_tasks = StaffTask.objects.select_for_update().filter(
            run=current_run,
            template_code=StaffWorkName.KITCHEN_PREPARATION.value,
            status=StaffTask.Status.CLAIMED,
            meal_service_location_id__in={item.service_location_id for item in MealRequest.objects.filter(
                activity_id__in=[item["activity_id"] for item in meal_order_items],
            )},
            activities__status=Activity.Status.RUNNING,
            activities__stage=ActivityStageName.SERVICE.value,
        ).select_related("owner", "target", "meal_service_location").distinct().order_by("code")
        source_event = min(meal_events.values(), key=lambda event: event.sequence)
        for task in active_tasks:
            _assign_meal_preparations(
                current_run, task, source_event, task.causal_decision,
                _meal_task_start_event(current_run, task),
            )
    completed_cooks = hooks._apply_meal_preparation_boundary(
        current_run, context.outcome.result, tasks, activities, persisted_boundary_events,
    )
    affected.update(completed_cooks)
    independently_affected.update(completed_cooks)
    from world.restaurant.meal_service_completion import apply_meal_service_completions

    apply_meal_service_completions(
        current_run, context.outcome.result, activities, persisted_boundary_events,
    )
    from world.housekeeping.visits import apply_room_visit_boundary_events

    room_visit_boundary = apply_room_visit_boundary_events(
        run=current_run, result=context.outcome.result, event_rows=event_rows,
        persisted_boundary_events=persisted_boundary_events,
        activities=activities, tasks=tasks, people_by_code=people_by_code,
        create_room_visit_request=hooks.create_room_visit_request,
        record_room_visit_experience=_record_room_visit_experience,
    )
    affected.update(room_visit_boundary.affected_person_codes)
    independently_affected.update(room_visit_boundary.affected_person_codes)
    terminal_activity_events = current_run.events.filter(
        sequence__gte=boundary_first_event_sequence,
        simulation_time__lte=current_run.simulation_time,
        kind__in=ACTIVITY_EXPERIENCE_OUTCOME_BY_EVENT,
    ).order_by("sequence")
    hooks._record_activity_experiences(
        run=current_run,
        events=terminal_activity_events,
        activities_by_id={str(key): value for key, value in activities.items()},
        people_by_id=people_by_id,
    )
    if available_event_sequences or task_causal_event_sequences:
        task_causal_event_sequences.update(available_event_sequences)
        new_events = {event.sequence: event for event in current_run.events.filter(
            sequence__in=task_causal_event_sequences.values())}
        for task_code, event_sequence in task_causal_event_sequences.items():
            tasks[task_code].causal_event = new_events[event_sequence]
    StaffTask.objects.bulk_update(list(tasks.values()),
                                  ["status", "owner", "review_at", "review_decision",
                                   "completed_at", "causal_event", "offered_by", "offered_to",
                                   "offer_expires_at"])
    new_cook_actors = hooks._ensure_meal_work(current_run)
    hooks._advance_person_history_watermark(current_run)
    new_housekeeping_tasks, housekeeping_actors = hooks._ensure_housekeeping_work(current_run)
    tasks.update({task.code: task for task in new_housekeeping_tasks})
    affected.update(housekeeping_actors)
    independently_affected.update(housekeeping_actors)
    affected.update(new_cook_actors)
    independently_affected.update(new_cook_actors)
    break_only = break_opened - independently_affected
    affected.update(break_opened)
    open_activity_work_reviews = set()
    for item in context.outcome.result["events"]:
        if item.get("kind") == StaffWorkEventName.REVIEW_DUE.value and item.get("person_id"):
            open_activity_work_reviews.add(item["person_id"])
        elif item.get("kind") == StaffWorkEventName.AVAILABLE.value:
            open_activity_work_reviews.update(item.get("actor_ids", []))
        elif item.get("kind") == ScenarioEventName.HEAD_CHEF_REPORTED_FOOD_STOCKOUT.value:
            open_activity_work_reviews.add(item.get("recipient_code"))
    available_tasks = [task for task in tasks.values()
                       if task.status == StaffTask.Status.AVAILABLE]
    for person_code in break_closed:
        person = people_by_code[person_code]
        if any(StaffJobName(person.job_code) in STAFF_WORK_DEFINITIONS[
                StaffWorkName(task.template_code)].eligible_jobs for task in available_tasks):
            open_activity_work_reviews.add(person_code)
    open_activity_work_reviews.update(new_cook_actors)
    open_activity_work_reviews.update(housekeeping_actors)
    open_activity_work_reviews.update(reception_work_review_codes)
    new_boundary = hooks.freeze_decisions(current_run, person_codes=affected,
                                    break_only_person_codes=break_only,
                                    allow_open_activity_person_codes=(open_activity_work_reviews
                                                                     | open_activity_meal_wait_reviews),
                                    meal_seat_observations={
                                        str(item["activity_id"]): item
                                        for item in context.outcome.result["events"]
                                        if item["kind"] == MealServiceEventName.SEAT_QUEUE_JOINED.value
                                    }, domain_catalog=context.domain_catalog,
                                    runtime_owner_id=context.owner_id,
                                    fencing_generation=context.fencing_generation)
    # Empty output at this boundary is not proof that the engine has no future work.
    # advance_run marks completion only from advance_to_next_boundary's explicit signal.
    hooks._advance_person_history_watermark(current_run)
    hooks._finalize_physical_candidate_coverage_cursor(current_run, context.outcome.result)
    persisted_engine_event_count = sum(not item.get("_skip_persist") for item in context.outcome.result["events"])
    command_result = {"simulation_time": context.outcome.result["simulation_time"],
                      "event_count": persisted_engine_event_count,
                      "new_decisions": new_boundary.decisions.count() if new_boundary else 0,
                      "no_future_work": False}
    meal_preparation_started = any(
        item["kind"] == MealServiceEventName.PREPARATION_STARTED.value
        and not item.get("_skip_persist")
        for item in context.outcome.result["events"]
    )
    if context.has_retained_runtime and not command_result["new_decisions"] and not meal_preparation_started:
        from world.kitchen.runtime_projection import project_committed_kitchen_preparations
        committed_kitchen_projection = project_committed_kitchen_preparations(
            current_run, revision=context.outcome.source_revision + 1,
            owner_id=context.owner_id, fencing_generation=context.fencing_generation,
        )
    return AdvancePersistenceResult(
        response=command_result,
        new_decision_count=command_result["new_decisions"],
        meal_preparation_started=meal_preparation_started,
        committed_kitchen_projection=committed_kitchen_projection,
    )

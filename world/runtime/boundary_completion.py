"""Complete an already locked and applied Run decision boundary."""

from django.db.models import Max

from world.models import Boundary, Run


def complete_applied_boundary(
        run: Run, boundary: Boundary, *, next_event_sequence: int,
        first_new_activity_sequence: int, activity_state_before: dict,
        activity_history_causes: dict, applied_decision_ids: list[int],
        touched_room_visits: set[str], retry_person_codes: set[str],
        reception_queue_changed: bool, created_activity_count: int,
        command_id, owner_id, fencing_generation, domain_catalog,
        resolve_touched_room_visits, cleaning_window_open,
        record_cleaning_window_skip, record_room_visit_experience,
        release_room_visit_task, record_boundary_activity_history,
        ensure_front_reception_service_task, reception_location_for_run,
        freeze_decisions, complete_command_locked):
    """Persist common completion in the caller's existing Run transaction.

    The caller owns Run/Boundary locks, revision and fencing checks, and the
    enclosing transaction. Injected collaborators retain their service-level
    call-time lookup and patch behavior.
    """
    resolution = resolve_touched_room_visits(
        run=run, visit_codes=touched_room_visits,
        next_event_sequence=next_event_sequence,
        cleaning_window_open=cleaning_window_open,
        record_cleaning_window_skip=record_cleaning_window_skip,
        record_room_visit_experience=record_room_visit_experience,
        release_room_visit_task=release_room_visit_task,
    )
    next_event_sequence = resolution.next_event_sequence
    retry_person_codes.update(resolution.retry_person_codes)
    activity_history_causes.update(resolution.activity_history_causes)
    boundary.status = Boundary.Status.APPLIED
    boundary.save(update_fields=["status"])
    next_event_sequence = record_boundary_activity_history(
        run, first_new_activity_sequence, next_event_sequence, activity_state_before,
        activity_history_causes, applied_decision_ids,
    )
    if run.history_contract_version == 1:
        max_history_sequence = run.events.filter(
            simulation_time=run.simulation_time,
        ).aggregate(value=Max("sequence"))["value"] or 0
        run.history_coverage_from = run.history_coverage_from or run.simulation_time
        run.history_coverage_through = run.simulation_time
        run.history_coverage_through_sequence = max_history_sequence
    run.revision += 1
    run.status = Run.Status.RUNNING
    updates = ["revision", "status"]
    if run.history_contract_version == 1:
        updates.extend(["history_coverage_from", "history_coverage_through",
                        "history_coverage_through_sequence"])
    run.save(update_fields=updates)
    if reception_queue_changed:
        reception_retry_codes = ensure_front_reception_service_task(
            run, reception_location_for_run(run),
        )
        retry_person_codes.update(reception_retry_codes)
    if retry_person_codes:
        freeze_decisions(
            run, person_codes=retry_person_codes,
            domain_catalog=domain_catalog,
            runtime_owner_id=owner_id, fencing_generation=fencing_generation,
        )
    if command_id is not None:
        complete_command_locked(
            run, command_id, owner_id, fencing_generation,
            {"applied": True, "waiting_for_provider": False,
             "activities_started": created_activity_count},
        )
    return created_activity_count

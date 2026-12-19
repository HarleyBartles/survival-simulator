"""Run continuation and SQL-to-runtime reconstruction operations."""

from django.db.models import Max

from world.decision import DecisionError
from world.models import Run, WorldEvent
from world.run_runtime import RunRuntime
from world.run_runtime_commands import (
    assert_run_lease_locked,
    complete_run_command_locked,
)
from world.runtime.unit_of_work import RunOperationContext, run_unit_of_work


_UNSET = object()


def _next_event_sequence(run):
    return (run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1


def record_observation_window_started(run, start_seconds, end_seconds, deferred_thresholds=None):
    WorldEvent.objects.create(
        run=run, sequence=_next_event_sequence(run), simulation_time=start_seconds,
        kind="observation_window_started", actors=[], location=None,
        payload={"interval_start_seconds": start_seconds, "interval_end_seconds": end_seconds,
                 "deferred_thresholds": deferred_thresholds or []},
    )


def continue_run_transaction(run, *, context, observation_end_seconds=_UNSET,
                             require_provider_attempt_owner,
                             record_observation_window_started):
    """Resume a paused Run in one locked state, event, and command transaction."""
    if context.operation != "continue":
        raise ValueError("continue_run_transaction requires a continuation context")
    if context.run_id is None or run.pk != context.run_id:
        raise ValueError("continuation Run does not match its operation context")
    with run_unit_of_work(context) as operation:
        current_run = operation.run
        require_provider_attempt_owner(
            current_run, context.owner_id, context.fencing_generation,
            operation="continuation",
        )
        if context.owner_id is not None:
            assert_run_lease_locked(context.run_id, context.owner_id, context.fencing_generation)
        return _continue_run_locked(
            current_run,
            context=context,
            observation_end_seconds=observation_end_seconds,
            record_observation_window_started=record_observation_window_started,
        )


def _continue_run_locked(current_run, *, context, observation_end_seconds,
                         record_observation_window_started):
    if current_run.status != Run.Status.PAUSED:
        raise DecisionError("run_not_paused", "Pause the run before continuing it")
    cap = current_run.observation_end_seconds
    ended = cap is not None and current_run.simulation_time >= cap
    if ended and observation_end_seconds is _UNSET:
        raise DecisionError("observation_window_ended",
                            "Choose a later observation end or explicitly continue without an end")
    if not ended and observation_end_seconds is not _UNSET:
        if cap is not None and observation_end_seconds != cap:
            raise DecisionError("observation_window_active",
                                "An observation end can change only after its boundary is reached")
        if cap is None and observation_end_seconds is not None:
            if (type(observation_end_seconds) is not int
                    or observation_end_seconds <= current_run.simulation_time):
                raise ValueError(
                    "observation_end_seconds must be null or a later integer simulation time",
                )
            current_run.observation_end_seconds = observation_end_seconds
            current_run.observation_boundary_pending_at = None
            current_run.save(update_fields=[
                "observation_end_seconds", "observation_boundary_pending_at",
            ])
            record_observation_window_started(
                current_run, current_run.simulation_time, observation_end_seconds,
            )
    if ended:
        if observation_end_seconds is not None and (
                type(observation_end_seconds) is not int
                or observation_end_seconds <= current_run.simulation_time):
            raise ValueError(
                "observation_end_seconds must be null or a later integer simulation time",
            )
        previous_end_event = current_run.events.filter(
            kind="observation_window_ended", simulation_time=current_run.simulation_time,
        ).order_by("-sequence").first()
        deferred_thresholds = (previous_end_event.payload.get("deferred_thresholds", [])
                               if previous_end_event is not None else [])
        current_run.observation_end_seconds = observation_end_seconds
        current_run.observation_boundary_pending_at = current_run.simulation_time
        record_observation_window_started(
            current_run, current_run.simulation_time, observation_end_seconds,
            deferred_thresholds=deferred_thresholds,
        )
        current_run.save(update_fields=[
            "observation_end_seconds", "observation_boundary_pending_at",
        ])
    current_run.status = Run.Status.RUNNING
    current_run.save(update_fields=["status"])
    if context.command_id is not None:
        complete_run_command_locked(
            current_run, context.command_id, context.owner_id, context.fencing_generation,
            {"id": current_run.pk, "status": current_run.status,
             "simulation_time": current_run.simulation_time,
             "observation_end_seconds": current_run.observation_end_seconds},
        )
    return current_run


def create_run_runtime_from_sql(run, *, context, domain_catalog=None, default_catalog,
                                require_current_ruleset, snapshot_builder):
    """Rebuild the detached, process-local runtime from the authoritative Run snapshot."""
    if context.operation != "runtime_reconstruction":
        raise ValueError("create_run_runtime_from_sql requires a reconstruction context")
    if run.pk != context.run_id:
        raise ValueError("runtime reconstruction Run does not match its operation context")
    catalog = domain_catalog or default_catalog
    run.refresh_from_db()
    require_current_ruleset(run)
    snapshot = snapshot_builder(run)
    engine_context = {"revision": run.revision, "simulation_time": snapshot["simulation_time"]}

    def complete_registered_intention(intention_code, person_state, activity_state):
        return catalog.complete_intention(intention_code, {
            "person": person_state,
            "activity": activity_state,
            "action_code": f"activity:{activity_state['activity_code']}",
            "run_id": str(run.pk),
            "simulation_time": engine_context["simulation_time"],
            "base_revision": engine_context["revision"],
        })

    return RunRuntime(
        run_id=context.run_id, revision=run.revision, snapshot=snapshot,
        intention_completion_handler=complete_registered_intention,
        owner_id=context.owner_id, fencing_generation=context.fencing_generation,
        engine_context=engine_context,
    )

"""Run-owned preparation for one engine boundary before SQL application."""

from dataclasses import dataclass
from typing import Any, Callable, Literal

from world.codex import StaffWorkEventName, StaffWorkName
from world.decision import DecisionError
from world.models import ProviderInvocation, Run
from world.provider_attempt_history import ProviderAttemptRecorder


@dataclass(frozen=True)
class AdvanceBoundaryOutcome:
    """Detached inputs and engine result handed to the SQL-owning service."""

    disposition: Literal["continue", "replayed"]
    source_revision: int
    notice_watermark: int
    notices_by_board: dict[str, Any]
    typed_notice_posts_before: dict[str, Any]
    engine_snapshot: dict[str, Any]
    source_activity_arrivals: dict[str, Any]
    source_activity_snapshots: dict[str, dict[str, Any]]
    source_person_locations: dict[str, Any]
    result: dict[str, Any]
    replay_response: dict[str, Any] | None = None


def prepare_advance_boundary(
    run: Run,
    domain_catalog,
    *,
    runtime=None,
    owner_id=None,
    fencing_generation=None,
    guest_board_notice_reader: Callable,
    typed_notice_post_reader: Callable,
    snapshot_builder: Callable,
    advance_engine_boundary: Callable,
    suppress_persisted_passage_replays: Callable,
    has_notice_provider_work: Callable,
    claim_notice_provider_work: Callable,
    revalidate_provider_owner: Callable,
    prepare_notice_generation: Callable,
    prepare_notice_interpretations: Callable,
    persist_notice_provider_work: Callable,
) -> AdvanceBoundaryOutcome:
    """Advance one boundary and finish fenced provider preparation outside its SQL commit."""
    source_revision = run.revision
    if runtime is not None:
        runtime.assert_current(
            run_id=run.pk, revision=source_revision, owner_id=owner_id,
            fencing_generation=fencing_generation,
        )
    notice_watermark, notices_by_board = guest_board_notice_reader(run)
    typed_notice_posts_before = typed_notice_post_reader(run, notice_watermark)
    engine_snapshot = runtime.state if runtime is not None else snapshot_builder(run)
    source_activity_arrivals = {
        item["id"]: item.get("resource_requested_at") for item in engine_snapshot["activities"]
    }
    source_activity_snapshots = {item["id"]: item for item in engine_snapshot["activities"]}
    source_person_locations = {
        item["id"]: item["location_id"] for item in engine_snapshot["people"]
    }

    def complete_registered_intention(intention_code, person_state, activity_state):
        return domain_catalog.complete_intention(intention_code, {
            "person": person_state,
            "activity": activity_state,
            "action_code": f"activity:{activity_state['activity_code']}",
            "run_id": str(run.pk),
            "simulation_time": engine_snapshot["simulation_time"],
            "base_revision": source_revision,
        })

    result = (runtime.advance_one_boundary(
        run_id=run.pk, revision=source_revision, owner_id=owner_id,
        fencing_generation=fencing_generation,
    ) if runtime is not None else advance_engine_boundary(
        engine_snapshot, intention_completion_handler=complete_registered_intention,
    ))
    suppress_persisted_passage_replays(run, result)

    provider_work = None
    if has_notice_provider_work(run, result):
        provider_work, cached_result = claim_notice_provider_work(
            run, source_revision,
            owner_id=owner_id,
            fencing_generation=fencing_generation,
        )
        if cached_result is not None:
            result = cached_result
            if runtime is not None:
                runtime.invalidate()

    if provider_work is not None:
        before_provider_call = None
        if owner_id is not None:
            before_provider_call = lambda: revalidate_provider_owner(
                run.pk, source_revision, owner_id, fencing_generation,
            )
        provider_attempt_recorder = None
        if run.provider_attempt_contract_version == 1:
            invocation = ProviderInvocation.objects.get(
                advance_provider_work=provider_work, owner_generation=fencing_generation,
            )
            provider_attempt_recorder = ProviderAttemptRecorder(
                invocation, owner_id, fencing_generation,
            )
        try:
            prepare_notice_generation(
                run, result, before_provider_call=before_provider_call,
                provider_attempt_recorder=provider_attempt_recorder,
            )
            prepare_notice_interpretations(
                run, result, before_provider_call=before_provider_call,
                provider_attempt_recorder=provider_attempt_recorder,
            )
        except Exception:
            persist_notice_provider_work(
                provider_work, source_revision,
                owner_id=owner_id,
                fencing_generation=fencing_generation,
                error_code="provider_work_failed",
            )
            raise
        persist_notice_provider_work(
            provider_work, source_revision,
            owner_id=owner_id,
            fencing_generation=fencing_generation,
            result=result,
        )
    elif provider_work is None and has_notice_provider_work(run, result):
        # A completed claim supplied the provider outcomes for this exact revision.
        pass
    else:
        prepare_notice_generation(run, result)
        prepare_notice_interpretations(run, result)

    replayed_notice_events = [
        item for item in result.get("events", [])
        if item.get("kind") == StaffWorkEventName.COMPLETED.value
        and item.get("task_code") == StaffWorkName.GUEST_NOTICE_POSTING.value
        and item.get("_skip_persist")
    ]
    if replayed_notice_events:
        if any(item.get("kind") == StaffWorkEventName.COMPLETED.value
               and item.get("task_code") == StaffWorkName.GUEST_NOTICE_POSTING.value
               and not item.get("_skip_persist") for item in result.get("events", [])):
            raise DecisionError("notice_post_conflict",
                                "A replay boundary cannot mix applied and unapplied notice tasks")
        if result["simulation_time"] > run.simulation_time:
            raise DecisionError("notice_post_conflict",
                                "The posted notice exists after the replayed engine boundary")
        if runtime is not None:
            runtime.invalidate()
        return AdvanceBoundaryOutcome(
            disposition="replayed",
            source_revision=source_revision,
            notice_watermark=notice_watermark,
            notices_by_board=notices_by_board,
            typed_notice_posts_before=typed_notice_posts_before,
            engine_snapshot=engine_snapshot,
            source_activity_arrivals=source_activity_arrivals,
            source_activity_snapshots=source_activity_snapshots,
            source_person_locations=source_person_locations,
            result=result,
            replay_response={
                "simulation_time": run.simulation_time,
                "event_count": 0,
                "new_decisions": 0,
                "no_future_work": False,
                "replayed": True,
            },
        )

    return AdvanceBoundaryOutcome(
        disposition="continue",
        source_revision=source_revision,
        notice_watermark=notice_watermark,
        notices_by_board=notices_by_board,
        typed_notice_posts_before=typed_notice_posts_before,
        engine_snapshot=engine_snapshot,
        source_activity_arrivals=source_activity_arrivals,
        source_activity_snapshots=source_activity_snapshots,
        source_person_locations=source_person_locations,
        result=result,
    )

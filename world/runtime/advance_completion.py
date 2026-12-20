"""Atomic SQL terminalization after SimPy reports no future work."""

from world.decision import DecisionError
from world.models import (
    Boundary,
    Run,
    StaffRoomCoallocationRequest,
    StaffRoomTimeShareRequest,
)
from world.runtime.unit_of_work import RunOperationContext, run_unit_of_work


def complete_advance_when_no_future_work(
    run: Run,
    *,
    source_revision: int,
    owner_id,
    fencing_generation,
    command_id,
    result,
    typed_notice_posts_before,
    persist_manager_notice_distributions,
    record_typed_notice_observations,
    finish_staff_room_coallocation,
    finish_staff_room_time_share,
):
    """Persist notice effects and complete the Run in its existing SQL boundary."""
    context = RunOperationContext(
        run_id=run.pk,
        operation="advance_completion",
        expected_revision=source_revision,
        owner_id=owner_id,
        fencing_generation=fencing_generation,
        command_id=command_id,
    )
    with run_unit_of_work(context) as locked_operation:
        current_run = locked_operation.run
        if not locked_operation.revision_matches:
            raise DecisionError("stale_state", "The run changed while SimPy was advancing")
        if owner_id is not None:
            from world.run_runtime_commands import assert_run_lease_locked

            assert_run_lease_locked(run.pk, owner_id, fencing_generation)

        locations_by_code = {location.code: location for location in current_run.locations.all()}
        created_notice_posts = persist_manager_notice_distributions(
            current_run, result.get("_manager_notice_distributions", []), locations_by_code,
        )
        record_typed_notice_observations(
            current_run, result, [], typed_notice_posts_before, created_notice_posts,
        )
        pending_boundary = Boundary.objects.filter(run=current_run).exclude(
            status__in=(Boundary.Status.APPLIED, Boundary.Status.STALE),
        ).exists()
        updates = []
        if created_notice_posts:
            current_run.revision += 1
            updates.append("revision")
        if not pending_boundary:
            for proposal in StaffRoomCoallocationRequest.objects.select_for_update().filter(
                    run=current_run, status=StaffRoomCoallocationRequest.Status.PENDING,
            ).order_by("id"):
                finish_staff_room_coallocation(
                    proposal, StaffRoomCoallocationRequest.Status.NOT_COMPLETED,
                    current_run.simulation_time,
                )
            for proposal in StaffRoomTimeShareRequest.objects.select_for_update().filter(
                    run=current_run,
                    status__in=[StaffRoomTimeShareRequest.Status.PENDING_HOLDER,
                                StaffRoomTimeShareRequest.Status.PENDING_REQUESTER,
                                StaffRoomTimeShareRequest.Status.APPROVED],
            ).order_by("requested_at", "id"):
                finish_staff_room_time_share(
                    proposal, StaffRoomTimeShareRequest.Status.NOT_COMPLETED,
                    current_run.simulation_time,
                )
            current_run.status = Run.Status.COMPLETE
            updates.append("status")
            if current_run.observation_boundary_pending_at == current_run.simulation_time:
                current_run.observation_boundary_pending_at = None
                updates.append("observation_boundary_pending_at")
        if updates:
            current_run.save(update_fields=updates)
        command_result = {
            "simulation_time": current_run.simulation_time,
            "event_count": 0,
            "no_future_work": True,
        }
        if command_id is not None:
            from world.run_runtime_commands import complete_run_command_locked

            complete_run_command_locked(
                current_run, command_id, owner_id, fencing_generation, command_result,
            )

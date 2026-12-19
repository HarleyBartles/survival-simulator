"""Coordinate decision provider resolution and boundary application."""

from world.decision import DecisionError
from world.models import Boundary, DecisionRequest


def coordinate_decision_resolution(
        run, domain_catalog=None, *, runtime_owner_id=None, fencing_generation=None,
        command_id=None, require_provider_attempt_owner, require_current_ruleset,
        provider_factory, resolve_one, apply_boundary):
    """Resolve the latest frozen boundary through its existing service owners."""
    run.refresh_from_db()
    require_provider_attempt_owner(
        run, runtime_owner_id, fencing_generation, operation="decision resolution",
    )
    require_current_ruleset(run)
    boundary = Boundary.objects.filter(run=run).order_by("-sequence").first()
    if boundary is None or boundary.status == Boundary.Status.APPLIED:
        raise DecisionError("no_pending_boundary", "There is no unapplied decision boundary")
    provider = None
    for decision in boundary.decisions.order_by("id"):
        if decision.status not in (DecisionRequest.Status.ANSWERED, DecisionRequest.Status.APPLIED):
            if provider is None:
                provider = provider_factory(run.provider)
            resolve_one(
                decision.id, provider, runtime_owner_id=runtime_owner_id,
                fencing_generation=fencing_generation,
            )
    boundary.refresh_from_db()
    if boundary.decisions.exclude(status=DecisionRequest.Status.ANSWERED).exclude(
            status=DecisionRequest.Status.APPLIED).exists():
        return {"applied": False, "waiting_for_provider": True, "activities_started": 0}
    started = apply_boundary(
        boundary.id, domain_catalog=domain_catalog,
        runtime_owner_id=runtime_owner_id, fencing_generation=fencing_generation,
        command_id=command_id,
    )
    if started < 0:
        if started == -1:
            raise DecisionError("room_use_conflict",
                                "The room's current assignment no longer permits this personal activity")
        raise DecisionError("stale_boundary", "The frozen state changed before its choices were applied")
    return {"applied": True, "waiting_for_provider": False, "activities_started": started}

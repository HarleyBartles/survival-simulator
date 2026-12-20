"""Coordinate decision provider resolution and boundary application."""

from world.decision import DecisionError
from world.models import Boundary, DecisionRequest


def selected_intentions_requiring_action(
        run, domain_catalog, *, decision_request_model, intention_phase):
    """Return latest same-time applied intention selections by person."""
    catalog = domain_catalog
    decisions = decision_request_model.objects.filter(
        boundary__run=run,
        boundary__simulation_time=run.simulation_time,
        status=decision_request_model.Status.APPLIED,
    ).select_related("boundary").order_by("person_id", "-boundary__sequence", "-pk")
    latest_by_person = {}
    seen_person_ids = set()
    for decision in decisions:
        if decision.person_id in seen_person_ids:
            continue
        seen_person_ids.add(decision.person_id)
        packet = decision.packet
        envelope = packet.get("decision_envelope") or {}
        if envelope.get("phase") != intention_phase:
            continue
        selected_id = (decision.answer or {}).get("option_id")
        selected = next((item for item in packet.get("options", [])
                         if item.get("id") == selected_id), None)
        if (selected and selected.get("kind") == "intention"
                and selected.get("intention_code") in catalog.intentions):
            latest_by_person[decision.person_id] = selected.get("intention_code")
    return latest_by_person


def open_action_phase_if_ready(
        run, catalog, *, selected_intentions, activity_model, open_activity_statuses,
        freeze_decisions, action_phase, runtime=None, runtime_owner_id=None,
        fencing_generation=None, command_id=None):
    """Freeze the follow-on action phase for applied intentions without open work."""
    selected = selected_intentions(run, catalog)
    open_person_ids = activity_model.objects.filter(
        run=run, status__in=open_activity_statuses,
    ).values("person_id")
    ready_codes = [person.code for person in run.people.filter(
        pk__in=selected.keys(),
    ).exclude(pk__in=open_person_ids).order_by("id")
                   if person.intention == selected[person.pk]
                   and person.intention in catalog.intentions]
    if not ready_codes:
        return None
    phase_boundary = freeze_decisions(
        run, person_codes=ready_codes, domain_catalog=catalog,
        runtime_owner_id=runtime_owner_id,
        fencing_generation=fencing_generation, command_id=command_id,
    )
    if phase_boundary is None or not phase_boundary.decisions.exists():
        return None
    if runtime is not None:
        runtime.invalidate()
    return {
        "simulation_time": run.simulation_time,
        "event_count": 0,
        "new_decisions": phase_boundary.decisions.count(),
        "no_future_work": False,
        "decision_phase": action_phase,
    }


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

"""Pending-decision response projections for Run detail."""

from datetime import timedelta

from django.db.models import F, Window
from django.db.models.functions import RowNumber
from django.utils import timezone

from world.decision_packet_fingerprint import _decision_packet_fingerprint
from world.models import DecisionRequest
from world.provider_catalog import DECISION_CLAIM_LEASE_SECONDS


DECISION_CLAIM_LEASE = timedelta(seconds=DECISION_CLAIM_LEASE_SECONDS)


def _decision_claim_state(decision, now=None):
    """Project the legacy decision claim without importing its retired writer."""
    now = now or timezone.now()
    age = (max(0, int((now - decision.claimed_at).total_seconds()))
           if decision.claimed_at is not None else None)
    stale = (decision.status == DecisionRequest.Status.CLAIMED
             and (decision.claimed_at is None or now - decision.claimed_at > DECISION_CLAIM_LEASE))
    return age, stale


def _latest_applied_decisions(latest_boundary, person_ids):
    if not person_ids:
        return []
    return list(
        DecisionRequest.objects.filter(
            person_id__in=person_ids,
            boundary__run_id=latest_boundary.run_id,
            boundary__simulation_time=latest_boundary.simulation_time,
            boundary__sequence__lt=latest_boundary.sequence,
            status=DecisionRequest.Status.APPLIED,
        )
        .annotate(
            _prior_rank=Window(
                expression=RowNumber(),
                partition_by=[F("person_id")],
                order_by=[F("boundary__sequence").desc(), F("pk").desc()],
            ),
        )
        .filter(
            _prior_rank=1,
        )
        .select_related("person", "boundary")
        .order_by("person_id")
    )


def _decision_input_signals(latest_boundary, current_decisions):
    """Return fixed, read-only signals for exact repeated input after an applied choice."""
    current = [
        decision
        for decision in current_decisions
        if decision.status != DecisionRequest.Status.APPLIED
    ]
    if not current:
        return []

    prior_decisions = _latest_applied_decisions(
        latest_boundary,
        [decision.person_id for decision in current],
    )
    prior_by_person = {decision.person_id: decision for decision in prior_decisions}

    signals = []
    for decision in current:
        previous = prior_by_person.get(decision.person_id)
        if previous is None or _decision_packet_fingerprint(
            previous.packet
        ) != _decision_packet_fingerprint(decision.packet):
            continue
        signals.append(
            {
                "signal_code": "repeated_input_after_applied_choice",
                "simulation_time": latest_boundary.simulation_time,
                "boundary_sequence": latest_boundary.sequence,
                "owner_code": decision.person.code,
                "owner_name": decision.person.name,
                "current_decision_id": decision.pk,
                "previous_applied_decision_id": previous.pk,
            }
        )
    return signals


def _pending_decisions_projection(latest_boundary):
    """Return the current boundary's pending rows and exact-repeat signals."""
    now = timezone.now()
    latest_decisions = list(
        latest_boundary.decisions.select_related("person").order_by("id")
    )
    decision_input_signals = _decision_input_signals(
        latest_boundary, latest_decisions
    )
    pending = []
    for item in latest_decisions:
        claim_age_seconds, claim_is_stale = _decision_claim_state(item, now)
        pending.append(
            {
                "id": item.id,
                "person_id": item.person.code,
                "person_name": item.person.name,
                "status": item.status,
                "reasons": item.reasons,
                "packet": item.packet,
                "attempt_count": item.attempt_count,
                "error_code": item.error_code,
                "claimed_at": item.claimed_at.isoformat()
                if item.claimed_at
                else None,
                "claim_age_seconds": claim_age_seconds,
                "claim_is_stale": claim_is_stale,
            }
        )
    return pending, decision_input_signals

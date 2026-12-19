"""Fenced Run and person-decision claim transactions."""

import uuid
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from world.decision import DecisionError
from world.models import DecisionRequest, ProviderInvocation, ProviderSubmission, Run
from world.provider_attempt_history import (
    ProviderAttemptHistoryError,
    create_decision_invocation_locked,
)
from world.provider_catalog import DECISION_CLAIM_LEASE_SECONDS
from world.run_runtime_commands import assert_run_lease_locked


DECISION_CLAIM_LEASE = timedelta(seconds=DECISION_CLAIM_LEASE_SECONDS)


def _decision_claim_state(decision, now=None):
    now = now or timezone.now()
    age = (max(0, int((now - decision.claimed_at).total_seconds()))
           if decision.claimed_at is not None else None)
    stale = (decision.status == DecisionRequest.Status.CLAIMED
             and (decision.claimed_at is None or now - decision.claimed_at > DECISION_CLAIM_LEASE))
    return age, stale


def _lock_run_and_decision(decision_id, *, runtime_owner_id=None, fencing_generation=None):
    run_id = DecisionRequest.objects.filter(pk=decision_id).values_list(
        "boundary__run_id", flat=True,
    ).get()
    run = Run.objects.select_for_update().get(pk=run_id)
    if runtime_owner_id is not None:
        assert_run_lease_locked(run_id, runtime_owner_id, fencing_generation)
    decision = DecisionRequest.objects.select_for_update().select_related(
        "boundary__run",
    ).get(pk=decision_id)
    return run, decision


def _claim_decision(decision_id, *, runtime_owner_id=None, fencing_generation=None):
    token = str(uuid.uuid4())
    now = timezone.now()
    with transaction.atomic():
        run, decision = _lock_run_and_decision(
            decision_id, runtime_owner_id=runtime_owner_id,
            fencing_generation=fencing_generation,
        )
        if run.provider_attempt_contract_version == 1 and (
                runtime_owner_id is None or fencing_generation is None):
            raise ProviderAttemptHistoryError("Versioned decision claims require a fenced Run owner")
        if decision.status in (DecisionRequest.Status.ANSWERED, DecisionRequest.Status.APPLIED):
            return None
        if run.provider_attempt_contract_version == 1 and decision.provider_invocations.filter(
                submissions__status__in=(ProviderSubmission.Status.STARTED,
                                         ProviderSubmission.Status.AMBIGUOUS),
        ).exists():
            raise DecisionError(
                "ambiguous_provider_outcome",
                "A prior provider submission may have been delivered; decision recovery requires a separate protocol",
            )
        stale_claim = (decision.status == DecisionRequest.Status.CLAIMED
                       and (decision.claimed_at is None
                            or decision.claimed_at < now - DECISION_CLAIM_LEASE))
        if decision.status == DecisionRequest.Status.CLAIMED and not stale_claim:
            return None
        if stale_claim and run.provider_attempt_contract_version == 1:
            stale_invocation = decision.provider_invocations.filter(
                claim_token=decision.claim_token,
            ).first()
            if stale_invocation is not None and not stale_invocation.submissions.exists():
                stale_invocation.status = ProviderInvocation.Status.FAILED
                stale_invocation.resolution_code = "stale_claim_before_submission"
                stale_invocation.error_category = "provider_error"
                stale_invocation.completed_at = now
                stale_invocation.save(update_fields=(
                    "status", "resolution_code", "error_category", "completed_at",
                ))
        decision.status = DecisionRequest.Status.CLAIMED
        decision.claim_token = token
        decision.claimed_at = now
        decision.attempt_count += 1
        decision.error_code = ""
        decision.save(update_fields=["status", "claim_token", "claimed_at", "attempt_count", "error_code"])
        if run.provider_attempt_contract_version == 1:
            create_decision_invocation_locked(
                run, decision, owner_generation=fencing_generation, claim_token=token,
            )
    return token

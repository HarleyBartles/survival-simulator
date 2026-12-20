"""Decision provider resolution and fenced answer persistence."""

import inspect
import time

from asgiref.sync import async_to_sync
from django.db import transaction
from pydantic import ValidationError

from world.codex import DecisionPacket
from world.decision import DecisionError
from world.decision_claims import _claim_decision, _lock_run_and_decision
from world.models import DecisionRequest, ProviderInvocation, ProviderSubmission
from world.provider_attempt_history import ProviderAttemptRecorder, bind_provider_attempt_recorder
from world.provider_catalog import (
    DecisionProviderCode, DecisionProviderEvidence, ProviderAttempt,
    ProviderAttemptOutcome, ProviderUsage, ProviderWinner,
)


def _choose_provider(provider, packet):
    if inspect.iscoroutinefunction(provider.choose):
        return async_to_sync(provider.choose)(packet)
    return provider.choose(packet)


def _decision_provider_code(provider, run):
    try:
        return DecisionProviderCode(provider.name)
    except ValueError:
        return DecisionProviderCode(run.provider)


def _provider_usage(usage):
    if not isinstance(usage, dict):
        return None
    input_tokens = usage.get("input_tokens")
    output_tokens = usage.get("output_tokens", 0)
    if (not isinstance(input_tokens, int) or isinstance(input_tokens, bool) or input_tokens < 0
            or not isinstance(output_tokens, int) or isinstance(output_tokens, bool) or output_tokens < 0):
        return None
    return ProviderUsage(input_tokens=input_tokens, output_tokens=output_tokens)


def _provider_attempt_outcome(error_code):
    if error_code in {"context_limit", "local_context_limit"}:
        return ProviderAttemptOutcome.CONTEXT_LIMIT
    if error_code == "local_context_unverified":
        return ProviderAttemptOutcome.CONTEXT_UNVERIFIED
    if error_code == "local_model_missing":
        return ProviderAttemptOutcome.MODEL_MISSING
    if error_code == "local_version_unsupported":
        return ProviderAttemptOutcome.UNSUPPORTED_VERSION
    if error_code in {"local_model_unsupported", "local_template_unsupported"}:
        return ProviderAttemptOutcome.UNSUPPORTED_PROFILE
    if error_code == "local_choice_limit":
        return ProviderAttemptOutcome.CHOICE_LIMIT
    if error_code in {"invalid_answer", "invalid_packet", "local_invalid_response"}:
        return ProviderAttemptOutcome.INVALID_ANSWER
    if error_code == "provider_deadline_exceeded":
        return ProviderAttemptOutcome.DEADLINE_EXCEEDED
    return ProviderAttemptOutcome.UNAVAILABLE


def _provider_success_evidence(provider, answer, evidence, elapsed_ms, run):
    try:
        return DecisionProviderEvidence.model_validate(evidence).model_dump(mode="json")
    except (ValidationError, TypeError):
        code = _decision_provider_code(provider, run)
        usage = _provider_usage(answer.usage)
        attempt = ProviderAttempt(
            provider=code, model=answer.model, outcome=ProviderAttemptOutcome.ANSWERED,
            elapsed_ms=elapsed_ms, usage=usage, probabilities=answer.probabilities,
        )
        winner = ProviderWinner(provider=code, model=answer.model, usage=usage,
                                probabilities=answer.probabilities)
        return DecisionProviderEvidence(requested_provider=code, attempts=[attempt], winner=winner).model_dump(mode="json")


def _provider_failure_evidence(provider, error, elapsed_ms, run):
    if error.provider_evidence is not None:
        try:
            return DecisionProviderEvidence.model_validate(error.provider_evidence).model_dump(mode="json")
        except (ValidationError, TypeError):
            pass
    code = _decision_provider_code(provider, run)
    attempt = ProviderAttempt(
        provider=code, model=getattr(provider, "model", None),
        outcome=_provider_attempt_outcome(error.code), elapsed_ms=elapsed_ms,
        error_code=error.code,
    )
    return DecisionProviderEvidence(requested_provider=code, attempts=[attempt],
                                    winner=None).model_dump(mode="json")


def _resolve_one(decision_id, provider, *, runtime_owner_id=None, fencing_generation=None):
    decision = DecisionRequest.objects.select_related("person", "boundary__run").get(pk=decision_id)
    token = _claim_decision(
        decision.id, runtime_owner_id=runtime_owner_id,
        fencing_generation=fencing_generation,
    )
    if token is None:
        return False
    recorder = None
    if decision.boundary.run.provider_attempt_contract_version == 1:
        invocation = ProviderInvocation.objects.get(
            decision_request=decision, claim_token=token,
        )
        recorder = ProviderAttemptRecorder(invocation, runtime_owner_id, fencing_generation)
    provider_started = time.perf_counter()
    try:
        packet = DecisionPacket.model_validate(decision.packet)
        with bind_provider_attempt_recorder(recorder, task=ProviderSubmission.Task.PERSON_DECISION):
            answer, evidence = _choose_provider(provider, packet)
        evidence = _provider_success_evidence(
            provider, answer, evidence, int((time.perf_counter() - provider_started) * 1_000),
            decision.boundary.run,
        )
    except (DecisionError, ValidationError) as error:
        if isinstance(error, ValidationError):
            error_code = "invalid_packet"
            provider_error = DecisionError(error_code, "Frozen decision packet is invalid")
            provider_error.provider_evidence = None
        else:
            provider_error = error
        failure_evidence = _provider_failure_evidence(
            provider, provider_error, int((time.perf_counter() - provider_started) * 1_000),
            decision.boundary.run,
        )
        with transaction.atomic():
            _, current = _lock_run_and_decision(
                decision.id, runtime_owner_id=runtime_owner_id,
                fencing_generation=fencing_generation,
            )
            if current.claim_token != token or current.status != DecisionRequest.Status.CLAIMED:
                raise DecisionError("stale_claim", "Decision request ownership changed while Jev was responding")
            current.status = DecisionRequest.Status.FAILED
            current.error_code = provider_error.code
            current.provider_evidence = failure_evidence
            current.save(update_fields=["status", "error_code", "provider_evidence"])
            if recorder is not None:
                recorder.finish_invocation_locked(
                    status=(ProviderInvocation.Status.AMBIGUOUS
                            if recorder.has_ambiguous_submission()
                            else ProviderInvocation.Status.FAILED),
                    error_code=provider_error.code,
                    resolution_code=("ambiguous_submission" if recorder.has_ambiguous_submission()
                                     else "provider_failure"),
                )
        raise
    with transaction.atomic():
        _, decision = _lock_run_and_decision(
            decision.id, runtime_owner_id=runtime_owner_id,
            fencing_generation=fencing_generation,
        )
        if decision.claim_token != token or decision.status != DecisionRequest.Status.CLAIMED:
            raise DecisionError("stale_claim", "Decision request ownership changed while Jev was responding")
        decision.answer = answer.model_dump(mode="json")
        decision.provider_evidence = evidence
        decision.status = DecisionRequest.Status.ANSWERED
        decision.save(update_fields=["answer", "provider_evidence", "status"])
        if recorder is not None:
            recorder.finish_invocation_locked(
                status=ProviderInvocation.Status.COMPLETED,
                resolution_code=("provider_answered" if recorder.has_submissions()
                                 else "no_provider_call"),
                answer_persisted=True,
            )
    return True

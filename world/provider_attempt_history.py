"""Fenced, privacy-safe persistence for provider invocations and inference sends."""

import asyncio
from contextlib import contextmanager
from contextvars import ContextVar
from uuid import uuid4

from asgiref.sync import sync_to_async
from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from world.models import (
    AdvanceProviderWork,
    DecisionRequest,
    ProviderInvocation,
    ProviderSubmission,
    Run,
    V3ChoiceRequest,
)
from world.run_runtime_commands import assert_run_lease_locked


class ProviderAttemptHistoryError(Exception):
    """A provider send could not be recorded or fenced safely."""


_current_recorder = ContextVar("provider_attempt_recorder", default=None)
_current_task = ContextVar("provider_attempt_task", default=None)
_last_local_submission = ContextVar("provider_attempt_last_local_submission", default=None)

_ERROR_CATEGORIES = {
    "ambiguous_provider_outcome", "authentication", "context_limit", "invalid_response",
    "network", "provider_error", "provider_unavailable", "timeout", "unknown",
}

ALLOWED_MODEL_CODES = {
    "", "system_one_verified_v1", "system_one_configured", "jev_configured",
    "notice_local_qwen3_v1", "v3_narrator_qwen3_5_4b",
    "v3_narrator_qwen3_5_9b",
    "notice_hosted_configured", "ollama_configured",
    "openrouter_configured",
}
ALLOWED_REQUESTED_PROVIDERS = {"system_one", "jev", "scripted", "language"}
MAX_TOKENS_PER_SUBMISSION = 2_000_000
MAX_RECONCILED_TOKENS = 1_000_000_000

def model_code_for(model, provider):
    if not isinstance(model, str) or not model:
        return ""
    if provider == "system_one" and model == "d1:3b-v2-32768":
        return "system_one_verified_v1"
    if provider == "system_one":
        return "system_one_configured"
    if provider == "ollama" and model == "qwen3:4b-instruct-2507-q4_K_M":
        return "notice_local_qwen3_v1"
    if provider == "ollama":
        return "ollama_configured"
    if provider == "openrouter":
        return "notice_hosted_configured"
    if provider == "jev":
        return "jev_configured"
    # Provider supplied names can contain deployment identifiers or secrets.
    return f"{provider}_configured"


def error_category_for(code):
    if code in _ERROR_CATEGORIES:
        return code
    if isinstance(code, str) and "timeout" in code.casefold():
        return "timeout"
    if isinstance(code, str) and any(word in code.casefold() for word in ("network", "connect", "transport")):
        return "network"
    if isinstance(code, str) and "invalid" in code.casefold():
        return "invalid_response"
    if isinstance(code, str) and "auth" in code.casefold():
        return "authentication"
    return "provider_error" if code else ""


def _bounded_usage(value):
    if (isinstance(value, int) and not isinstance(value, bool)
            and 0 <= value <= MAX_TOKENS_PER_SUBMISSION):
        return value
    return None


def create_decision_invocation_locked(run, decision, *, owner_generation, claim_token):
    """Insert inside the transaction that changes the source decision claim."""
    if run.provider_attempt_contract_version not in (1, 2):
        return None
    if owner_generation is None or not claim_token:
        raise ProviderAttemptHistoryError("A versioned decision claim requires a fenced owner")
    return ProviderInvocation.objects.create(
        run=run, decision_request=decision, source_revision=run.revision,
        ordinal=decision.attempt_count, owner_generation=owner_generation,
        claim_token=claim_token, requested_provider=run.provider,
    )


def create_advance_invocation_locked(run, work, *, owner_generation, retry_of=None,
                                     retry_authorization_event=None):
    """Insert inside the transaction that claims the notice-work revision."""
    if run.provider_attempt_contract_version not in (1, 2):
        return None
    if owner_generation is None:
        raise ProviderAttemptHistoryError("A versioned notice-work claim requires a fenced owner")
    return ProviderInvocation.objects.create(
        run=run, advance_provider_work=work, source_revision=work.source_revision,
        ordinal=1, owner_generation=owner_generation, claim_token=str(uuid4()),
        requested_provider="language", retry_of=retry_of,
        retry_authorization_event=retry_authorization_event,
    )


def create_choice_invocation_locked(run, choice, *, owner_generation):
    """Insert a v3 invocation while Run and frozen choice are locked."""
    if run.provider_attempt_contract_version != 2:
        return None
    if owner_generation is None or choice.run_id != run.pk:
        raise ProviderAttemptHistoryError("A v3 choice invocation requires its fenced Run owner")
    ordinal = (choice.provider_invocations.aggregate(value=Max("ordinal"))["value"] or 0) + 1
    return ProviderInvocation.objects.create(
        run=run, v3_choice_request=choice, source_revision=choice.source_revision,
        ordinal=ordinal, owner_generation=owner_generation, claim_token=str(uuid4()),
        requested_provider=run.provider,
    )


def claim_choice_invocation_locked(run, choice, invocation, *, owner_generation):
    """Move a safe pre-D1 choice invocation to the successor fenced owner."""
    if (run.provider_attempt_contract_version != 2
            or run.execution_version != Run.ExecutionVersion.V3
            or choice.run_id != run.pk
            or invocation.v3_choice_request_id != choice.pk
            or invocation.status != ProviderInvocation.Status.STARTED):
        raise ProviderAttemptHistoryError("v3 choice invocation is not claimable")
    invocation = ProviderInvocation.objects.select_for_update().get(pk=invocation.pk)
    if invocation.owner_generation == owner_generation:
        return invocation
    submissions = list(ProviderSubmission.objects.select_for_update().filter(
        invocation=invocation,
    ).order_by("ordinal"))
    if any(row.task == ProviderSubmission.Task.PERSON_DECISION for row in submissions):
        raise ProviderAttemptHistoryError("Prior D1 submission prevents automatic recovery")
    now = timezone.now()
    for row in submissions:
        if row.status == ProviderSubmission.Status.STARTED:
            row.status = ProviderSubmission.Status.AMBIGUOUS
            row.error_category = "ambiguous_provider_outcome"
            row.completed_at = now
            row.save(update_fields=("status", "error_category", "completed_at"))
    invocation.owner_generation = owner_generation
    invocation.save(update_fields=("owner_generation",))
    run.decision_state_version += 1
    run.save(update_fields=("decision_state_version",))
    return invocation


def _lock_source(invocation, owner_id, fencing_generation):
    run = Run.objects.select_for_update().get(pk=invocation.run_id)
    assert_run_lease_locked(run.pk, owner_id, fencing_generation)
    if (invocation.owner_generation != fencing_generation
            or run.provider_attempt_contract_version not in (1, 2)):
        raise ProviderAttemptHistoryError("Provider-attempt owner generation is stale")
    invocation = ProviderInvocation.objects.select_for_update().get(pk=invocation.pk)
    if invocation.decision_request_id is not None:
        source = DecisionRequest.objects.select_for_update().get(pk=invocation.decision_request_id)
        if (run.provider_attempt_contract_version != 1
                or source.status != DecisionRequest.Status.CLAIMED
                or source.claim_token != invocation.claim_token
                or source.boundary.run_id != run.pk
                or run.revision != invocation.source_revision):
            raise ProviderAttemptHistoryError("Decision provider claim is no longer current")
    elif invocation.advance_provider_work_id is not None:
        source = AdvanceProviderWork.objects.select_for_update().get(
            pk=invocation.advance_provider_work_id,
        )
        if (run.provider_attempt_contract_version != 1
                or source.status != AdvanceProviderWork.Status.CLAIMED
                or source.run_id != run.pk or source.source_revision != invocation.source_revision
                or run.revision != invocation.source_revision):
            raise ProviderAttemptHistoryError("Notice provider claim is no longer current")
    else:
        source = V3ChoiceRequest.objects.select_for_update().get(pk=invocation.v3_choice_request_id)
        if (run.provider_attempt_contract_version != 2
                or run.execution_version != Run.ExecutionVersion.V3
                or source.run_id != run.pk or source.source_revision != invocation.source_revision
                or source.status not in (V3ChoiceRequest.Status.FROZEN, V3ChoiceRequest.Status.ANSWERED)
                or run.revision != invocation.source_revision):
            raise ProviderAttemptHistoryError("v3 choice source is no longer current")
    return run, source, invocation


class ProviderAttemptRecorder:
    """Short fenced transactions around write-ahead starts and terminal outcomes."""

    def __init__(self, invocation, owner_id, fencing_generation):
        self.invocation_id = invocation.pk
        self.owner_id = owner_id
        self.fencing_generation = fencing_generation

    def start_submission(self, *, task, provider, model_code="", fallback_from=None):
        if (task not in ProviderSubmission.Task.values
                or provider not in ProviderSubmission.Provider.values
                or model_code not in ALLOWED_MODEL_CODES):
            raise ProviderAttemptHistoryError("Provider task, route, or model code is not allowlisted")
        with transaction.atomic():
            invocation = ProviderInvocation.objects.get(pk=self.invocation_id)
            _, _, invocation = _lock_source(invocation, self.owner_id, self.fencing_generation)
            if invocation.status != ProviderInvocation.Status.STARTED:
                raise ProviderAttemptHistoryError("Provider invocation is already terminal")
            ordinal = (invocation.submissions.aggregate(value=Max("ordinal"))["value"] or 0) + 1
            if fallback_from is not None:
                previous = ProviderSubmission.objects.get(pk=fallback_from)
                if (previous.invocation_id != invocation.pk or previous.ordinal >= ordinal
                        or previous.status not in (
                            ProviderSubmission.Status.PROVIDER_ERROR,
                            ProviderSubmission.Status.INVALID_RESPONSE,
                            ProviderSubmission.Status.CANCELLED_BEFORE_SEND,
                        ) or previous.provider not in (
                            ProviderSubmission.Provider.SYSTEM_ONE,
                            ProviderSubmission.Provider.OLLAMA,
                        ) or provider not in (
                            ProviderSubmission.Provider.JEV,
                            ProviderSubmission.Provider.OPENROUTER,
                        )):
                    raise ProviderAttemptHistoryError("Fallback source is not a known terminal submission")
            submission = ProviderSubmission.objects.create(
                invocation=invocation, ordinal=ordinal, task=task, provider=provider,
                model_code=model_code, owner_generation=self.fencing_generation,
                fallback_from_id=fallback_from,
            )
            return str(submission.pk)

    def finish_submission(self, submission_id, *, status, error_code="", elapsed_ms=None,
                          input_tokens=None, output_tokens=None):
        if status not in ProviderSubmission.Status.values or status == ProviderSubmission.Status.STARTED:
            raise ValueError("A submission needs a terminal status")
        with transaction.atomic():
            invocation = ProviderInvocation.objects.get(pk=self.invocation_id)
            _, _, invocation = _lock_source(invocation, self.owner_id, self.fencing_generation)
            submission = ProviderSubmission.objects.select_for_update().get(
                pk=submission_id, invocation=invocation,
            )
            if submission.status != ProviderSubmission.Status.STARTED:
                raise ProviderAttemptHistoryError("Provider submission was already terminal")
            submission.status = status
            submission.error_category = error_category_for(error_code)
            submission.elapsed_ms = max(0, int(elapsed_ms)) if elapsed_ms is not None else None
            submission.input_tokens = _bounded_usage(input_tokens)
            submission.output_tokens = _bounded_usage(output_tokens)
            submission.completed_at = timezone.now()
            submission.save(update_fields=(
                "status", "error_category", "elapsed_ms", "input_tokens", "output_tokens", "completed_at",
            ))
            return submission

    def finish_invocation_locked(self, *, status, resolution_code="", error_code="",
                                 answer_persisted=False, result_persisted=False):
        """Call in the same transaction that persists the answer or notice result."""
        if status not in ProviderInvocation.Status.values or status == ProviderInvocation.Status.STARTED:
            raise ValueError("A provider invocation needs a terminal status")
        invocation = ProviderInvocation.objects.select_for_update().get(pk=self.invocation_id)
        if invocation.status != ProviderInvocation.Status.STARTED:
            raise ProviderAttemptHistoryError("Provider invocation was already terminal")
        invocation.status = status
        invocation.resolution_code = resolution_code[:64]
        invocation.error_category = error_category_for(error_code)
        invocation.answer_persisted = answer_persisted
        invocation.result_persisted = result_persisted
        invocation.completed_at = timezone.now()
        invocation.save(update_fields=(
            "status", "resolution_code", "error_category", "answer_persisted",
            "result_persisted", "completed_at",
        ))
        return invocation

    def has_submissions(self):
        return ProviderSubmission.objects.filter(invocation_id=self.invocation_id).exists()

    def has_ambiguous_submission(self):
        return ProviderSubmission.objects.filter(
            invocation_id=self.invocation_id,
            status__in=(ProviderSubmission.Status.STARTED, ProviderSubmission.Status.AMBIGUOUS),
        ).exists()

    def mark_started_submissions_ambiguous(self):
        """Close provider sends whose caller failed without a terminal receipt."""
        with transaction.atomic():
            invocation = ProviderInvocation.objects.get(pk=self.invocation_id)
            _lock_source(invocation, self.owner_id, self.fencing_generation)
            ProviderSubmission.objects.filter(
                invocation_id=self.invocation_id,
                status=ProviderSubmission.Status.STARTED,
            ).update(
                status=ProviderSubmission.Status.AMBIGUOUS,
                error_category="ambiguous_provider_outcome",
                completed_at=timezone.now(),
            )


@contextmanager
def bind_provider_attempt_recorder(recorder, *, task):
    recorder_token = _current_recorder.set(recorder)
    task_token = _current_task.set(task)
    fallback_token = _last_local_submission.set(None)
    try:
        yield
    finally:
        _last_local_submission.reset(fallback_token)
        _current_task.reset(task_token)
        _current_recorder.reset(recorder_token)


def start_current_submission_sync(*, provider, model, fallback_from=None):
    recorder = _current_recorder.get()
    task = _current_task.get()
    if recorder is None or task is None:
        return None
    if fallback_from is None and provider in ("jev", "openrouter"):
        fallback_from = _last_local_submission.get()
    submission_id = recorder.start_submission(
        task=task, provider=provider, model_code=model_code_for(model, provider),
        fallback_from=fallback_from,
    )
    if fallback_from is not None and provider in ("jev", "openrouter"):
        _last_local_submission.set(None)
    return submission_id


def finish_current_submission_sync(submission_id, *, provider, status, error_code="",
                                   elapsed_ms=None, input_tokens=None, output_tokens=None):
    recorder = _current_recorder.get()
    if recorder is None or submission_id is None:
        return None
    submission = recorder.finish_submission(
        submission_id, status=status, error_code=error_code, elapsed_ms=elapsed_ms,
        input_tokens=input_tokens, output_tokens=output_tokens,
    )
    if provider in ("system_one", "ollama"):
        if status in (ProviderSubmission.Status.PROVIDER_ERROR,
                      ProviderSubmission.Status.INVALID_RESPONSE,
                      ProviderSubmission.Status.CANCELLED_BEFORE_SEND):
            _last_local_submission.set(str(submission.pk))
        else:
            _last_local_submission.set(None)
    return submission


async def start_current_submission(*, provider, model, fallback_from=None):
    return await sync_to_async(start_current_submission_sync, thread_sensitive=True)(
        provider=provider, model=model, fallback_from=fallback_from,
    )


async def finish_current_submission(submission_id, *, provider, status, error_code="", elapsed_ms=None,
                                    input_tokens=None, output_tokens=None):
    recorder = _current_recorder.get()
    if recorder is None or submission_id is None:
        return None
    submission = await sync_to_async(finish_current_submission_sync, thread_sensitive=True)(
        submission_id, provider=provider, status=status,
        error_code=error_code, elapsed_ms=elapsed_ms, input_tokens=input_tokens,
        output_tokens=output_tokens,
    )
    return submission


async def finish_current_submission_ambiguously_after_cancel(submission_id, *, provider, elapsed_ms=None):
    """Persist uncertainty after request cancellation before propagating cancellation."""
    if submission_id is None:
        return None
    return await asyncio.shield(finish_current_submission(
        submission_id, provider=provider, status=ProviderSubmission.Status.AMBIGUOUS,
        error_code="ambiguous_provider_outcome", elapsed_ms=elapsed_ms,
    ))


def reconcile_run_provider_attempts(run_id):
    """Return a privacy-safe, read-only aggregate for one Run's durable history."""
    run = Run.objects.get(pk=run_id)
    if run.provider_attempt_contract_version not in (1, 2):
        return {
            "schema_version": 1, "coverage_status": "unversioned",
            "invocation_count": 0, "submission_count": 0,
            "submissions_by_task": {}, "submissions_by_provider": {},
            "submissions_by_model": {}, "submissions_by_outcome": {},
            "fallback_count": 0, "ambiguous_count": 0,
            "input_tokens_total": 0, "output_tokens_total": 0,
            "operator_retry_used": False,
        }

    invocations = list(ProviderInvocation.objects.filter(run=run).select_related(
        "decision_request__boundary", "advance_provider_work", "retry_of__advance_provider_work",
        "retry_authorization_event", "v3_choice_request",
    ).prefetch_related("submissions").order_by("started_at", "id"))
    invocation_ids = {item.pk for item in invocations}
    by_decision = {}
    by_work = {}
    by_choice = {}
    invalid = False
    authorized_retry_prior_ids = set()
    for invocation in invocations:
        has_decision = invocation.decision_request_id is not None
        has_work = invocation.advance_provider_work_id is not None
        has_choice = invocation.v3_choice_request_id is not None
        if sum((has_decision, has_work, has_choice)) != 1 or invocation.run_id != run.pk:
            invalid = True
            continue
        if invocation.status not in ProviderInvocation.Status.values:
            invalid = True
        invocation_is_started = invocation.status == ProviderInvocation.Status.STARTED
        if (invocation_is_started != (invocation.completed_at is None)
                or (invocation.completed_at is not None
                    and invocation.completed_at < invocation.started_at)):
            invalid = True
        if invocation.requested_provider not in ALLOWED_REQUESTED_PROVIDERS:
            invalid = True
        if has_decision:
            source = invocation.decision_request
            if (run.provider_attempt_contract_version != 1
                    or source.status not in DecisionRequest.Status.values
                    or source.boundary.run_id != run.pk
                    or invocation.source_revision != source.boundary.base_revision):
                invalid = True
            by_decision.setdefault(source.pk, []).append(invocation)
        elif has_work:
            source = invocation.advance_provider_work
            if (run.provider_attempt_contract_version != 1
                    or source.status not in AdvanceProviderWork.Status.values
                    or source.run_id != run.pk
                    or invocation.source_revision != source.source_revision
                    or ((source.status == AdvanceProviderWork.Status.CLAIMED)
                        != (source.completed_at is None))
                    or (source.completed_at is not None and source.completed_at < source.created_at)):
                invalid = True
            by_work.setdefault(source.pk, []).append(invocation)
        else:
            source = invocation.v3_choice_request
            if (run.provider_attempt_contract_version != 2
                    or run.execution_version != Run.ExecutionVersion.V3
                    or source.run_id != run.pk
                    or invocation.source_revision != source.source_revision
                    or invocation.ordinal != 1):
                invalid = True
            by_choice.setdefault(source.pk, []).append(invocation)
        if invocation.retry_of_id is not None or invocation.retry_authorization_event_id is not None:
            event = invocation.retry_authorization_event
            prior = invocation.retry_of
            if (event is None or prior is None or event.run_id != run.pk
                    or event.kind != "provider_work_retry_authorized"
                    or prior.run_id != run.pk
                    or prior.advance_provider_work_id is None
                    or prior.advance_provider_work.source_revision
                    != event.payload.get("source_revision")
                    or event.payload.get("replacement_source_revision") != invocation.source_revision
                    or invocation.advance_provider_work_id is None
                    or invocation.advance_provider_work.source_revision != invocation.source_revision
                    or prior.pk not in invocation_ids):
                invalid = True
            else:
                authorized_retry_prior_ids.add(prior.pk)

    decisions = DecisionRequest.objects.filter(boundary__run=run).values_list("id", "attempt_count")
    for decision_id, attempt_count in decisions:
        rows = sorted(by_decision.get(decision_id, []), key=lambda item: item.ordinal)
        if [item.ordinal for item in rows] != list(range(1, attempt_count + 1)):
            invalid = True
    works = AdvanceProviderWork.objects.filter(run=run).values_list("id", "status")
    for work_id, _status in works:
        rows = sorted(by_work.get(work_id, []), key=lambda item: item.ordinal)
        if rows and [item.ordinal for item in rows] != [1]:
            invalid = True
        if not rows:
            invalid = True

    submissions = [submission for invocation in invocations for submission in invocation.submissions.all()]
    by_task = {}
    by_provider = {}
    by_model = {}
    by_outcome = {}
    fallback_count = 0
    ambiguous_count = 0
    unresolved_ambiguous = False
    input_tokens_total = 0
    output_tokens_total = 0
    for invocation in invocations:
        rows = sorted(invocation.submissions.all(), key=lambda item: item.ordinal)
        if [item.ordinal for item in rows] != list(range(1, len(rows) + 1)):
            invalid = True
        for row in rows:
            if (row.task not in ProviderSubmission.Task.values
                    or row.provider not in ProviderSubmission.Provider.values
                    or row.model_code not in ALLOWED_MODEL_CODES):
                invalid = True
            status_is_valid = row.status in ProviderSubmission.Status.values
            if not status_is_valid:
                invalid = True
            submission_is_started = row.status == ProviderSubmission.Status.STARTED
            if (submission_is_started != (row.completed_at is None)
                    or (row.completed_at is not None and row.completed_at < row.started_at)):
                invalid = True
            if (row.started_at < invocation.started_at
                    or (invocation.completed_at is not None
                        and (row.started_at > invocation.completed_at
                             or (row.completed_at is not None
                                 and row.completed_at > invocation.completed_at)))):
                invalid = True
            if (invocation.decision_request_id is not None
                    and row.task != ProviderSubmission.Task.PERSON_DECISION):
                invalid = True
            if (invocation.advance_provider_work_id is not None
                    and row.task in (ProviderSubmission.Task.PERSON_DECISION,
                                     ProviderSubmission.Task.PERSON_PRESENTATION)):
                invalid = True
            if (invocation.v3_choice_request_id is not None
                    and row.task not in (ProviderSubmission.Task.PERSON_DECISION,
                                         ProviderSubmission.Task.PERSON_PRESENTATION)):
                invalid = True
            if (invocation.v3_choice_request_id is not None
                    and (row.owner_generation <= 0
                         or row.owner_generation > invocation.owner_generation)):
                invalid = True
            by_task[row.task] = by_task.get(row.task, 0) + 1
            by_provider[row.provider] = by_provider.get(row.provider, 0) + 1
            by_model[row.model_code or "unspecified"] = by_model.get(row.model_code or "unspecified", 0) + 1
            outcome_code = row.status if status_is_valid else "unknown"
            by_outcome[outcome_code] = by_outcome.get(outcome_code, 0) + 1
            if row.fallback_from_id is not None:
                fallback_count += 1
                prior = row.fallback_from
                if (prior.invocation_id != invocation.pk or prior.ordinal >= row.ordinal
                        or prior.status not in (ProviderSubmission.Status.PROVIDER_ERROR,
                                                ProviderSubmission.Status.INVALID_RESPONSE,
                                                ProviderSubmission.Status.CANCELLED_BEFORE_SEND)
                        or prior.provider not in (ProviderSubmission.Provider.SYSTEM_ONE,
                                                  ProviderSubmission.Provider.OLLAMA)
                        or row.provider not in (ProviderSubmission.Provider.JEV,
                                                ProviderSubmission.Provider.OPENROUTER)):
                    invalid = True
            if row.status in (ProviderSubmission.Status.STARTED, ProviderSubmission.Status.AMBIGUOUS):
                ambiguous_count += 1
            if row.status == ProviderSubmission.Status.STARTED:
                invalid = True
            elif (row.status == ProviderSubmission.Status.AMBIGUOUS
                  and invocation.pk not in authorized_retry_prior_ids):
                unresolved_ambiguous = True
            if row.input_tokens is not None:
                input_tokens_total += row.input_tokens
            if row.output_tokens is not None:
                output_tokens_total += row.output_tokens
            if (input_tokens_total > MAX_RECONCILED_TOKENS
                    or output_tokens_total > MAX_RECONCILED_TOKENS):
                invalid = True
        if invocation.status == ProviderInvocation.Status.STARTED:
            invalid = True
        if (invocation.status == ProviderInvocation.Status.AMBIGUOUS
                and invocation.pk not in authorized_retry_prior_ids):
            unresolved_ambiguous = True
        if invocation.status == ProviderInvocation.Status.COMPLETED:
            if invocation.decision_request_id is not None:
                if (invocation.decision_request.status not in (
                        DecisionRequest.Status.ANSWERED, DecisionRequest.Status.APPLIED,
                    ) or not invocation.answer_persisted or invocation.decision_request.answer is None):
                    invalid = True
            elif invocation.advance_provider_work_id is not None and (
                    not invocation.result_persisted or invocation.advance_provider_work.status
                  != AdvanceProviderWork.Status.COMPLETED
                  or invocation.advance_provider_work.result is None):
                invalid = True
            elif invocation.v3_choice_request_id is not None and (
                    not invocation.answer_persisted
                    or invocation.v3_choice_request.status not in (
                        V3ChoiceRequest.Status.ANSWERED, V3ChoiceRequest.Status.APPLIED,
                    ) or invocation.v3_choice_request.answer is None):
                invalid = True
        elif invocation.status in (ProviderInvocation.Status.AMBIGUOUS,
                                   ProviderInvocation.Status.FAILED):
            source_status = (invocation.decision_request.status if invocation.decision_request_id is not None
                             else invocation.advance_provider_work.status if invocation.advance_provider_work_id is not None
                             else invocation.v3_choice_request.status)
            if source_status not in (DecisionRequest.Status.FAILED, AdvanceProviderWork.Status.FAILED):
                invalid = True

    if invalid:
        coverage_status = "incomplete"
    elif unresolved_ambiguous:
        coverage_status = "ambiguous"
    elif any(invocation.retry_authorization_event_id for invocation in invocations):
        coverage_status = "complete_with_deviation"
    else:
        coverage_status = "verified"
    return {
        "schema_version": 1,
        "coverage_status": coverage_status,
        "invocation_count": len(invocations),
        "submission_count": len(submissions),
        "submissions_by_task": dict(sorted(by_task.items())),
        "submissions_by_provider": dict(sorted(by_provider.items())),
        "submissions_by_model": dict(sorted(by_model.items())),
        "submissions_by_outcome": dict(sorted(by_outcome.items())),
        "fallback_count": fallback_count,
        "ambiguous_count": ambiguous_count,
        "input_tokens_total": input_tokens_total,
        "output_tokens_total": output_tokens_total,
        "operator_retry_used": any(
            invocation.retry_authorization_event_id is not None for invocation in invocations
        ),
    }

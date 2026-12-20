"""Fenced persistence lifecycle for advance-time notice provider work."""

from django.db import transaction
from django.utils import timezone

from world.decision import DecisionError
from world.models import AdvanceProviderWork, ProviderInvocation, Run, WorldEvent
from world.provider_attempt_history import (
    ProviderAttemptHistoryError,
    ProviderAttemptRecorder,
    create_advance_invocation_locked,
)
from world.run_runtime_commands import assert_run_lease_locked


def _lock_advance_provider_owner(run_id, source_revision, owner_id, fencing_generation):
    current_run = Run.objects.select_for_update().get(pk=run_id)
    if owner_id is not None:
        if fencing_generation is None:
            raise ValueError("fencing_generation is required for an owned provider-work transition")
        assert_run_lease_locked(run_id, owner_id, fencing_generation)
    elif fencing_generation is not None:
        raise ValueError("owner_id is required for an owned provider-work transition")
    if current_run.revision != source_revision:
        raise DecisionError("stale_state", "The run changed before provider work could be claimed")
    return current_run


def _claim_advance_provider_work(run, source_revision, *, owner_id=None, fencing_generation=None):
    with transaction.atomic():
        current_run = _lock_advance_provider_owner(
            run.pk, source_revision, owner_id, fencing_generation,
        )
        if current_run.provider_attempt_contract_version == 1 and (
                owner_id is None or fencing_generation is None):
            raise ProviderAttemptHistoryError("Versioned notice work requires a fenced Run owner")
        work, created = AdvanceProviderWork.objects.get_or_create(
            run=current_run, source_revision=source_revision,
            defaults={"status": AdvanceProviderWork.Status.CLAIMED},
        )
        if created:
            if current_run.provider_attempt_contract_version == 1:
                retry_event = WorldEvent.objects.filter(
                    run=current_run, kind="provider_work_retry_authorized",
                    payload__replacement_source_revision=source_revision,
                ).order_by("sequence").last()
                retry_of = None
                if retry_event is not None:
                    previous_revision = retry_event.payload.get("source_revision")
                    previous_work = AdvanceProviderWork.objects.filter(
                        run=current_run, source_revision=previous_revision,
                    ).first()
                    retry_of = (ProviderInvocation.objects.filter(
                        advance_provider_work=previous_work,
                    ).order_by("ordinal", "started_at").last() if previous_work is not None else None)
                    if retry_of is None:
                        raise DecisionError(
                            "provider_retry_history_missing",
                            "Authorized notice retry has no retained prior invocation to link",
                        )
                create_advance_invocation_locked(
                    current_run, work, owner_generation=fencing_generation,
                    retry_of=retry_of, retry_authorization_event=retry_event,
                )
            return work, None
        work = AdvanceProviderWork.objects.select_for_update().get(pk=work.pk)
        if work.status == AdvanceProviderWork.Status.COMPLETED:
            if work.result is None:
                raise DecisionError("provider_work_result_missing",
                                    "Completed provider work has no saved engine result")
            return None, work.result
        if work.status == AdvanceProviderWork.Status.FAILED:
            raise DecisionError(work.error_code or "provider_work_failed",
                                "Provider work failed; use retry_advance_provider_work after confirming "
                                "no worker is active")
    raise DecisionError("advance_provider_work_in_progress",
                        "Provider work for this engine boundary is already in progress")


def _persist_advance_provider_work(work, source_revision, *, owner_id=None,
                                   fencing_generation=None, result=None, error_code=None):
    with transaction.atomic():
        _lock_advance_provider_owner(
            work.run_id, source_revision, owner_id, fencing_generation,
        )
        current = AdvanceProviderWork.objects.select_for_update().get(pk=work.pk)
        if current.source_revision != source_revision or current.status != AdvanceProviderWork.Status.CLAIMED:
            raise DecisionError("provider_work_claim_changed",
                                "Provider work claim changed before its result could be saved")
        current.result = result
        current.status = (AdvanceProviderWork.Status.FAILED if error_code
                          else AdvanceProviderWork.Status.COMPLETED)
        current.error_code = error_code or ""
        current.completed_at = timezone.now()
        current.save(update_fields=["result", "status", "error_code", "completed_at"])
        invocation = current.provider_invocations.filter(
            owner_generation=fencing_generation,
        ).first()
        if invocation is not None:
            recorder = ProviderAttemptRecorder(invocation, owner_id, fencing_generation)
            if error_code:
                ambiguous = recorder.has_ambiguous_submission()
                recorder.finish_invocation_locked(
                    status=(ProviderInvocation.Status.AMBIGUOUS if ambiguous
                            else ProviderInvocation.Status.FAILED),
                    resolution_code=("ambiguous_submission" if ambiguous else "provider_work_failed"),
                    error_code=error_code,
                )
            else:
                recorder.finish_invocation_locked(
                    status=ProviderInvocation.Status.COMPLETED,
                    resolution_code=("provider_submissions_recorded" if recorder.has_submissions()
                                     else "no_provider_call"),
                    result_persisted=True,
                )
        return current


def _revalidate_advance_provider_owner(run_id, source_revision, owner_id, fencing_generation):
    with transaction.atomic():
        _lock_advance_provider_owner(run_id, source_revision, owner_id, fencing_generation)

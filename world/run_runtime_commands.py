"""Durable command and fencing primitives for the run-owned simulation worker."""

import hashlib
import json
from datetime import timedelta
from uuid import UUID

from django.db import transaction
from django.db.models import Max, Q
from django.utils import timezone

from world.models import Run, RunCommand, RunRuntimeLease


class RunRuntimeOwnershipError(Exception):
    """The caller no longer owns the current fenced Run lease."""


class RunCommandConflict(Exception):
    """An idempotency key was reused with a different command payload."""


def _payload_hash(kind, payload):
    encoded = json.dumps(
        {"kind": kind, "payload": payload}, sort_keys=True, separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def acquire_run_lease(run_id, owner_id, *, lease_seconds=30, now=None):
    now = now or timezone.now()
    owner_id = UUID(str(owner_id))
    if lease_seconds < 1:
        raise ValueError("lease_seconds must be positive")
    with transaction.atomic():
        run = Run.objects.select_for_update().get(pk=run_id)
        lease, _ = RunRuntimeLease.objects.get_or_create(run=run)
        lease = RunRuntimeLease.objects.select_for_update().get(pk=lease.pk)
        if lease.owner_id and lease.lease_expires_at and lease.lease_expires_at > now:
            if lease.owner_id != owner_id:
                raise RunRuntimeOwnershipError("Run already has a live owner")
            lease.fencing_generation += 1
        else:
            lease.fencing_generation += 1
        lease.owner_id = owner_id
        lease.lease_expires_at = now + timedelta(seconds=lease_seconds)
        lease.heartbeat_at = now
        lease.save(update_fields=["owner_id", "fencing_generation", "lease_expires_at", "heartbeat_at"])
        return lease.fencing_generation


def renew_run_lease(run_id, owner_id, generation, *, lease_seconds=30, now=None):
    now = now or timezone.now()
    owner_id = UUID(str(owner_id))
    if lease_seconds < 1:
        raise ValueError("lease_seconds must be positive")
    with transaction.atomic():
        lease = RunRuntimeLease.objects.select_for_update().get(run_id=run_id)
        if (lease.owner_id != owner_id or lease.fencing_generation != generation
                or lease.lease_expires_at is None or lease.lease_expires_at <= now):
            raise RunRuntimeOwnershipError("Run lease is expired or fenced by a newer owner")
        lease.lease_expires_at = now + timedelta(seconds=lease_seconds)
        lease.heartbeat_at = now
        lease.save(update_fields=["lease_expires_at", "heartbeat_at"])
        return lease.lease_expires_at


def assert_run_lease_locked(run_id, owner_id, generation, *, now=None):
    """Validate ownership in the caller's transaction before a Run write."""
    now = now or timezone.now()
    lease = RunRuntimeLease.objects.select_for_update().get(run_id=run_id)
    if (lease.owner_id != UUID(str(owner_id)) or lease.fencing_generation != generation
            or lease.lease_expires_at is None or lease.lease_expires_at <= now):
        raise RunRuntimeOwnershipError("Run lease is expired or fenced by a newer owner")
    return lease


def submit_run_command(run_id, *, idempotency_key, kind, payload=None):
    payload = payload or {}
    if not idempotency_key or len(idempotency_key) > 128:
        raise ValueError("idempotency_key must contain 1 to 128 characters")
    if kind not in RunCommand.Kind.values:
        raise ValueError("Unknown Run command kind")
    digest = _payload_hash(kind, payload)
    with transaction.atomic():
        run = Run.objects.select_for_update().get(pk=run_id)
        existing = RunCommand.objects.filter(run=run, idempotency_key=idempotency_key).first()
        if existing:
            if existing.payload_hash != digest:
                raise RunCommandConflict("Idempotency key already names a different command")
            return existing, False
        sequence = (RunCommand.objects.filter(run=run).aggregate(value=Max("sequence"))["value"] or 0) + 1
        command = RunCommand.objects.create(
            run=run, sequence=sequence, idempotency_key=idempotency_key,
            kind=kind, payload=payload, payload_hash=digest,
        )
        return command, True


def claim_next_run_command(run_id, owner_id, generation, *, now=None):
    now = now or timezone.now()
    owner_id = UUID(str(owner_id))
    with transaction.atomic():
        run = Run.objects.select_for_update().get(pk=run_id)
        assert_run_lease_locked(run.pk, owner_id, generation, now=now)
        command = RunCommand.objects.select_for_update().filter(run=run).filter(
            Q(status=RunCommand.Status.QUEUED)
            | Q(status=RunCommand.Status.RUNNING, owner_generation__lt=generation)
        ).order_by("sequence").first()
        if command is None:
            return None
        if (command.status == RunCommand.Status.RUNNING
                and command.source_revision is not None
                and run.revision > command.source_revision):
            command.status = RunCommand.Status.COMPLETE
            command.result = {
                "run_id": run.pk,
                "simulation_time": run.simulation_time,
                "revision": run.revision,
                "reconciled_after_owner_takeover": True,
            }
            command.completed_at = now
            command.save(update_fields=["status", "result", "completed_at"])
            return None
        if (command.status == RunCommand.Status.RUNNING
                and command.kind == RunCommand.Kind.PAUSE
                and run.status == Run.Status.PAUSED):
            command.status = RunCommand.Status.COMPLETE
            command.result = {"run_id": run.pk, "status": run.status,
                              "reconciled_after_owner_takeover": True}
            command.completed_at = now
            command.save(update_fields=["status", "result", "completed_at"])
            return None
        if (command.status == RunCommand.Status.RUNNING
                and command.kind == RunCommand.Kind.RESUME
                and run.status == Run.Status.RUNNING):
            command.status = RunCommand.Status.COMPLETE
            command.result = {"run_id": run.pk, "status": run.status,
                              "reconciled_after_owner_takeover": True}
            command.completed_at = now
            command.save(update_fields=["status", "result", "completed_at"])
            return None
        command.status = RunCommand.Status.RUNNING
        command.source_revision = run.revision
        command.owner_generation = generation
        command.started_at = now
        command.save(update_fields=["status", "source_revision", "owner_generation", "started_at"])
        return command


def release_run_lease(run_id, owner_id, generation, *, now=None):
    now = now or timezone.now()
    owner_id = UUID(str(owner_id))
    with transaction.atomic():
        lease = RunRuntimeLease.objects.select_for_update().get(run_id=run_id)
        if lease.owner_id != owner_id or lease.fencing_generation != generation:
            raise RunRuntimeOwnershipError("Cannot release a lease owned by a newer generation")
        lease.owner_id = None
        lease.lease_expires_at = now
        lease.heartbeat_at = now
        lease.save(update_fields=["owner_id", "lease_expires_at", "heartbeat_at"])


def complete_run_command(command_id, owner_id, generation, result, *, now=None):
    now = now or timezone.now()
    run_id = RunCommand.objects.values_list("run_id", flat=True).get(pk=command_id)
    with transaction.atomic():
        run = Run.objects.select_for_update().get(pk=run_id)
        assert_run_lease_locked(run.pk, owner_id, generation, now=now)
        command = RunCommand.objects.select_for_update().get(pk=command_id)
        if (command.status == RunCommand.Status.COMPLETE
                and command.owner_generation == generation and command.result == result):
            return command
        if (command.status != RunCommand.Status.RUNNING
                or command.owner_generation != generation):
            raise RunRuntimeOwnershipError("Command is not claimed by the current owner generation")
        command.status = RunCommand.Status.COMPLETE
        command.result = result
        command.completed_at = now
        command.save(update_fields=["status", "result", "completed_at"])
        return command


def complete_run_command_locked(run, command_id, owner_id, generation, result, *, now=None):
    """Complete a boundary command inside its already-open Run transaction."""
    now = now or timezone.now()
    assert_run_lease_locked(run.pk, owner_id, generation, now=now)
    command = RunCommand.objects.select_for_update().get(pk=command_id, run=run)
    if (command.status != RunCommand.Status.RUNNING
            or command.owner_generation != generation):
        raise RunRuntimeOwnershipError("Command is not claimed by the current owner generation")
    command.status = RunCommand.Status.COMPLETE
    command.result = result
    command.completed_at = now
    command.save(update_fields=["status", "result", "completed_at"])
    return command


def fail_run_command(command_id, owner_id, generation, error_code, *, now=None):
    now = now or timezone.now()
    run_id = RunCommand.objects.values_list("run_id", flat=True).get(pk=command_id)
    with transaction.atomic():
        run = Run.objects.select_for_update().get(pk=run_id)
        assert_run_lease_locked(run.pk, owner_id, generation, now=now)
        command = RunCommand.objects.select_for_update().get(pk=command_id)
        if (command.status != RunCommand.Status.RUNNING
                or command.owner_generation != generation):
            raise RunRuntimeOwnershipError("Command is not claimed by the current owner generation")
        command.status = RunCommand.Status.FAILED
        command.error_code = error_code[:64]
        command.completed_at = now
        command.save(update_fields=["status", "error_code", "completed_at"])
        return command

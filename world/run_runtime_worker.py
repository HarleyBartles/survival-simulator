"""Serialized command execution for one fenced Run owner."""

import threading
import time
from uuid import uuid4

from django.db import close_old_connections
from django.utils import timezone

from world.decision import DecisionError
from world.models import Run, RunCommand
from world.run_runtime_commands import (
    RunRuntimeOwnershipError,
    acquire_run_lease,
    claim_next_run_command,
    complete_run_command,
    fail_run_command,
    release_run_lease,
    renew_run_lease,
)
from world.services import advance_run, continue_run, create_run_runtime, resolve_decisions


class RunRuntimeWorker:
    def __init__(self, run_id, *, owner_id=None, lease_seconds=60, heartbeat_seconds=10):
        self.run_id = run_id
        self.owner_id = owner_id or uuid4()
        self.lease_seconds = lease_seconds
        self.heartbeat_seconds = heartbeat_seconds
        self.generation = acquire_run_lease(
            run_id, self.owner_id, lease_seconds=lease_seconds,
        )
        self.runtime = None
        self._stop_heartbeat = threading.Event()
        self._lease_lost = threading.Event()
        self._heartbeat = threading.Thread(target=self._renew, daemon=True)
        self._heartbeat.start()

    def _renew(self):
        while not self._stop_heartbeat.wait(self.heartbeat_seconds):
            close_old_connections()
            try:
                renew_run_lease(
                    self.run_id, self.owner_id, self.generation,
                    lease_seconds=self.lease_seconds,
                )
            except Exception:
                self._lease_lost.set()
                return

    def run_once(self):
        if self._lease_lost.is_set():
            raise RunRuntimeOwnershipError("Worker lost its Run lease")
        command = claim_next_run_command(self.run_id, self.owner_id, self.generation)
        if command is None:
            if self.runtime is not None and self.runtime.invalidated:
                self.runtime = None
            return False
        try:
            result = self._execute(command)
            if self._lease_lost.is_set():
                raise RunRuntimeOwnershipError("Worker lost its Run lease during command execution")
            try:
                complete_run_command(command.pk, self.owner_id, self.generation, result)
            except Exception:
                # A boundary service may have committed both the Run state and
                # this exact receipt before the acknowledgement failed. Trust
                # only that command-specific durable result, never Run revision
                # or status alone, so a takeover cannot apply the boundary twice.
                command.refresh_from_db(fields=["status", "owner_generation", "result"])
                if (command.status != RunCommand.Status.COMPLETE
                        or command.owner_generation != self.generation
                        or command.result != result):
                    raise
        except DecisionError as error:
            if self.runtime is not None:
                self.runtime.invalidate()
                self.runtime = None
            fail_run_command(command.pk, self.owner_id, self.generation, error.code)
        except RunRuntimeOwnershipError:
            if self.runtime is not None:
                self.runtime.invalidate()
                self.runtime = None
            raise
        except Exception:
            if self.runtime is not None:
                self.runtime.invalidate()
                self.runtime = None
            fail_run_command(command.pk, self.owner_id, self.generation, "runtime_worker_error")
            raise
        if self.runtime is not None and self.runtime.invalidated:
            self.runtime = None
        return True

    def _execute(self, command):
        run = Run.objects.get(pk=self.run_id)
        if command.kind == RunCommand.Kind.ADVANCE:
            if self.runtime is None:
                self.runtime = create_run_runtime(
                    run, owner_id=self.owner_id, fencing_generation=self.generation,
                )
            result = advance_run(
                run, runtime=self.runtime, owner_id=self.owner_id,
                fencing_generation=self.generation, command_id=command.pk,
            )
            return result
        if command.kind == RunCommand.Kind.RESOLVE:
            result = resolve_decisions(
                run, runtime_owner_id=self.owner_id, fencing_generation=self.generation,
                command_id=command.pk,
            )
            if self.runtime is not None:
                self.runtime.invalidate()
                self.runtime = None
            return result
        if command.kind == RunCommand.Kind.PAUSE:
            from django.db import transaction
            from world.run_runtime_commands import assert_run_lease_locked

            with transaction.atomic():
                current_run = Run.objects.select_for_update().get(pk=self.run_id)
                assert_run_lease_locked(self.run_id, self.owner_id, self.generation)
                current_run.status = Run.Status.PAUSED
                current_run.save(update_fields=["status"])
                result = {"id": current_run.pk, "status": current_run.status}
                from world.run_runtime_commands import complete_run_command_locked
                complete_run_command_locked(
                    current_run, command.pk, self.owner_id, self.generation, result,
                )
            if self.runtime is not None:
                self.runtime.invalidate()
                self.runtime = None
            return result
        if command.kind == RunCommand.Kind.RESUME:
            result = continue_run(
                run, runtime_owner_id=self.owner_id,
                fencing_generation=self.generation,
                command_id=command.pk,
                **command.payload,
            )
            if self.runtime is not None:
                self.runtime.invalidate()
                self.runtime = None
            return {"id": result.pk, "status": result.status,
                    "simulation_time": result.simulation_time,
                    "observation_end_seconds": result.observation_end_seconds}
        raise ValueError("Unknown Run command")

    def close(self):
        self._stop_heartbeat.set()
        self._heartbeat.join(timeout=self.heartbeat_seconds + 1)
        if self.runtime is not None:
            self.runtime.invalidate()
            self.runtime = None
        if not self._lease_lost.is_set():
            release_run_lease(self.run_id, self.owner_id, self.generation,
                              now=timezone.now())


def run_worker_loop(run_id, *, poll_seconds=0.25, stop_event=None):
    worker = RunRuntimeWorker(run_id)
    stop_event = stop_event or threading.Event()
    try:
        while not stop_event.is_set():
            if not worker.run_once():
                time.sleep(poll_seconds)
    finally:
        worker.close()

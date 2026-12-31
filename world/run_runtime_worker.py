"""Serialized command execution for one fenced Run owner."""

import threading
import time
from uuid import uuid4

from django.db import close_old_connections
from django.utils import timezone

from world.decision import DecisionError
from world.models import Person, Run, RunCommand, V3ChoiceRequest, V3RestaurantOrder
from world.run_runtime_commands import (
    RunRuntimeOwnershipError,
    acquire_run_lease,
    claim_next_run_command,
    complete_run_command,
    fail_run_command,
    release_run_lease,
    renew_run_lease,
)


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
        if run.execution_version == Run.ExecutionVersion.V3:
            if command.kind in (RunCommand.Kind.PAUSE, RunCommand.Kind.RESUME):
                from world.v3.worker import transition_run_lifecycle

                return transition_run_lifecycle(
                    run.pk, command.pk, command.kind, command.payload,
                    owner_id=self.owner_id, fencing_generation=self.generation,
                )
            if run.status == Run.Status.PAUSED:
                raise DecisionError("run_paused", "A paused v3 Run cannot advance or resolve")
            if command.kind == RunCommand.Kind.ADVANCE:
                from world.v3.worker import advance_one

                self.runtime, result = advance_one(
                    run, runtime=self.runtime, owner_id=self.owner_id,
                    fencing_generation=self.generation, command_id=command.pk,
                )
                return result
            if command.kind == RunCommand.Kind.RESOLVE:
                if command.payload.get("action") == "housekeeping_consent":
                    from world.v3.worker import housekeeping_command_one

                    self.runtime, result = housekeeping_command_one(
                        run, runtime=self.runtime, owner_id=self.owner_id,
                        fencing_generation=self.generation, command_id=command.pk,
                        payload=command.payload,
                    )
                    return result
                if command.payload.get("action") == "restaurant_departure":
                    from world.v3.worker import depart_restaurant_one

                    self.runtime, result = depart_restaurant_one(
                        run, runtime=self.runtime, owner_id=self.owner_id,
                        fencing_generation=self.generation, command_id=command.pk,
                        order_id=command.payload["order_id"],
                        person_id=command.payload["person_id"],
                    )
                    return result
                if not command.payload:
                    from world.v3.worker import resolve_guest_one

                    guest_result = resolve_guest_one(
                        run, runtime=self.runtime, owner_id=self.owner_id,
                        fencing_generation=self.generation, command_id=command.pk,
                    )
                    if guest_result is not None:
                        self.runtime, result = guest_result
                        return result
                    from world.v3.worker import (
                        dispatch_staff_work_offer_one, resolve_staff_work_offer_one,
                    )

                    offer_result = resolve_staff_work_offer_one(
                        run, owner_id=self.owner_id,
                        fencing_generation=self.generation, command_id=command.pk,
                    )
                    if offer_result is not None:
                        self.runtime, result = offer_result
                        return result
                    from world.v3.worker import resolve_receptionist_one

                    receptionist_result = resolve_receptionist_one(
                        run, runtime=self.runtime, owner_id=self.owner_id,
                        fencing_generation=self.generation, command_id=command.pk,
                    )
                    if receptionist_result is not None:
                        self.runtime, result = receptionist_result
                        return result
                    pending_cook_choice = V3ChoiceRequest.objects.filter(
                        run=run, person__job_code="cook",
                        status__in=(V3ChoiceRequest.Status.FROZEN,
                                    V3ChoiceRequest.Status.ANSWERED),
                        source_revision=run.revision,
                    ).exists()
                    seated_order = V3RestaurantOrder.objects.filter(
                        run=run, status=V3RestaurantOrder.Status.SEATED,
                        person__location__code="restaurant",
                    ).exists()
                    from world.v3.choices import eligible_cook_for_run
                    if pending_cook_choice or (
                            seated_order and eligible_cook_for_run(run) is not None):
                        from world.v3.worker import resolve_cook_one

                        self.runtime, result = resolve_cook_one(
                            run, runtime=self.runtime, owner_id=self.owner_id,
                            fencing_generation=self.generation, command_id=command.pk,
                        )
                        return result
                    dispatch_result = dispatch_staff_work_offer_one(
                        run, owner_id=self.owner_id,
                        fencing_generation=self.generation, command_id=command.pk,
                    )
                    if dispatch_result is not None:
                        self.runtime, result = dispatch_result
                        return result
                    housekeeping_due = run.v3_housekeeping_obligations.filter(
                        status="available", due_at__lte=run.simulation_time,
                    ).exists()
                    if housekeeping_due:
                        from world.v3.housekeeping import (
                            eligible_room_obligations, housekeeper_can_start_work,
                        )
                        has_local_housekeeper = any(
                            housekeeper_can_start_work(person, run.simulation_time)
                            and eligible_room_obligations(run.pk, person.pk, run.simulation_time)
                            for person in run.people.filter(
                                role=Person.Role.STAFF, job_code="housekeeper",
                            ).select_related("location").order_by("code")
                        )
                        if has_local_housekeeper:
                            from world.v3.worker import resolve_housekeeper_one
                            self.runtime, result = resolve_housekeeper_one(
                                run, runtime=self.runtime, owner_id=self.owner_id,
                                fencing_generation=self.generation, command_id=command.pk,
                            )
                            return result
                        raise DecisionError(
                            "no_eligible_housekeeper", "No housekeeper is available for due work",
                        )
                    raise DecisionError("no_eligible_v3_choice", "No eligible v3 choice could be resolved")
                from world.v3.worker import resolve_cook_one

                self.runtime, result = resolve_cook_one(
                    run, runtime=self.runtime, owner_id=self.owner_id,
                    fencing_generation=self.generation, command_id=command.pk,
                )
                return result
            raise DecisionError(
                "execution_version_unavailable",
                "This v3 command is not implemented yet",
            )
        raise DecisionError(
            "historical_run_read_only",
            "V2 Runs retain historical reads and no longer enter an execution worker.",
        )

    def close(self):
        self._stop_heartbeat.set()
        self._heartbeat.join(timeout=self.heartbeat_seconds + 1)
        if self.runtime is not None:
            self.runtime.invalidate()
            self.runtime = None
        if not self._lease_lost.is_set():
            release_run_lease(self.run_id, self.owner_id, self.generation,
                              now=timezone.now())


def pending_worker_run_ids(*, now=None):
    """Return pending Runs without a live owner lease for dispatcher startup."""
    now = now or timezone.now()
    return list(
        RunCommand.objects.filter(
            status__in=(RunCommand.Status.QUEUED, RunCommand.Status.RUNNING),
        ).exclude(
            run__runtime_lease__lease_expires_at__gt=now,
        ).order_by("run_id").values_list("run_id", flat=True).distinct()
    )


def _run_dispatched_worker(run_id, *, stop_event, poll_seconds, idle_seconds):
    try:
        run_worker_loop(
            run_id, poll_seconds=poll_seconds, idle_seconds=idle_seconds,
            stop_event=stop_event,
        )
    except RunRuntimeOwnershipError:
        # Another dispatcher won the database lease between candidate scan and acquire.
        return


class RunRuntimeDispatcher:
    """Poll SQL and host bounded per-Run actors in this separate worker process."""

    def __init__(self, *, poll_seconds=0.25, idle_seconds=30, max_active_runs=8):
        if poll_seconds <= 0 or idle_seconds <= 0 or max_active_runs < 1:
            raise ValueError("poll, idle, and active-run limits must be positive")
        self.poll_seconds = poll_seconds
        self.idle_seconds = idle_seconds
        self.max_active_runs = max_active_runs
        self._workers = {}

    def dispatch_once(self):
        self._workers = {
            run_id: pair for run_id, pair in self._workers.items()
            if pair[0].is_alive()
        }
        available = self.max_active_runs - len(self._workers)
        if available <= 0:
            return 0
        started = 0
        for run_id in pending_worker_run_ids():
            if run_id in self._workers:
                continue
            stop_event = threading.Event()
            worker_thread = threading.Thread(
                target=_run_dispatched_worker,
                kwargs={
                    "run_id": run_id,
                    "stop_event": stop_event,
                    "poll_seconds": self.poll_seconds,
                    "idle_seconds": self.idle_seconds,
                },
                name=f"run-runtime-{run_id}",
                daemon=True,
            )
            self._workers[run_id] = (worker_thread, stop_event)
            worker_thread.start()
            started += 1
            if started >= available:
                break
        return started

    def shutdown(self):
        workers = list(self._workers.values())
        for _, stop_event in workers:
            stop_event.set()
        for worker_thread, _ in workers:
            worker_thread.join()
        self._workers.clear()


def run_runtime_dispatcher_loop(*, poll_seconds=0.25, idle_seconds=30,
                                max_active_runs=8, stop_event=None):
    dispatcher = RunRuntimeDispatcher(
        poll_seconds=poll_seconds, idle_seconds=idle_seconds,
        max_active_runs=max_active_runs,
    )
    stop_event = stop_event or threading.Event()
    try:
        while not stop_event.is_set():
            close_old_connections()
            dispatcher.dispatch_once()
            stop_event.wait(poll_seconds)
    finally:
        dispatcher.shutdown()
        close_old_connections()


def run_worker_loop(run_id, *, poll_seconds=0.25, idle_seconds=30, stop_event=None):
    if poll_seconds <= 0 or idle_seconds <= 0:
        raise ValueError("poll_seconds and idle_seconds must be positive")
    worker = RunRuntimeWorker(run_id)
    stop_event = stop_event or threading.Event()
    idle_since = time.monotonic()
    try:
        while not stop_event.is_set():
            close_old_connections()
            if worker.run_once():
                idle_since = time.monotonic()
                continue
            if time.monotonic() - idle_since >= idle_seconds:
                break
            stop_event.wait(poll_seconds)
    finally:
        worker.close()
        close_old_connections()

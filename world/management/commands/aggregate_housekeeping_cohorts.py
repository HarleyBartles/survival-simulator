import json
import math
from collections import Counter, defaultdict

from django.core.management.base import BaseCommand, CommandError

from world.codex import (
    HousekeepingDemandEventName,
    PersonHistoryEventName,
    StaffWorkEventName,
    StaffWorkName,
)
from world.models import Location, Person, Run, StaffTask, WorldEvent
from world.scenario_contract import LIVE_START


SECONDS_PER_DAY = 86_400
GENERATION_SECONDS_AFTER_MIDNIGHT = 21_600
HOUSEKEEPING_CODE = StaffWorkName.GUEST_ROOM_CLEANING.value
HISTORY_EVENT_KINDS = {
    PersonHistoryEventName.INITIALIZED.value,
    PersonHistoryEventName.ARRIVED.value,
}


def _percentile_nearest_rank(values, percentile):
    if not values:
        return None
    ordered = sorted(values)
    return ordered[math.ceil(percentile * len(ordered)) - 1]


def _latency_summary(values):
    ordered = sorted(values)
    if not ordered:
        return {"count": 0, "median": None, "p95": None}
    middle = len(ordered) // 2
    median = (
        ordered[middle]
        if len(ordered) % 2
        else (ordered[middle - 1] + ordered[middle]) / 2
    )
    return {
        "count": len(ordered),
        "median": median,
        "p95": _percentile_nearest_rank(ordered, 0.95),
    }


def _history_is_complete(run, generation_at, events):
    same_tick_use_sequence = max(
        (
            event.sequence
            for event in events
            if event.simulation_time == generation_at
            and event.kind in HISTORY_EVENT_KINDS
            and event.person_id is not None
            and event.person.role == Person.Role.GUEST
            and event.location_id is not None
            and event.location.party_code
        ),
        default=0,
    )
    return (
        run.history_contract_version == 1
        and run.history_coverage_from is not None
        and run.history_coverage_from <= LIVE_START
        and run.history_coverage_through is not None
        and run.history_coverage_through >= generation_at
        and run.history_coverage_through_sequence is not None
        and run.history_coverage_through_sequence >= same_tick_use_sequence
    )


def _event_has_valid_run_relations(event, run_id):
    if event.person_id is not None and event.person.run_id != run_id:
        return False
    if event.location_id is not None and event.location.run_id != run_id:
        return False
    return True


class Command(BaseCommand):
    help = "Emit read-only aggregate housekeeping cohort evidence for one existing Run."

    def add_arguments(self, parser):
        parser.add_argument("run_id", type=int)

    def handle(self, *args, **options):
        try:
            run = Run.objects.get(pk=options["run_id"])
        except Run.DoesNotExist as exc:
            raise CommandError("unknown run_id") from exc

        events = list(
            WorldEvent.objects.filter(run_id=run.pk)
            .select_related("person", "location")
            .order_by("simulation_time", "sequence")
        )
        tasks = list(
            StaffTask.objects.filter(run_id=run.pk)
            .select_related("target", "causal_event")
            .order_by("available_at", "id")
        )
        rooms = list(
            Location.objects.filter(run_id=run.pk).exclude(party_code="").order_by("id")
        )
        guests = list(
            Person.objects.filter(run_id=run.pk, role=Person.Role.GUEST)
            .only("id", "run_id", "role")
            .order_by("id")
        )

        task_by_code = {task.code: task for task in tasks}
        tasks_by_cohort = defaultdict(list)
        for task in tasks:
            if task.template_code == HOUSEKEEPING_CODE:
                tasks_by_cohort[task.available_at].append(task)

        history_events_by_guest = defaultdict(list)
        for event in events:
            if event.kind in HISTORY_EVENT_KINDS and event.person_id is not None:
                history_events_by_guest[event.person_id].append(event)

        generation_events_by_time = defaultdict(list)
        for event in events:
            if (
                event.kind == HousekeepingDemandEventName.GENERATION_DUE.value
                and event.simulation_time % SECONDS_PER_DAY
                == GENERATION_SECONDS_AFTER_MIDNIGHT
            ):
                generation_events_by_time[event.simulation_time].append(event)
        cohorts = []
        unavailable_reasons = set()
        guest_by_id = {guest.pk: guest for guest in guests}
        room_by_id = {room.pk: room for room in rooms}

        for at in sorted(generation_events_by_time):
            generation = generation_events_by_time[at][0]
            reason = (
                "duplicate_generation_event"
                if len(generation_events_by_time[at]) != 1
                else None
            )
            if not _event_has_valid_run_relations(generation, run.pk):
                reason = "cross_run_reference"

            for event in events:
                if (
                    event.kind in HISTORY_EVENT_KINDS
                    and event.person_id is not None
                    and event.simulation_time <= at
                    and event.person_id not in guest_by_id
                ):
                    if event.person.run_id != run.pk:
                        reason = reason or "cross_run_reference"
                if (
                    event.kind in HISTORY_EVENT_KINDS
                    and event.location_id is not None
                    and event.simulation_time <= at
                    and event.location.run_id != run.pk
                ):
                    reason = reason or "cross_run_reference"

            if not _history_is_complete(run, at, events):
                reason = reason or "history_coverage_incomplete"

            eligible_room_ids = set()
            prior_clean_at = {}
            completion_events = [
                event
                for event in events
                if event.kind == StaffWorkEventName.COMPLETED.value
                and event.simulation_time <= at
            ]
            for event in completion_events:
                if event.location_id not in room_by_id:
                    continue
                task_code = event.payload.get("task_id")
                task = task_by_code.get(task_code)
                if (
                    event.payload.get("task_code") != HOUSEKEEPING_CODE
                    and (not task or task.template_code != HOUSEKEEPING_CODE)
                ):
                    continue
                if (
                    not task
                    or task.template_code != HOUSEKEEPING_CODE
                    or task.target_id != event.location_id
                    or task.run_id != run.pk
                ):
                    reason = reason or "completion_evidence_mismatch"
                    continue
                if event.payload.get("task_code") != HOUSEKEEPING_CODE:
                    reason = reason or "completion_evidence_mismatch"
                    continue
                prior_clean_at[event.location_id] = max(
                    prior_clean_at.get(event.location_id, -1), event.simulation_time
                )

            for guest in guests:
                guest_history = history_events_by_guest.get(guest.pk, [])
                if not guest_history:
                    reason = reason or "history_event_missing"
                    continue
                at_or_before = [
                    event for event in guest_history if event.simulation_time <= at
                ]
                if not at_or_before:
                    # A guest first initialized after this boundary was not yet present.
                    continue
                latest = max(
                    at_or_before,
                    key=lambda event: (event.simulation_time, event.sequence),
                )
                if latest.location_id in room_by_id:
                    eligible_room_ids.add(latest.location_id)

            last_clean_tuple = {}
            for event in completion_events:
                if event.location_id not in room_by_id:
                    continue
                task = task_by_code.get(event.payload.get("task_id"))
                if (
                    task
                    and task.template_code == HOUSEKEEPING_CODE
                    and task.target_id == event.location_id
                    and event.payload.get("task_code") == HOUSEKEEPING_CODE
                ):
                    previous = last_clean_tuple.get(event.location_id, (-1, -1))
                    last_clean_tuple[event.location_id] = max(
                        previous, (event.simulation_time, event.sequence)
                    )

            if reason is None:
                for event in events:
                    if (
                        event.simulation_time > at
                        or event.kind not in HISTORY_EVENT_KINDS
                        or event.person_id is None
                        or event.person.role != Person.Role.GUEST
                        or event.location_id not in room_by_id
                    ):
                        continue
                    clean = last_clean_tuple.get(event.location_id)
                    if clean is None or (event.simulation_time, event.sequence) > clean:
                        eligible_room_ids.add(event.location_id)

            cohort_tasks = tasks_by_cohort.get(at, [])
            generated_events = [
                event
                for event in events
                if event.simulation_time == at
                and event.kind == StaffWorkEventName.AVAILABLE.value
                and event.payload.get("task_code") == HOUSEKEEPING_CODE
            ]
            expected_task_rooms = Counter()
            for event in generated_events:
                task_code = event.payload.get("task_id")
                task = task_by_code.get(task_code)
                if (
                    not task
                    or task.template_code != HOUSEKEEPING_CODE
                    or task.available_at != at
                    or task.target_id != event.location_id
                    or task.run_id != run.pk
                    or task.causal_event_id != event.pk
                    or event.payload.get("available_at") != at
                    or not _event_has_valid_run_relations(event, run.pk)
                    or task.target_id not in room_by_id
                ):
                    reason = reason or "task_generation_mismatch"
                    continue
                expected_task_rooms[task.target_id] += 1
            if len(generated_events) != len(cohort_tasks):
                reason = reason or "task_generation_event_count_mismatch"
            task_room_counts = Counter(task.target_id for task in cohort_tasks)
            if any(
                task.template_code != HOUSEKEEPING_CODE
                or task.target_id not in room_by_id
                or task.run_id != run.pk
                for task in cohort_tasks
            ):
                reason = reason or "task_generation_mismatch"
            if reason is None and (
                task_room_counts
                != Counter({room_id: 1 for room_id in eligible_room_ids})
                or expected_task_rooms != task_room_counts
            ):
                if task_room_counts != Counter(
                    {room_id: 1 for room_id in eligible_room_ids}
                ):
                    reason = "task_room_eligibility_mismatch"
                else:
                    reason = "task_event_task_mismatch"

            # Validate completion evidence for every same-Run housekeeping task before using it.
            completion_events_by_task = defaultdict(list)
            for event in events:
                if event.kind != StaffWorkEventName.COMPLETED.value:
                    continue
                code = event.payload.get("task_id")
                task = task_by_code.get(code)
                if task and task.template_code == HOUSEKEEPING_CODE:
                    completion_events_by_task[code].append(event)
                    if (
                        task.run_id != run.pk
                        or task.target_id != event.location_id
                        or event.payload.get("task_code") != HOUSEKEEPING_CODE
                        or task.status != StaffTask.Status.COMPLETE
                        or task.completed_at != event.simulation_time
                        or task.completed_at < task.available_at
                        or not _event_has_valid_run_relations(event, run.pk)
                    ):
                        reason = reason or "completion_evidence_mismatch"
            for task in tasks:
                if task.template_code != HOUSEKEEPING_CODE:
                    continue
                if (
                    task.target.run_id != run.pk
                    or (
                        task.causal_event_id is not None
                        and task.causal_event.run_id != run.pk
                    )
                    or (task.owner_id is not None and task.owner.run_id != run.pk)
                ):
                    reason = reason or "cross_run_reference"
                matching = completion_events_by_task.get(task.code, [])
                if (
                    task.status == StaffTask.Status.COMPLETE
                    and (task.completed_at is None or len(matching) != 1)
                ) or (task.status != StaffTask.Status.COMPLETE and matching):
                    reason = reason or "completion_evidence_mismatch"

            replacement_links = []
            replaced_task_codes = set()
            for event in events:
                if (
                    event.kind != HousekeepingDemandEventName.MISSED.value
                    or event.simulation_time != at
                ):
                    continue
                old_task = task_by_code.get(event.payload.get("task_id"))
                new_task = task_by_code.get(event.payload.get("replacement_task_id"))
                if (
                    not old_task
                    or not new_task
                    or old_task.template_code != HOUSEKEEPING_CODE
                    or new_task.template_code != HOUSEKEEPING_CODE
                    or old_task.run_id != run.pk
                    or new_task.run_id != run.pk
                    or old_task.target_id != new_task.target_id
                    or old_task.status != StaffTask.Status.EXPIRED
                    or new_task.available_at != at
                    or event.location_id != old_task.target_id
                    or old_task.code in replaced_task_codes
                    or not _event_has_valid_run_relations(event, run.pk)
                ):
                    reason = reason or "replacement_evidence_mismatch"
                else:
                    replacement_links.append(event)
                    replaced_task_codes.add(old_task.code)

            task_status_counts = Counter(task.status.upper() for task in cohort_tasks)
            completed_tasks = [
                task
                for task in cohort_tasks
                if task.status == StaffTask.Status.COMPLETE
            ]
            latencies = [
                task.completed_at - at
                for task in completed_tasks
                if task.completed_at is not None
            ]
            overdue_count = sum(
                1
                for room_id in eligible_room_ids
                if room_id not in prior_clean_at
                or prior_clean_at[room_id] < at - SECONDS_PER_DAY
            )

            if reason is None:
                room_count = len(eligible_room_ids)
                completion_fraction = (
                    (len(completed_tasks) / room_count) if room_count else None
                )
                fraction_reason = "no_obligations" if room_count == 0 else None
                integrity = "valid"
                integrity_reason = None
            else:
                room_count = None
                completion_fraction = None
                fraction_reason = "integrity_unavailable"
                integrity = "unavailable"
                integrity_reason = reason
                unavailable_reasons.add(reason)

            latency_summary = (
                _latency_summary(latencies)
                if reason is None
                else {"count": None, "median": None, "p95": None}
            )

            cohorts.append(
                {
                    "generation_at": at,
                    "eligible_room_count": room_count,
                    "generated_task_count": len(cohort_tasks),
                    "overdue_count": overdue_count if reason is None else None,
                    "task_status_counts": dict(sorted(task_status_counts.items())),
                    "completed_count": len(completed_tasks) if reason is None else None,
                    "completion_fraction": completion_fraction,
                    "completion_fraction_reason": fraction_reason,
                    "completion_latency_seconds": latency_summary,
                    "replacement_link_count": len(replacement_links),
                    "integrity": integrity,
                    "integrity_reason": integrity_reason,
                }
            )

        result = {
            "schema_version": 1,
            "run_id": run.pk,
            "status": "unavailable" if unavailable_reasons else "complete",
            "unavailable_reasons": sorted(unavailable_reasons),
            "observed_cohorts": cohorts,
            "excluded_measures": {
                "meals": "not_included",
                "reception": "not_included",
                "on_duty_idle": "unavailable",
            },
        }
        self.stdout.write(json.dumps(result, sort_keys=True, allow_nan=False))
        if unavailable_reasons:
            reasons = ", ".join(sorted(unavailable_reasons))
            raise CommandError(
                f"one or more housekeeping cohorts could not be reconciled: {reasons}"
            )

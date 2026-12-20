"""Capture bounded, opt-in longitudinal performance evidence for a disposable run."""

from collections import Counter
import atexit
import ctypes
from ctypes import wintypes
import hashlib
import json
from pathlib import Path
import platform
import re
import statistics
import subprocess
import time
import tracemalloc
from types import SimpleNamespace
from uuid import uuid4

from django.apps import apps
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.db.migrations.recorder import MigrationRecorder
from django.db.models import F, Sum, TextField
from django.db.models.functions import Cast, Length
from django.test import Client

from world.capacity_study import CAPACITY_STUDY_SCENARIO, validate_capacity_study_roster
from world.decision import DecisionError, JevProvider
from world.codex import (DEFAULT_MEAL_PREPARATION_SECONDS, DEFAULT_MEAL_SLOT_CAPACITY,
                         STAFF_SCHEDULE_DEFINITIONS, STAFF_SHIFT_DEFINITIONS)
from world.models import Boundary, DecisionRequest, Run, WorldEvent
from world.run_runtime_worker import RunRuntimeWorker
from world.run_runtime_commands import acquire_run_lease, release_run_lease, renew_run_lease
from world.restaurant_tables import restaurant_table_definitions
from world.people.roster_validation import StaffRosterValidationRequest
from world.run_schedule import resolve_run_schedule
from world.scenario import (MAX_SUPPORTED_PERSON_COUNT, MINIMUM_PERSON_COUNT,
                            SCENARIO_NAMES, STORM_HOTEL_SCENARIO,
                            staff_roster_for_scenario, validate_scenario_population)
from world.scenario_contract import (MEAL_PREPARATION_DURATION_OPTIONS_SECONDS,
                                     MEAL_SLOT_CAPACITY_VALUES,
                                     LIVE_START)


SCRIPTED_WALL_CAP_SECONDS = 28_800
JEV_WALL_CAP_SECONDS = 900
JEV_SIMULATION_CAP_SECONDS = 900
JEV_CHOICE_CAP = 60


class QueryRecorder:
    """Count and time SQL without retaining query text or parameters."""

    def __init__(self):
        self.count = 0
        self.reads = 0
        self.writes = 0
        self.elapsed_seconds = 0.0
        self.slowest_queries = []

    def __call__(self, execute, sql, params, many, context):
        operation = sql.lstrip().split(None, 1)[0].upper() if sql.strip() else "OTHER"
        started = time.perf_counter()
        try:
            return execute(sql, params, many, context)
        finally:
            self.count += 1
            query_duration = time.perf_counter() - started
            self.elapsed_seconds += query_duration
            normalized = re.sub(r"'(?:''|[^'])*'", "?", sql)
            normalized = re.sub(r"\b\d+\b", "?", normalized)
            normalized = re.sub(r"\s+", " ", normalized).strip().lower()
            tables = sorted(set(re.findall(
                r"\b(?:from|join|update|into)\s+[`\"]?([a-z_][a-z0-9_$]*)",
                sql, flags=re.IGNORECASE,
            )))
            self.slowest_queries.append({
                "operation": operation, "duration_seconds": query_duration,
                "fingerprint": hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:12],
                "tables": tables,
            })
            self.slowest_queries.sort(key=lambda item: item["duration_seconds"], reverse=True)
            del self.slowest_queries[5:]
            if operation in {"INSERT", "UPDATE", "DELETE", "REPLACE"}:
                self.writes += 1
            else:
                self.reads += 1


def _memory_reading():
    if platform.system() == "Windows":
        class ProcessMemoryCounters(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        counters = ProcessMemoryCounters()
        counters.cb = ctypes.sizeof(counters)
        psapi = ctypes.WinDLL("Psapi.dll")
        kernel32 = ctypes.WinDLL("kernel32.dll")
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        psapi.GetProcessMemoryInfo.argtypes = [
            wintypes.HANDLE, ctypes.POINTER(ProcessMemoryCounters), wintypes.DWORD,
        ]
        psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
        process = kernel32.GetCurrentProcess()
        result = psapi.GetProcessMemoryInfo(process, ctypes.byref(counters), counters.cb)
        if result:
            return {"metric": "process_working_set_bytes", "value": counters.WorkingSetSize,
                    "peak_value": counters.PeakWorkingSetSize}
    if not tracemalloc.is_tracing():
        tracemalloc.start()
    current, peak = tracemalloc.get_traced_memory()
    return {"metric": "python_traced_allocations_bytes", "value": current,
            "peak_value": peak}


def _run_lookup_path(model, run_model, visited=None):
    if model is run_model:
        return ""
    visited = set(visited or ())
    if model in visited:
        return None
    visited.add(model)
    for field in model._meta.concrete_fields:
        related_model = getattr(field, "related_model", None)
        if not field.is_relation or related_model is None:
            continue
        if related_model is run_model:
            return field.name
        nested = _run_lookup_path(related_model, run_model, visited)
        if nested is not None:
            return f"{field.name}__{nested}"
    return None


def _history_size(run):
    """Measure run-owned rows and JSON payload bytes outside timed API requests."""
    counts = {}
    payload_bytes = {}
    run_model = Run
    for model in apps.get_app_config("world").get_models():
        path = _run_lookup_path(model, run_model)
        if path is None:
            continue
        filters = {f"{path}__pk" if path else "pk": run.pk}
        queryset = model.objects.filter(**filters)
        counts[model._meta.label_lower] = queryset.count()
        json_fields = [field for field in model._meta.concrete_fields
                       if field.get_internal_type() == "JSONField"]
        if json_fields:
            totals = queryset.aggregate(**{
                f"field_{index}": Sum(Length(Cast(F(field.name), output_field=TextField())))
                for index, field in enumerate(json_fields)
            })
            payload_bytes[model._meta.label_lower] = sum(value or 0 for value in totals.values())
    return {"rows_by_model": counts, "json_payload_bytes_by_model": payload_bytes,
            "total_rows": sum(counts.values()), "total_json_payload_bytes": sum(payload_bytes.values())}


def _semantic_output_document(run):
    """Return durable semantic output with database-generated identities normalized."""
    from world.services import _snapshot

    activities = list(run.activities.select_related("person").order_by("created_sequence", "id"))
    activity_ids = {
        str(item.pk): f"{item.person.code}:{item.created_sequence}:{item.activity_code}"
        for item in activities
    }
    person_ids = {str(item.pk): item.code for item in run.people.all()}
    decision_ids = {
        str(item.pk): f"{item.boundary.sequence}:{item.person.code}"
        for item in DecisionRequest.objects.filter(boundary__run=run)
        .select_related("boundary", "person")
    }

    def normalize(value, key=""):
        lowered = key.lower()
        if isinstance(value, dict):
            return {name: normalize(item, name) for name, item in sorted(value.items())
                    if name not in {"request_id", "run_id"}}
        if isinstance(value, list):
            return [normalize(item, key) for item in value]
        if "activity" in lowered and lowered.endswith("id"):
            return activity_ids.get(str(value), value)
        if "decision" in lowered and lowered.endswith("id"):
            return decision_ids.get(str(value), value)
        if lowered == "subject_id":
            return activity_ids.get(str(value), person_ids.get(str(value), value))
        if lowered.endswith("person_id"):
            return person_ids.get(str(value), value)
        return value

    snapshot = _snapshot(run)
    for item in snapshot["activities"]:
        item["id"] = activity_ids.get(str(item["id"]), item["id"])
    normalized_snapshot = normalize(snapshot)
    event_rows = []
    for event in run.events.select_related("person", "location", "causal_decision").order_by("sequence"):
        event_rows.append({
            "sequence": event.sequence, "time": event.simulation_time, "kind": event.kind,
            "person": event.person.code if event.person_id else None,
            "activity": activity_ids.get(str(event.activity_pk), event.activity_pk)
            if event.activity_pk is not None else None,
            "actors": event.actors,
            "location": event.location.code if event.location_id else None,
            "causal_event_sequence": event.causal_event_sequence,
            "causal_decision": (decision_ids.get(str(event.causal_decision_id),
                                                   event.causal_decision_id)
                                if event.causal_decision_id else None),
            "payload": normalize(event.payload),
        })
    boundaries = []
    for boundary in run.boundaries.order_by("sequence"):
        boundaries.append({
            "sequence": boundary.sequence, "time": boundary.simulation_time,
            "status": boundary.status, "base_revision": boundary.base_revision,
            "decisions": [{
                "person": item.person.code, "status": item.status,
                "reasons": normalize(item.reasons), "packet": normalize({
                    key: value for key, value in item.packet.items()
                    if key not in {"request_id", "run_id"}
                }), "answer": normalize(item.answer),
            } for item in boundary.decisions.select_related("person").order_by("person__code")],
        })
    payload = {
        "scenario": run.scenario, "seed": run.seed, "status": run.status,
        "revision": run.revision, "simulation_time": run.simulation_time,
        "snapshot": normalized_snapshot, "events": event_rows, "boundaries": boundaries,
    }
    return payload


def _semantic_output_sha256(run):
    payload = _semantic_output_document(run)
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _semantic_output_json(payload):
    """Serialize the full canonical output for private exact-difference diagnosis."""
    return json.dumps(payload, indent=2, sort_keys=True, default=str) + "\n"


def _window_for(elapsed_seconds):
    windows = ((900, "00:00-00:15"), (1_800, "00:15-00:30"),
               (3_600, "00:30-01:00"), (7_200, "01:00-02:00"),
               (14_400, "02:00-04:00"))
    for end, name in windows:
        if elapsed_seconds < end:
            return name
    hour_start = int(elapsed_seconds // 3_600)
    return f"{hour_start:02}:00-{hour_start + 1:02}:00"


def _window_duration_seconds(label):
    start, end = _window_bounds(label)
    return end - start


def _window_bounds(label):
    start, end = label.split("-")
    start_hours, start_minutes = (int(item) for item in start.split(":"))
    end_hours, end_minutes = (int(item) for item in end.split(":"))
    return (start_hours * 3_600 + start_minutes * 60,
            end_hours * 3_600 + end_minutes * 60)


def _split_elapsed_interval(start_seconds, end_seconds):
    """Split logical-time advancement at reporting window edges."""
    segments = []
    cursor = start_seconds
    while cursor < end_seconds:
        window = _window_for(cursor)
        _, window_end = _window_bounds(window)
        segment_end = min(end_seconds, window_end)
        if segment_end <= cursor:
            raise ValueError("profiling window did not advance logical time")
        segments.append((window, segment_end - cursor))
        cursor = segment_end
    return segments


def _new_window_sample():
    return {
        "wall_seconds": 0.0, "harness_wall_seconds": 0.0, "api_calls": 0,
        "engine_seconds": 0.0, "cpu_seconds": 0.0, "sql_seconds": 0.0,
        "sql_queries": 0, "sql_writes": 0,
        "simulation_gaps": [], "boundary_gaps": [], "simulation_seconds_advanced": 0,
        "boundaries": 0, "same_time_boundaries": 0, "decisions": 0,
        "provider_attempt_seconds": [], "history": None, "memory": None,
        "request_metrics": [], "diagnostic_seconds": 0.0,
    }


def _decision_observations(run, boundary_sequence):
    boundary = Boundary.objects.filter(run=run, sequence=boundary_sequence).first()
    if boundary is None:
        return []
    observations = []
    for decision in boundary.decisions.select_related("person").order_by("id"):
        packet = decision.packet
        person = packet.get("person", {})
        profile = person.get("staff_profile") or {}
        option_id = (decision.answer or {}).get("option_id")
        options = packet.get("options", [])
        selected = next((item for item in options if item.get("id") == option_id), None)
        observations.append({
            "decision_id": decision.pk,
            "person_code": decision.person.code,
            "role": person.get("role"),
            "job_code": profile.get("job_code"),
            "intention": person.get("intention"),
            "needs": person.get("needs", {}),
            "reasons": decision.reasons,
            "eligible_option_count": len(options),
            "eligible_options": [{"id": item.get("id"), "label": item.get("label"),
                                  "intention": item.get("intention"),
                                  "activity": item.get("activity_code") or item.get("activity")}
                                 for item in options],
            "decision_status": decision.status,
            "selected_option_id": option_id,
            "selected_option_label": selected.get("label") if selected else None,
            "provider": (decision.provider_evidence or {}).get("provider"),
            "attempt_count": decision.attempt_count,
            "provider_usage": (decision.provider_evidence or {}).get("usage"),
        })
    return observations


def _event_counts(run, after_sequence):
    kinds = {}
    latest_sequence = after_sequence
    for sequence, kind in WorldEvent.objects.filter(
            run=run, sequence__gt=after_sequence).order_by("sequence").values_list("sequence", "kind"):
        latest_sequence = max(latest_sequence, sequence)
        kinds[kind] = kinds.get(kind, 0) + 1
    return kinds, latest_sequence


def _code_revision():
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=settings.BASE_DIR,
                              check=True, capture_output=True, text=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def _worktree_dirty():
    try:
        result = subprocess.run(["git", "status", "--porcelain"], cwd=settings.BASE_DIR,
                                check=True, capture_output=True, text=True)
        return bool(result.stdout.strip())
    except (OSError, subprocess.CalledProcessError):
        return None


def _canonical_json_bytes(document):
    return json.dumps(
        document, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":"),
    ).encode("utf-8")


def _receipt(document):
    return {"data": document, "sha256": hashlib.sha256(_canonical_json_bytes(document)).hexdigest()}


def _source_provenance_receipt():
    """Capture a clean whole-tree identity without recording machine paths."""
    root = Path(settings.BASE_DIR).resolve()
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "--verify", "HEAD"], cwd=root, check=True,
            capture_output=True, text=True,
        ).stdout.strip()
        tree = subprocess.run(
            ["git", "rev-parse", "--verify", "HEAD^{tree}"], cwd=root, check=True,
            capture_output=True, text=True,
        ).stdout.strip()
        status = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=all", "--ignore-submodules=none"],
            cwd=root, check=True, capture_output=True, text=True,
        ).stdout
        profiler_digest = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    except (OSError, subprocess.CalledProcessError) as error:
        raise CommandError("capacity-study source provenance could not be verified") from error
    if not commit or not tree:
        raise CommandError("capacity-study source provenance could not be verified")
    if status.strip():
        raise CommandError("capacity-study source worktree is dirty; refusing Run creation")
    document = {
        "commit": commit,
        "tree": tree,
        "worktree_clean": True,
        "profiler_sha256": profiler_digest,
    }
    return _receipt(document)


def _applied_migration_provenance_receipt():
    """Capture consistent Django migration recorder state, not physical DDL."""
    try:
        executor = MigrationExecutor(connection)
        executor.loader.check_consistent_history(connection)
        applied = sorted([
            {"app_label": app_label, "name": name}
            for app_label, name in MigrationRecorder(connection).applied_migrations()
        ], key=lambda item: (item["app_label"], item["name"]))
        pending = sorted(
            f"{migration.app_label}.{migration.name}"
            for migration, backwards in executor.migration_plan(
                executor.loader.graph.leaf_nodes(),
            ) if not backwards
        )
        alias = connection.alias
        vendor = connection.vendor
    except Exception as error:  # Fail closed for loader, recorder, and backend failures.
        raise CommandError("capacity-study applied-migration provenance could not be verified") from error
    if pending:
        raise CommandError("capacity-study has pending Django migrations; refusing Run creation")
    return _receipt({
        "database_alias": alias,
        "database_vendor": vendor,
        "history_consistent": True,
        "applied_migrations": applied,
        "pending_migrations": [],
    })


def _capacity_study_config_projection(selection, seed, provider):
    expected = selection["capacity_study"]
    return {
        "scenario": CAPACITY_STUDY_SCENARIO,
        "guest_count": expected["guest_count"],
        "person_count": selection["person_count"],
        "staff_count": selection["staff_count"],
        "seed": seed,
        "configured_provider": provider,
        "staff_schedule_counts": expected["staff_schedule_counts"],
        "staff_reporting_counts": expected["staff_reporting_counts"],
        "resolved_schedule": expected["resolved_schedule"],
        "sandbox_settings": expected["sandbox_settings"],
    }


def _run_binding_projection(run_id, persisted_observation, seed, provider):
    return {
        "run_id": run_id,
        "scenario": persisted_observation["scenario"],
        "guest_count": persisted_observation["guest_count"],
        "person_count": persisted_observation["person_count"],
        "staff_count": persisted_observation["staff_count"],
        "seed": seed,
        "configured_provider": provider,
        "staff_schedule_counts": persisted_observation["staff_schedule_counts"],
        "staff_reporting_counts": persisted_observation["staff_reporting_counts"],
        "resolved_schedule": persisted_observation["resolved_schedule"],
        "sandbox_settings": persisted_observation["sandbox_settings"],
    }


def _write_envelope_record(path, record_type, **fields):
    document = {"schema_version": 1, "record_type": record_type, **fields}
    digest = hashlib.sha256(_canonical_json_bytes(document)).hexdigest()
    document["record_sha256"] = digest
    try:
        with path.open("xb") as output:
            output.write(_canonical_json_bytes(document) + b"\n")
    except FileExistsError as error:
        raise CommandError(f"refusing to overwrite existing provenance record: {record_type}") from error
    except OSError as error:
        raise CommandError(f"could not write provenance record: {record_type}") from error
    return digest


class Command(BaseCommand):
    help = "Profile one bounded disposable scripted or Jev simulation run."

    def add_arguments(self, parser):
        parser.add_argument("--person-count", type=int)
        parser.add_argument("--scenario")
        parser.add_argument(
            "--capacity-study-config", type=Path,
            help="JSON file with the explicit capacity-study guest, typed roster, schedule and Sandbox settings.",
        )
        parser.add_argument("--validate-only", action="store_true")
        parser.add_argument("--provider", choices=("scripted", "jev"))
        parser.add_argument("--runtime-mode", choices=("rebuild", "warm"), default="warm",
                            help="Use the one-shot rebuild service path or the Run-owned worker.")
        parser.add_argument("--seed", type=int)
        parser.add_argument("--meal-slot-capacity", type=int, choices=MEAL_SLOT_CAPACITY_VALUES,
                            default=None)
        parser.add_argument("--meal-preparation-seconds", type=int,
                            choices=MEAL_PREPARATION_DURATION_OPTIONS_SECONDS,
                            default=None)
        parser.add_argument("--max-simulation-seconds", type=int)
        parser.add_argument("--fixed-endpoint", action="store_true",
                            help="Set the Run observation end to the requested simulation horizon.")
        parser.add_argument("--wall-seconds", type=int)
        parser.add_argument("--output-dir", type=Path)
        parser.add_argument("--include-semantic-output", action="store_true",
                            help=("Write the full canonical snapshot, events and decisions to "
                                  "the output directory for exact parity diagnosis. It may "
                                  "contain private decision data."))
        parser.add_argument("--max-choice-requests", type=int, default=JEV_CHOICE_CAP)
        parser.add_argument("--trace-sql", action="store_true",
                            help="Count and time SQL per API call; adds wrapper overhead.")

    def handle(self, *args, **options):
        person_count = options.get("person_count")
        requested_scenario = options.get("scenario")
        if options["validate_only"] and not requested_scenario:
            raise CommandError("--validate-only requires an explicit --scenario")
        scenario = (STORM_HOTEL_SCENARIO if requested_scenario is None
                    else requested_scenario)
        client = Client(HTTP_HOST="127.0.0.1")
        capacity_config_path = options.get("capacity_study_config")
        if scenario == CAPACITY_STUDY_SCENARIO:
            if person_count is not None:
                raise CommandError("--person-count is not accepted for capacity_study")
            if capacity_config_path is None:
                raise CommandError("capacity_study requires --capacity-study-config")
            if (options["meal_slot_capacity"] is not None
                    or options["meal_preparation_seconds"] is not None):
                raise CommandError(
                    "capacity-study Sandbox settings must come from --capacity-study-config"
                )
            capacity_config = self._read_capacity_study_config(capacity_config_path)
            selection, scenario_config_metrics = self._resolve_capacity_study_selection(
                client, capacity_config, trace_sql=options["trace_sql"],
            )
            person_count = selection["person_count"]
        else:
            if capacity_config_path is not None:
                raise CommandError("--capacity-study-config is supported only for capacity_study")
            if person_count is None:
                raise CommandError("ordinary profiler scenarios require --person-count")
            if options["meal_slot_capacity"] is None:
                options["meal_slot_capacity"] = DEFAULT_MEAL_SLOT_CAPACITY
            if options["meal_preparation_seconds"] is None:
                options["meal_preparation_seconds"] = DEFAULT_MEAL_PREPARATION_SECONDS
            selection, scenario_config_metrics = self._resolve_scenario_selection(
                client, scenario, person_count, trace_sql=options["trace_sql"],
            )
        if options["validate_only"]:
            self.stdout.write(json.dumps(selection, sort_keys=True))
            return

        provider = options["provider"]
        seed = options["seed"]
        sim_limit = options["max_simulation_seconds"]
        wall_limit = options["wall_seconds"]
        choice_limit = options["max_choice_requests"]
        if provider is None:
            raise CommandError("profile mode requires --provider")
        if seed is None:
            raise CommandError("profile mode requires --seed")
        if sim_limit is None:
            raise CommandError("profile mode requires --max-simulation-seconds")
        if wall_limit is None:
            raise CommandError("profile mode requires --wall-seconds")
        if options["output_dir"] is None:
            raise CommandError("profile mode requires --output-dir")
        if not MINIMUM_PERSON_COUNT <= person_count <= MAX_SUPPORTED_PERSON_COUNT:
            raise CommandError(
                f"person count must be between {MINIMUM_PERSON_COUNT} and {MAX_SUPPORTED_PERSON_COUNT}"
            )
        if not 0 <= seed < 2**31:
            raise CommandError("seed must be between 0 and 2147483647")
        if sim_limit <= 0 or wall_limit <= 0:
            raise CommandError("simulation and wall-time limits must be positive")
        if choice_limit <= 0:
            raise CommandError("choice request limit must be positive")
        if provider == "jev":
            if person_count > 12 or sim_limit > JEV_SIMULATION_CAP_SECONDS:
                raise CommandError("Jev profiling is limited to 12 people and 900 simulated seconds")
            if wall_limit > JEV_WALL_CAP_SECONDS or choice_limit > JEV_CHOICE_CAP:
                raise CommandError("Jev profiling is limited to 900 wall seconds and 60 choices")
            try:
                configured_provider = JevProvider()
                provider_timeout_seconds = configured_provider.timeout
            except DecisionError as error:
                raise CommandError(f"Jev is not configured: {error.code}") from error
        elif wall_limit > SCRIPTED_WALL_CAP_SECONDS:
            raise CommandError("scripted profiling is limited to 28800 wall seconds")
        else:
            provider_timeout_seconds = None

        code_revision = _code_revision()
        worktree_dirty = _worktree_dirty()
        profiler_sha256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
        started = time.monotonic()
        deadline = started + wall_limit

        output_dir = options["output_dir"].resolve()
        if scenario == CAPACITY_STUDY_SCENARIO:
            checkout_root = Path(settings.BASE_DIR).resolve()
            try:
                output_dir.relative_to(checkout_root)
            except ValueError:
                pass
            else:
                raise CommandError(
                    "capacity-study output-dir must be outside the source checkout"
                )
        output_dir.mkdir(parents=True, exist_ok=True)
        if not output_dir.is_dir():
            raise CommandError("output-dir must be a directory")
        if any(output_dir.iterdir()):
            raise CommandError("output-dir must be empty so existing evidence cannot be overwritten")

        envelope_dir = None
        intent_digest = None
        if scenario == CAPACITY_STUDY_SCENARIO:
            source_receipt = _source_provenance_receipt()
            migration_receipt = _applied_migration_provenance_receipt()
            envelope_dir = output_dir / "provenance-envelope"
            try:
                envelope_dir.mkdir()
            except FileExistsError as error:
                raise CommandError("provenance envelope already exists; choose a new output directory") from error
            except OSError as error:
                raise CommandError("provenance envelope could not be created") from error
            config_projection = _capacity_study_config_projection(selection, seed, provider)
            intent_digest = _write_envelope_record(
                envelope_dir / "intent.json",
                "intent",
                config_projection=config_projection,
                config_sha256=hashlib.sha256(_canonical_json_bytes(config_projection)).hexdigest(),
                source_receipt=source_receipt,
                applied_migration_receipt=migration_receipt,
            )

        create_data = ({"provider": provider, "seed": seed, **selection["create_data"]}
                       if scenario == CAPACITY_STUDY_SCENARIO else {
                           "provider": provider, "person_count": person_count, "seed": seed,
                           "scenario": scenario,
                           "meal_slot_capacity": options["meal_slot_capacity"],
                           "meal_preparation_seconds": options["meal_preparation_seconds"],
                       })
        if options["fixed_endpoint"]:
            create_data["observation_end_seconds"] = LIVE_START + sim_limit
        create, create_metrics = self._request(
            client, "post", "/api/runs/",
            data=create_data,
            trace_sql=options["trace_sql"],
        )
        if create.status_code != 201:
            if scenario == CAPACITY_STUDY_SCENARIO:
                raise CommandError(
                    "capacity-study create result is unverified; intent retained and no automatic retry was attempted"
                )
            raise CommandError(f"run creation failed with HTTP {create.status_code}")
        created_payload = create.json()
        if not isinstance(created_payload, dict):
            if scenario == CAPACITY_STUDY_SCENARIO:
                raise CommandError(
                    "capacity-study create response is invalid; intent retained and no automatic retry was attempted"
                )
            raise CommandError("run creation response is invalid")
        run_id = created_payload.get("id")
        if run_id is None:
            if scenario == CAPACITY_STUDY_SCENARIO:
                raise CommandError(
                    "capacity-study create response omitted the Run ID; intent retained and no automatic retry was attempted"
                )
            raise CommandError("run creation response omitted the run ID")
        if scenario == CAPACITY_STUDY_SCENARIO:
            self._verify_capacity_study_observation(
                run_id, created_payload, selection, seed, provider, "run creation response",
            )
        else:
            self._verify_scenario_observation(
                run_id, created_payload, selection, "run creation response",
            )
        start_simulation_time = created_payload.get("simulation_time")
        if type(start_simulation_time) is not int:
            raise CommandError(
                f"run {run_id} was created but its scenario configuration could not be verified; "
                "no profiling was attempted"
            )
        requested_observation_end = (LIVE_START + sim_limit if options["fixed_endpoint"] else None)
        if (options["fixed_endpoint"]
                and (start_simulation_time != LIVE_START
                     or created_payload.get("observation_end_seconds") != requested_observation_end)):
            raise CommandError(
                f"run {run_id} did not retain the requested fixed observation endpoint; "
                "no profiling was attempted"
            )
        data_path = output_dir / f"profile-{run_id}.jsonl"
        summary_path = output_dir / f"summary-{run_id}.json"
        semantic_output_path = output_dir / f"semantic-output-{run_id}.json"
        if (data_path.exists() or summary_path.exists()
                or (options["include_semantic_output"] and semantic_output_path.exists())):
            raise CommandError("profile output already exists; choose a new output directory")

        initial_detail, detail_metrics = self._request(
            client, "get", f"/api/runs/{run_id}/", trace_sql=options["trace_sql"],
        )
        if initial_detail.status_code != 200:
            raise CommandError(
                f"run {run_id} was created but could not be verified through the API; "
                "no profiling was attempted"
            )
        detail = initial_detail.json()
        if scenario == CAPACITY_STUDY_SCENARIO:
            detail_observation = self._verify_capacity_study_observation(
                run_id, detail, selection, seed, provider, "initial persisted run detail",
            )
        else:
            detail_observation = self._verify_scenario_observation(
                run_id, detail, selection, "initial persisted run detail",
            )
        if detail.get("simulation_time") != start_simulation_time:
            raise CommandError(
                f"run {run_id} was created but its initial time changed before verification; "
                "no profiling was attempted"
            )
        run = Run.objects.get(pk=run_id)
        rebuild_owner_id = None
        rebuild_fencing_generation = None
        cleanup_rebuild_owner = None
        if options["runtime_mode"] == "rebuild":
            rebuild_owner_id = uuid4()
            rebuild_fencing_generation = acquire_run_lease(
                run_id, rebuild_owner_id, lease_seconds=max(120, int(wall_limit) + 120),
            )

            def cleanup_owner():
                release_run_lease(run_id, rebuild_owner_id, rebuild_fencing_generation)

            cleanup_rebuild_owner = cleanup_owner
            atexit.register(cleanup_rebuild_owner)
        worker = None
        cleanup_worker = None

        def ensure_worker():
            nonlocal worker, cleanup_worker
            if worker is None:
                worker = RunRuntimeWorker(run_id)
                cleanup_worker = worker.close
                atexit.register(cleanup_worker)
            return worker
        persisted_observation = detail_observation
        if scenario == CAPACITY_STUDY_SCENARIO:
            persisted_observation = self._verify_capacity_study_run(
                run_id, run, selection, seed, provider,
            )
            try:
                _write_envelope_record(
                    envelope_dir / "run-binding.json",
                    "run-binding",
                    intent_sha256=intent_digest,
                    run_projection=_run_binding_projection(
                        run_id, persisted_observation, seed, provider,
                    ),
                    verification_status="verified",
                    checks={
                        "create_response": "verified",
                        "initial_run_detail": "verified",
                        "persisted_run_orm": "verified",
                    },
                )
            except CommandError as error:
                raise CommandError(
                    f"run {run_id} was verified but its provenance binding could not be written; "
                    "no profiling was attempted"
                ) from error
        last_event_sequence = 0
        rows = []
        request_calls = [scenario_config_metrics, create_metrics, detail_metrics]
        choices = 0
        pulse_number = 0
        terminal_reason = "limit_reached"
        window_samples = {}
        provider_attempts = []
        seen_decision_status = {}
        completed_decision_ids = set()
        last_history_window = None
        last_history = None
        previous_elapsed_wall = 0.0

        while time.monotonic() < deadline:
            if detail["simulation_time"] - start_simulation_time >= sim_limit:
                terminal_reason = "simulation_limit"
                break
            pending = detail.get("pending_decisions", [])
            outstanding = [item for item in pending if item["status"] in ("pending", "failed")
                           or (item["status"] == "claimed" and item.get("claim_is_stale"))]
            all_answered = bool(pending) and all(item["status"] == "answered" for item in pending)
            fresh_claimed = any(item["status"] == "claimed" and not item.get("claim_is_stale")
                                for item in pending)
            if fresh_claimed:
                terminal_reason = "fresh_claim_requires_external_owner"
                break
            action = "resolve" if outstanding or all_answered else "advance"
            if rebuild_owner_id is not None:
                renew_run_lease(
                    run_id, rebuild_owner_id, rebuild_fencing_generation,
                    lease_seconds=max(120, int(wall_limit) + 120),
                )
            if action == "resolve" and provider == "jev":
                new_choices = len(outstanding)
                if choices + new_choices > choice_limit:
                    terminal_reason = "choice_limit"
                    break
                choices += new_choices
            provider_attempts.clear()
            before_time = detail["simulation_time"]
            before_boundary = (detail.get("latest_boundary") or {}).get("sequence", 0)
            request_started = time.perf_counter()
            cpu_started = time.process_time()
            if options["runtime_mode"] == "rebuild":
                from world import services

                recorder = QueryRecorder()
                engine_timings = []
                sql_context = (connection.execute_wrapper(recorder)
                               if options["trace_sql"] else _null_context())
                engine_context = (_engine_measurement(engine_timings)
                                  if action == "advance" else _null_context())
                provider_context = (
                    _provider_transport_wrapper(provider_attempts, deadline)
                    if action == "resolve" else _null_context()
                )
                with sql_context:
                    with engine_context:
                        with provider_context:
                            result = (services.resolve_decisions(
                                run, runtime_owner_id=rebuild_owner_id,
                                fencing_generation=rebuild_fencing_generation,
                            ) if action == "resolve" else services.advance_run(
                                run, owner_id=rebuild_owner_id,
                                fencing_generation=rebuild_fencing_generation,
                            ))
                action_metrics = {
                    "method": "SERVICE", "path": f"/api/runs/{run_id}/{action}/",
                    "status_code": 200, "wall_seconds": time.perf_counter() - request_started,
                    "response_bytes": 0, "engine_seconds": sum(engine_timings),
                }
                if options["trace_sql"]:
                    action_metrics.update({"sql_seconds": recorder.elapsed_seconds,
                                           "sql_queries": recorder.count,
                                           "sql_reads": recorder.reads,
                                           "sql_writes": recorder.writes,
                                           "slowest_queries": recorder.slowest_queries})
                response = SimpleNamespace(status_code=200, json=lambda: result)
            elif action == "resolve":
                response, action_metrics = self._request(
                    client, "post", f"/api/runs/{run_id}/resolve/",
                    data={}, trace_sql=options["trace_sql"],
                    provider_attempts=provider_attempts, provider_deadline=deadline,
                )
            else:
                response, action_metrics = self._request(
                    client, "post", f"/api/runs/{run_id}/advance/", data={},
                    trace_sql=options["trace_sql"],
                )
            action_metrics["action_wall_seconds"] = time.perf_counter() - request_started
            action_metrics["cpu_seconds"] = time.process_time() - cpu_started
            request_calls.append(action_metrics)
            pulse_number += 1
            if response.status_code not in (200, 202):
                rows.append({"record_type": "api_error", "action": action,
                             "status_code": response.status_code})
                terminal_reason = "api_error"
                break
            command_payload = response.json()
            if response.status_code == 202:
                worker = ensure_worker()
                command_id = command_payload.get("command_id")
                worker_recorder = QueryRecorder()
                worker_engine_timings = []
                worker_started = time.perf_counter()
                worker_context = (connection.execute_wrapper(worker_recorder)
                                  if options["trace_sql"] else _null_context())
                worker_engine_context = (_engine_measurement(worker_engine_timings)
                                         if action == "advance" else _null_context())
                worker_provider_context = (
                    _provider_transport_wrapper(provider_attempts, deadline)
                    if action == "resolve" else _null_context()
                )
                with worker_context:
                    with worker_engine_context:
                        with worker_provider_context:
                            processed = worker.run_once()
                    command_response = client.get(
                        f"/api/runs/{run_id}/commands/{command_id}/",
                    )
                worker_wall_seconds = time.perf_counter() - worker_started
                action_metrics["worker_wall_seconds"] = worker_wall_seconds
                action_metrics["wall_seconds"] += worker_wall_seconds
                action_metrics["action_wall_seconds"] += worker_wall_seconds
                action_metrics["engine_seconds"] = sum(worker_engine_timings)
                if options["trace_sql"]:
                    action_metrics["sql_seconds"] = (
                        action_metrics.get("sql_seconds", 0.0) + worker_recorder.elapsed_seconds
                    )
                    action_metrics["sql_queries"] = (
                        action_metrics.get("sql_queries", 0) + worker_recorder.count
                    )
                    action_metrics["sql_writes"] = (
                        action_metrics.get("sql_writes", 0) + worker_recorder.writes
                    )
                if not processed or command_response.status_code != 200:
                    rows.append({"record_type": "api_error", "action": action,
                                 "status_code": command_response.status_code,
                                 "command_processed": processed})
                    terminal_reason = "command_error"
                    break
                command_status = command_response.json()
                if command_status.get("status") != "complete":
                    rows.append({"record_type": "command_error", "action": action,
                                 "command_status": command_status})
                    terminal_reason = "command_error"
                    break
                result = command_status.get("result") or {}
            else:
                result = command_payload

            detail_response, detail_metrics = self._request(
                client, "get", f"/api/runs/{run_id}/", trace_sql=options["trace_sql"],
            )
            request_calls.append(detail_metrics)
            list_response, list_metrics = self._request(
                client, "get", "/api/runs/", trace_sql=options["trace_sql"],
            )
            request_calls.append(list_metrics)
            if detail_response.status_code != 200 or list_response.status_code != 200:
                terminal_reason = "refresh_error"
                break
            detail = detail_response.json()
            simulation_time = detail["simulation_time"]
            boundary = detail.get("latest_boundary") or {}
            boundary_sequence = boundary.get("sequence", 0)
            gap = simulation_time - before_time
            observation_started = time.perf_counter()
            event_counts, last_event_sequence = _event_counts(run, last_event_sequence)
            decision_boundary_sequence = before_boundary if action == "resolve" else None
            boundary_observations = (_decision_observations(run, decision_boundary_sequence)
                                     if decision_boundary_sequence else [])
            observations = []
            status_changes = []
            for observation in boundary_observations:
                decision_id = observation["decision_id"]
                previous_status = seen_decision_status.get(decision_id)
                current_status = observation["decision_status"]
                if previous_status != current_status:
                    status_changes.append({"decision_id": decision_id,
                                           "from_status": previous_status,
                                           "to_status": current_status})
                if (current_status in (DecisionRequest.Status.ANSWERED, DecisionRequest.Status.APPLIED)
                        and decision_id not in completed_decision_ids):
                    observations.append(observation)
                    completed_decision_ids.add(decision_id)
                seen_decision_status[decision_id] = current_status
            decision_counts = {}
            reason_counts = {}
            for change in status_changes:
                decision_counts[change["to_status"]] = decision_counts.get(
                    change["to_status"], 0) + 1
            for observation in observations:
                for reason in observation["reasons"]:
                    key = reason if isinstance(reason, str) else json.dumps(reason, sort_keys=True)
                    reason_counts[key] = reason_counts.get(key, 0) + 1
            elapsed_simulation = simulation_time - start_simulation_time
            elapsed_before_action = before_time - start_simulation_time
            processing_window = _window_for(elapsed_before_action)
            end_window = _window_for(elapsed_simulation)
            window_segments = _split_elapsed_interval(elapsed_before_action, elapsed_simulation)
            memory = _memory_reading()
            measurement_seconds = 0.0
            if end_window != last_history_window:
                measurement_started = time.perf_counter()
                last_history = _history_size(run)
                measurement_seconds = time.perf_counter() - measurement_started
                last_history_window = end_window
            observation_seconds = time.perf_counter() - observation_started
            pulse_requests = [action_metrics, detail_metrics, list_metrics]
            pulse_wall_seconds = sum(item.get("wall_seconds", 0.0) for item in pulse_requests)
            pulse_sql_seconds = sum(item.get("sql_seconds", 0.0) for item in pulse_requests)
            pulse_sql_queries = sum(item.get("sql_queries", 0) for item in pulse_requests)
            pulse_sql_writes = sum(item.get("sql_writes", 0) for item in pulse_requests)
            record = {
                "record_type": "pulse", "run_id": run_id, "provider": provider, "seed": seed,
                "runtime_mode": options["runtime_mode"],
                "code_revision": code_revision, "worktree_dirty": worktree_dirty,
                "profiler_sha256": profiler_sha256, "ruleset": detail.get("bootstrap_ruleset"),
                "pulse": pulse_number, "action": action,
                "simulation_time_before": before_time, "simulation_time_after": simulation_time,
                "simulation_time_gap_seconds": gap,
                "same_time_pulse": gap == 0,
                "same_time_new_boundary": gap == 0 and boundary_sequence != before_boundary,
                "boundary_sequence": boundary_sequence, "boundary_status": boundary.get("status"),
                "decision_boundary_sequence": decision_boundary_sequence,
                "event_counts_by_kind": event_counts, "decision_counts_by_status": decision_counts,
                "decision_status_changes": status_changes,
                "decision_reasons": reason_counts, "decision_count": len(observations),
                "decision_observations": observations,
                "provider_attempts": list(provider_attempts),
                "http": pulse_requests,
                "process_cpu_seconds": action_metrics.get("cpu_seconds", 0.0),
                "no_future_work": result.get("no_future_work", False),
                "memory": memory,
                "history_checkpoint": last_history if measurement_seconds else None,
                "history_measurement_seconds": measurement_seconds,
                "post_request_observation_seconds": observation_seconds,
                "window_simulation_segments": [
                    {"window": name, "seconds": seconds} for name, seconds in window_segments
                ],
            }
            elapsed_wall = time.monotonic() - started
            harness_wall_delta = elapsed_wall - previous_elapsed_wall
            previous_elapsed_wall = elapsed_wall
            record["elapsed_simulation_seconds"] = elapsed_simulation
            record["elapsed_wall_seconds"] = elapsed_wall
            record["harness_wall_delta_seconds"] = harness_wall_delta
            record["window"] = processing_window
            record["simulation_end_window"] = end_window
            rows.append(record)
            sample = window_samples.setdefault(processing_window, _new_window_sample())
            boundary_sample = window_samples.setdefault(end_window, _new_window_sample())
            for name, seconds in window_segments:
                segment_sample = window_samples.setdefault(name, _new_window_sample())
                segment_sample["simulation_seconds_advanced"] += seconds
            sample["wall_seconds"] += pulse_wall_seconds
            sample["harness_wall_seconds"] += harness_wall_delta
            sample["api_calls"] += len(pulse_requests)
            sample["engine_seconds"] += action_metrics.get("engine_seconds", 0.0)
            sample["cpu_seconds"] += action_metrics.get("cpu_seconds", 0.0)
            sample["sql_seconds"] += pulse_sql_seconds
            sample["sql_queries"] += pulse_sql_queries
            sample["sql_writes"] += pulse_sql_writes
            sample["simulation_gaps"].append(gap)
            if action == "advance" and not result.get("no_future_work"):
                boundary_sample["boundary_gaps"].append(gap)
                boundary_sample["boundaries"] += 1
            boundary_sample["same_time_boundaries"] += int(
                action == "advance" and gap == 0 and not result.get("no_future_work")
            )
            sample["decisions"] += len(observations)
            sample["provider_attempt_seconds"].extend(
                item["duration_seconds"] for item in provider_attempts
            )
            sample["request_metrics"].extend(pulse_requests)
            boundary_sample["diagnostic_seconds"] += observation_seconds + measurement_seconds
            boundary_sample["history"] = last_history
            boundary_sample["memory"] = memory
            if result.get("no_future_work") or detail["status"] == Run.Status.COMPLETE:
                terminal_reason = "run_complete"
                break
        if terminal_reason == "limit_reached" and time.monotonic() >= deadline:
            terminal_reason = "wall_limit"

        if detail.get("status") not in (Run.Status.PAUSED, Run.Status.COMPLETE):
            if options["runtime_mode"] == "rebuild":
                pause_started = time.perf_counter()
                with transaction.atomic():
                    current_run = Run.objects.select_for_update().get(pk=run_id)
                    if rebuild_owner_id is not None:
                        from world.run_runtime_commands import assert_run_lease_locked
                        assert_run_lease_locked(run_id, rebuild_owner_id,
                                                rebuild_fencing_generation)
                    current_run.status = Run.Status.PAUSED
                    current_run.save(update_fields=["status"])
                request_calls.append({
                    "method": "SERVICE", "path": f"/api/runs/{run_id}/pause/",
                    "status_code": 200, "wall_seconds": time.perf_counter() - pause_started,
                    "response_bytes": 0,
                })
                paused_status = 200
            else:
                paused, pause_metrics = self._request(
                    client, "post", f"/api/runs/{run_id}/pause/", data={},
                    trace_sql=options["trace_sql"],
                )
                request_calls.append(pause_metrics)
                paused_status = paused.status_code
                if paused.status_code == 202:
                    worker = ensure_worker()
                    pause_command_id = paused.json().get("command_id")
                    worker.run_once()
                    pause_status = client.get(
                        f"/api/runs/{run_id}/commands/{pause_command_id}/",
                    )
                    if (pause_status.status_code != 200
                            or pause_status.json().get("status") != "complete"):
                        terminal_reason = "pause_command_error"
            if paused_status in (200, 202):
                status_response, status_metrics = self._request(
                    client, "get", f"/api/runs/{run_id}/", trace_sql=options["trace_sql"],
                )
                request_calls.append(status_metrics)
                if status_response.status_code == 200:
                    detail = status_response.json()

        if cleanup_worker is not None:
            cleanup_worker()
            atexit.unregister(cleanup_worker)

        if cleanup_rebuild_owner is not None:
            cleanup_rebuild_owner()
            atexit.unregister(cleanup_rebuild_owner)

        if isinstance(run, Run):
            run.refresh_from_db()
            if options["include_semantic_output"]:
                semantic_output_document = _semantic_output_document(run)
                encoded_semantic_output = json.dumps(
                    semantic_output_document, sort_keys=True, separators=(",", ":"), default=str,
                )
                semantic_output_sha256 = hashlib.sha256(
                    encoded_semantic_output.encode("utf-8"),
                ).hexdigest()
            else:
                semantic_output_document = None
                semantic_output_sha256 = _semantic_output_sha256(run)
        else:
            semantic_output_document = None
            semantic_output_sha256 = None
        from world.provider_attempt_history import reconcile_run_provider_attempts
        provider_attempt_history = reconcile_run_provider_attempts(run_id)
        memory_peaks = [item.get("memory", {}).get("peak_value") for item in rows
                        if item.get("memory", {}).get("peak_value") is not None]
        metadata = {
            "run_id": run_id, "provider": provider, "runtime_mode": options["runtime_mode"],
            "seed": seed,
            "person_count": person_count, "scenario": persisted_observation["scenario"],
            "scenario_selection": {
                "requested_code": requested_scenario,
                "selected_code": scenario,
                "advertised": selection["advertised"],
                "expected_staff_schedule_counts": selection["expected_staff_schedule_counts"],
                "persisted": persisted_observation,
            },
            "meal_slot_capacity": run.meal_slot_capacity,
            "meal_preparation_seconds": run.meal_preparation_seconds,
            "bootstrap_ruleset": run.bootstrap_ruleset, "code_revision": code_revision,
            "worktree_dirty": worktree_dirty, "profiler_sha256": profiler_sha256,
            "initial_simulation_time": start_simulation_time,
            "maximum_simulation_seconds": sim_limit, "maximum_wall_seconds": wall_limit,
            "fixed_endpoint": options["fixed_endpoint"],
            "observation_end_seconds": requested_observation_end,
            "maximum_choice_requests": choice_limit if provider == "jev" else None,
            "choice_requests_issued": choices,
            "provider_attempt_history": provider_attempt_history,
            "provider_transport_timeout_seconds": provider_timeout_seconds,
            "terminal_reason": terminal_reason, "elapsed_wall_seconds": time.monotonic() - started,
            "final_simulation_time": detail.get("simulation_time"),
            "final_status": detail.get("status"),
            "semantic_output_sha256": semantic_output_sha256,
            "semantic_output_file": (semantic_output_path.name
                                     if semantic_output_document is not None else None),
            "peak_memory_bytes": max(memory_peaks, default=None),
            "actual_simulation_seconds": detail.get("simulation_time", start_simulation_time)
            - start_simulation_time,
            "simulation_limit_overrun_seconds": max(
                0, detail.get("simulation_time", start_simulation_time)
                - start_simulation_time - sim_limit,
            ),
            "simulation_cap_semantics": (
                "checked before each API action; an advance already underway may land at the next "
                "scheduled event past the threshold, and no new decision resolution is sent afterward"
            ),
            "trace_sql": options["trace_sql"],
            "window_axis": "elapsed simulated time since run creation; world clock begins at 18:00",
            "window_allocation_policy": (
                "API, SQL, engine, decision and provider costs, plus harness pulse time, are "
                "assigned to the elapsed-time window where the pulse starts; simulated seconds "
                "are split across every elapsed-time window the pulse crosses; boundary counts, "
                "gaps, history and memory samples are assigned to the window where the pulse ends"
            ),
            "harness_wall_scope": (
                "monotonic command elapsed time; includes bootstrap, API calls and profiling work, "
                "but not TCP, Vite, browser rendering or the React polling interval"
            ),
            "sql_capture_note": "connection.execute_wrapper timing adds observer overhead"
            if options["trace_sql"] else "SQL statements were not individually timed",
            "memory_metric": _memory_reading()["metric"],
            "request_count": len(request_calls),
            "request_sql_seconds": sum(item.get("sql_seconds", 0.0) for item in request_calls),
            "request_sql_queries": sum(item.get("sql_queries", 0) for item in request_calls),
            "request_sql_writes": sum(item.get("sql_writes", 0) for item in request_calls),
            "request_timing_by_endpoint": self._endpoint_summary(request_calls),
            "bootstrap_http_wall_seconds": create_metrics["wall_seconds"],
            "bootstrap_response_bytes": create_metrics["response_bytes"],
            "windows": self._summaries(window_samples),
        }
        self._write_exclusive(data_path, "\n".join(json.dumps(row, sort_keys=True) for row in rows) + "\n")
        if semantic_output_document is not None:
            self._write_exclusive(semantic_output_path,
                                  _semantic_output_json(semantic_output_document))
        self._write_exclusive(summary_path, json.dumps(metadata, indent=2, sort_keys=True) + "\n")
        self.stdout.write(self.style.SUCCESS(
            f"Profile run {run_id}: {terminal_reason}, sim {detail.get('clock')}, "
            f"{len(rows)} recorded pulses; output {output_dir}"
        ))

    @staticmethod
    def _read_capacity_study_config(path):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, TypeError, ValueError) as error:
            raise CommandError(f"capacity-study config could not be read: {error}") from error
        if not isinstance(payload, dict):
            raise CommandError("capacity-study config must be a JSON object")
        return payload

    def _resolve_capacity_study_selection(self, client, config, *, trace_sql=False):
        response, metrics = self._request(
            client, "get", "/api/scenario-configuration/", trace_sql=trace_sql,
        )
        if response.status_code != 200:
            raise CommandError(
                f"scenario configuration could not be read through the API (HTTP {response.status_code})"
            )
        try:
            catalog = response.json()
        except (TypeError, ValueError):
            raise CommandError("scenario configuration response is invalid") from None
        profiler_scenarios = (catalog.get("profiler_scenarios")
                              if isinstance(catalog, dict) else None)
        if (not isinstance(profiler_scenarios, list)
                or any(not isinstance(item, dict) for item in profiler_scenarios)):
            raise CommandError("scenario configuration response omits a valid profiler scenario catalog")
        advertised = next((item for item in profiler_scenarios
                           if item.get("code") == CAPACITY_STUDY_SCENARIO), None)
        if advertised is None:
            raise CommandError("capacity_study is not supported by this profiler revision")

        fields = {
            "guest_count", "staff_roster", "schedule", "meal_slot_capacity",
            "meal_preparation_seconds", "guest_room_cleaning_seconds",
            "reception_service_capacity", "staff_room_offer_response_seconds",
            "staff_room_count", "staff_room_time_sharing_enabled",
            "restaurant_table_capacities",
        }
        missing = fields - config.keys()
        extra = config.keys() - fields
        if missing or extra:
            details = []
            if missing:
                details.append("missing " + ", ".join(sorted(missing)))
            if extra:
                details.append("unknown " + ", ".join(sorted(extra)))
            raise CommandError("capacity-study config has " + "; ".join(details))

        guest_count = config["guest_count"]
        guest_values = advertised.get("guest_count_values")
        population_limit = advertised.get("technical_population_limit")
        if (type(guest_count) is not int or not isinstance(guest_values, list)
                or guest_count not in guest_values):
            raise CommandError("guest_count must be one of the advertised capacity-study values")
        if type(population_limit) is not int or population_limit < guest_count:
            raise CommandError("capacity-study catalog has an invalid population limit")

        try:
            parsed = StaffRosterValidationRequest.model_validate({
                "staff_roster": config["staff_roster"],
                "schedule": config["schedule"],
                "staff_room_count": config["staff_room_count"],
            })
            resolved_schedule = resolve_run_schedule(parsed.schedule)
            validate_capacity_study_roster(
                parsed.staff_roster, guest_count=guest_count, schedule=resolved_schedule,
                population_limit=population_limit,
            )
            table_definitions = restaurant_table_definitions(config["restaurant_table_capacities"])
        except (TypeError, ValueError) as error:
            raise CommandError(f"capacity-study config is invalid: {error}") from error

        if not isinstance(config["schedule"], dict):
            raise CommandError("capacity-study schedule must be a JSON object")
        if type(config["staff_room_count"]) is not int or config["staff_room_count"] != 0:
            raise CommandError("capacity-study supports staff_room_count=0 only")
        if type(config["staff_room_time_sharing_enabled"]) is not bool:
            raise CommandError("staff_room_time_sharing_enabled must be a boolean")
        if config["staff_room_time_sharing_enabled"]:
            raise CommandError("staff room time-sharing is not supported for capacity_study")

        catalog_value_fields = {
            "meal_slot_capacity": "meal_slot_capacity_values",
            "meal_preparation_seconds": "meal_preparation_duration_seconds",
            "guest_room_cleaning_seconds": "guest_room_cleaning_duration_seconds",
            "reception_service_capacity": "reception_service_capacity_values",
        }
        for field, catalog_field in catalog_value_fields.items():
            value = config[field]
            allowed = catalog.get(catalog_field)
            if (type(value) is not int or not isinstance(allowed, list)
                    or value not in allowed):
                raise CommandError(f"{field} must be one of the advertised values")
        offer_seconds = config["staff_room_offer_response_seconds"]
        if type(offer_seconds) is not int or offer_seconds <= 0:
            raise CommandError("staff_room_offer_response_seconds must be a positive integer")
        capacities = config["restaurant_table_capacities"]
        if (not isinstance(capacities, list)
                or len(capacities) != len(table_definitions)
                or any(type(value) is not int for value in capacities)):
            raise CommandError("restaurant_table_capacities must be a list of integer seat capacities")

        staff_roster = [member.model_dump(mode="json") for member in parsed.staff_roster]
        staff_roster.sort(key=lambda member: member["code"])
        expected_schedule_counts = Counter(
            (member["job_code"], member["schedule_code"]) for member in staff_roster
        )
        expected_schedule_summary = [
            {"job_code": job_code, "schedule_code": schedule_code, "count": count}
            for (job_code, schedule_code), count in sorted(expected_schedule_counts.items())
        ]
        job_by_code = {member["code"]: member["job_code"] for member in staff_roster}
        expected_reporting_counts = Counter(
            (member["job_code"], member["schedule_code"],
             job_by_code.get(member["supervisor_code"]))
            for member in staff_roster
        )
        expected_reporting_summary = [
            {"job_code": job_code, "schedule_code": schedule_code,
             "supervisor_job_code": supervisor_job_code, "count": count}
            for (job_code, schedule_code, supervisor_job_code), count
            in sorted(expected_reporting_counts.items())
        ]
        resolved_schedule_data = resolved_schedule.model_dump(mode="json")
        sandbox_settings = {
            field: config[field] for field in (
                "meal_slot_capacity", "meal_preparation_seconds",
                "guest_room_cleaning_seconds", "reception_service_capacity",
                "staff_room_offer_response_seconds", "staff_room_count",
                "staff_room_time_sharing_enabled",
            )
        }
        sandbox_settings["restaurant_table_capacities"] = list(capacities)
        create_data = {
            "scenario": CAPACITY_STUDY_SCENARIO,
            "guest_count": guest_count,
            "staff_roster": staff_roster,
            "schedule": config["schedule"],
            **sandbox_settings,
        }
        staff_count = len(staff_roster)
        return ({
            "scenario": CAPACITY_STUDY_SCENARIO,
            "person_count": guest_count + staff_count,
            "guest_count": guest_count,
            "staff_count": staff_count,
            "advertised": {
                "code": advertised["code"],
                "label": advertised.get("label"),
                "guest_count_values": guest_values,
                "technical_population_limit": population_limit,
            },
            "capacity_study": {
                "guest_count": guest_count,
                "staff_roster": staff_roster,
                "staff_schedule_counts": expected_schedule_summary,
                "staff_reporting_counts": expected_reporting_summary,
                "resolved_schedule": resolved_schedule_data,
                "sandbox_settings": sandbox_settings,
            },
            "expected_staff_schedule_counts": expected_schedule_summary,
            "resolved_schedule": resolved_schedule_data,
            "sandbox_settings": sandbox_settings,
            "create_data": create_data,
        }, metrics)

    def _resolve_scenario_selection(self, client, scenario, person_count, *, trace_sql=False):
        response, metrics = self._request(
            client, "get", "/api/scenario-configuration/?audience=tooling", trace_sql=trace_sql,
        )
        if response.status_code != 200:
            raise CommandError(
                f"scenario configuration could not be read through the API (HTTP {response.status_code})"
            )
        try:
            configuration = response.json()
        except (TypeError, ValueError):
            raise CommandError("scenario configuration response is invalid") from None
        scenario_entries = (configuration.get("scenarios")
                            if isinstance(configuration, dict) else None)
        if (not isinstance(scenario_entries, list)
                or any(not isinstance(item, dict) for item in scenario_entries)):
            raise CommandError("scenario configuration response is invalid")
        advertised = next((item for item in scenario_entries
                           if item.get("code") == scenario), None)
        if advertised is None or scenario not in SCENARIO_NAMES:
            raise CommandError(f"scenario {scenario!r} is not supported by this profiler revision")
        try:
            validate_scenario_population(scenario, person_count)
        except ValueError as error:
            raise CommandError(str(error)) from error

        staff_count = advertised.get("staff_count")
        fixed_person_count = advertised.get("person_count")
        advertised_guest_count = advertised.get("guest_count")
        if type(staff_count) is not int or staff_count < 0:
            raise CommandError(f"scenario {scenario!r} has invalid advertised staff count")
        if fixed_person_count is not None and (
                type(fixed_person_count) is not int or fixed_person_count != person_count):
            raise CommandError(
                f"scenario {scenario!r} requires exactly {fixed_person_count} people"
            )
        guest_count = (person_count - staff_count if advertised_guest_count is None
                       else advertised_guest_count)
        if (type(guest_count) is not int or guest_count < 1
                or guest_count + staff_count != person_count):
            raise CommandError(
                f"scenario {scenario!r} does not advertise a compatible population of {person_count}"
            )

        expected_schedule_counts = Counter()
        for member in staff_roster_for_scenario(scenario):
            shift = STAFF_SCHEDULE_DEFINITIONS[member.schedule_code].shift.value
            expected_schedule_counts[(member.job_code.value, shift)] += 1
        if sum(expected_schedule_counts.values()) != staff_count:
            raise CommandError(
                f"scenario {scenario!r} advertised staff count does not match its supported roster"
            )
        expected_schedule_summary = self._scenario_schedule_summary(scenario)
        advertised_schedule_summary = advertised.get("schedule")
        if expected_schedule_summary is None:
            if advertised_schedule_summary is not None:
                raise CommandError(
                    f"scenario {scenario!r} has an unsupported advertised staff schedule"
                )
        elif advertised_schedule_summary != expected_schedule_summary:
            raise CommandError(
                f"scenario {scenario!r} advertised staff schedule does not match its supported roster"
            )

        advertised_selection = {
            "code": scenario,
            "label": advertised.get("label"),
            "person_count": fixed_person_count,
            "guest_count": advertised_guest_count,
            "staff_count": staff_count,
            "staff_schedule": advertised.get("schedule"),
        }
        expected_schedule = [
            {"job_code": job_code, "shift_code": shift, "people": count}
            for (job_code, shift), count in sorted(expected_schedule_counts.items())
        ]
        return ({
            "scenario": scenario,
            "person_count": person_count,
            "guest_count": guest_count,
            "staff_count": staff_count,
            "advertised": advertised_selection,
            "expected_staff_schedule_counts": expected_schedule,
        }, metrics)

    @staticmethod
    def _scenario_schedule_summary(scenario):
        schedules_by_job = {}
        for member in staff_roster_for_scenario(scenario):
            job_code = member.job_code.value
            if job_code not in {"hotel_manager", "deputy_manager"}:
                continue
            schedule = STAFF_SCHEDULE_DEFINITIONS[member.schedule_code]
            shift = STAFF_SHIFT_DEFINITIONS[schedule.shift]
            schedules_by_job[job_code] = (shift.start_seconds, shift.end_seconds)
        if set(schedules_by_job) != {"hotel_manager", "deputy_manager"}:
            return None

        def clock_time(seconds):
            return f"{seconds // 3600:02}:{seconds % 3600 // 60:02}"

        manager_start, manager_end = schedules_by_job["hotel_manager"]
        deputy_start, deputy_end = schedules_by_job["deputy_manager"]
        return (f"Manager {clock_time(manager_start)}-{clock_time(manager_end)}; "
                f"deputy {clock_time(deputy_start)}-{clock_time(deputy_end)}")

    @staticmethod
    def _capacity_study_mismatch(run_id, source, field):
        raise CommandError(
            f"run {run_id} was created but {source} has a mismatched {field}; "
            "no profiling was attempted"
        )

    @classmethod
    def _verify_capacity_study_observation(cls, run_id, payload, selection, seed, provider, source):
        if not isinstance(payload, dict):
            cls._capacity_study_mismatch(run_id, source, "payload")
        expected = selection["capacity_study"]
        summary = payload.get("selected_guest_count")
        if (payload.get("id") != run_id
                or payload.get("scenario") != CAPACITY_STUDY_SCENARIO
                or summary != expected["guest_count"]
                or payload.get("guest_count") != expected["guest_count"]
                or payload.get("staff_count") != selection["staff_count"]
                or payload.get("total_count") != selection["person_count"]):
            cls._capacity_study_mismatch(run_id, source, "scenario or population")
        if payload.get("seed") != seed or payload.get("provider") != provider:
            cls._capacity_study_mismatch(run_id, source, "seed or provider")
        if payload.get("schedule") != expected["resolved_schedule"]:
            cls._capacity_study_mismatch(run_id, source, "resolved schedule")

        sandbox = expected["sandbox_settings"]
        for field in (
                "meal_slot_capacity", "meal_preparation_seconds", "guest_room_cleaning_seconds",
                "staff_room_offer_response_seconds", "staff_room_count",
                "staff_room_time_sharing_enabled"):
            if payload.get(field) != sandbox[field]:
                cls._capacity_study_mismatch(run_id, source, field)
        reception = payload.get("reception_service")
        if not isinstance(reception, dict) or reception.get("capacity") != sandbox["reception_service_capacity"]:
            cls._capacity_study_mismatch(run_id, source, "reception_service_capacity")
        tables = payload.get("restaurant_tables")
        if not isinstance(tables, list) or any(not isinstance(item, dict) for item in tables):
            cls._capacity_study_mismatch(run_id, source, "restaurant_table_capacities")
        actual_table_capacities = [item.get("seat_capacity") for item in tables]
        if (any(type(value) is not int for value in actual_table_capacities)
                or sorted(actual_table_capacities) != sorted(sandbox["restaurant_table_capacities"])):
            cls._capacity_study_mismatch(run_id, source, "restaurant_table_capacities")

        people = payload.get("people")
        if (not isinstance(people, list) or len(people) != selection["person_count"]
                or any(not isinstance(person, dict) for person in people)):
            cls._capacity_study_mismatch(run_id, source, "people")
        expected_roster = {member["code"]: member for member in expected["staff_roster"]}
        actual_staff = {}
        actual_guests = set()
        for person in people:
            code = person.get("id")
            if not isinstance(code, str) or code in actual_staff or code in actual_guests:
                cls._capacity_study_mismatch(run_id, source, "person codes")
            if person.get("role") == "guest":
                actual_guests.add(code)
                continue
            if person.get("role") != "staff":
                cls._capacity_study_mismatch(run_id, source, "person roles")
            profile = person.get("staff_profile")
            if not isinstance(profile, dict):
                cls._capacity_study_mismatch(run_id, source, "staff profile")
            reports_to = profile.get("reports_to")
            supervisor_code = reports_to.get("id") if isinstance(reports_to, dict) else None
            supervisor_job = reports_to.get("job_code") if isinstance(reports_to, dict) else None
            actual_staff[code] = {
                "job_code": profile.get("job_code"),
                "supervisor_code": supervisor_code,
                "supervisor_job_code": supervisor_job,
            }
        expected_staff = {
            code: {
                "job_code": member["job_code"],
                "supervisor_code": member["supervisor_code"],
                "supervisor_job_code": (expected_roster[member["supervisor_code"]]["job_code"]
                                         if member["supervisor_code"] is not None else None),
            }
            for code, member in expected_roster.items()
        }
        expected_guests = {f"guest-{number:03d}"
                           for number in range(1, expected["guest_count"] + 1)}
        if actual_staff != expected_staff or actual_guests != expected_guests:
            cls._capacity_study_mismatch(run_id, source, "typed roster")

        actual_counts = payload.get("staff_counts_by_job_schedule")
        if not isinstance(actual_counts, list) or any(not isinstance(item, dict) for item in actual_counts):
            cls._capacity_study_mismatch(run_id, source, "staff schedule counts")
        normalized_counts = sorted(
            (item.get("job_code"), item.get("schedule_code"), item.get("count"))
            for item in actual_counts
        )
        expected_counts = sorted(
            (item["job_code"], item["schedule_code"], item["count"])
            for item in expected["staff_schedule_counts"]
        )
        if normalized_counts != expected_counts:
            cls._capacity_study_mismatch(run_id, source, "staff schedule counts")
        reporting_counts = Counter(
            (item["job_code"], item["supervisor_job_code"])
            for item in actual_staff.values()
        )
        return {
            "scenario": CAPACITY_STUDY_SCENARIO,
            "person_count": selection["person_count"],
            "guest_count": expected["guest_count"],
            "staff_count": selection["staff_count"],
            "staff_schedule_counts": expected["staff_schedule_counts"],
            "staff_reporting_counts": [
                {"job_code": job_code, "supervisor_job_code": supervisor_job_code,
                 "count": count}
                for (job_code, supervisor_job_code), count in sorted(reporting_counts.items())
            ],
            "resolved_schedule": expected["resolved_schedule"],
            "sandbox_settings": sandbox,
            "verification_status": "verified",
        }

    @classmethod
    def _verify_capacity_study_run(cls, run_id, run, selection, seed, provider):
        expected = selection["capacity_study"]
        sandbox = expected["sandbox_settings"]
        run_fields = {
            "scenario": CAPACITY_STUDY_SCENARIO,
            "guest_count": expected["guest_count"],
            "seed": seed,
            "provider": provider,
            "schedule": expected["resolved_schedule"],
            "meal_slot_capacity": sandbox["meal_slot_capacity"],
            "meal_preparation_seconds": sandbox["meal_preparation_seconds"],
            "guest_room_cleaning_seconds": sandbox["guest_room_cleaning_seconds"],
            "reception_service_capacity": sandbox["reception_service_capacity"],
            "staff_room_offer_response_seconds": sandbox["staff_room_offer_response_seconds"],
            "staff_room_count": sandbox["staff_room_count"],
            "staff_room_time_sharing_enabled": sandbox["staff_room_time_sharing_enabled"],
        }
        for field, expected_value in run_fields.items():
            if getattr(run, field, None) != expected_value:
                cls._capacity_study_mismatch(run_id, "read-only persisted Run", field)
        actual_table_capacities = list(run.restaurant_tables.order_by(
            "seat_capacity", "code",
        ).values_list("seat_capacity", flat=True))
        if actual_table_capacities != sorted(sandbox["restaurant_table_capacities"]):
            cls._capacity_study_mismatch(run_id, "read-only persisted Run", "restaurant_table_capacities")

        actual_roster = []
        reporting_counts = Counter()
        guest_count = 0
        total_count = 0
        for person in run.people.select_related("supervisor").order_by("code"):
            total_count += 1
            if person.role == "guest":
                guest_count += 1
                continue
            supervisor_code = person.supervisor.code if person.supervisor_id else None
            supervisor_job_code = person.supervisor.job_code if person.supervisor_id else None
            actual_roster.append({
                "code": person.code,
                "job_code": person.job_code,
                "schedule_code": person.staff_schedule_code,
                "supervisor_code": supervisor_code,
            })
            reporting_counts[(person.job_code, person.staff_schedule_code,
                              supervisor_job_code)] += 1
        if (total_count != selection["person_count"]
                or guest_count != expected["guest_count"]
                or actual_roster != expected["staff_roster"]):
            cls._capacity_study_mismatch(run_id, "read-only persisted Run", "typed roster")
        return {
            "scenario": CAPACITY_STUDY_SCENARIO,
            "person_count": total_count,
            "guest_count": guest_count,
            "staff_count": len(actual_roster),
            "staff_schedule_counts": expected["staff_schedule_counts"],
            "staff_reporting_counts": [
                {"job_code": job_code, "schedule_code": schedule_code,
                 "supervisor_job_code": supervisor_job_code, "count": count}
                for (job_code, schedule_code, supervisor_job_code), count
                in sorted(reporting_counts.items())
            ],
            "resolved_schedule": expected["resolved_schedule"],
            "sandbox_settings": sandbox,
            "verification_status": "verified",
        }

    @staticmethod
    def _verify_scenario_observation(run_id, payload, selection, source):
        if not isinstance(payload, dict):
            raise CommandError(
                f"run {run_id} was created but {source} is invalid; no profiling was attempted"
            )
        people = payload.get("people")
        if (payload.get("id") != run_id
                or payload.get("scenario") != selection["scenario"]
                or not isinstance(people, list)
                or any(not isinstance(person, dict) for person in people)):
            raise CommandError(
                f"run {run_id} was created but {source} does not match the selected scenario; "
                "no profiling was attempted"
            )

        role_counts = Counter(person.get("role") for person in people)
        if (len(people) != selection["person_count"]
                or role_counts.get("guest", 0) != selection["guest_count"]
                or role_counts.get("staff", 0) != selection["staff_count"]):
            raise CommandError(
                f"run {run_id} was created but {source} has a different roster; "
                "no profiling was attempted"
            )

        schedule_counts = Counter()
        for person in people:
            if person.get("role") != "staff":
                continue
            profile = person.get("staff_profile") or {}
            schedule = person.get("staff_schedule") or {}
            job_code = profile.get("job_code")
            shift_code = schedule.get("shift_code")
            if not isinstance(job_code, str) or not isinstance(shift_code, str):
                raise CommandError(
                    f"run {run_id} was created but {source} omits a staff schedule; "
                    "no profiling was attempted"
                )
            schedule_counts[(job_code, shift_code)] += 1
        actual_schedule = [
            {"job_code": job_code, "shift_code": shift, "people": count}
            for (job_code, shift), count in sorted(schedule_counts.items())
        ]
        if actual_schedule != selection["expected_staff_schedule_counts"]:
            raise CommandError(
                f"run {run_id} was created but {source} has a different staff schedule; "
                "no profiling was attempted"
            )
        return {
            "scenario": payload["scenario"],
            "person_count": len(people),
            "guest_count": role_counts.get("guest", 0),
            "staff_count": role_counts.get("staff", 0),
            "staff_schedule_counts": actual_schedule,
        }

    @staticmethod
    def _request(client, method, path, *, data=None, trace_sql=False, provider_attempts=None,
                 provider_deadline=None):
        recorder = QueryRecorder()
        engine_timings = []
        started = time.perf_counter()
        request_context = connection.execute_wrapper(recorder) if trace_sql else _null_context()
        with request_context:
            engine_context = _engine_measurement(engine_timings) if path.endswith("/advance/") \
                else _null_context()
            provider_context = (
                _provider_transport_wrapper(provider_attempts, provider_deadline)
                if provider_attempts is not None else _null_context()
            )
            with engine_context:
                with provider_context:
                    if method == "get":
                        response = client.get(path)
                    else:
                        headers = {}
                        if path.endswith(("/resolve/", "/advance/", "/pause/", "/resume/")):
                            headers["HTTP_IDEMPOTENCY_KEY"] = str(uuid4())
                        response = client.post(path, data=json.dumps(data or {}),
                                               content_type="application/json", **headers)
        elapsed = time.perf_counter() - started
        metrics = {"method": method.upper(), "path": path, "status_code": response.status_code,
                   "wall_seconds": elapsed, "response_bytes": len(response.content)}
        if trace_sql:
            metrics.update({"sql_seconds": recorder.elapsed_seconds,
                            "sql_queries": recorder.count, "sql_reads": recorder.reads,
                            "sql_writes": recorder.writes,
                            "slowest_queries": recorder.slowest_queries})
        if engine_timings:
            metrics["engine_seconds"] = sum(engine_timings)
        return response, metrics

    @staticmethod
    def _summaries(samples):
        summaries = {}
        for name, sample in samples.items():
            gaps = sample["simulation_gaps"]
            boundary_gaps = sample["boundary_gaps"]
            positive = [gap for gap in boundary_gaps if gap > 0]
            window_duration = _window_duration_seconds(name)
            summaries[name] = {
                "api_request_seconds_in_window": round(sample["wall_seconds"], 3),
                "harness_elapsed_wall_seconds_in_window": round(sample["harness_wall_seconds"], 3),
                "simulated_seconds_advanced": sample["simulation_seconds_advanced"],
                "simulated_minutes_advanced": round(sample["simulation_seconds_advanced"] / 60, 3),
                "window_coverage_fraction": round(min(1.0, sample["simulation_seconds_advanced"] /
                                                       window_duration), 4),
                "boundaries": sample["boundaries"], "decisions": sample["decisions"],
                "api_actions": sample["api_calls"], "engine_seconds": round(sample["engine_seconds"], 3),
                "process_cpu_seconds": round(sample["cpu_seconds"], 3),
                "sql_seconds": round(sample["sql_seconds"], 3),
                "api_request_seconds_per_simulated_minute": round(
                    sample["wall_seconds"] / (sample["simulation_seconds_advanced"] / 60), 3
                ) if sample["simulation_seconds_advanced"] >= 60 else None,
                "harness_elapsed_wall_seconds_per_simulated_minute": round(
                    sample["harness_wall_seconds"] / (sample["simulation_seconds_advanced"] / 60), 3
                ) if sample["simulation_seconds_advanced"] >= 60 else None,
                "sql_queries": sample["sql_queries"], "sql_writes": sample["sql_writes"],
                "zero_time_api_pulses": sum(gap == 0 for gap in gaps),
                "same_time_simulation_boundaries": sample["same_time_boundaries"],
                "one_second_gaps": sum(gap == 1 for gap in boundary_gaps),
                "minimum_positive_gap_seconds": min(positive, default=None),
                "median_positive_gap_seconds": statistics.median(positive) if positive else None,
                "provider_attempt_seconds": [round(value, 3)
                                             for value in sample["provider_attempt_seconds"]],
                "provider_attempt_count": len(sample["provider_attempt_seconds"]),
                "provider_wait_seconds": round(sum(sample["provider_attempt_seconds"]), 3),
                "profiler_database_observation_seconds": round(sample["diagnostic_seconds"], 3),
                "request_non_sql_non_engine_seconds": round(
                    sample["wall_seconds"] - sample["sql_seconds"] - sample["engine_seconds"], 3
                ),
                "request_timing_by_endpoint": Command._endpoint_summary(sample["request_metrics"]),
                "last_history_measurement": sample["history"],
                "last_memory_reading": sample["memory"],
            }
        return summaries

    @staticmethod
    def _endpoint_summary(requests):
        grouped = {}
        for request in requests:
            key = f"{request['method']} {request['path']}"
            grouped.setdefault(key, []).append(request)
        result = {}
        for key, calls in grouped.items():
            durations = sorted(item["wall_seconds"] for item in calls)
            slowest_queries = sorted(
                (query for call in calls for query in call.get("slowest_queries", [])),
                key=lambda item: item["duration_seconds"], reverse=True,
            )[:5]
            result[key] = {
                "calls": len(calls), "wall_seconds_total": round(sum(durations), 3),
                "wall_seconds_mean": round(statistics.mean(durations), 4),
                "wall_seconds_p95": round(durations[min(len(durations) - 1,
                                                        int(0.95 * len(durations)))], 4),
                "wall_seconds_max": round(durations[-1], 4),
                "response_bytes_total": sum(item["response_bytes"] for item in calls),
                "sql_queries": sum(item.get("sql_queries", 0) for item in calls),
                "sql_seconds": round(sum(item.get("sql_seconds", 0.0) for item in calls), 3),
                "sql_writes": sum(item.get("sql_writes", 0) for item in calls),
                "slowest_queries": [{"operation": item["operation"],
                                     "duration_seconds": round(item["duration_seconds"], 4),
                                     "fingerprint": item["fingerprint"],
                                     "tables": item["tables"]}
                                    for item in slowest_queries],
            }
        return result

    @staticmethod
    def _write_exclusive(path, content):
        try:
            with path.open("x", encoding="utf-8", newline="\n") as output:
                output.write(content)
        except FileExistsError as error:
            raise CommandError(f"refusing to overwrite existing output: {path}") from error


class _null_context:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False


class _engine_measurement:
    def __init__(self, timings):
        self.timings = timings

    def __enter__(self):
        from unittest.mock import patch
        from world import services
        from world.run_runtime import EngineRuntime

        original = services.advance_to_next_boundary
        original_create_runtime = services.create_run_runtime
        original_runtime_advance = EngineRuntime.advance_one_boundary
        timings = self.timings

        def measured(*args, **kwargs):
            started = time.perf_counter()
            try:
                return original(*args, **kwargs)
            finally:
                timings.append(time.perf_counter() - started)

        def measured_runtime(self, *args, **kwargs):
            started = time.perf_counter()
            try:
                return original_runtime_advance(self, *args, **kwargs)
            finally:
                timings.append(time.perf_counter() - started)

        def measured_create_runtime(*args, **kwargs):
            started = time.perf_counter()
            try:
                return original_create_runtime(*args, **kwargs)
            finally:
                timings.append(time.perf_counter() - started)

        self.patches = [
            patch("world.services.advance_to_next_boundary", side_effect=measured),
            patch("world.services.create_run_runtime", side_effect=measured_create_runtime),
            patch("world.run_runtime.EngineRuntime.advance_one_boundary",
                  side_effect=measured_runtime, autospec=True),
        ]
        for active_patch in self.patches:
            active_patch.start()
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        for active_patch in reversed(self.patches):
            active_patch.stop()
        return False


class _provider_transport_wrapper:
    def __init__(self, attempts, deadline):
        self.attempts = attempts
        self.deadline = deadline
        self.original_factory = None

    def __enter__(self):
        from unittest.mock import patch
        from world import services

        self.original_factory = services.provider_for

        def factory(name):
            provider = self.original_factory(name)
            if isinstance(provider, JevProvider):
                transport = provider.transport

                def measured(endpoint, body, headers, timeout):
                    if time.monotonic() >= self.deadline:
                        raise DecisionError("profile_wall_limit", "Profile wall-time cap reached")
                    started = time.perf_counter()
                    entry = {"duration_seconds": 0.0, "status_code": None,
                             "error_code": None}
                    try:
                        status, payload = transport(endpoint, body, headers, timeout)
                        entry["status_code"] = status
                        return status, payload
                    except DecisionError as error:
                        entry["error_code"] = error.code
                        raise
                    finally:
                        entry["duration_seconds"] = time.perf_counter() - started
                        self.attempts.append(entry)

                provider.transport = measured
            return provider

        self.patch = patch("world.services.provider_for", side_effect=factory)
        self.patch.start()
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.patch.stop()
        return False

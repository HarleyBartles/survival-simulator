import json

from django.db import DatabaseError, transaction
from django.utils import timezone
from django.db.migrations.exceptions import InconsistentMigrationHistory
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods
from pydantic import ValidationError

from world.codex import (ACTIVITY_DEFINITIONS, CODEX, CONDITION_DEFINITIONS, CONTRACT_ID,
                         CONTRACT_VERSION, INTENTION_DEFINITIONS, MEAL_SERVICE_WINDOWS,
                         DEFAULT_MEAL_PREPARATION_SECONDS, DEFAULT_MEAL_SLOT_CAPACITY,
                         DEFAULT_STAFF_ROOM_OFFER_RESPONSE_SECONDS,
                         PRESSURE_DEFINITIONS, SETTING_DEFINITIONS,
                         PRESSURE_DEFERRAL_POLICY,
                         StaffFamilyName, STAFF_JOB_DEFINITIONS,
                         STAFF_JOB_FAMILY, STAFF_SCHEDULE_DEFINITIONS,
                         STAFF_SHIFT_DEFINITIONS, TRAIT_DEFINITIONS, serialize_catalog)
from world.capacity_study import (CAPACITY_STUDY_GUEST_COUNTS, CAPACITY_STUDY_SCENARIO,
                                  capacity_study_configuration,
                                  validate_capacity_study_roster)
from world.decision import DecisionError
from world.models import Run, RunCommand, RunRuntimeLease
from world.models import Boundary
from world.middleware import pending_migrations
from world.provider_catalog import (DECISION_PROVIDER_CATALOG, DEFAULT_DECISION_PROVIDER,
                                    DecisionProviderCode)
from world.provider_readiness import decision_provider_readiness
from world.restaurant_tables import (DEFAULT_RESTAURANT_TABLE_CAPACITIES,
                                     restaurant_table_definitions)
from world.scenario_contract import (MEAL_PREPARATION_DURATION_OPTIONS_SECONDS,
                                     DEFAULT_GUEST_ROOM_CLEANING_SECONDS,
                                     GUEST_ROOM_CLEANING_DURATION_OPTIONS_SECONDS,
                                     MEAL_SLOT_CAPACITY_VALUES,
                                     DEFAULT_RECEPTION_SERVICE_CAPACITY,
                                     RECEPTION_SERVICE_CAPACITY_VALUES)
from world.services import (_require_current_ruleset, clock_label, create_run,
                            serialize_person, serialize_run)
from world.run_runtime_commands import RunCommandConflict, submit_run_command
from world.scenario import (MANAGEMENT_COVERAGE_CONTROL_SCENARIO,
                            MANAGEMENT_COVERAGE_EXPERIMENTAL_SCENARIO,
                            INJECTED_LOCKED_RESTAURANT_ENTRANCE_SCENARIO,
                            INJECTED_LOCKED_RECEPTION_DOOR_SCENARIO,
                            MAX_SUPPORTED_PERSON_COUNT, MINIMUM_PERSON_COUNT, SCENARIO_NAMES,
                            RATIO_STAFFED_HOTEL_SCENARIO, STORM_HOTEL_SCENARIO,
                            validate_scenario_population)
from world.roster_validation import StaffRosterValidationRequest, analyze_staff_roster
from world.run_schedule import resolve_run_schedule


def _body(request):
    try:
        value = json.loads(request.body or b"{}")
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError("Request body must be valid JSON") from None
    if not isinstance(value, dict):
        raise ValueError("Request body must be a JSON object")
    return value


def _error(error):
    code = getattr(error, "code", "invalid_request")
    status = 502 if code in ("provider_unavailable", "authentication") else (
        400 if code in ("invalid_request", "invalid_provider", "invalid_configuration",
                        "provider_fixed_to_run") else 409)
    return JsonResponse({"error": code, "message": str(error)}, status=status)


@require_http_methods(["GET"])
def health(request):
    try:
        pending = pending_migrations()
    except (DatabaseError, InconsistentMigrationHistory):
        return JsonResponse({"status": "unavailable", "database": "mysql", "engine": "simpy",
                             "schema": "unknown"}, status=503)
    if pending:
        return JsonResponse({"status": "unavailable", "database": "mysql", "engine": "simpy",
                             "schema": "migrations_pending", "pending_migrations": pending}, status=503)
    return JsonResponse({"status": "ok", "database": "mysql", "engine": "simpy", "schema": "current"})


@require_http_methods(["GET"])
def codex(request):
    return JsonResponse({"contract_id": CONTRACT_ID, "contract_version": CONTRACT_VERSION,
                         "terms": CODEX, "pressures": serialize_catalog(PRESSURE_DEFINITIONS),
                         "pressure_deferral_policy": PRESSURE_DEFERRAL_POLICY.model_dump(mode="json"),
                         "traits": serialize_catalog(TRAIT_DEFINITIONS),
                         "conditions": serialize_catalog(CONDITION_DEFINITIONS),
                         "intentions": serialize_catalog(INTENTION_DEFINITIONS),
                         "activities": serialize_catalog(ACTIVITY_DEFINITIONS),
                         "meal_service_windows": serialize_catalog(MEAL_SERVICE_WINDOWS),
                         "staff_families": [family.value for family in StaffFamilyName],
                         "staff_job_families": {
                             job.value: family.value for job, family in STAFF_JOB_FAMILY.items()},
                         "staff_jobs": serialize_catalog(STAFF_JOB_DEFINITIONS),
                         "staff_shifts": serialize_catalog(STAFF_SHIFT_DEFINITIONS),
                         "staff_schedules": serialize_catalog(STAFF_SCHEDULE_DEFINITIONS),
                         "settings": serialize_catalog(SETTING_DEFINITIONS)})


@csrf_exempt
@require_http_methods(["POST"])
def validate_staff_roster(request):
    """Validate roster shape and coverage without creating or loading a Run."""
    try:
        body = _body(request)
        parsed = StaffRosterValidationRequest.model_validate(body)
        schedule = resolve_run_schedule(parsed.schedule)
        analysis = analyze_staff_roster(parsed.staff_roster, schedule,
                                        staff_room_count=parsed.staff_room_count)
    except (TypeError, ValueError, ValidationError) as error:
        return JsonResponse({"error": "invalid_request", "message": str(error)}, status=400)

    return JsonResponse(_staff_roster_analysis_payload(analysis))


def _staff_roster_analysis_payload(analysis):
    payload = analysis.model_dump(mode="json")
    payload.update({
        "structural_valid": not analysis.structural_errors,
        "family_post_coverage_complete": not analysis.family_gaps,
        "cook_meal_coverage_complete": not analysis.cook_window_gaps,
        "coverage_scope": (
            "scheduled presence only; does not establish duty completion, service throughput, "
            "or operational viability"
        ),
    })
    return payload


@require_http_methods(["GET"])
def decision_providers(request):
    readiness = decision_provider_readiness()
    fallback_ready = readiness["fallback_ready"]
    providers = []
    for code, definition in DECISION_PROVIDER_CATALOG.items():
        item = {"code": code.value, "label": definition.label,
                "default": definition.default_for_new_runs}
        if code == DecisionProviderCode.SYSTEM_ONE:
            item.update(readiness)
        elif code == DecisionProviderCode.JEV:
            item.update({"status": "ready" if fallback_ready else "unavailable",
                         "action": "Hosted fallback credentials are configured." if fallback_ready
                         else "Configure the Jev provider credential to enable hosted decisions."})
        else:
            item.update({"status": "ready", "action": "Deterministic local decisions are available."})
        providers.append(item)
    return JsonResponse({"default_provider": DEFAULT_DECISION_PROVIDER.value, "providers": providers})


@require_http_methods(["GET"])
def scenario_configuration(request):
    return JsonResponse({
        "population_guidance": (
            "person_count is total people. 112 is the current technical support ceiling for the "
            "opt-in coverage comparison, not a product population maximum."
        ),
        "scenarios": [
            {"code": STORM_HOTEL_SCENARIO, "label": "Storm hotel", "default": True,
             "person_count": None, "guest_count": None, "staff_count": 11,
             "experimental": False},
            {"code": MANAGEMENT_COVERAGE_CONTROL_SCENARIO,
             "label": "Management coverage - control", "default": False,
             "person_count": 112, "guest_count": 100, "staff_count": 12,
             "staff_room_count_options": [0, 6],
             "staff_room_time_sharing_supported": True,
             "default_staff_room_time_sharing_enabled": False,
             "experimental": False,
             "schedule": "Manager 06:00-18:00; deputy 18:00-06:00"},
            {"code": MANAGEMENT_COVERAGE_EXPERIMENTAL_SCENARIO,
             "label": "Management coverage - experimental shifts", "default": False,
             "person_count": 112, "guest_count": 100, "staff_count": 12,
             "staff_room_count_options": [0, 6],
             "staff_room_time_sharing_supported": True,
             "default_staff_room_time_sharing_enabled": False,
             "experimental": True,
             "schedule": "Manager 08:00-20:00; deputy 20:00-08:00"},
            {"code": RATIO_STAFFED_HOTEL_SCENARIO,
             "label": "Ratio-scaled roster", "default": False,
             "person_count": None, "guest_count": None, "staff_count": None,
             "staff_room_count_default": "ceil(staff_count/3)",
             "staff_room_count_override_supported": True,
             "staff_room_time_sharing_supported": False,
             "experimental": True},
            {"code": INJECTED_LOCKED_RESTAURANT_ENTRANCE_SCENARIO,
             "label": "Restaurant entrance secured and reopened", "default": False,
             "person_count": None, "guest_count": None, "staff_count": 11,
             "experimental": True},
            {"code": INJECTED_LOCKED_RECEPTION_DOOR_SCENARIO,
             "label": "Reception corridor secured and reopened", "default": False,
             "person_count": None, "guest_count": None, "staff_count": 11,
             "experimental": True},
        ],
        "profiler_scenarios": [capacity_study_configuration(MAX_SUPPORTED_PERSON_COUNT)],
        "meal_slot_capacity_values": MEAL_SLOT_CAPACITY_VALUES,
        "meal_preparation_duration_seconds": MEAL_PREPARATION_DURATION_OPTIONS_SECONDS,
        "default_meal_slot_capacity": DEFAULT_MEAL_SLOT_CAPACITY,
        "default_meal_preparation_seconds": DEFAULT_MEAL_PREPARATION_SECONDS,
        "guest_room_cleaning_duration_seconds": GUEST_ROOM_CLEANING_DURATION_OPTIONS_SECONDS,
        "default_guest_room_cleaning_seconds": DEFAULT_GUEST_ROOM_CLEANING_SECONDS,
        "reception_service_capacity_values": RECEPTION_SERVICE_CAPACITY_VALUES,
        "default_reception_service_capacity": DEFAULT_RECEPTION_SERVICE_CAPACITY,
        "default_staff_room_offer_response_seconds": DEFAULT_STAFF_ROOM_OFFER_RESPONSE_SECONDS,
        "default_staff_room_count": 0,
        "default_staff_room_time_sharing_enabled": False,
        "default_restaurant_table_capacities": DEFAULT_RESTAURANT_TABLE_CAPACITIES,
    })


@csrf_exempt
@require_http_methods(["GET", "POST"])
def run_list(request):
    if request.method == "GET":
        return JsonResponse({"runs": [{"id": item.pk, "scenario": item.scenario, "status": item.status,
                                       "simulation_time": item.simulation_time,
                                       "clock": clock_label(item.simulation_time), "provider": item.provider,
                                       "seed": item.seed, "meal_slot_capacity": item.meal_slot_capacity,
                                       "meal_preparation_seconds": item.meal_preparation_seconds,
                                       "guest_room_cleaning_seconds": item.guest_room_cleaning_seconds,
                                       "schedule": item.schedule,
                                       "observation_end_seconds": item.observation_end_seconds,
                                       "staff_room_offer_response_seconds": item.staff_room_offer_response_seconds,
                                       "staff_room_count": item.staff_room_count,
                                       "staff_room_time_sharing_enabled": item.staff_room_time_sharing_enabled,
                                       "restaurant_table_capacities": list(item.restaurant_tables.order_by(
                                           "code").values_list("seat_capacity", flat=True))}
                              for item in Run.objects.order_by("-id")[:50]]})
    try:
        body = _body(request)
        provider = body.get("provider", DEFAULT_DECISION_PROVIDER.value)
        scenario = body.get("scenario", STORM_HOTEL_SCENARIO)
        person_count = body.get("person_count", 12)
        meal_slot_capacity = body.get("meal_slot_capacity", DEFAULT_MEAL_SLOT_CAPACITY)
        meal_preparation_seconds = body.get("meal_preparation_seconds", DEFAULT_MEAL_PREPARATION_SECONDS)
        guest_room_cleaning_seconds = body.get("guest_room_cleaning_seconds",
                                               DEFAULT_GUEST_ROOM_CLEANING_SECONDS)
        reception_service_capacity = body.get(
            "reception_service_capacity", DEFAULT_RECEPTION_SERVICE_CAPACITY,
        )
        staff_room_offer_response_seconds = body.get(
            "staff_room_offer_response_seconds", DEFAULT_STAFF_ROOM_OFFER_RESPONSE_SECONDS,
        )
        restaurant_table_capacities = body.get(
            "restaurant_table_capacities", DEFAULT_RESTAURANT_TABLE_CAPACITIES,
        )
        table_definitions = restaurant_table_definitions(restaurant_table_capacities)
        restaurant_table_capacities = [table.seat_capacity for table in table_definitions]
        seed = body.get("seed")
        staff_room_time_sharing_enabled = body.get("staff_room_time_sharing_enabled", False)
        if not isinstance(provider, str) or provider not in {code.value for code in DECISION_PROVIDER_CATALOG}:
            raise DecisionError("invalid_provider", "Provider must be selected from the decision provider catalog")
        if not isinstance(scenario, str) or scenario not in SCENARIO_NAMES:
            raise ValueError("scenario must be one of the supported storm-hotel variants")
        ratio_scenario = scenario == RATIO_STAFFED_HOTEL_SCENARIO
        capacity_study_scenario = scenario == CAPACITY_STUDY_SCENARIO
        staff_roster = None
        analysis = None
        guest_count = None
        staff_room_count = body.get("staff_room_count", None if ratio_scenario else 0)
        if ratio_scenario:
            if "person_count" in body:
                raise ValueError("person_count is derived from staff_roster for ratio runs")
            if "guest_count" in body:
                raise ValueError("guest_count is derived from staff_roster for ratio runs")
            parsed_roster = StaffRosterValidationRequest.model_validate({
                "staff_roster": body.get("staff_roster"),
                "schedule": body.get("schedule", {}),
                "staff_room_count": staff_room_count,
            })
            staff_roster = parsed_roster.staff_roster
            analysis = analyze_staff_roster(
                staff_roster, resolve_run_schedule(parsed_roster.schedule),
                staff_room_count=parsed_roster.staff_room_count,
            )
            if analysis.structural_errors:
                raise ValueError("staff_roster has structural errors: " + "; ".join(
                    error.message for error in analysis.structural_errors
                ))
            if not analysis.ratio_run_creation_supported:
                raise ValueError(analysis.ratio_run_creation_reason)
            person_count = None
        elif capacity_study_scenario:
            if "person_count" in body:
                raise ValueError("person_count is not accepted for capacity_study")
            if type(seed) is not int:
                raise ValueError("an explicit integer seed is required for capacity_study")
            if "guest_count" not in body:
                raise ValueError("guest_count is required for capacity_study")
            guest_count = body["guest_count"]
            if type(guest_count) is not int or guest_count not in CAPACITY_STUDY_GUEST_COUNTS:
                raise ValueError("guest_count must be one of the supported capacity-study values: 60 or 80")
            if not isinstance(body.get("schedule"), dict):
                raise ValueError("schedule must be supplied as an object for capacity_study")
            parsed_roster = StaffRosterValidationRequest.model_validate({
                "staff_roster": body.get("staff_roster"),
                "schedule": body["schedule"],
                "staff_room_count": staff_room_count,
            })
            staff_roster = parsed_roster.staff_roster
            resolved_schedule = resolve_run_schedule(parsed_roster.schedule)
            validate_capacity_study_roster(
                staff_roster, guest_count=guest_count, schedule=resolved_schedule,
                population_limit=MAX_SUPPORTED_PERSON_COUNT,
            )
            person_count = None
        elif "guest_count" in body:
            raise ValueError("guest_count is supported only for capacity_study")
        if ((not ratio_scenario and not capacity_study_scenario and type(person_count) is not int)
                or type(meal_slot_capacity) is not int
                or type(meal_preparation_seconds) is not int
                or type(guest_room_cleaning_seconds) is not int
                or type(reception_service_capacity) is not int
                or type(staff_room_offer_response_seconds) is not int
                or (seed is not None and type(seed) is not int)):
            raise ValueError("person count, meal settings, cleaning duration, offer response duration and any supplied seed "
                             "must be integers")
        if type(staff_room_time_sharing_enabled) is not bool:
            raise ValueError("staff_room_time_sharing_enabled must be a boolean")
        if staff_room_time_sharing_enabled and (
                scenario not in {MANAGEMENT_COVERAGE_CONTROL_SCENARIO,
                                 MANAGEMENT_COVERAGE_EXPERIMENTAL_SCENARIO}
                or body.get("staff_room_count", 0) != 6):
            raise ValueError("staff room time-sharing requires a six-room management coverage scenario")
        if (not ratio_scenario and not capacity_study_scenario
                and not MINIMUM_PERSON_COUNT <= person_count <= MAX_SUPPORTED_PERSON_COUNT):
            raise ValueError(
                f"person_count must be between {MINIMUM_PERSON_COUNT} and {MAX_SUPPORTED_PERSON_COUNT}"
            )
        if not ratio_scenario and not capacity_study_scenario:
            validate_scenario_population(scenario, person_count)
        if staff_room_offer_response_seconds <= 0:
            raise ValueError("staff_room_offer_response_seconds must be a positive integer")
        if guest_room_cleaning_seconds not in GUEST_ROOM_CLEANING_DURATION_OPTIONS_SECONDS:
            raise ValueError("guest_room_cleaning_seconds must be a supported cleaning duration")
        if reception_service_capacity not in RECEPTION_SERVICE_CAPACITY_VALUES:
            raise ValueError("reception_service_capacity must be one of the supported values: 1 or 2")
        if seed is not None and not 0 <= seed < 2**31:
            raise ValueError("seed must be an integer from 0 through 2147483647")
        run = create_run(person_count=person_count, guest_count=guest_count,
                         seed=seed, provider=provider, scenario=scenario,
                         meal_slot_capacity=meal_slot_capacity,
                         meal_preparation_seconds=meal_preparation_seconds,
                         guest_room_cleaning_seconds=guest_room_cleaning_seconds,
                         reception_service_capacity=reception_service_capacity,
                         restaurant_table_capacities=restaurant_table_capacities,
                         schedule=body.get("schedule"),
                         observation_end_seconds=body.get("observation_end_seconds"),
                         staff_room_offer_response_seconds=staff_room_offer_response_seconds,
                          staff_room_count=staff_room_count,
                          staff_roster=staff_roster,
                         staff_room_time_sharing_enabled=staff_room_time_sharing_enabled)
        payload = serialize_run(run)
        if ratio_scenario:
            payload.update(_staff_roster_analysis_payload(analysis))
        return JsonResponse(payload, status=201)
    except (DecisionError, ValueError, DatabaseError) as error:
        return _error(error)


@csrf_exempt
@require_http_methods(["GET"])
def run_detail(request, run_id):
    run = Run.objects.filter(pk=run_id).first()
    if run is None:
        return JsonResponse({"error": "not_found"}, status=404)
    return JsonResponse(serialize_run(run))


@csrf_exempt
@require_http_methods(["POST"])
def run_sandbox_settings(request, run_id):
    try:
        body = _body(request)
        allowed_fields = {"guest_room_cleaning_seconds", "reception_service_capacity"}
        if not body or set(body) - allowed_fields:
            raise ValueError("Sandbox settings require one or more supported settings")
        settings = {}
        if "guest_room_cleaning_seconds" in body:
            value = body["guest_room_cleaning_seconds"]
            if type(value) is not int or value not in GUEST_ROOM_CLEANING_DURATION_OPTIONS_SECONDS:
                raise ValueError("guest_room_cleaning_seconds must be a supported cleaning duration")
            settings["guest_room_cleaning_seconds"] = value
        if "reception_service_capacity" in body:
            value = body["reception_service_capacity"]
            if type(value) is not int or value not in RECEPTION_SERVICE_CAPACITY_VALUES:
                raise ValueError("reception_service_capacity must be one of the supported values: 1 or 2")
            settings["reception_service_capacity"] = value
        with transaction.atomic():
            run = Run.objects.select_for_update().filter(pk=run_id).first()
            if run is None:
                return JsonResponse({"error": "not_found"}, status=404)
            if run.status != Run.Status.READY:
                return JsonResponse({"error": "run_settings_frozen",
                                     "message": "Sandbox settings can only change while a Run is READY"},
                                    status=409)
            changed_settings = {
                field: value for field, value in settings.items()
                if getattr(run, field) != value
            }
            if changed_settings:
                now = timezone.now()
                lease = RunRuntimeLease.objects.select_for_update().filter(run=run).first()
                has_live_owner = bool(
                    lease is not None and lease.owner_id is not None
                    and lease.lease_expires_at is not None and lease.lease_expires_at > now
                )
                has_pending_commands = RunCommand.objects.filter(
                    run=run,
                    status__in=(RunCommand.Status.QUEUED, RunCommand.Status.RUNNING),
                ).exists()
                if has_live_owner or has_pending_commands:
                    return JsonResponse({
                        "error": "run_settings_frozen",
                        "message": "Sandbox settings cannot change while Run commands or an owner are active",
                    }, status=409)
                for field, value in changed_settings.items():
                    setattr(run, field, value)
                run.revision += 1
                run.save(update_fields=[*changed_settings, "revision"])
        return JsonResponse(serialize_run(run))
    except (ValueError, DatabaseError) as error:
        return _error(error)


@csrf_exempt
@require_http_methods(["GET"])
def person_detail(request, run_id, person_code):
    run = Run.objects.filter(pk=run_id).first()
    if run is None:
        return JsonResponse({"error": "not_found"}, status=404)
    history_modes = request.GET.getlist("history")
    if len(history_modes) > 1 or (history_modes and history_modes[0] != "bounded"):
        return JsonResponse({"error": "invalid_request", "message": "history must be bounded when supplied"},
                            status=400)
    result = serialize_person(run, person_code, bounded_history=bool(history_modes))
    return JsonResponse(result) if result is not None else JsonResponse({"error": "not_found"}, status=404)


@csrf_exempt
@require_http_methods(["POST"])
def run_resolve(request, run_id):
    run = Run.objects.filter(pk=run_id).first()
    if run is None:
        return JsonResponse({"error": "not_found"}, status=404)
    try:
        body = _body(request)
        if "provider" in body:
            raise DecisionError("provider_fixed_to_run", "Decision provider is fixed when a run is created")
        command = _enqueue_run_command(
            request, run, RunCommand.Kind.RESOLVE, body,
            validate=_require_pending_decision_boundary,
        )
        return JsonResponse(command, status=202)
    except (DecisionError, RunCommandConflict, ValueError, ValidationError) as error:
        return _error(error)


@csrf_exempt
@require_http_methods(["POST"])
def run_advance(request, run_id):
    run = Run.objects.filter(pk=run_id).first()
    if run is None:
        return JsonResponse({"error": "not_found"}, status=404)
    try:
        body = _body(request)
        if body:
            raise ValueError("advance does not accept a request body")
        command = _enqueue_run_command(
            request, run, RunCommand.Kind.ADVANCE, {}, validate=_require_advanceable,
        )
        return JsonResponse(command, status=202)
    except (DecisionError, RunCommandConflict, ValueError) as error:
        return _error(error)


@csrf_exempt
@require_http_methods(["POST"])
def run_pause(request, run_id):
    run = Run.objects.filter(pk=run_id).first()
    if run is None:
        return JsonResponse({"error": "not_found"}, status=404)
    try:
        body = _body(request)
        if body:
            raise ValueError("pause does not accept a request body")
        return JsonResponse(_enqueue_run_command(
            request, run, RunCommand.Kind.PAUSE, {}, validate=_require_pauseable,
        ), status=202)
    except (DecisionError, RunCommandConflict, ValueError) as error:
        return _error(error)


@csrf_exempt
@require_http_methods(["POST"])
def run_resume(request, run_id):
    run = Run.objects.filter(pk=run_id).first()
    if run is None:
        return JsonResponse({"error": "not_found"}, status=404)
    try:
        body = _body(request)
        unknown = set(body) - {"observation_end_seconds"}
        if unknown:
            raise ValueError("resume accepts only observation_end_seconds")
        kwargs = ({"observation_end_seconds": body["observation_end_seconds"]}
                  if "observation_end_seconds" in body else {})
        command = _enqueue_run_command(
            request, run, RunCommand.Kind.RESUME, kwargs,
            validate=lambda locked_run: _require_resumeable(locked_run, kwargs),
        )
        return JsonResponse(command, status=202)
    except (DecisionError, RunCommandConflict, ValueError, ValidationError) as error:
        return _error(error)


def _enqueue_run_command(request, run, kind, payload, *, validate=None):
    key = request.headers.get("Idempotency-Key") or payload.pop("idempotency_key", None)
    command, created = submit_run_command(
        run.pk, idempotency_key=key, kind=kind, payload=payload, validate=validate,
    )
    return {"command_id": str(command.command_id), "status": command.status,
            "created": created}


def _require_pending_decision_boundary(run):
    _require_current_ruleset(run)
    boundary = Boundary.objects.filter(run=run).order_by("-sequence").first()
    if boundary is None or boundary.status == Boundary.Status.APPLIED:
        raise DecisionError("no_pending_boundary", "There is no unapplied decision boundary")
    if RunCommand.objects.filter(
            run=run, kind=RunCommand.Kind.RESOLVE,
            status__in=(RunCommand.Status.QUEUED, RunCommand.Status.RUNNING),
    ).exists():
        raise DecisionError("resolve_in_progress", "A decision resolve command is already queued or running")


def _require_advanceable(run):
    _require_current_ruleset(run)
    if RunCommand.objects.filter(
            run=run, kind=RunCommand.Kind.ADVANCE,
            status__in=(RunCommand.Status.QUEUED, RunCommand.Status.RUNNING),
    ).exists():
        raise DecisionError("advance_in_progress", "A Run advance command is already queued or running")
    if run.status == Run.Status.PAUSED:
        raise DecisionError("run_paused", "Resume the run before advancing it")
    boundary = Boundary.objects.filter(run=run).order_by("-sequence").first()
    if boundary and boundary.status not in (Boundary.Status.APPLIED, Boundary.Status.STALE):
        raise DecisionError("decision_pending", "Resolve the frozen decision boundary before advancing")


def _require_pauseable(run):
    _require_current_ruleset(run)


def _require_resumeable(run, payload):
    _require_current_ruleset(run)
    if run.status != Run.Status.PAUSED:
        raise DecisionError("run_not_paused", "Pause the run before continuing it")
    ended = (run.observation_end_seconds is not None
             and run.simulation_time >= run.observation_end_seconds)
    if ended and "observation_end_seconds" not in payload:
        raise DecisionError("observation_window_ended",
                            "Choose a later observation end or explicitly continue without an end")
    requested_end = payload.get("observation_end_seconds")
    if ended and requested_end is not None and (
            type(requested_end) is not int or requested_end <= run.simulation_time):
        raise ValueError("observation_end_seconds must be null or a later integer simulation time")
    if not ended and "observation_end_seconds" in payload:
        if (run.observation_end_seconds is not None
                and requested_end != run.observation_end_seconds):
            raise DecisionError("observation_window_active",
                                "An observation end can change only after its boundary is reached")
        if run.observation_end_seconds is None and requested_end is not None and (
                type(requested_end) is not int or requested_end <= run.simulation_time):
            raise ValueError("observation_end_seconds must be null or a later integer simulation time")


@require_http_methods(["GET"])
def run_command_status(request, run_id, command_id):
    command = RunCommand.objects.filter(run_id=run_id, command_id=command_id).first()
    if command is None:
        return JsonResponse({"error": "not_found"}, status=404)
    return JsonResponse({"command_id": str(command.command_id), "status": command.status,
                         "result": command.result, "error_code": command.error_code or None})


from django.db import DatabaseError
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
from world.capacity_study import (capacity_study_configuration)
from world.middleware import pending_migrations
from world.provider_catalog import (DECISION_PROVIDER_CATALOG, DEFAULT_DECISION_PROVIDER,
                                    DecisionProviderCode)
from world.provider_readiness import decision_provider_readiness
from world.restaurant_tables import (DEFAULT_RESTAURANT_TABLE_CAPACITIES)
from world.scenario_contract import (MEAL_PREPARATION_DURATION_OPTIONS_SECONDS,
                                     DEFAULT_GUEST_ROOM_CLEANING_SECONDS,
                                     GUEST_ROOM_CLEANING_DURATION_OPTIONS_SECONDS,
                                     MEAL_SLOT_CAPACITY_VALUES,
                                     DEFAULT_RECEPTION_SERVICE_CAPACITY,
                                     RECEPTION_SERVICE_CAPACITY_VALUES)
from world.scenario_catalog import scenarios_for_audience
from world.scenario import (MAX_SUPPORTED_PERSON_COUNT)
from world.roster_validation import (StaffRosterValidationRequest, analyze_staff_roster,
                                     _staff_roster_analysis_payload)
from world.run_schedule import resolve_run_schedule






from world.api.http import _body, _error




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
    audience = request.GET.get("audience", "setup")
    if audience not in {"setup", "tooling"}:
        return _error(ValueError("audience must be one of the supported scenario configuration audiences"))
    return JsonResponse({
        "population_guidance": (
            "person_count is total people. 112 is the current technical support ceiling for the "
            "opt-in coverage comparison, not a product population maximum."
        ),
        "scenarios": scenarios_for_audience(audience),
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

from django.db import DatabaseError, transaction
from django.utils import timezone
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from world.api.http import _body, _error
from world.capacity_study import (
    CAPACITY_STUDY_GUEST_COUNTS,
    CAPACITY_STUDY_SCENARIO,
    validate_capacity_study_roster,
)
from world.codex import (
    DEFAULT_MEAL_PREPARATION_SECONDS,
    DEFAULT_MEAL_SLOT_CAPACITY,
    DEFAULT_STAFF_ROOM_OFFER_RESPONSE_SECONDS,
)
from world.decision import DecisionError
from world.models import Run, RunCommand, RunRuntimeLease
from world.people.roster_validation import (
    StaffRosterValidationRequest,
    _staff_roster_analysis_payload,
    analyze_staff_roster,
)
from world.provider_catalog import DECISION_PROVIDER_CATALOG, DEFAULT_DECISION_PROVIDER
from world.restaurant_tables import (
    DEFAULT_RESTAURANT_TABLE_CAPACITIES,
    restaurant_table_definitions,
)
from world.run_schedule import resolve_run_schedule
from world.scenario import (
    MANAGEMENT_COVERAGE_CONTROL_SCENARIO,
    MANAGEMENT_COVERAGE_EXPERIMENTAL_SCENARIO,
    MAX_SUPPORTED_PERSON_COUNT,
    MINIMUM_PERSON_COUNT,
    RATIO_STAFFED_HOTEL_SCENARIO,
    STORM_HOTEL_SCENARIO,
    validate_scenario_population,
)
from world.scenario_catalog import resolve_scenario
from world.scenario_contract import (
    DEFAULT_GUEST_ROOM_CLEANING_SECONDS,
    DEFAULT_RECEPTION_SERVICE_CAPACITY,
    GUEST_ROOM_CLEANING_DURATION_OPTIONS_SECONDS,
    RECEPTION_SERVICE_CAPACITY_VALUES,
)
from world.services import create_run, serialize_run
from world.runs.projections import run_list_summaries
from world.v3.hotel import HotelSettings, HotelStart
from world.v3.persistence import create_run as create_declared_v3_run


@csrf_exempt
@require_http_methods(["GET", "POST"])
def run_list(request):
    if request.method == "GET":
        return JsonResponse({"runs": run_list_summaries()})
    try:
        body = _body(request)
        provider = body.get("provider", DEFAULT_DECISION_PROVIDER.value)
        scenario = body.get("scenario", STORM_HOTEL_SCENARIO)
        person_count = body.get("person_count", 12)
        meal_slot_capacity = body.get("meal_slot_capacity", DEFAULT_MEAL_SLOT_CAPACITY)
        meal_preparation_seconds = body.get(
            "meal_preparation_seconds", DEFAULT_MEAL_PREPARATION_SECONDS
        )
        guest_room_cleaning_seconds = body.get(
            "guest_room_cleaning_seconds", DEFAULT_GUEST_ROOM_CLEANING_SECONDS
        )
        reception_service_capacity = body.get(
            "reception_service_capacity",
            DEFAULT_RECEPTION_SERVICE_CAPACITY,
        )
        staff_room_offer_response_seconds = body.get(
            "staff_room_offer_response_seconds",
            DEFAULT_STAFF_ROOM_OFFER_RESPONSE_SECONDS,
        )
        restaurant_table_capacities = body.get(
            "restaurant_table_capacities",
            DEFAULT_RESTAURANT_TABLE_CAPACITIES,
        )
        table_definitions = restaurant_table_definitions(restaurant_table_capacities)
        restaurant_table_capacities = [
            table.seat_capacity for table in table_definitions
        ]
        seed = body.get("seed")
        staff_room_time_sharing_enabled = body.get(
            "staff_room_time_sharing_enabled", False
        )
        if not isinstance(provider, str) or provider not in {
            code.value for code in DECISION_PROVIDER_CATALOG
        }:
            raise DecisionError(
                "invalid_provider",
                "Provider must be selected from the decision provider catalog",
            )
        if resolve_scenario(scenario) is None:
            raise ValueError(
                "scenario must be one of the supported storm-hotel variants"
            )
        ratio_scenario = scenario == RATIO_STAFFED_HOTEL_SCENARIO
        capacity_study_scenario = scenario == CAPACITY_STUDY_SCENARIO
        staff_roster = None
        analysis = None
        guest_count = None
        staff_room_count = body.get("staff_room_count", None if ratio_scenario else 0)
        if ratio_scenario:
            if "person_count" in body:
                raise ValueError(
                    "person_count is derived from staff_roster for ratio runs"
                )
            if "guest_count" in body:
                raise ValueError(
                    "guest_count is derived from staff_roster for ratio runs"
                )
            parsed_roster = StaffRosterValidationRequest.model_validate(
                {
                    "staff_roster": body.get("staff_roster"),
                    "schedule": body.get("schedule", {}),
                    "staff_room_count": staff_room_count,
                }
            )
            staff_roster = parsed_roster.staff_roster
            analysis = analyze_staff_roster(
                staff_roster,
                resolve_run_schedule(parsed_roster.schedule),
                staff_room_count=parsed_roster.staff_room_count,
            )
            if analysis.structural_errors:
                raise ValueError(
                    "staff_roster has structural errors: "
                    + "; ".join(error.message for error in analysis.structural_errors)
                )
            if not analysis.ratio_run_creation_supported:
                raise ValueError(analysis.ratio_run_creation_reason)
            person_count = None
        elif capacity_study_scenario:
            if "person_count" in body:
                raise ValueError("person_count is not accepted for capacity_study")
            if type(seed) is not int:
                raise ValueError(
                    "an explicit integer seed is required for capacity_study"
                )
            if "guest_count" not in body:
                raise ValueError("guest_count is required for capacity_study")
            guest_count = body["guest_count"]
            if (
                type(guest_count) is not int
                or guest_count not in CAPACITY_STUDY_GUEST_COUNTS
            ):
                raise ValueError(
                    "guest_count must be one of the supported capacity-study values: 60 or 80"
                )
            if not isinstance(body.get("schedule"), dict):
                raise ValueError(
                    "schedule must be supplied as an object for capacity_study"
                )
            parsed_roster = StaffRosterValidationRequest.model_validate(
                {
                    "staff_roster": body.get("staff_roster"),
                    "schedule": body["schedule"],
                    "staff_room_count": staff_room_count,
                }
            )
            staff_roster = parsed_roster.staff_roster
            resolved_schedule = resolve_run_schedule(parsed_roster.schedule)
            validate_capacity_study_roster(
                staff_roster,
                guest_count=guest_count,
                schedule=resolved_schedule,
                population_limit=MAX_SUPPORTED_PERSON_COUNT,
            )
            person_count = None
        elif "guest_count" in body:
            raise ValueError("guest_count is supported only for capacity_study")
        if (
            (
                not ratio_scenario
                and not capacity_study_scenario
                and type(person_count) is not int
            )
            or type(meal_slot_capacity) is not int
            or type(meal_preparation_seconds) is not int
            or type(guest_room_cleaning_seconds) is not int
            or type(reception_service_capacity) is not int
            or type(staff_room_offer_response_seconds) is not int
            or (seed is not None and type(seed) is not int)
        ):
            raise ValueError(
                "person count, meal settings, cleaning duration, offer response duration and any supplied seed "
                "must be integers"
            )
        if type(staff_room_time_sharing_enabled) is not bool:
            raise ValueError("staff_room_time_sharing_enabled must be a boolean")
        if staff_room_time_sharing_enabled and (
            scenario
            not in {
                MANAGEMENT_COVERAGE_CONTROL_SCENARIO,
                MANAGEMENT_COVERAGE_EXPERIMENTAL_SCENARIO,
            }
            or body.get("staff_room_count", 0) != 6
        ):
            raise ValueError(
                "staff room time-sharing requires a six-room management coverage scenario"
            )
        if (
            not ratio_scenario
            and not capacity_study_scenario
            and not MINIMUM_PERSON_COUNT <= person_count <= MAX_SUPPORTED_PERSON_COUNT
        ):
            raise ValueError(
                f"person_count must be between {MINIMUM_PERSON_COUNT} and {MAX_SUPPORTED_PERSON_COUNT}"
            )
        if not ratio_scenario and not capacity_study_scenario:
            validate_scenario_population(scenario, person_count)
        if staff_room_offer_response_seconds <= 0:
            raise ValueError(
                "staff_room_offer_response_seconds must be a positive integer"
            )
        if (
            guest_room_cleaning_seconds
            not in GUEST_ROOM_CLEANING_DURATION_OPTIONS_SECONDS
        ):
            raise ValueError(
                "guest_room_cleaning_seconds must be a supported cleaning duration"
            )
        if reception_service_capacity not in RECEPTION_SERVICE_CAPACITY_VALUES:
            raise ValueError(
                "reception_service_capacity must be one of the supported values: 1 or 2"
            )
        if seed is not None and not 0 <= seed < 2**31:
            raise ValueError("seed must be an integer from 0 through 2147483647")
        run = create_run(
            person_count=person_count,
            guest_count=guest_count,
            seed=seed,
            provider=provider,
            scenario=scenario,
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
            staff_room_time_sharing_enabled=staff_room_time_sharing_enabled,
        )
        payload = serialize_run(run)
        if ratio_scenario:
            payload.update(_staff_roster_analysis_payload(analysis))
        return JsonResponse(payload, status=201)
    except (DecisionError, ValueError, DatabaseError) as error:
        return _error(error)


@csrf_exempt
@require_http_methods(["POST"])
def create_v3_run(request):
    """Create a declared v3 hotel without the v2 scenario/bootstrap path."""
    try:
        body = _body(request)
        if set(body) != {"start", "settings"}:
            raise ValueError("v3 Run creation requires exactly start and settings")
        start_data = body["start"]
        settings_data = body["settings"]
        if not isinstance(start_data, dict) or not isinstance(settings_data, dict):
            raise ValueError("start and settings must be objects")
        if set(start_data) != {
                "code", "start_time", "guest_count", "cook_count", "housekeeper_count",
        }:
            raise ValueError("start must declare code, start_time, guest_count, cook_count, and housekeeper_count")
        if set(settings_data) - {
                "meal_preparation_seconds", "room_cleaning_seconds", "restaurant_tables", "seed",
        }:
            raise ValueError("settings contain unsupported v3 fields")
        start = HotelStart(**start_data)
        settings = HotelSettings(**settings_data)
        run = create_declared_v3_run(start, settings)
        return JsonResponse({
            "id": run.pk,
            "execution_version": run.execution_version,
            "scenario": run.scenario,
            "status": run.status,
            "simulation_time": run.simulation_time,
            "revision": run.revision,
            "seed": run.seed,
            "configuration": run.v3_configuration,
            "people_count": run.people.count(),
            "location_count": run.locations.count(),
            "restaurant_table_count": run.restaurant_tables.count(),
        }, status=201)
    except (TypeError, DecisionError, ValueError, DatabaseError) as error:
        return _error(error)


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
            if (
                type(value) is not int
                or value not in GUEST_ROOM_CLEANING_DURATION_OPTIONS_SECONDS
            ):
                raise ValueError(
                    "guest_room_cleaning_seconds must be a supported cleaning duration"
                )
            settings["guest_room_cleaning_seconds"] = value
        if "reception_service_capacity" in body:
            value = body["reception_service_capacity"]
            if type(value) is not int or value not in RECEPTION_SERVICE_CAPACITY_VALUES:
                raise ValueError(
                    "reception_service_capacity must be one of the supported values: 1 or 2"
                )
            settings["reception_service_capacity"] = value
        with transaction.atomic():
            run = Run.objects.select_for_update().filter(pk=run_id).first()
            if run is None:
                return JsonResponse({"error": "not_found"}, status=404)
            if run.status != Run.Status.READY:
                return JsonResponse(
                    {
                        "error": "run_settings_frozen",
                        "message": "Sandbox settings can only change while a Run is READY",
                    },
                    status=409,
                )
            changed_settings = {
                field: value
                for field, value in settings.items()
                if getattr(run, field) != value
            }
            if changed_settings:
                now = timezone.now()
                lease = (
                    RunRuntimeLease.objects.select_for_update().filter(run=run).first()
                )
                has_live_owner = bool(
                    lease is not None
                    and lease.owner_id is not None
                    and lease.lease_expires_at is not None
                    and lease.lease_expires_at > now
                )
                has_pending_commands = RunCommand.objects.filter(
                    run=run,
                    status__in=(RunCommand.Status.QUEUED, RunCommand.Status.RUNNING),
                ).exists()
                if has_live_owner or has_pending_commands:
                    return JsonResponse(
                        {
                            "error": "run_settings_frozen",
                            "message": "Sandbox settings cannot change while Run commands or an owner are active",
                        },
                        status=409,
                    )
                for field, value in changed_settings.items():
                    setattr(run, field, value)
                run.revision += 1
                run.save(update_fields=[*changed_settings, "revision"])
        return JsonResponse(serialize_run(run))
    except (ValueError, DatabaseError) as error:
        return _error(error)

from django.db import DatabaseError
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from world.api.http import _body, _error
from world.decision import DecisionError
from world.models import Run
from world.provider_catalog import DECISION_PROVIDER_CATALOG, DEFAULT_DECISION_PROVIDER
from world.runs.projections import run_list_summaries
from world.v3.hotel import HotelSettings, HotelStart, setup_configuration_payload
from world.v3.persistence import create_run as create_declared_v3_run


@csrf_exempt
@require_http_methods(["GET"])
def run_list(request):
    return JsonResponse({"runs": run_list_summaries()})


@csrf_exempt
@require_http_methods(["GET"])
def v3_setup(request):
    return JsonResponse(setup_configuration_payload())


@csrf_exempt
@require_http_methods(["POST"])
def create_v3_run(request):
    """Create a declared v3 hotel without the v2 scenario/bootstrap path."""
    try:
        body = _body(request)
        if not {"start", "settings"} <= set(body) or set(body) - {"start", "settings", "provider"}:
            raise ValueError("v3 Run creation requires start and settings, with optional provider")
        provider = body.get("provider", DEFAULT_DECISION_PROVIDER.value)
        if not isinstance(provider, str) or provider not in {
                code.value for code in DECISION_PROVIDER_CATALOG}:
            raise DecisionError("invalid_provider", "Provider must be selected from the decision provider catalog")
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
        run.provider = provider
        run.save(update_fields=["provider"])
        from world.v3.projections import serialize_run as serialize_v3_run

        payload = serialize_v3_run(run)
        payload["configuration"] = run.v3_configuration
        return JsonResponse(payload, status=201)
    except (TypeError, DecisionError, ValueError, DatabaseError) as error:
        return _error(error)

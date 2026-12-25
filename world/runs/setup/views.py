import hashlib
import json
from dataclasses import asdict

from django.db import DatabaseError
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from world.api.http import _body, _error
from world.decision import DecisionError
from world.models import Run
from world.provider_catalog import DECISION_PROVIDER_CATALOG, DEFAULT_DECISION_PROVIDER
from world.runs.projections import run_list_summaries
from world.scenarios.catalog import resolve_scenario
from world.scenarios.contracts import ScenarioName
from world.v3.hotel import HotelSettings, HotelStart, setup_configuration_payload
from world.v3.persistence import create_run as create_declared_v3_run


@csrf_exempt
@require_http_methods(["GET"])
def run_list(request):
    allowed = {"limit", "before_id", "status", "execution_version", "provider", "scenario_prefix"}
    if any(name not in allowed for name in request.GET):
        return JsonResponse({"error": "invalid_request", "message": "Unknown run-list filter"}, status=400)
    try:
        limit = _query_integer(request, "limit", default=50, minimum=1, maximum=50)
        before_id = _query_integer(request, "before_id", minimum=1)
        status = _query_single(request, "status")
        execution_version = _query_single(request, "execution_version")
        provider = _query_single(request, "provider")
        scenario_prefix = _query_single(request, "scenario_prefix")
        if status is not None and status not in Run.Status.values:
            raise ValueError("status is not a supported Run status")
        if execution_version is not None and execution_version not in Run.ExecutionVersion.values:
            raise ValueError("execution_version is not supported")
        if provider is not None and provider not in {item.value for item in DECISION_PROVIDER_CATALOG}:
            raise ValueError("provider is not supported")
        if scenario_prefix is not None and not 1 <= len(scenario_prefix) <= 100:
            raise ValueError("scenario_prefix must contain 1 to 100 characters")
    except ValueError as error:
        return JsonResponse({"error": "invalid_request", "message": str(error)}, status=400)
    return JsonResponse(run_list_summaries(
        limit=limit,
        before_id=before_id,
        status=status,
        execution_version=execution_version,
        provider=provider,
        scenario_prefix=scenario_prefix,
    ))


def _query_single(request, name):
    values = request.GET.getlist(name)
    if len(values) > 1:
        raise ValueError(f"{name} must be supplied once")
    return values[0] if values else None


def _query_integer(request, name, *, default=None, minimum, maximum=None):
    values = request.GET.getlist(name)
    if len(values) > 1:
        raise ValueError(f"{name} must be supplied once")
    if not values:
        return default
    raw = values[0]
    if not raw.isascii() or not raw.isdigit():
        raise ValueError(f"{name} must be a positive integer")
    value = int(raw)
    if value < minimum or (maximum is not None and value > maximum):
        if maximum is None:
            raise ValueError(f"{name} must be at least {minimum}")
        raise ValueError(f"{name} must be between {minimum} and {maximum}")
    return value


@csrf_exempt
@require_http_methods(["GET"])
def v3_setup(request):
    return JsonResponse(setup_configuration_payload())


def _v3_creation_response(run, *, status, replay=False):
    from world.v3.projections import serialize_run as serialize_v3_run

    payload = serialize_v3_run(run)
    payload["configuration"] = run.v3_configuration
    if replay:
        payload["idempotent_replay"] = True
    return JsonResponse(payload, status=status)


def _idempotency_conflict():
    return JsonResponse({
        "error": "idempotency_key_conflict",
        "message": "This creation key was already used with a different effective configuration",
    }, status=409)


@csrf_exempt
@require_http_methods(["POST"])
def v3_run_by_creation_key(request):
    from world.mcp_identity import is_loopback_request

    if not is_loopback_request(request):
        return JsonResponse({"error": "not_found"}, status=404)
    key = request.headers.get("Idempotency-Key")
    try:
        if key is None or not 1 <= len(key) <= 128 or key.strip() != key:
            raise ValueError("Idempotency-Key must contain 1 to 128 characters without surrounding spaces")
        _, _, _, payload_hash = _validated_v3_creation(_body(request), key)
    except (TypeError, DecisionError, ValueError) as error:
        return _error(error)
    run = Run.objects.filter(creation_idempotency_key=key).first()
    if run is None:
        return JsonResponse({"error": "not_found"}, status=404)
    if run.creation_payload_hash != payload_hash:
        return _idempotency_conflict()
    return _v3_creation_response(run, status=200, replay=True)


def _validated_v3_creation(body, key):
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
            "meal_preparation_seconds", "meal_eating_seconds", "room_cleaning_seconds", "restaurant_tables", "seed",
    }:
        raise ValueError("settings contain unsupported v3 fields")
    preset = resolve_scenario(start_data.get("code"))
    if (preset is None or preset.code != ScenarioName.FIRST_HOTEL
            or preset.purpose != "product" or "setup" not in preset.audiences):
        raise ValueError("start.code must be a supported v3 product start")
    start = HotelStart(**start_data)
    settings = HotelSettings(**settings_data)
    if key is not None and (
            not 1 <= len(key) <= 128 or key.strip() != key):
        raise ValueError("Idempotency-Key must contain 1 to 128 characters without surrounding spaces")
    canonical = json.dumps({
        "provider": provider,
        "start": asdict(start),
        "settings": asdict(settings),
    }, sort_keys=True, separators=(",", ":"))
    payload_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return start, settings, provider, payload_hash


@csrf_exempt
@require_http_methods(["POST"])
def create_v3_run(request):
    """Create a declared v3 hotel without the v2 scenario/bootstrap path."""
    key = request.headers.get("Idempotency-Key")
    payload_hash = None
    try:
        start, settings, provider, payload_hash = _validated_v3_creation(_body(request), key)
        if key is not None:
            existing = Run.objects.filter(creation_idempotency_key=key).first()
            if existing is not None:
                if existing.creation_payload_hash != payload_hash:
                    return _idempotency_conflict()
                return _v3_creation_response(existing, status=200, replay=True)

        from django.db import transaction
        with transaction.atomic():
            run = create_declared_v3_run(start, settings)
            run.provider = provider
            run.creation_idempotency_key = key
            run.creation_payload_hash = payload_hash if key is not None else None
            run.save(update_fields=[
                "provider", "creation_idempotency_key", "creation_payload_hash",
            ])
        return _v3_creation_response(run, status=201)
    except DatabaseError as error:
        if key is not None:
            existing = Run.objects.filter(creation_idempotency_key=key).first()
            if existing is not None:
                if existing.creation_payload_hash == payload_hash:
                    return _v3_creation_response(existing, status=200, replay=True)
                return _idempotency_conflict()
        return _error(error)
    except (TypeError, DecisionError, ValueError) as error:
        return _error(error)

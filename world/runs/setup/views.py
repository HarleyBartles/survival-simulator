from django.db import DatabaseError
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from world.api.http import _body, _error
from world.decision import DecisionError
from world.models import Run
from world.provider_catalog import DECISION_PROVIDER_CATALOG
from world.runs.projections import run_list_summaries
from world.v3.hotel import setup_configuration_payload
from world.v3.persistence import create_run as create_declared_v3_run
from world.runs.setup.creation import (
    creation_intent_matches_run,
    parse_v3_creation_intent,
    resolve_v3_creation_intent,
)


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
        intent = parse_v3_creation_intent(_body(request))
    except (TypeError, DecisionError, ValueError) as error:
        return _error(error)
    run = Run.objects.filter(creation_idempotency_key=key).first()
    if run is None:
        return JsonResponse({"error": "not_found"}, status=404)
    if not creation_intent_matches_run(run, intent):
        return _idempotency_conflict()
    return _v3_creation_response(run, status=200, replay=True)


@csrf_exempt
@require_http_methods(["POST"])
def create_v3_run(request):
    """Create a declared v3 hotel without the v2 scenario/bootstrap path."""
    key = request.headers.get("Idempotency-Key")
    try:
        if key is not None and (not 1 <= len(key) <= 128 or key.strip() != key):
            raise ValueError("Idempotency-Key must contain 1 to 128 characters without surrounding spaces")
        intent = parse_v3_creation_intent(_body(request))
        if key is not None:
            existing = Run.objects.filter(creation_idempotency_key=key).first()
            if existing is not None:
                if creation_intent_matches_run(existing, intent):
                    return _v3_creation_response(existing, status=200, replay=True)
                return _idempotency_conflict()

        creation = resolve_v3_creation_intent(intent)

        from django.db import transaction
        with transaction.atomic():
            run = create_declared_v3_run(creation.start, creation.settings)
            run.provider = creation.provider
            run.creation_idempotency_key = key
            run.creation_payload_hash = creation.intent_hash if key is not None else None
            run.save(update_fields=[
                "provider", "creation_idempotency_key", "creation_payload_hash",
            ])
        return _v3_creation_response(run, status=201)
    except DatabaseError as error:
        if key is not None:
            existing = Run.objects.filter(creation_idempotency_key=key).first()
            if existing is not None:
                if creation_intent_matches_run(existing, intent):
                    return _v3_creation_response(existing, status=200, replay=True)
                return _idempotency_conflict()
        return _error(error)
    except (TypeError, DecisionError, ValueError) as error:
        return _error(error)

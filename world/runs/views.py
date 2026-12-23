from django.http import JsonResponse
from django.db import transaction
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods
from pydantic import ValidationError

from world.api.http import _body, _error
from world.decision import DecisionError
from world.models import Run, RunCommand
from world.run_runtime_commands import RunCommandConflict, submit_run_command
from world.runs.projections import serialize_run


@csrf_exempt
@require_http_methods(["GET"])
def run_detail(request, run_id):
    run = Run.objects.filter(pk=run_id).first()
    if run is None:
        return JsonResponse({"error": "not_found"}, status=404)
    if run.execution_version == Run.ExecutionVersion.V3:
        from world.v3.projections import serialize_run as serialize_v3_run

        return JsonResponse(serialize_v3_run(run))
    return JsonResponse(serialize_run(run))


@csrf_exempt
@require_http_methods(["GET"])
@transaction.atomic
def run_mcp_summary(request, run_id):
    from world.mcp_identity import is_loopback_request

    if not is_loopback_request(request):
        return JsonResponse({"error": "not_found"}, status=404)
    run = Run.objects.select_for_update().filter(pk=run_id).first()
    if run is None:
        return JsonResponse({"error": "not_found"}, status=404)
    from world.runs.mcp_projection import mcp_run_summary

    try:
        return JsonResponse(mcp_run_summary(run))
    except ValueError as error:
        return JsonResponse({"error": "historical_run_read_only", "message": str(error)}, status=409)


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
        if (run.execution_version == Run.ExecutionVersion.V3
                and body.get("action") in {"housekeeping_start", "housekeeping_stop"}):
            raise DecisionError("person_choice_required",
                                "Housekeeping work and guest stop choices use the affected person's D1 choice")
        if run.execution_version == Run.ExecutionVersion.V3 and body.get("action") == "housekeeping_consent":
            action = body["action"]
            allowed = {"action", "visit_id", "person_id", "response"}
            if (set(body) != allowed or any(type(body.get(key)) is not int for key in
                    ("person_id",) if key in allowed)
                    or (action == "housekeeping_consent"
                        and (type(body.get("visit_id")) is not int
                             or body.get("response") not in {"allow", "refuse", "ignore"}))):
                raise ValueError("housekeeping command fields are invalid")
            command = _enqueue_run_command(
                request, run, RunCommand.Kind.RESOLVE, body,
                validate=lambda locked_run: _require_v3_housekeeping_action(locked_run, body),
            )
            return JsonResponse(command, status=202)
        if run.execution_version == Run.ExecutionVersion.V3 and body.get("action") == "restaurant_departure":
            if (set(body) != {"action", "order_id", "person_id"}
                    or type(body.get("order_id")) is not int
                    or type(body.get("person_id")) is not int):
                raise ValueError("restaurant_departure requires integer order_id and person_id")
            command = _enqueue_run_command(
                request, run, RunCommand.Kind.RESOLVE, body,
                validate=lambda locked_run: _require_v3_guest_departure(locked_run, body),
            )
            return JsonResponse(command, status=202)
        if run.execution_version == Run.ExecutionVersion.V3 and body:
            raise ValueError("resolve contains an unsupported v3 action or fields")
        command = _enqueue_run_command(
            request, run, RunCommand.Kind.RESOLVE, body,
            validate=_require_pending_decision_boundary,
        )
        return JsonResponse(command, status=202)
    except (DecisionError, RunCommandConflict, ValueError, ValidationError) as error:
        return _error(error)


def _require_v3_housekeeping_action(run, payload):
    if run.execution_version != Run.ExecutionVersion.V3:
        raise DecisionError("wrong_execution_version", "Housekeeping requires a v3 Run")
    from world.models import Person, V3HousekeepingVisit

    if not V3HousekeepingVisit.objects.filter(
            pk=payload["visit_id"], run=run,
            status__in=(V3HousekeepingVisit.Status.ACCESS_PENDING,),
            consents__occupant_id=payload["person_id"],
    ).exists():
        raise DecisionError("housekeeping_consent_unavailable",
                            "Occupant has no answerable room visit")


def _require_v3_guest_departure(run, payload):
    if run.execution_version != Run.ExecutionVersion.V3:
        raise DecisionError("wrong_execution_version", "Restaurant departure requires a v3 Run")
    from world.models import V3RestaurantOrder

    if not V3RestaurantOrder.objects.filter(
            pk=payload["order_id"], run=run, person_id=payload["person_id"],
            status=V3RestaurantOrder.Status.PREPARING,
    ).exists():
        raise DecisionError("restaurant_order_unavailable",
                            "Guest has no meal currently being prepared")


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
    if run.execution_version == Run.ExecutionVersion.V3:
        from world.v3.choices import next_choice_available

        if not next_choice_available(run):
            raise DecisionError("no_pending_boundary", "There is no v3 owner choice to resolve")
        if RunCommand.objects.filter(
                run=run, kind=RunCommand.Kind.RESOLVE,
                status__in=(RunCommand.Status.QUEUED, RunCommand.Status.RUNNING),
        ).exists():
            raise DecisionError("resolve_in_progress", "A decision resolve command is already queued or running")
        return
    raise DecisionError("historical_run_read_only",
                        "V2 Runs retain historical reads and cannot be advanced or resolved.")

def _require_advanceable(run):
    if run.execution_version == Run.ExecutionVersion.V3:
        from world.v3.choices import next_choice_available

        if next_choice_available(run):
            raise DecisionError("person_choice_due", "Resolve the available v3 person choice before advancing")
        if RunCommand.objects.filter(
                run=run, kind=RunCommand.Kind.ADVANCE,
                status__in=(RunCommand.Status.QUEUED, RunCommand.Status.RUNNING),
        ).exists():
            raise DecisionError("advance_in_progress", "A Run advance command is already queued or running")
        return
    raise DecisionError("historical_run_read_only",
                        "V2 Runs retain historical reads and cannot be advanced or resolved.")

def _require_pauseable(run):
    if run.execution_version != Run.ExecutionVersion.V3:
        raise DecisionError("historical_run_read_only", "V2 Runs are available for historical reads only.")
    raise DecisionError("v3_command_unavailable", "Pause is not implemented for v3 Runs yet.")

def _require_resumeable(run, payload):
    if run.execution_version != Run.ExecutionVersion.V3:
        raise DecisionError("historical_run_read_only", "V2 Runs are available for historical reads only.")
    raise DecisionError("v3_command_unavailable", "Resume is not implemented for v3 Runs yet.")

@require_http_methods(["GET"])
def run_command_status(request, run_id, command_id):
    command = RunCommand.objects.filter(run_id=run_id, command_id=command_id).first()
    if command is None:
        return JsonResponse({"error": "not_found"}, status=404)
    return JsonResponse({"command_id": str(command.command_id), "status": command.status,
                         "result": command.result, "error_code": command.error_code or None})


@require_http_methods(["GET"])
def run_command_by_key(request, run_id):
    from world.mcp_identity import is_loopback_request

    if not is_loopback_request(request):
        return JsonResponse({"error": "not_found"}, status=404)
    values = request.GET.getlist("idempotency_key")
    if len(values) != 1 or not 1 <= len(values[0]) <= 128:
        return JsonResponse({"error": "invalid_request",
                             "message": "idempotency_key must contain 1 to 128 characters"},
                            status=400)
    command = RunCommand.objects.filter(
        run_id=run_id, idempotency_key=values[0],
    ).first()
    if command is None:
        return JsonResponse({"error": "not_found"}, status=404)
    return JsonResponse({"command_id": str(command.command_id), "status": command.status,
                         "result": command.result, "error_code": command.error_code or None})

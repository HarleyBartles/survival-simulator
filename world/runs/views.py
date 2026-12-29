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
        expected_snapshot = None
        snapshot_fields = {"expected_revision", "expected_decision_state_version"}
        if snapshot_fields.intersection(body):
            if set(body) != snapshot_fields:
                raise ValueError("resolve snapshot requires both expected version fields")
            if any(type(body[field]) is not int or body[field] < 0 for field in snapshot_fields):
                raise ValueError("resolve snapshot versions must be non-negative integers")
            expected_snapshot = (
                body["expected_revision"], body["expected_decision_state_version"],
            )
        if run.execution_version == Run.ExecutionVersion.V3 and body and expected_snapshot is None:
            raise ValueError("resolve contains an unsupported v3 action or fields")
        command = _enqueue_run_command(
            request, run, RunCommand.Kind.RESOLVE, {},
            validate=lambda locked_run: _require_pending_decision_boundary(
                locked_run, expected_snapshot=expected_snapshot,
            ),
        )
        return JsonResponse(command, status=202)
    except (DecisionError, RunCommandConflict, ValueError, ValidationError) as error:
        return _error(error)


def _require_v3_housekeeping_action(run, payload):
    if run.execution_version != Run.ExecutionVersion.V3:
        raise DecisionError("wrong_execution_version", "Housekeeping requires a v3 Run")
    _require_v3_resolve_allowed(run)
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
    _require_v3_resolve_allowed(run)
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

def _require_pending_decision_boundary(run, *, expected_snapshot=None):
    if run.execution_version == Run.ExecutionVersion.V3:
        if (expected_snapshot is not None
                and expected_snapshot != (run.revision, run.decision_state_version)):
            raise DecisionError(
                "stale_snapshot",
                "Run decision state changed since get_run; refresh before resolving.",
            )
        _require_v3_resolve_allowed(run)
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
        _require_v3_active(run)
        if run.status == Run.Status.PAUSED:
            raise DecisionError("run_paused", "Resume the v3 Run before advancing")
        if _transition_pending(run, RunCommand.Kind.PAUSE):
            raise DecisionError("pause_in_progress", "A Run pause command is already queued or running")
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
    _require_v3_active(run)
    if run.status == Run.Status.PAUSED:
        raise DecisionError("run_paused", "The v3 Run is already paused")
    if _transition_pending(run, RunCommand.Kind.PAUSE):
        raise DecisionError("pause_in_progress", "A Run pause command is already queued or running")

def _require_resumeable(run, payload):
    if run.execution_version != Run.ExecutionVersion.V3:
        raise DecisionError("historical_run_read_only", "V2 Runs are available for historical reads only.")
    if run.status != Run.Status.PAUSED:
        raise DecisionError("run_not_paused", "Only a paused v3 Run can be resumed")
    if _transition_pending(run, RunCommand.Kind.RESUME):
        raise DecisionError("resume_in_progress", "A Run resume command is already queued or running")
    end_reached = (
        run.observation_end_seconds is not None
        and run.simulation_time >= run.observation_end_seconds
    )
    if end_reached and "observation_end_seconds" not in payload:
        raise DecisionError(
            "observation_window_ended",
            "Choose a later observation end or explicitly clear the observation end",
        )
    if "observation_end_seconds" in payload:
        requested_end = payload["observation_end_seconds"]
        if (requested_end is not None
                and (type(requested_end) is not int or requested_end <= run.simulation_time)):
            raise ValueError("observation_end_seconds must be null or an integer after the current simulation time")
        if (not end_reached and run.observation_end_seconds is not None
                and requested_end != run.observation_end_seconds):
            raise DecisionError(
                "observation_window_active",
                "An active observation end can change only after its boundary is reached",
            )

def _require_v3_active(run):
    if run.status == Run.Status.COMPLETE:
        raise DecisionError("run_complete", "A complete v3 Run cannot accept lifecycle commands")

def _require_v3_resolve_allowed(run):
    _require_v3_active(run)
    if run.status == Run.Status.PAUSED:
        raise DecisionError("run_paused", "Resume the v3 Run before resolving decisions")
    if _transition_pending(run, RunCommand.Kind.PAUSE):
        raise DecisionError("pause_in_progress", "A Run pause command is already queued or running")

def _transition_pending(run, kind):
    return RunCommand.objects.filter(
        run=run, kind=kind,
        status__in=(RunCommand.Status.QUEUED, RunCommand.Status.RUNNING),
    ).exists()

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
    return JsonResponse({"command_id": str(command.command_id), "kind": command.kind,
                         "status": command.status,
                         "result": command.result, "error_code": command.error_code or None})

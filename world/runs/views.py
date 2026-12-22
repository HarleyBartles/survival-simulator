from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods
from pydantic import ValidationError

from world.api.http import _body, _error
from world.decision import DecisionError
from world.models import Boundary, Run, RunCommand
from world.run_runtime_commands import RunCommandConflict, submit_run_command
from world.services import _require_current_ruleset, serialize_run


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
@require_http_methods(["POST"])
def run_resolve(request, run_id):
    run = Run.objects.filter(pk=run_id).first()
    if run is None:
        return JsonResponse({"error": "not_found"}, status=404)
    try:
        body = _body(request)
        if "provider" in body:
            raise DecisionError("provider_fixed_to_run", "Decision provider is fixed when a run is created")
        if run.execution_version == Run.ExecutionVersion.V3 and body.get("action") == "restaurant_arrival":
            unknown = set(body) - {"action", "person_id"}
            if unknown or type(body.get("person_id")) is not int:
                raise ValueError("restaurant_arrival requires only an integer person_id")
            command = _enqueue_run_command(
                request, run, RunCommand.Kind.RESOLVE, body,
                validate=lambda locked_run: _require_v3_guest_arrival(locked_run, body),
            )
            return JsonResponse(command, status=202)
        if run.execution_version == Run.ExecutionVersion.V3 and body.get("action") in {
                "housekeeping_start", "housekeeping_consent"}:
            action = body["action"]
            allowed = ({"action", "person_id"} if action == "housekeeping_start"
                       else {"action", "visit_id", "person_id", "response"})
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
        command = _enqueue_run_command(
            request, run, RunCommand.Kind.RESOLVE, body,
            validate=_require_pending_decision_boundary,
        )
        return JsonResponse(command, status=202)
    except (DecisionError, RunCommandConflict, ValueError, ValidationError) as error:
        return _error(error)


def _require_v3_guest_arrival(run, payload):
    if run.execution_version != Run.ExecutionVersion.V3:
        raise DecisionError("wrong_execution_version", "Guest arrival requires a v3 Run")
    from world.models import Person, V3RestaurantOrder

    guest = Person.objects.filter(
        pk=payload["person_id"], run=run, role=Person.Role.GUEST,
    ).first()
    if guest is None or guest.location.code == "restaurant":
        raise DecisionError("guest_unavailable", "Guest is not available to arrive at the restaurant")
    if V3RestaurantOrder.objects.filter(
            run=run, person=guest,
            status__in=(V3RestaurantOrder.Status.WAITING, V3RestaurantOrder.Status.SEATED,
                        V3RestaurantOrder.Status.PREPARING, V3RestaurantOrder.Status.READY),
    ).exists():
        raise DecisionError("guest_has_active_order", "Guest already has an active restaurant order")


def _require_v3_housekeeping_action(run, payload):
    if run.execution_version != Run.ExecutionVersion.V3:
        raise DecisionError("wrong_execution_version", "Housekeeping requires a v3 Run")
    from world.models import Person, V3HousekeepingVisit

    if payload["action"] == "housekeeping_start":
        person = Person.objects.filter(
            pk=payload["person_id"], run=run, role=Person.Role.STAFF,
            job_code="housekeeper",
        ).first()
        if person is None:
            raise DecisionError("housekeeper_unavailable", "Person is not this Run's housekeeper")
    elif not V3HousekeepingVisit.objects.filter(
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
        from world.models import V3ChoiceRequest, V3RestaurantOrder

        has_choice = V3ChoiceRequest.objects.filter(
            run=run, status__in=(V3ChoiceRequest.Status.FROZEN,
                                 V3ChoiceRequest.Status.ANSWERED),
        ).exists()
        has_seated_diner = V3RestaurantOrder.objects.filter(
            run=run, status=V3RestaurantOrder.Status.SEATED,
        ).exists()
        if not has_choice and not has_seated_diner:
            raise DecisionError("no_pending_boundary", "There is no v3 owner choice to resolve")
        if RunCommand.objects.filter(
                run=run, kind=RunCommand.Kind.RESOLVE,
                status__in=(RunCommand.Status.QUEUED, RunCommand.Status.RUNNING),
        ).exists():
            raise DecisionError("resolve_in_progress", "A decision resolve command is already queued or running")
        return
    _require_v2_execution_available(run)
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
    if run.execution_version == Run.ExecutionVersion.V3:
        if RunCommand.objects.filter(
                run=run, kind=RunCommand.Kind.ADVANCE,
                status__in=(RunCommand.Status.QUEUED, RunCommand.Status.RUNNING),
        ).exists():
            raise DecisionError("advance_in_progress", "A Run advance command is already queued or running")
        return
    _require_v2_execution_available(run)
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
    _require_v2_execution_available(run)
    _require_current_ruleset(run)

def _require_resumeable(run, payload):
    _require_v2_execution_available(run)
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


def _require_v2_execution_available(run):
    if run.execution_version != Run.ExecutionVersion.V2:
        raise DecisionError(
            "execution_version_unavailable",
            "V3 execution is not available for this Run yet; historical reads remain available",
        )

@require_http_methods(["GET"])
def run_command_status(request, run_id, command_id):
    command = RunCommand.objects.filter(run_id=run_id, command_id=command_id).first()
    if command is None:
        return JsonResponse({"error": "not_found"}, status=404)
    return JsonResponse({"command_id": str(command.command_id), "status": command.status,
                         "result": command.result, "error_code": command.error_code or None})

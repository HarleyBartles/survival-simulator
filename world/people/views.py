from django.http import JsonResponse
from django.db import transaction
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods
from pydantic import ValidationError

from world.api.http import _body

from world.models import Run
from world.people.projections import serialize_person
from world.people.mcp_projection import mcp_person_summary
from world.people.roster_validation import (StaffRosterValidationRequest, _staff_roster_analysis_payload,
                                     analyze_staff_roster)
from world.run_schedule import resolve_run_schedule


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
@require_http_methods(["GET"])
@transaction.atomic
def person_mcp_summary(request, run_id, person_code):
    from world.mcp_identity import is_loopback_request

    if not is_loopback_request(request):
        return JsonResponse({"error": "not_found"}, status=404)
    run = Run.objects.select_for_update().filter(pk=run_id).first()
    if run is None:
        return JsonResponse({"error": "not_found"}, status=404)
    result = mcp_person_summary(run, person_code)
    return JsonResponse(result) if result is not None else JsonResponse({"error": "not_found"}, status=404)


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

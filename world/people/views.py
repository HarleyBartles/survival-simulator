from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from world.models import Run
from world.people.projections import serialize_person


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

from django.http import JsonResponse
from django.views.decorators.http import require_http_methods

from world.catalog.projections import codex_payload


@require_http_methods(["GET"])
def codex(request):
    return JsonResponse(codex_payload())

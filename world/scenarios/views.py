from django.http import JsonResponse
from django.views.decorators.http import require_http_methods

from world.api.http import _error
from world.scenarios.projections import scenario_configuration_payload


@require_http_methods(["GET"])
def scenario_configuration(request):
    audience = request.GET.get("audience", "setup")
    if audience not in {"setup", "tooling"}:
        return _error(ValueError("audience must be one of the supported scenario configuration audiences"))
    return JsonResponse(scenario_configuration_payload(audience))

from django.http import JsonResponse
from django.views.decorators.http import require_http_methods

from world.provider_catalog import (DECISION_PROVIDER_CATALOG, DEFAULT_DECISION_PROVIDER,
                                    DecisionProviderCode)
from world.provider_readiness import decision_provider_readiness


@require_http_methods(["GET"])
def decision_provider_catalog(request):
    readiness = decision_provider_readiness()
    fallback_ready = readiness["fallback_ready"]
    providers = []
    for code, definition in DECISION_PROVIDER_CATALOG.items():
        item = {"code": code.value, "label": definition.label,
                "default": definition.default_for_new_runs}
        if code == DecisionProviderCode.SYSTEM_ONE:
            item.update(readiness)
        elif code == DecisionProviderCode.JEV:
            item.update({"status": "ready" if fallback_ready else "unavailable",
                         "action": "Hosted fallback credentials are configured." if fallback_ready
                         else "Configure the Jev provider credential to enable hosted decisions."})
        else:
            item.update({"status": "ready", "action": "Deterministic local decisions are available."})
        providers.append(item)
    return JsonResponse({"default_provider": DEFAULT_DECISION_PROVIDER.value, "providers": providers})

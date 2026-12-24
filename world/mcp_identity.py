"""Local-only identity endpoint for the configured MCP adapter."""

import ipaddress

from django.conf import settings
from django.http import JsonResponse
from django.views.decorators.http import require_GET


def is_loopback_request(request):
    try:
        return ipaddress.ip_address(request.META.get("REMOTE_ADDR", "")).is_loopback
    except ValueError:
        return False


@require_GET
def identity(request):
    if not is_loopback_request(request):
        return JsonResponse({"error": "not_found"}, status=404)
    return JsonResponse({
        "service": "survival-simulator",
        "database_name": settings.DATABASES["default"]["NAME"],
        "engine": "simpy",
        "schema": "current",
        "capabilities": {"v3_run_creation_idempotency": 1},
    })

"""Local development endpoints for structured collaboration data."""

import ipaddress

from django.conf import settings
from django.http import HttpResponseNotAllowed, JsonResponse

from tools.roadmap_dashboard import build_dashboard_snapshot


def manager_dashboard(request):
    """Return the allowlisted manager snapshot only to loopback development callers."""
    remote_address = request.META.get("REMOTE_ADDR", "")
    try:
        is_loopback = ipaddress.ip_address(remote_address).is_loopback
    except (TypeError, ValueError):
        is_loopback = False
    if not settings.DEBUG or not is_loopback:
        return JsonResponse({"error": "not_found"}, status=404)
    if request.method != "GET":
        return HttpResponseNotAllowed(["GET"])

    response = JsonResponse(build_dashboard_snapshot())
    response["Cache-Control"] = "no-store"
    return response

import json

from django.http import JsonResponse


def _body(request):
    try:
        value = json.loads(request.body or b"{}")
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError("Request body must be valid JSON") from None
    if not isinstance(value, dict):
        raise ValueError("Request body must be a JSON object")
    return value


def _error(error):
    code = getattr(error, "code", "invalid_request")
    status = 502 if code in ("provider_unavailable", "authentication") else (
        400 if code in ("invalid_request", "invalid_provider", "invalid_configuration",
                        "provider_fixed_to_run") else 409)
    return JsonResponse({"error": code, "message": str(error)}, status=status)

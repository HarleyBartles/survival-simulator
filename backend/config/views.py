from django.db import DatabaseError, connection
from django.http import JsonResponse
from django.views.decorators.csrf import ensure_csrf_cookie


def health(request):
    try:
        connection.ensure_connection()
    except DatabaseError:
        return JsonResponse({'status': 'unavailable'}, status=503)
    return JsonResponse({'status': 'ok'})


@ensure_csrf_cookie
def csrf_token(request):
    return JsonResponse({'status': 'ok'})

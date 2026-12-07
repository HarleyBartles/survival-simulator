from django.db import DatabaseError, connection
from django.http import JsonResponse
from django.views.decorators.csrf import ensure_csrf_cookie

from simulation.worker_status import current_worker_status


def health(request):
    try:
        connection.ensure_connection()
        worker = current_worker_status()
    except DatabaseError:
        return JsonResponse({'status': 'unavailable', 'ready': False,
                             'worker': {'available': False, 'state': 'unknown'}}, status=503)
    return JsonResponse({'status': 'ok', 'ready': worker['available'], 'worker': worker})


@ensure_csrf_cookie
def csrf_token(request):
    return JsonResponse({'status': 'ok'})

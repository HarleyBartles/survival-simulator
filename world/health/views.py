from django.db import DatabaseError
from django.db.migrations.exceptions import InconsistentMigrationHistory
from django.http import JsonResponse
from django.views.decorators.http import require_http_methods

from world.middleware import pending_migrations


@require_http_methods(["GET"])
def health(request):
    try:
        pending = pending_migrations()
    except (DatabaseError, InconsistentMigrationHistory):
        return JsonResponse({"status": "unavailable", "database": "mysql", "engine": "simpy",
                             "schema": "unknown"}, status=503)
    if pending:
        return JsonResponse({"status": "unavailable", "database": "mysql", "engine": "simpy",
                             "schema": "migrations_pending", "pending_migrations": pending}, status=503)
    return JsonResponse({"status": "ok", "database": "mysql", "engine": "simpy", "schema": "current"})

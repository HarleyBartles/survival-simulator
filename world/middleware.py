from django.db import DatabaseError, connection
from django.db.migrations.exceptions import InconsistentMigrationHistory
from django.db.migrations.executor import MigrationExecutor
from django.http import JsonResponse


def pending_migrations():
    executor = MigrationExecutor(connection)
    plan = executor.migration_plan(executor.loader.graph.leaf_nodes())
    return [f"{migration.app_label}.{migration.name}" for migration, backwards in plan if not backwards]


class SchemaMigrationGuardMiddleware:
    """Keep API handlers from running against a database behind the code schema."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path not in {"/api/health/", "/api/manager-dashboard/"}:
            try:
                pending = pending_migrations()
            except (DatabaseError, InconsistentMigrationHistory):
                return JsonResponse({
                    "error": "schema_status_unavailable",
                    "message": "The database schema could not be checked. Verify the database and migrations, then restart the backend.",
                }, status=503)
            if pending:
                return JsonResponse({
                    "error": "schema_migrations_pending",
                    "message": "Database migrations are required before the simulation API can run. Run `python manage.py migrate`, then restart the backend.",
                    "pending_migrations": pending,
                }, status=503)
        return self.get_response(request)

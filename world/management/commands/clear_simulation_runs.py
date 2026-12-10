from django.apps import apps
from django.core.management.base import BaseCommand
from django.db import connection, transaction

from world.models import Run


class Command(BaseCommand):
    help = "Delete all local simulation runs and their recorded world state."

    def add_arguments(self, parser):
        parser.add_argument("--yes", action="store_true", help="Skip the confirmation prompt.")

    def handle(self, *args, **options):
        run_count = Run.objects.count()
        if run_count == 0:
            self.stdout.write("No simulation runs to clear.")
            return

        if not options["yes"]:
            confirmation = input(
                f"This clears {run_count} simulation run(s) and all associated world data. Type 'clear' to continue: "
            )
            if confirmation != "clear":
                self.stdout.write("Cancelled; no simulation data was changed.")
                return

        tables = [model._meta.db_table for model in apps.get_app_config("world").get_models()]
        try:
            with connection.cursor() as cursor:
                cursor.execute("SET FOREIGN_KEY_CHECKS=0")
            with transaction.atomic():
                with connection.cursor() as cursor:
                    for table in tables:
                        cursor.execute(f"DELETE FROM {connection.ops.quote_name(table)}")
        finally:
            with connection.cursor() as cursor:
                cursor.execute("SET FOREIGN_KEY_CHECKS=1")

        self.stdout.write(self.style.SUCCESS(f"Cleared {run_count} simulation run(s) and their world data."))

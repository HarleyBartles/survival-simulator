import threading

from django.core.management.base import BaseCommand, CommandError

from world.models import Run
from world.run_runtime_worker import run_worker_loop


class Command(BaseCommand):
    help = "Run the serialized command worker for one simulation Run."

    def add_arguments(self, parser):
        parser.add_argument("run_id", type=int)
        parser.add_argument("--poll-seconds", type=float, default=0.25)

    def handle(self, *args, **options):
        run_id = options["run_id"]
        if not Run.objects.filter(pk=run_id).exists():
            raise CommandError(f"Run {run_id} does not exist")
        if options["poll_seconds"] <= 0:
            raise CommandError("--poll-seconds must be positive")
        self.stdout.write(f"Run runtime worker active for Run {run_id}")
        try:
            run_worker_loop(run_id, poll_seconds=options["poll_seconds"])
        except KeyboardInterrupt:
            self.stdout.write("Stopping Run runtime worker")

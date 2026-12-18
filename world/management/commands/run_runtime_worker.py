import signal
import threading

from django.core.management.base import BaseCommand, CommandError

from world.models import Run
from world.run_runtime_worker import run_runtime_dispatcher_loop, run_worker_loop


class Command(BaseCommand):
    help = "Poll durable Run commands in a separate worker process."

    def add_arguments(self, parser):
        parser.add_argument("run_id", type=int, nargs="?")
        parser.add_argument("--poll-seconds", type=float, default=0.25)
        parser.add_argument("--idle-seconds", type=float, default=30)
        parser.add_argument("--max-active-runs", type=int, default=8)

    def handle(self, *args, **options):
        run_id = options["run_id"]
        poll_seconds = options["poll_seconds"]
        idle_seconds = options["idle_seconds"]
        max_active_runs = options["max_active_runs"]
        if poll_seconds <= 0 or idle_seconds <= 0 or max_active_runs < 1:
            raise CommandError("poll/idle seconds and max active Runs must be positive")
        if run_id is not None and not Run.objects.filter(pk=run_id).exists():
            raise CommandError(f"Run {run_id} does not exist")
        if run_id is None:
            self.stdout.write("Run runtime dispatcher active")
            run = run_runtime_dispatcher_loop
            worker_options = {
                "poll_seconds": poll_seconds,
                "idle_seconds": idle_seconds,
                "max_active_runs": max_active_runs,
            }
        else:
            self.stdout.write(f"Run runtime worker active for Run {run_id}")
            run = run_worker_loop
            worker_options = {
                "poll_seconds": poll_seconds,
                "idle_seconds": idle_seconds,
            }
        stop_event = threading.Event()
        previous_sigterm = signal.signal(signal.SIGTERM, lambda *_: stop_event.set())
        try:
            if run_id is None:
                run(**worker_options, stop_event=stop_event)
            else:
                run(run_id, **worker_options, stop_event=stop_event)
        except KeyboardInterrupt:
            stop_event.set()
            self.stdout.write("Stopping Run runtime dispatcher")
        finally:
            signal.signal(signal.SIGTERM, previous_sigterm)

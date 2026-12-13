"""Inspect the bounded provider fallback log without consulting simulation state."""

import json

from django.core.management.base import BaseCommand

from world.provider_diagnostics import read_recent_provider_fallback_diagnostics


class Command(BaseCommand):
    help = "Print recent privacy-bounded provider fallback diagnostics."
    requires_system_checks = []
    requires_migrations_checks = False

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=20,
                            help="Maximum number of recent diagnostic entries to print (1-100).")

    def handle(self, *args, **options):
        limit = options["limit"]
        if not 1 <= limit <= 100:
            self.stderr.write("--limit must be between 1 and 100.")
            return
        entries = read_recent_provider_fallback_diagnostics(limit=limit)
        self.stdout.write(json.dumps(entries, ensure_ascii=True, indent=2))

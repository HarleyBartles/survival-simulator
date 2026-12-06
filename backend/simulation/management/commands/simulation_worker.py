import os
import time

from django.core.management.base import BaseCommand

from simulation.jev import JevClient
from simulation.models import SimulationRun
from simulation.worker import claim_run, run_once


class Command(BaseCommand):
    help = 'Process running simulations until interrupted.'

    def handle(self, *args, **options):
        route = os.environ.get('JEV_ROUTE', 'openrouter')
        client = JevClient(route=route, model=os.environ.get('JEV_MODEL') or None)
        while True:
            run_ids = list(SimulationRun.objects.filter(status='running').values_list('id', flat=True))
            worked = False
            for run_id in run_ids:
                token = claim_run(run_id)
                if token:
                    run_once(run_id, token, client)
                    worked = True
            if not worked:
                time.sleep(1)

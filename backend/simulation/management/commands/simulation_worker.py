import os
import threading
import time

from django.core.management.base import BaseCommand
from django.db import close_old_connections
from django.utils import timezone

from simulation.domain.versions import SUPPORTED_SIMULATION_VERSIONS
from simulation.jev import JevClient
from simulation.models import SimulationRun, WorkerHeartbeat
from simulation.worker import claim_run, run_once

HEARTBEAT_INTERVAL_SECONDS = 5


def _write_heartbeat(state, run_id):
    close_old_connections()
    now = timezone.now()
    WorkerHeartbeat.objects.update_or_create(
        worker='simulation',
        defaults={'state': state, 'run_id': run_id, 'last_seen': now,
                  'supported_snapshot_versions': list(SUPPORTED_SIMULATION_VERSIONS),
                  'capabilities_seen_at': now},
    )
    close_old_connections()


def _heartbeat_loop(stop, worker_state, state_lock):
    while not stop.wait(HEARTBEAT_INTERVAL_SECONDS):
        with state_lock:
            state, run_id = worker_state['state'], worker_state['run_id']
        _write_heartbeat(state, run_id)


class Command(BaseCommand):
    help = 'Process running simulations until interrupted.'

    def handle(self, *args, **options):
        route = os.environ.get('JEV_ROUTE', 'openrouter')
        client = JevClient(route=route, model=os.environ.get('JEV_MODEL') or None)
        stop = threading.Event()
        state_lock = threading.Lock()
        worker_state = {'state': 'idle', 'run_id': None}
        _write_heartbeat('idle', None)
        heartbeat = threading.Thread(target=_heartbeat_loop, args=(stop, worker_state, state_lock), daemon=True)
        heartbeat.start()
        try:
            while True:
                run_ids = list(SimulationRun.objects.filter(status='running').values_list('id', flat=True))
                worked = False
                for run_id in run_ids:
                    token = claim_run(run_id)
                    if token:
                        worked = True
                        with state_lock:
                            worker_state.update(state='working', run_id=run_id)
                        _write_heartbeat('working', run_id)
                        try:
                            run_once(run_id, token, client)
                        finally:
                            with state_lock:
                                worker_state.update(state='idle', run_id=None)
                            _write_heartbeat('idle', None)
                if not worked:
                    time.sleep(1)
        finally:
            stop.set()
            heartbeat.join(timeout=HEARTBEAT_INTERVAL_SECONDS + 1)
            _write_heartbeat('offline', None)

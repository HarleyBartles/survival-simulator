from datetime import timedelta

import pytest
from django.utils import timezone

from simulation.domain.versions import CURRENT_SIMULATION_VERSION, SUPPORTED_SIMULATION_VERSIONS
from simulation.models import WorkerHeartbeat
from simulation.management.commands.simulation_worker import _write_heartbeat
from simulation.worker_status import current_worker_status

pytestmark = pytest.mark.django_db(transaction=True)


def test_worker_readiness_expires_a_stale_heartbeat():
    WorkerHeartbeat.objects.create(worker='simulation', state='working', run_id=None,
                                   last_seen=timezone.now(),
                                   supported_snapshot_versions=list(SUPPORTED_SIMULATION_VERSIONS),
                                   capabilities_seen_at=timezone.now())
    assert current_worker_status()['available'] is True

    WorkerHeartbeat.objects.filter(worker='simulation').update(
        last_seen=timezone.now() - timedelta(seconds=21))

    status = current_worker_status()
    assert status['available'] is False
    assert status['state'] == 'offline'


def test_missing_worker_heartbeat_is_not_ready():
    assert current_worker_status() == {
        'available': False, 'online': False, 'compatible': False,
        'required_version': CURRENT_SIMULATION_VERSION,
        'supported_snapshot_versions': [], 'state': 'offline', 'last_seen': None, 'run_id': None}


def test_old_worker_is_online_but_not_ready_for_the_current_simulation_rules():
    WorkerHeartbeat.objects.create(worker='simulation', state='idle', run_id=None,
                                   last_seen=timezone.now(), supported_snapshot_versions=[1, 2],
                                   capabilities_seen_at=timezone.now())

    status = current_worker_status()

    assert status['online'] is True
    assert status['available'] is False
    assert status['compatible'] is False
    assert status['state'] == 'incompatible'


def test_heartbeat_without_fresh_capabilities_is_not_ready():
    WorkerHeartbeat.objects.create(worker='simulation', state='idle', run_id=None,
                                   last_seen=timezone.now(),
                                   supported_snapshot_versions=list(SUPPORTED_SIMULATION_VERSIONS),
                                   capabilities_seen_at=timezone.now() - timedelta(seconds=21))

    status = current_worker_status()

    assert status['online'] is True
    assert status['available'] is False
    assert status['state'] == 'incompatible'


def test_worker_heartbeat_advertises_versions_from_the_shared_registry():
    _write_heartbeat('idle', None)
    heartbeat = WorkerHeartbeat.objects.get(worker='simulation')

    assert heartbeat.supported_snapshot_versions == list(SUPPORTED_SIMULATION_VERSIONS)
    assert heartbeat.capabilities_seen_at == heartbeat.last_seen
    assert CURRENT_SIMULATION_VERSION in heartbeat.supported_snapshot_versions

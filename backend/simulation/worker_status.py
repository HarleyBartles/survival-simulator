from datetime import timedelta

from django.utils import timezone

from .domain.versions import CURRENT_SIMULATION_VERSION
from .models import WorkerHeartbeat

ONLINE_WINDOW_SECONDS = 20


def current_worker_status(required_version=None):
    try:
        heartbeat = WorkerHeartbeat.objects.get(worker='simulation')
    except WorkerHeartbeat.DoesNotExist:
        heartbeat = None
    required_version = CURRENT_SIMULATION_VERSION if required_version is None else required_version
    cutoff = timezone.now() - timedelta(seconds=ONLINE_WINDOW_SECONDS)
    online = bool(heartbeat and heartbeat.state != 'offline' and heartbeat.last_seen >= cutoff)
    supported = heartbeat.supported_snapshot_versions if heartbeat else []
    capabilities_fresh = bool(heartbeat and heartbeat.capabilities_seen_at
                              and heartbeat.capabilities_seen_at >= cutoff)
    compatible = bool(online and capabilities_fresh and required_version in supported)
    return {'available': compatible,
            'online': online,
            'compatible': compatible,
            'required_version': required_version,
            'supported_snapshot_versions': supported,
            'state': ('offline' if not online else heartbeat.state if compatible else 'incompatible'),
            'last_seen': heartbeat.last_seen.isoformat() if heartbeat else None,
            'run_id': str(heartbeat.run_id) if heartbeat and heartbeat.run_id else None}

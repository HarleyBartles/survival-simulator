import uuid

from django.db import models


class SimulationRun(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    status = models.CharField(max_length=24, default='ready')
    initial_state = models.JSONField()
    checkpoint = models.JSONField()
    next_moment = models.PositiveIntegerField(default=0)
    pause_requested = models.BooleanField(default=False)
    stop_requested = models.BooleanField(default=False)
    lease_token = models.UUIDField(null=True, blank=True)
    lease_until = models.DateTimeField(null=True, blank=True)
    error = models.JSONField(null=True, blank=True)
    parent = models.ForeignKey('self', null=True, blank=True, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)


class WorkerHeartbeat(models.Model):
    worker = models.CharField(max_length=32, primary_key=True)
    state = models.CharField(max_length=16, default='idle')
    run_id = models.UUIDField(null=True, blank=True)
    last_seen = models.DateTimeField()
    supported_snapshot_versions = models.JSONField(default=list)
    capabilities_seen_at = models.DateTimeField(null=True, blank=True)


class Moment(models.Model):
    run = models.ForeignKey(SimulationRun, on_delete=models.CASCADE, related_name='moments')
    sequence = models.PositiveIntegerField()
    time = models.PositiveIntegerField()
    status = models.CharField(max_length=16, default='open')
    snapshot = models.JSONField()
    expected_requests = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)
    committed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=['run', 'status', 'id'], name='moment_run_status_id_idx')]
        constraints = [models.UniqueConstraint(fields=['run', 'sequence'], name='unique_run_moment')]


class Decision(models.Model):
    moment = models.ForeignKey(Moment, on_delete=models.CASCADE, related_name='decisions')
    request_id = models.CharField(max_length=100)
    request = models.JSONField()
    answer = models.JSONField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['moment', 'request_id'], name='unique_moment_request')]


class WorldEvent(models.Model):
    run = models.ForeignKey(SimulationRun, on_delete=models.CASCADE, related_name='events')
    moment = models.ForeignKey(Moment, null=True, blank=True, on_delete=models.CASCADE)
    sequence = models.PositiveBigIntegerField()
    payload = models.JSONField()

    class Meta:
        ordering = ['sequence']
        constraints = [models.UniqueConstraint(fields=['run', 'sequence'], name='unique_run_event_sequence')]


class Checkpoint(models.Model):
    run = models.ForeignKey(SimulationRun, on_delete=models.CASCADE, related_name='checkpoints')
    moment = models.OneToOneField(Moment, on_delete=models.CASCADE)
    snapshot = models.JSONField()


class Intervention(models.Model):
    run = models.ForeignKey(SimulationRun, on_delete=models.CASCADE, related_name='interventions')
    time = models.PositiveIntegerField()
    payload = models.JSONField()
    boundary_sequence = models.PositiveIntegerField(default=0)
    before_state = models.JSONField(default=dict)
    after_state = models.JSONField(default=dict)

"""Canonical open-activity status filter shared by services and read projections."""

from world.models import Activity


OPEN_ACTIVITY_STATUSES = (
    Activity.Status.QUEUED,
    Activity.Status.RUNNING,
    Activity.Status.WAITING_RESOURCE,
    Activity.Status.WAITING_ACCESS,
)

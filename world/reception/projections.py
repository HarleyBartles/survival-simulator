"""Read projections for persisted reception service requests."""

from django.db.models import Count

from world.models import (
    ReceptionServiceRequest, V3GuestCheckIn, V3ScheduledGuestArrival,
)
from world.scenarios.manifest import run_supports_first_hotel_checkin


def reception_service_history_for_person(run, person):
    """Return the selected person's bounded reception request history."""
    requests = list(
        ReceptionServiceRequest.objects.filter(
            run=run,
            inquiry__requester=person,
        )
        .select_related(
            "inquiry", "causal_event", "source_evidence__event", "response_event"
        )
        .order_by("-sequence")[:12]
    )
    requests.reverse()
    return [
        {
            "id": item.code,
            "question_code": item.inquiry.question_code,
            "status": item.status,
            "queued_at": item.queued_at,
            "deadline_at": item.deadline_at,
            "remaining_seconds": (
                max(0, item.deadline_at - run.simulation_time)
                if item.status == ReceptionServiceRequest.Status.QUEUED
                else None
            ),
            "observed_busy": item.observed_busy,
            "observed_queue_ahead": item.observed_queue_ahead,
            "service_started_at": item.service_started_at,
            "response_delivered_at": item.response_delivered_at,
            "closed_at": item.closed_at,
            "response": (
                item.response
                if item.status == ReceptionServiceRequest.Status.DELIVERED
                else None
            ),
            "source_event_sequence": (
                item.source_evidence.event.sequence
                if item.source_evidence_id and item.source_evidence.event_id
                else None
            ),
            "causal_event_sequence": item.causal_event.sequence,
            "response_event_sequence": (
                item.response_event.sequence if item.response_event_id else None
            ),
        }
        for item in requests
    ]


def reception_service_projection(run):
    """Return the configured capacity and persisted request counts for a Run."""
    request_counts = {
        row["status"]: row["count"]
        for row in run.reception_service_requests.values("status").annotate(
            count=Count("pk")
        )
    }
    projection = {
        "capacity": run.reception_service_capacity,
        "service_seconds": run.reception_service_seconds,
        "requests": {
            status.value: request_counts.get(status.value, 0)
            for status in ReceptionServiceRequest.Status
        },
        "queued": request_counts.get(ReceptionServiceRequest.Status.QUEUED.value, 0),
        "in_service": request_counts.get(
            ReceptionServiceRequest.Status.IN_SERVICE.value, 0
        ),
    }
    if run_supports_first_hotel_checkin(run):
        arrivals = run.v3_scheduled_guest_arrivals
        projection["guest_check_in"] = {
            "scheduled": arrivals.filter(status=V3ScheduledGuestArrival.Status.PENDING).count(),
            "arrived": arrivals.filter(
                status=V3ScheduledGuestArrival.Status.ARRIVED,
                person__v3_guest_checkins__isnull=True,
            ).count(),
            "waiting": run.v3_guest_checkins.filter(
                status=V3GuestCheckIn.Status.WAITING,
            ).count(),
            "servicing": run.v3_guest_checkins.filter(
                status=V3GuestCheckIn.Status.SERVICING,
            ).count(),
            "paused": run.v3_guest_checkins.filter(
                status=V3GuestCheckIn.Status.PAUSED,
            ).count(),
            "travelling": run.v3_guest_checkins.filter(
                status=V3GuestCheckIn.Status.TRAVELLING,
            ).count(),
            "checked_in": run.v3_guest_checkins.filter(
                status=V3GuestCheckIn.Status.COMPLETE,
            ).count() + run.people.filter(
                role="guest", v3_room_assignment__isnull=False,
                v3_guest_checkins__isnull=True,
            ).count(),
        }
    return projection


def guest_check_in_state_for_person(run, person):
    """Describe only the selected guest's public check-in phase."""
    if not run_supports_first_hotel_checkin(run) or person.role != "guest":
        return None
    arrival = V3ScheduledGuestArrival.objects.filter(run=run, person=person).first()
    if arrival is None:
        if hasattr(person, "v3_room_assignment"):
            return {"status": "checked_in"}
        return None
    checkin = V3GuestCheckIn.objects.filter(run=run, guest=person).order_by("-pk").first()
    if checkin is None:
        return {"status": "arrived"}
    status = "checked_in" if checkin.status == V3GuestCheckIn.Status.COMPLETE else checkin.status
    result = {"status": status}
    if checkin.status in (V3GuestCheckIn.Status.WAITING, V3GuestCheckIn.Status.PAUSED):
        result["wait_deadline"] = checkin.patience_deadline
    elif checkin.status == V3GuestCheckIn.Status.SERVICING:
        result["service_deadline"] = checkin.service_due_at
    elif checkin.status == V3GuestCheckIn.Status.TRAVELLING:
        result["travel_deadline"] = checkin.travel_due_at
    return result

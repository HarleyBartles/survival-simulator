"""Person-scoped active housekeeping visit details."""

from world.models import (
    Person,
    V3HousekeepingConsent,
    V3HousekeepingEntryResponse,
    V3HousekeepingVisit,
)


ACTIVE_VISIT_STATUSES = (
    V3HousekeepingVisit.Status.TRAVELLING,
    V3HousekeepingVisit.Status.ACCESS_PENDING,
    V3HousekeepingVisit.Status.ENTRY_PERMISSION_PENDING,
    V3HousekeepingVisit.Status.CLEANING,
    V3HousekeepingVisit.Status.EXITING,
    V3HousekeepingVisit.Status.DND_EXITING,
)


def active_room_visit_for_person(run, person):
    if run.execution_version != run.ExecutionVersion.V3:
        return None
    visits = V3HousekeepingVisit.objects.filter(run=run, status__in=ACTIVE_VISIT_STATUSES)
    if person.role == Person.Role.STAFF:
        visit = visits.filter(housekeeper=person).select_related(
            "obligation__room",
        ).first()
        if visit is None:
            return None
        deadline = (
            visit.entry_response_deadline_at
            or visit.access_deadline_at
            or visit.cleaning_due_at
            or visit.exit_due_at
            or visit.arrived_at
        )
        return {
            "id": str(visit.pk),
            "visit_id": visit.pk,
            "person_id": person.pk,
            "role": "requester",
            "room_id": visit.obligation.room.code,
            "room": visit.obligation.room.name,
            "status": visit.status,
            "response": "",
            "requested_at": visit.started_at,
            "deadline_at": deadline,
        }

    visit = visits.filter(obligation__room_id=person.location_id).select_related(
        "obligation__room", "housekeeper",
    ).first()
    if visit is None:
        return None
    consent = V3HousekeepingConsent.objects.filter(
        visit=visit, occupant=person,
    ).values_list("status", flat=True).first()
    entry_response = V3HousekeepingEntryResponse.objects.filter(
        visit=visit, occupant=person,
    ).values_list("status", flat=True).first()
    if visit.status == V3HousekeepingVisit.Status.ACCESS_PENDING:
        response = consent or V3HousekeepingConsent.Status.PENDING
    elif visit.status == V3HousekeepingVisit.Status.ENTRY_PERMISSION_PENDING:
        response = entry_response or ""
    elif visit.status == V3HousekeepingVisit.Status.CLEANING:
        response = V3HousekeepingVisit.Status.CLEANING
    elif visit.status in (V3HousekeepingVisit.Status.EXITING,
                          V3HousekeepingVisit.Status.DND_EXITING):
        response = entry_response or visit.status
    else:
        response = visit.status
    deadline = {
        V3HousekeepingVisit.Status.ACCESS_PENDING: visit.access_deadline_at,
        V3HousekeepingVisit.Status.ENTRY_PERMISSION_PENDING: visit.entry_response_deadline_at,
        V3HousekeepingVisit.Status.CLEANING: visit.cleaning_due_at,
        V3HousekeepingVisit.Status.EXITING: visit.exit_due_at,
        V3HousekeepingVisit.Status.DND_EXITING: visit.exit_due_at,
    }.get(visit.status)
    return {
        "id": str(visit.pk),
        "visit_id": visit.pk,
        "person_id": person.pk,
        "role": "occupant",
        "room_id": visit.obligation.room.code,
        "room": visit.obligation.room.name,
        "status": visit.status,
        "response": response,
        "requested_at": visit.arrived_at,
        "deadline_at": deadline,
        "requester_name": visit.housekeeper.name,
    }

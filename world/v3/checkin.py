"""Durable guest check-in transitions for first-hotel definition 3."""

from django.db import transaction

from world.codex import StaffJobName, staff_duty_context, StaffDutyStateName
from world.knowledge import EvidenceKind, EvidencePredicate, EvidenceSubjectKind
from world.models import (
    Evidence, Person, Run, V3GuestCheckIn, V3GuestRoomAssignment, V3RestaurantOrder,
    V3SleepEpisode, V3WaterJourney, V3ReceptionistReturnJourney,
    V3ScheduledGuestArrival,
)
from world.scenarios.manifest import run_supports_first_hotel_checkin
from world.v3.events import append_event


SERVICE_SECONDS = 300
PATIENCE_SECONDS = 900
ROOM_TRAVEL_SECONDS = 60


class CheckInRuleError(ValueError):
    """A check-in transition is not supported by the current Run state."""


def request_checkin(run: Run, guest: Person, at: int) -> V3GuestCheckIn:
    """Create one purposeful, bounded lobby wait for an arrived guest."""
    if not run_supports_first_hotel_checkin(run):
        raise CheckInRuleError("Run does not support first-hotel check-in")
    if (guest.run_id != run.pk or guest.role != Person.Role.GUEST
            or guest.location.code != "lobby"
            or V3GuestRoomAssignment.objects.filter(person=guest).exists()):
        raise CheckInRuleError("guest is not an arrived, unassigned lobby guest")
    if not V3ScheduledGuestArrival.objects.filter(
        run=run, person=guest, status=V3ScheduledGuestArrival.Status.ARRIVED,
    ).exists():
        raise CheckInRuleError("guest has not arrived in this Run")
    if V3GuestCheckIn.objects.filter(
        run=run, guest=guest,
        status__in=(V3GuestCheckIn.Status.WAITING, V3GuestCheckIn.Status.SERVICING,
                    V3GuestCheckIn.Status.PAUSED, V3GuestCheckIn.Status.TRAVELLING),
    ).exists():
        raise CheckInRuleError("guest already has an active check-in")
    request_order = (V3GuestCheckIn.objects.filter(run=run).order_by("-request_order")
                     .values_list("request_order", flat=True).first() or 0) + 1
    checkin = V3GuestCheckIn.objects.create(
        run=run,
        guest=guest,
        request_order=request_order,
        requested_at=at,
        patience_deadline=at + PATIENCE_SECONDS,
        remaining_service_seconds=SERVICE_SECONDS,
    )
    append_event(
        run, "v3.guest.checkin_requested", at=at,
        person_id=guest.pk, actors=(guest.code,), location_id=guest.location_id,
        payload={"checkin_id": checkin.pk, "request_order": request_order,
                 "patience_deadline": checkin.patience_deadline},
    )
    return checkin


def receptionist_is_present(receptionist: Person, at: int) -> bool:
    if (receptionist.role != Person.Role.STAFF
            or receptionist.job_code != StaffJobName.RECEPTIONIST.value
            or receptionist.location.code != "lobby"):
        return False
    _, duty, _ = staff_duty_context(receptionist.staff_schedule_code, at)
    if duty != StaffDutyStateName.ON_SHIFT:
        return False
    if V3WaterJourney.objects.filter(
            run=receptionist.run, active_person=receptionist,
            status=V3WaterJourney.Status.TRAVELLING,
    ).exists():
        return False
    if V3SleepEpisode.objects.filter(
            run=receptionist.run, active_person=receptionist,
            status__in=(V3SleepEpisode.Status.TRAVELLING, V3SleepEpisode.Status.SLEEPING),
    ).exists():
        return False
    return not V3RestaurantOrder.objects.filter(
        run=receptionist.run, person=receptionist,
        status=V3RestaurantOrder.Status.TRAVELLING,
    ).exists()


def receptionist_is_at_lobby_and_able(receptionist: Person) -> bool:
    """Whether a receptionist is physically at the desk without a conflicting activity."""
    if (receptionist.role != Person.Role.STAFF
            or receptionist.job_code != StaffJobName.RECEPTIONIST.value
            or receptionist.location.code != "lobby"):
        return False
    if V3WaterJourney.objects.filter(
            run=receptionist.run, active_person=receptionist,
            status__in=(V3WaterJourney.Status.TRAVELLING, V3WaterJourney.Status.DRINKING),
    ).exists():
        return False
    if V3SleepEpisode.objects.filter(
            run=receptionist.run, active_person=receptionist,
            status__in=(V3SleepEpisode.Status.TRAVELLING, V3SleepEpisode.Status.SLEEPING),
    ).exists():
        return False
    if V3RestaurantOrder.objects.filter(
            run=receptionist.run, person=receptionist,
            status__in=(V3RestaurantOrder.Status.TRAVELLING,
                        V3RestaurantOrder.Status.WAIT_CHOICE,
                        V3RestaurantOrder.Status.WAITING,
                        V3RestaurantOrder.Status.SEATED,
                        V3RestaurantOrder.Status.PREPARING,
                        V3RestaurantOrder.Status.READY,
                        V3RestaurantOrder.Status.EATING,
                        V3RestaurantOrder.Status.RETURNING),
    ).exists():
        return False
    from world.models import V3MealServiceWait
    return not V3MealServiceWait.objects.filter(
        run=receptionist.run, person=receptionist,
        status__in=(V3MealServiceWait.Status.TRAVELLING,
                    V3MealServiceWait.Status.WAITING),
    ).exists()


def receptionist_service_commitment(run: Run, receptionist: Person, at: int):
    """Return scheduled duty or explicit-volunteer eligibility for real queued work."""
    from world.scenarios.manifest import run_supports_off_duty_reception_volunteer

    if (receptionist.run_id != run.pk
            or not receptionist_is_at_lobby_and_able(receptionist)
            or V3ReceptionistReturnJourney.objects.filter(
                run=run, active_checkin__isnull=False,
                status=V3ReceptionistReturnJourney.Status.TRAVELLING,
            ).exists()):
        return None
    _, duty, _ = staff_duty_context(receptionist.staff_schedule_code, at)
    if duty == StaffDutyStateName.ON_SHIFT:
        return V3GuestCheckIn.ServiceCommitment.SHIFT_DUTY
    if (duty in (StaffDutyStateName.BREAK_AVAILABLE, StaffDutyStateName.OFF_SHIFT)
            and run_supports_off_duty_reception_volunteer(run)):
        return V3GuestCheckIn.ServiceCommitment.VOLUNTARY
    return None


def receptionist_offer_commitment(run: Run, receptionist: Person, at: int, *,
                                 exclude_journey_id: int | None = None):
    """Return a commitment for a qualified receptionist who can reach the lobby."""
    from world.codex import StaffJobName, StaffWorkCommitmentName
    from world.scenarios.manifest import run_supports_off_duty_reception_volunteer
    from world.v3.choices import _staff_has_active_work
    from world.v3.routing import shortest_route

    if (receptionist.run_id != run.pk or receptionist.role != Person.Role.STAFF
            or receptionist.job_code != StaffJobName.RECEPTIONIST.value
            or _staff_has_active_work(
                run, receptionist,
                exclude_receptionist_return_journey_id=exclude_journey_id,
            )
            or V3ReceptionistReturnJourney.objects.filter(
                run=run, active_receptionist=receptionist,
                status=V3ReceptionistReturnJourney.Status.TRAVELLING,
            ).exclude(pk=exclude_journey_id).exists()):
        return None
    lobby = run.locations.filter(code="lobby").first()
    if lobby is None:
        return None
    if receptionist.location_id != lobby.pk:
        route, seconds = shortest_route(run, receptionist.location_id, lobby.pk)
        if route is None or seconds <= 0:
            return None
    local_commitment = receptionist_service_commitment(run, receptionist, at)
    if local_commitment is not None:
        return local_commitment
    _, duty, _ = staff_duty_context(receptionist.staff_schedule_code, at)
    if duty == StaffDutyStateName.ON_SHIFT:
        return StaffWorkCommitmentName.SHIFT_DUTY
    if (duty in (StaffDutyStateName.BREAK_AVAILABLE, StaffDutyStateName.OFF_SHIFT)
            and run_supports_off_duty_reception_volunteer(run)):
        return StaffWorkCommitmentName.VOLUNTARY
    return None


@transaction.atomic
def accept_reception_work(run: Run, receptionist: Person, checkin: V3GuestCheckIn,
                          at: int, *, commitment, choice_id: int):
    """Start reception locally or persist accepted travel to the lobby."""
    from world.codex import StaffWorkCommitmentName
    from world.v3.routing import shortest_route

    commitment = StaffWorkCommitmentName(commitment)
    available = receptionist_offer_commitment(run, receptionist, at)
    if available != commitment or checkin.run_id != run.pk:
        raise CheckInRuleError("reception work or receptionist is no longer available")
    if receptionist_is_at_lobby_and_able(receptionist):
        return accept_checkin(run, receptionist, checkin, at, commitment=commitment)
    lobby = run.locations.get(code="lobby")
    route, seconds = shortest_route(run, receptionist.location_id, lobby.pk)
    if route is None or seconds <= 0:
        raise CheckInRuleError("receptionist cannot reach the lobby")
    journey = V3ReceptionistReturnJourney.objects.create(
        run=run, checkin=checkin, receptionist=receptionist,
        active_receptionist=receptionist, active_checkin=checkin,
        choice_id=choice_id, commitment=commitment.value,
        status=V3ReceptionistReturnJourney.Status.TRAVELLING,
        route=route, started_at=at, arrival_due_at=at + seconds,
    )
    append_event(
        run, "v3.reception.work_accepted", at=at, person_id=receptionist.pk,
        actors=(receptionist.code, checkin.guest.code), location_id=receptionist.location_id,
        payload={"checkin_id": checkin.pk, "choice_request_id": choice_id,
                 "return_journey_id": journey.pk, "commitment": commitment.value,
                 "arrival_due_at": journey.arrival_due_at},
    )
    append_event(
        run, "v3.reception.receptionist_return_started", at=at,
        person_id=receptionist.pk, actors=(receptionist.code,), location_id=receptionist.location_id,
        payload={"checkin_id": checkin.pk, "return_journey_id": journey.pk,
                 "route": route, "arrival_due_at": journey.arrival_due_at},
    )
    return journey


@transaction.atomic
def settle_receptionist_return_journey(run: Run, journey_id: int, at: int):
    """Revalidate route, recipient commitment and waiting guest before service."""
    from world.codex import StaffWorkCommitmentName
    from world.v3.staff_work_journey import saved_work_route_is_current

    journey = V3ReceptionistReturnJourney.objects.select_for_update().select_related(
        "receptionist", "checkin__guest",
    ).get(pk=journey_id, run=run)
    if (journey.status != V3ReceptionistReturnJourney.Status.TRAVELLING
            or journey.arrival_due_at != at or run.simulation_time != at):
        raise CheckInRuleError("receptionist return journey is not due")
    receptionist = Person.objects.select_for_update().select_related("location").get(
        pk=journey.receptionist_id,
    )
    lobby = run.locations.get(code="lobby")
    route_valid = saved_work_route_is_current(
        run, receptionist.location_id, lobby.pk, saved_route=journey.route,
        started_at=journey.started_at, arrival_at=at,
    )
    available = receptionist_offer_commitment(
        run, receptionist, at, exclude_journey_id=journey.pk,
    )
    checkin = V3GuestCheckIn.objects.select_for_update().select_related(
        "guest", "reserved_room",
    ).filter(pk=journey.checkin_id, run=run).first()
    failure = ""
    if available != StaffWorkCommitmentName(journey.commitment):
        failure = "receptionist_unavailable"
    elif not route_valid:
        failure = "route_unavailable"
    elif checkin is None or checkin.status not in (
            V3GuestCheckIn.Status.WAITING, V3GuestCheckIn.Status.PAUSED):
        failure = "checkin_unavailable"
    elif (checkin.status == V3GuestCheckIn.Status.WAITING
          and at >= checkin.patience_deadline):
        failure = "checkin_expired"
    elif V3GuestCheckIn.objects.filter(
            run=run, status=V3GuestCheckIn.Status.SERVICING,
    ).exclude(pk=journey.checkin_id).exists():
        failure = "reception_busy"
    if not failure:
        receptionist.location = lobby
        receptionist.save(update_fields=["location"])
        journey.active_receptionist = None
        journey.active_checkin = None
        journey.arrival_due_at = None
        journey.terminal_at = at
        journey.status = V3ReceptionistReturnJourney.Status.COMPLETE
        journey.save(update_fields=["active_receptionist", "active_checkin", "arrival_due_at",
                                    "terminal_at", "status"])
        accept_checkin(run, receptionist, checkin, at,
                       commitment=StaffWorkCommitmentName(journey.commitment))
        append_event(
            run, "v3.reception.receptionist_return_completed", at=at,
            person_id=receptionist.pk, actors=(receptionist.code, checkin.guest.code),
            location_id=lobby.pk,
            payload={"checkin_id": checkin.pk, "return_journey_id": journey.pk},
        )
        return journey
    journey.active_receptionist = None
    journey.active_checkin = None
    journey.arrival_due_at = None
    journey.terminal_at = at
    journey.failure_code = failure
    journey.status = V3ReceptionistReturnJourney.Status.UNAVAILABLE
    journey.save(update_fields=["active_receptionist", "active_checkin", "arrival_due_at",
                                "terminal_at", "failure_code", "status"])
    append_event(
        run, "v3.reception.receptionist_return_unavailable", at=at,
        person_id=receptionist.pk, actors=(receptionist.code, checkin.guest.code if checkin else ""),
        payload={"checkin_id": journey.checkin_id, "return_journey_id": journey.pk,
                 "failure_code": failure},
    )
    return journey


@transaction.atomic
def accept_checkin(run: Run, receptionist: Person, checkin: V3GuestCheckIn, at: int,
                   *, commitment=None) -> V3GuestCheckIn:
    """Reserve a ready room and start service after a Receptionist's choice."""
    available_commitment = receptionist_service_commitment(run, receptionist, at)
    commitment = commitment or available_commitment
    if available_commitment is None:
        raise CheckInRuleError("Receptionist must be on shift and at the lobby")
    if commitment != available_commitment:
        raise CheckInRuleError("Receptionist commitment is unavailable")
    if V3GuestCheckIn.objects.filter(
        run=run, status=V3GuestCheckIn.Status.SERVICING,
    ).exclude(pk=checkin.pk).exists():
        raise CheckInRuleError("another check-in service is active")
    if V3ReceptionistReturnJourney.objects.filter(
        run=run, active_checkin=checkin,
        status=V3ReceptionistReturnJourney.Status.TRAVELLING,
    ).exists():
        raise CheckInRuleError("check-in service is reserved during receptionist travel")
    if (checkin.run_id != run.pk
            or (checkin.status == V3GuestCheckIn.Status.WAITING
                and at >= checkin.patience_deadline)):
        raise CheckInRuleError("check-in request is expired or belongs to another Run")
    if checkin.status not in (V3GuestCheckIn.Status.WAITING, V3GuestCheckIn.Status.PAUSED):
        raise CheckInRuleError("check-in request is not available to accept or resume")
    reserved_ids = V3GuestCheckIn.objects.filter(
        run=run, status__in=(V3GuestCheckIn.Status.SERVICING, V3GuestCheckIn.Status.PAUSED,
                            V3GuestCheckIn.Status.TRAVELLING, V3GuestCheckIn.Status.COMPLETE),
    ).exclude(pk=checkin.pk).exclude(reserved_room_id__isnull=True).values_list(
        "reserved_room_id", flat=True,
    )
    room = run.locations.filter(code__startswith="room-").exclude(
        v3_guest_assignments__run=run,
    ).exclude(pk__in=reserved_ids).order_by("code").first()
    if checkin.reserved_room_id is not None:
        room = checkin.reserved_room
    if room is None:
        raise CheckInRuleError("no ready room is available")
    checkin.reserved_room = room
    checkin.receptionist = receptionist
    checkin.service_commitment = commitment
    checkin.status = V3GuestCheckIn.Status.SERVICING
    checkin.service_started_at = checkin.service_started_at or at
    checkin.service_due_at = at + checkin.remaining_service_seconds
    checkin.save(update_fields=[
        "reserved_room", "receptionist", "service_commitment", "status",
        "service_started_at", "service_due_at",
    ])
    service_started = append_event(
        run, "v3.guest.checkin_service_started", at=at,
        person_id=checkin.guest_id,
        actors=(receptionist.code, checkin.guest.code), location_id=receptionist.location_id,
        payload={"checkin_id": checkin.pk,
                 "remaining_service_seconds": checkin.remaining_service_seconds,
                 "commitment": commitment},
    )
    from world.v3.awareness import record_checkin_service_observations

    record_checkin_service_observations(run, service_started)
    return checkin


def pause_checkin(run: Run, checkin: V3GuestCheckIn, at: int, *, reason: str) -> V3GuestCheckIn:
    """Release the Receptionist and preserve service time at an interruption."""
    if checkin.status != V3GuestCheckIn.Status.SERVICING or checkin.service_due_at is None:
        raise CheckInRuleError("check-in service is not active")
    if at > checkin.service_due_at or (
            at == checkin.service_due_at and reason != "receptionist_absent"):
        raise CheckInRuleError("completed service must settle before it is paused")
    receptionist = checkin.receptionist
    remaining = max(0, checkin.service_due_at - at)
    checkin.status = V3GuestCheckIn.Status.PAUSED
    checkin.receptionist = None
    checkin.service_due_at = None
    checkin.remaining_service_seconds = remaining
    checkin.save(update_fields=[
        "status", "receptionist", "service_due_at", "remaining_service_seconds",
    ])
    append_event(
        run, "v3.guest.checkin_service_paused", at=at,
        person_id=checkin.guest_id,
        actors=((receptionist.code, checkin.guest.code) if receptionist else (checkin.guest.code,)),
        location_id=checkin.guest.location_id,
        payload={"checkin_id": checkin.pk, "reason": reason,
                 "remaining_service_seconds": remaining},
    )
    return checkin


def pause_reception_service_before_departure(run: Run, receptionist: Person, at: int) -> None:
    """Settle an exact-time finish or pause before the owner starts travel away from reception."""
    checkin = V3GuestCheckIn.objects.select_for_update().select_related(
        "guest", "receptionist", "reserved_room",
    ).filter(
        run=run, receptionist=receptionist, status=V3GuestCheckIn.Status.SERVICING,
    ).first()
    if checkin is None:
        return
    if checkin.service_due_at == at:
        settle_checkin_service(run, checkin, at)
        return
    if checkin.service_due_at is None or checkin.service_due_at < at:
        raise CheckInRuleError("active service deadline is inconsistent with Run time")
    pause_checkin(run, checkin, at, reason="receptionist_departed")


def settle_checkin_service(run: Run, checkin: V3GuestCheckIn, at: int) -> V3GuestCheckIn:
    """Complete attended service and communicate the reserved room to its guest."""
    if (checkin.status != V3GuestCheckIn.Status.SERVICING
            or checkin.service_due_at != at or checkin.receptionist_id is None):
        raise CheckInRuleError("check-in service is not due")
    receptionist = checkin.receptionist
    attended_at_completion = (
        receptionist_is_at_lobby_and_able(receptionist)
        if checkin.service_commitment == V3GuestCheckIn.ServiceCommitment.VOLUNTARY
        else receptionist_is_present(receptionist, at)
    )
    if not attended_at_completion and receptionist.location.code == "lobby" and at > 0:
        schedule, current_duty, _ = staff_duty_context(receptionist.staff_schedule_code, at)
        _, previous_duty, previous_remaining = staff_duty_context(
            receptionist.staff_schedule_code, at - 1,
        )
        attended_at_completion = (
            previous_duty == StaffDutyStateName.ON_SHIFT
            and (previous_remaining == 1
                 or (current_duty == StaffDutyStateName.BREAK_AVAILABLE
                     and at % 86_400 == schedule.break_start_seconds))
        )
    if not attended_at_completion:
        pause_checkin(run, checkin, at, reason="receptionist_absent")
        return checkin
    room = checkin.reserved_room
    if room is None:
        raise CheckInRuleError("active check-in has no reserved room")
    schedule_fact = None
    if run.scenario_manifest.get("definition_version") in {"5", "6", "7", "8", "9", "10", "11", "12", "13", "14", "15", "16", "17", "18", "19", "20", "21", "22", "23"}:
        schedule_fact = Evidence.objects.filter(
            run=run, owner=receptionist,
            subject_kind=EvidenceSubjectKind.WORLD.value, subject_code="restaurant",
            predicate=EvidencePredicate.MEAL_SERVICE_SCHEDULE.value,
        ).order_by("-learned_at", "-pk").first()
        if schedule_fact is None:
            raise CheckInRuleError("receptionist does not know the meal service schedule")
    assignment = V3GuestRoomAssignment.objects.create(
        run=run, person=checkin.guest, room=room, assigned_at=at,
    )
    event = append_event(
        run, "v3.guest.checkin_completed", at=at,
        person_id=checkin.guest_id,
        actors=(receptionist.code, checkin.guest.code), location_id=receptionist.location_id,
        payload={"checkin_id": checkin.pk, "room_code": room.code,
                 "communicated_by": receptionist.code},
    )
    Evidence.objects.create(
        run=run, owner=checkin.guest,
        subject_kind=EvidenceSubjectKind.WORLD.value,
        subject_code=room.code,
        predicate=EvidencePredicate.PERSONAL_ROOM_ASSIGNMENT.value,
        value={"room_code": room.code},
        kind=EvidenceKind.REPORTED.value,
        source="v3.guest.checkin_completed",
        learned_at=at, effective_at=at, event=event,
    )
    if run.scenario_manifest.get("definition_version") in {"5", "6", "7", "8", "9", "10", "11", "12", "13", "14", "15", "16", "17", "18", "19", "20", "21", "22", "23"}:
        Evidence.objects.create(
            run=run, owner=checkin.guest,
            subject_kind=EvidenceSubjectKind.WORLD.value, subject_code="restaurant",
            predicate=EvidencePredicate.MEAL_SERVICE_SCHEDULE.value,
            value=schedule_fact.value, kind=EvidenceKind.REPORTED.value,
            source="v3.guest.checkin_completed", learned_at=at, effective_at=at,
            event=event,
        )
    checkin.status = V3GuestCheckIn.Status.TRAVELLING
    checkin.receptionist = None
    checkin.service_due_at = None
    checkin.remaining_service_seconds = 0
    checkin.travel_due_at = at + ROOM_TRAVEL_SECONDS
    checkin.save(update_fields=[
        "status", "receptionist", "service_due_at", "remaining_service_seconds", "travel_due_at",
    ])
    return checkin


def arrive_in_room(run: Run, checkin: V3GuestCheckIn, at: int) -> V3GuestCheckIn:
    if checkin.status != V3GuestCheckIn.Status.TRAVELLING or checkin.travel_due_at != at:
        raise CheckInRuleError("guest room travel is not due")
    checkin.guest.location = checkin.reserved_room
    checkin.guest.save(update_fields=["location"])
    checkin.status = V3GuestCheckIn.Status.COMPLETE
    checkin.travel_due_at = None
    checkin.completed_at = at
    checkin.save(update_fields=["status", "travel_due_at", "completed_at"])
    append_event(
        run, "v3.guest.arrived_at_room", at=at,
        person_id=checkin.guest_id, actors=(checkin.guest.code,),
        location_id=checkin.reserved_room_id,
        payload={"checkin_id": checkin.pk, "room_code": checkin.reserved_room.code},
    )
    return checkin


def expire_checkin_wait(run: Run, checkin: V3GuestCheckIn, at: int) -> V3GuestCheckIn:
    if checkin.status != V3GuestCheckIn.Status.WAITING or checkin.patience_deadline != at:
        raise CheckInRuleError("check-in wait is not due")
    checkin.status = V3GuestCheckIn.Status.EXPIRED
    checkin.closed_at = at
    checkin.save(update_fields=["status", "closed_at"])
    append_event(
        run, "v3.guest.checkin_wait_expired", at=at,
        person_id=checkin.guest_id, actors=(checkin.guest.code,),
        location_id=checkin.guest.location_id,
        payload={"checkin_id": checkin.pk, "requested_at": checkin.requested_at},
    )
    return checkin

"""Engine-owned discovery and delivery of existing staff work."""

from dataclasses import dataclass

from django.db import models, transaction

from world.codex import StaffDutyStateName, StaffJobName, StaffWorkCommitmentName, StaffWorkName, staff_duty_context
from world.decision import DecisionError
from world.models import (
    Person, Run, RunCommand, V3ChoiceRequest, V3GuestCheckIn,
    V3HousekeepingObligation, V3ReceptionistReturnJourney, V3RestaurantOrder,
    V3StaffWorkOffer,
)
from world.run_runtime_commands import assert_run_lease_locked, complete_run_command_locked
from world.v3.events import append_event
from world.v3.routing import shortest_route


OFF_DUTY_KITCHEN_OFFER_DELAY_SECONDS = 300


@dataclass(frozen=True)
class WorkDispatch:
    task_code: StaffWorkName
    task_id: str
    recipient: Person
    target_code: str
    target_name: str
    facts: dict
    commitment: StaffWorkCommitmentName


def _has_prior_pair(run: Run, task_code: StaffWorkName, task_id: str, person: Person) -> bool:
    return V3StaffWorkOffer.objects.filter(
        run=run, task_code=task_code.value, task_id=task_id, offered_to=person,
    ).exists()


def _recipient_has_pending_offer(run: Run, person: Person) -> bool:
    return V3StaffWorkOffer.objects.filter(
        run=run, offered_to=person, status=V3StaffWorkOffer.Status.PENDING,
    ).exists()


def _kitchen_dispatches(run: Run):
    from world.v3.choices import cook_work_commitment, cook_work_orders

    kitchen = run.locations.filter(code="kitchen").first()
    if kitchen is None:
        return
    orders = V3RestaurantOrder.objects.filter(
        run=run, status=V3RestaurantOrder.Status.SEATED,
        person__location__code="restaurant",
    ).select_related("person").order_by("arrival_order", "person__code")
    for order in orders:
        task_code = StaffWorkName.KITCHEN_PREPARATION
        task_id = f"v3-order:{order.pk}"
        if V3StaffWorkOffer.objects.filter(
                run=run, task_code=task_code.value, task_id=task_id,
                status=V3StaffWorkOffer.Status.PENDING,
        ).exists():
            continue
        remote = []
        voluntary = []
        for cook in run.people.filter(
                role=Person.Role.STAFF, job_code=StaffJobName.COOK.value,
        ).select_related("location").order_by("code"):
            if cook.location_id == kitchen.pk or _recipient_has_pending_offer(run, cook):
                continue
            commitment = cook_work_commitment(run, cook, allow_remote_shift_duty=True)
            if commitment is None or order.pk not in {
                    item.pk for item in cook_work_orders(run, cook, commitment)}:
                continue
            if _has_prior_pair(run, task_code, task_id, cook):
                continue
            route, travel_seconds = shortest_route(run, cook.location_id, kitchen.pk)
            if route is None:
                continue
            item = (cook, commitment, travel_seconds)
            (remote if commitment == StaffWorkCommitmentName.SHIFT_DUTY else voluntary).append(item)
        recipients = remote
        if not recipients and order.seated_at is not None \
                and run.simulation_time >= order.seated_at + OFF_DUTY_KITCHEN_OFFER_DELAY_SECONDS:
            voluntary.sort(key=lambda item: item[0].code)
            recipients = voluntary
        if recipients:
            cook, commitment, travel_seconds = recipients[0]
            yield WorkDispatch(
                task_code=task_code, task_id=task_id, recipient=cook,
                target_code=kitchen.code, target_name=kitchen.name,
                facts={
                    "need": "A seated diner is waiting for meal preparation.",
                    "guest_name": order.person.name,
                    "meal_preparation_seconds": run.meal_preparation_seconds,
                    "travel_seconds": travel_seconds,
                    "estimated_duration_seconds": run.meal_preparation_seconds + travel_seconds,
                },
                commitment=commitment,
            )


def _reception_dispatches(run: Run):
    from world.v3.checkin import receptionist_offer_commitment

    if V3GuestCheckIn.objects.filter(run=run, status=V3GuestCheckIn.Status.SERVICING).exists():
        return
    lobby = run.locations.filter(code="lobby").first()
    if lobby is None:
        return
    checkins = V3GuestCheckIn.objects.filter(
        run=run, status__in=(V3GuestCheckIn.Status.WAITING, V3GuestCheckIn.Status.PAUSED),
    ).filter(
        # A paused check-in has no patience deadline; a waiting request must remain live.
        models.Q(status=V3GuestCheckIn.Status.PAUSED)
        | models.Q(status=V3GuestCheckIn.Status.WAITING,
                   patience_deadline__gt=run.simulation_time),
    ).select_related("guest").order_by("request_order")
    for checkin in checkins:
        task_code = StaffWorkName.RECEPTION_SERVICE
        task_id = f"v3-checkin:{checkin.pk}"
        if V3StaffWorkOffer.objects.filter(
                run=run, task_code=task_code.value, task_id=task_id,
                status=V3StaffWorkOffer.Status.PENDING,
        ).exists() or V3ReceptionistReturnJourney.objects.filter(
                run=run, active_checkin=checkin,
                status=V3ReceptionistReturnJourney.Status.TRAVELLING,
        ).exists():
            continue
        eligible = []
        for receptionist in run.people.filter(
                role=Person.Role.STAFF, job_code=StaffJobName.RECEPTIONIST.value,
        ).select_related("location").order_by("code"):
            if receptionist.location_id == lobby.pk or _recipient_has_pending_offer(run, receptionist):
                continue
            if V3StaffWorkOffer.objects.filter(
                    run=run, task_code=task_code.value, task_id=task_id,
                    offered_to=receptionist,
            ).exists():
                continue
            commitment = receptionist_offer_commitment(run, receptionist, run.simulation_time)
            if commitment is None:
                continue
            route, travel_seconds = shortest_route(run, receptionist.location_id, lobby.pk)
            if route is None:
                continue
            eligible.append((receptionist, commitment, travel_seconds))
        if not eligible:
            continue
        eligible.sort(key=lambda item: (
            item[1] != StaffWorkCommitmentName.SHIFT_DUTY, item[0].code,
        ))
        receptionist, commitment, travel_seconds = eligible[0]
        yield WorkDispatch(
            task_code=task_code, task_id=task_id, recipient=receptionist,
            target_code=lobby.code, target_name=lobby.name,
            facts={
                "need": "A guest is waiting for check-in service.",
                "guest_name": checkin.guest.name,
                "request_status": checkin.status,
                "travel_seconds": travel_seconds,
                "estimated_duration_seconds": travel_seconds,
            }, commitment=commitment,
        )


def _housekeeping_dispatches(run: Run):
    from world.v3.housekeeping import eligible_room_obligations

    for obligation in V3HousekeepingObligation.objects.filter(
            run=run, status=V3HousekeepingObligation.Status.AVAILABLE,
            due_at__lte=run.simulation_time,
    ).select_related("room").order_by("due_at", "room__code"):
        task_code = StaffWorkName.GUEST_ROOM_CLEANING
        task_id = f"v3-room-obligation:{obligation.pk}"
        if V3StaffWorkOffer.objects.filter(
                run=run, task_code=task_code.value, task_id=task_id,
                status=V3StaffWorkOffer.Status.PENDING,
        ).exists():
            continue
        for housekeeper in run.people.filter(
                role=Person.Role.STAFF, job_code=StaffJobName.HOUSEKEEPER.value,
        ).select_related("location").order_by("code"):
            if (_recipient_has_pending_offer(run, housekeeper)
                    or _has_prior_pair(run, task_code, task_id, housekeeper)):
                continue
            try:
                eligible = eligible_room_obligations(
                    run.pk, housekeeper.pk, run.simulation_time,
                )
            except ValueError:
                eligible = []
            if obligation.pk not in {item.pk for item in eligible}:
                continue
            route, travel_seconds = shortest_route(
                run, housekeeper.location_id, obligation.room_id,
            )
            if route is None:
                continue
            yield WorkDispatch(
                task_code=task_code, task_id=task_id, recipient=housekeeper,
                target_code=obligation.room.code, target_name=obligation.room.name,
                facts={
                    "need": "This room has a due housekeeping obligation.",
                    "room_code": obligation.room.code,
                    "travel_seconds": travel_seconds,
                    "room_cleaning_seconds": run.guest_room_cleaning_seconds,
                    "estimated_duration_seconds": travel_seconds + run.guest_room_cleaning_seconds,
                }, commitment=StaffWorkCommitmentName.SHIFT_DUTY,
            )
            break


def work_dispatches(run: Run) -> list[WorkDispatch]:
    """Find one eligible task in each domain, without cross-domain blocking."""
    from world.scenarios.manifest import run_supports_manager_directed_work

    if not run_supports_manager_directed_work(run):
        return []
    result = []
    used_recipients = set()
    for source in (_kitchen_dispatches, _reception_dispatches, _housekeeping_dispatches):
        candidate = next(iter(source(run)), None)
        if candidate is None or candidate.recipient.pk in used_recipients:
            continue
        result.append(candidate)
        used_recipients.add(candidate.recipient.pk)
    return result


def next_work_dispatch(run: Run) -> WorkDispatch | None:
    """Return the first deterministic remote work offer that can be delivered now."""
    return next(iter(work_dispatches(run)), None)


def next_off_duty_kitchen_offer_boundary(run: Run) -> int | None:
    """Return the next five-minute point when seated demand can invite a cook volunteer."""
    if not V3RestaurantOrder.objects.filter(
            run=run, status=V3RestaurantOrder.Status.SEATED,
            person__location__code="restaurant", seated_at__isnull=False,
    ).exists():
        return None
    now = run.simulation_time
    pending_orders = set(V3StaffWorkOffer.objects.filter(
        run=run, task_code=StaffWorkName.KITCHEN_PREPARATION.value,
        status=V3StaffWorkOffer.Status.PENDING,
    ).values_list("task_id", flat=True))
    due = []
    for seated_at, pk in V3RestaurantOrder.objects.filter(
            run=run, status=V3RestaurantOrder.Status.SEATED,
            person__location__code="restaurant", seated_at__isnull=False,
    ).values_list("seated_at", "pk"):
        if f"v3-order:{pk}" in pending_orders:
            continue
        boundary = seated_at + OFF_DUTY_KITCHEN_OFFER_DELAY_SECONDS
        if boundary > now:
            due.append(boundary)
    return min(due, default=None)


def dispatch_one(run_id: int, *, owner_id, fencing_generation, command_id: int):
    """Persist one manager-authorized offer without creating a manager D1 decision."""
    with transaction.atomic():
        run = Run.objects.select_for_update().get(pk=run_id)
        assert_run_lease_locked(run.pk, owner_id, fencing_generation)
        command = RunCommand.objects.select_for_update().get(pk=command_id, run=run)
        if command.status != RunCommand.Status.RUNNING or command.owner_generation != fencing_generation:
            raise DecisionError("command_not_owned", "Dispatch command is not owned by this worker")
        candidates = work_dispatches(run)
        if not candidates:
            return None
        offers = []
        for index, candidate in enumerate(candidates):
            if candidate.task_code == StaffWorkName.KITCHEN_PREPARATION:
                label = f"Prepare the seated meal for {candidate.facts['guest_name']}"
            elif candidate.task_code == StaffWorkName.RECEPTION_SERVICE:
                label = f"Provide check-in service for {candidate.facts['guest_name']}"
            else:
                label = f"Clean room {candidate.facts['room_code']}"
            offer = V3StaffWorkOffer.objects.create(
                run=run,
                code=f"engine-{run.pk}-{run.revision}-{index}-{candidate.recipient.code}",
                task_code=candidate.task_code.value, task_id=candidate.task_id,
                communicated_facts={
                    **candidate.facts,
                    "label": label,
                    "target_location_id": candidate.target_code,
                    "target_location_name": candidate.target_name,
                    "estimated_duration_seconds": candidate.facts.get(
                        "estimated_duration_seconds", 0,
                    ),
                    "dispatch_source": "management_work_queue",
                },
                offered_by=None, offered_to=candidate.recipient,
                created_at=run.simulation_time, manager_choice=None,
            )
            event = append_event(
                run, "v3.staff_work.offer_created", at=run.simulation_time,
                person_id=candidate.recipient.pk, actors=(candidate.recipient.code,),
                location_id=candidate.recipient.location_id,
                payload={
                    "offer_id": offer.code, "task_code": offer.task_code,
                    "task_id": offer.task_id, "offered_to_person_id": candidate.recipient.code,
                    "dispatch_source": "management_work_queue",
                    "commitment_basis": candidate.commitment.value,
                    "communicated_facts": offer.communicated_facts,
                },
            )
            offer.offer_event = event
            offer.save(update_fields=("offer_event",))
            offers.append(offer)
        run.revision += 1
        run.save(update_fields=("revision",))
        result = {
            "id": run.pk, "revision": run.revision,
            "decision_state_version": run.decision_state_version,
            "simulation_time": run.simulation_time,
            "work_offer_id": offers[0].pk,
            "work_offer_ids": [offer.pk for offer in offers],
            "offered_to_person_ids": [offer.offered_to.code for offer in offers],
        }
        complete_run_command_locked(run, command_id, owner_id, fencing_generation, result)
        return None, result

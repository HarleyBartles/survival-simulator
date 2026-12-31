"""V3 actor command handling for one Run owner."""

from world.decision import DecisionError
from world.models import (
    Person, Run, RunCommand, V3ChoiceRequest, V3GuestCheckIn, V3RecreationEpisode,
    V3HousekeepingVisit, V3MealServiceWait, V3RestaurantOrder, V3CookReturnJourney,
    V3ReceptionistReturnJourney,
)
from world.v3.persistence import commit_preparation_boundary
from world.v3.persistence import runtime_from_sql_snapshot
from world.v3.runtime import RunIdentity, RunRuntime
from world.v3.choices import (
    apply_cook_choice, apply_guest_choice, apply_ready_meal_choice,
    apply_guest_checkin_choice, apply_receptionist_checkin_choice,
    freeze_cook_choice, freeze_guest_choice, freeze_ready_meal_choice,
    freeze_arriving_guest_choice, freeze_receptionist_checkin_choice,
    freeze_staff_personal_choice, staff_personal_choice_due,
    apply_housekeeper_choice, freeze_housekeeper_choice, resolve_frozen_choice,
    next_choice_available, eligible_cook_for_run, eligible_receptionists_for_checkin,
    ready_meal_has_competing_choice,
    next_cook_work_boundary, next_staff_meal_opportunity_boundary,
    apply_staff_work_offer_response, freeze_staff_work_offer_response,
)
from world.v3.hunger import guest_hunger_choice_due, sync_person_hunger_timers
from world.v3.sleep import sleep_choice_due, sleep_route_available
from world.run_runtime_commands import assert_run_lease_locked, complete_run_command_locked
from django.db import transaction


def transition_run_lifecycle(run_id, command_id, kind, payload, *, owner_id, fencing_generation):
    """Commit one fenced pause/resume transition with its durable receipt."""
    with transaction.atomic():
        run = Run.objects.select_for_update().get(pk=run_id)
        assert_run_lease_locked(run.pk, owner_id, fencing_generation)
        command = RunCommand.objects.select_for_update().get(pk=command_id, run=run)
        if (command.status != RunCommand.Status.RUNNING
                or command.owner_generation != fencing_generation):
            raise DecisionError("command_not_owned", "Lifecycle command is not claimed by this worker")
        if kind == RunCommand.Kind.PAUSE:
            if run.status == Run.Status.COMPLETE:
                raise DecisionError("run_complete", "A complete v3 Run cannot be paused")
            if run.status == Run.Status.PAUSED:
                raise DecisionError("run_paused", "The v3 Run is already paused")
            run.status = Run.Status.PAUSED
        elif kind == RunCommand.Kind.RESUME:
            if run.status != Run.Status.PAUSED:
                raise DecisionError("run_not_paused", "Only a paused v3 Run can be resumed")
            end_reached = (
                run.observation_end_seconds is not None
                and run.simulation_time >= run.observation_end_seconds
            )
            if end_reached and "observation_end_seconds" not in payload:
                raise DecisionError(
                    "observation_window_ended",
                    "Choose a later observation end or explicitly clear the observation end",
                )
            if "observation_end_seconds" in payload:
                end = payload["observation_end_seconds"]
                if (end is not None and (type(end) is not int or end <= run.simulation_time)):
                    raise DecisionError(
                        "invalid_observation_end",
                        "Observation end must be an integer after the current simulation time",
                    )
                if (not end_reached and run.observation_end_seconds is not None
                        and end != run.observation_end_seconds):
                    raise DecisionError(
                        "observation_window_active",
                        "An active observation end can change only after its boundary is reached",
                    )
                run.observation_end_seconds = end
                run.observation_boundary_pending_at = None
            run.status = Run.Status.RUNNING
        else:
            raise DecisionError("unknown_lifecycle_command", "Unsupported v3 lifecycle command")
        run.revision += 1
        run.save(update_fields=[
            "status", "revision", "observation_end_seconds",
            "observation_boundary_pending_at",
        ])
        result = {
            "status": run.status,
            "simulation_time": run.simulation_time,
            "revision": run.revision,
        }
        complete_run_command_locked(
            run, command.pk, owner_id, fencing_generation, result,
        )
        return result


def advance_one(run: Run, *, runtime: RunRuntime | None, owner_id, fencing_generation,
                command_id: int):
    """Advance one v3 Run to its next durable preparation boundary."""
    if (run.observation_end_seconds is not None
            and run.observation_end_seconds <= run.simulation_time):
        raise DecisionError(
            "observation_window_ended",
            "Resume with a later observation end or explicitly clear the observation end",
        )
    if next_choice_available(run):
        raise DecisionError("person_choice_due", "Resolve the available v3 person choice before advancing")
    from world.v3.restaurant import continue_ready_meals_without_choice
    if continue_ready_meals_without_choice(run):
        run = Run.objects.get(pk=run.pk)
        if runtime is not None:
            runtime.invalidate()
    if (runtime is None or runtime.invalidated
            or runtime.identity.revision != run.revision
            or runtime.identity.decision_state_version != run.decision_state_version):
        runtime = runtime_from_sql_snapshot(
            run.pk, owner_id=owner_id, fencing_generation=fencing_generation,
        )
    next_due = V3RestaurantOrder.objects.filter(
        run=run, status=V3RestaurantOrder.Status.PREPARING,
        preparation_due_at__gte=run.simulation_time,
    ).order_by("preparation_due_at", "arrival_order").values_list(
        "preparation_due_at", flat=True,
    ).first()
    seated_review_due = V3RestaurantOrder.objects.filter(
        run=run, status__in=(V3RestaurantOrder.Status.SEATED,
                            V3RestaurantOrder.Status.PREPARING),
        seated_wait_review_at__gte=run.simulation_time,
        person__location__code="restaurant",
    ).order_by("seated_wait_review_at", "arrival_order").values_list(
        "seated_wait_review_at", flat=True,
    ).first()
    if seated_review_due is not None:
        next_due = min([due for due in (next_due, seated_review_due) if due is not None])
    eating_due = V3RestaurantOrder.objects.filter(
        run=run, status=V3RestaurantOrder.Status.EATING,
        eating_due_at__gte=run.simulation_time,
    ).order_by("eating_due_at", "arrival_order").values_list(
        "eating_due_at", flat=True,
    ).first()
    if eating_due is not None:
        next_due = min([due for due in (next_due, eating_due) if due is not None])
    cook_return_due = V3CookReturnJourney.objects.filter(
        run=run, status=V3CookReturnJourney.Status.TRAVELLING,
        arrival_due_at__gte=run.simulation_time,
    ).order_by("arrival_due_at", "pk").values_list("arrival_due_at", flat=True).first()
    if cook_return_due is not None:
        next_due = min([due for due in (next_due, cook_return_due) if due is not None])
    receptionist_return_due = V3ReceptionistReturnJourney.objects.filter(
        run=run, status=V3ReceptionistReturnJourney.Status.TRAVELLING,
        arrival_due_at__gte=run.simulation_time,
    ).order_by("arrival_due_at", "pk").values_list("arrival_due_at", flat=True).first()
    if receptionist_return_due is not None:
        next_due = min([due for due in (next_due, receptionist_return_due) if due is not None])
    arrival_due = V3RestaurantOrder.objects.filter(
        run=run, status__in=(V3RestaurantOrder.Status.TRAVELLING,
                            V3RestaurantOrder.Status.RETURNING),
        arrival_due_at__gte=run.simulation_time,
    ).order_by("arrival_due_at", "arrival_order").values_list("arrival_due_at", flat=True).first()
    if arrival_due is not None:
        next_due = min([due for due in (next_due, arrival_due) if due is not None])
    wait_due = V3RestaurantOrder.objects.filter(
        run=run, status=V3RestaurantOrder.Status.WAITING,
        patience_deadline__gte=run.simulation_time,
    ).order_by("patience_deadline", "arrival_order").values_list(
        "patience_deadline", flat=True,
    ).first()
    if wait_due is not None:
        next_due = min([due for due in (next_due, wait_due) if due is not None])
    service_wait_due = V3MealServiceWait.objects.filter(
        run=run, status=V3MealServiceWait.Status.TRAVELLING,
        arrival_due_at__gte=run.simulation_time,
    ).order_by("arrival_due_at").values_list("arrival_due_at", flat=True).first()
    service_open_due = V3MealServiceWait.objects.filter(
        run=run, status=V3MealServiceWait.Status.WAITING,
        service_open_due_at__gte=run.simulation_time,
    ).order_by("service_open_due_at").values_list("service_open_due_at", flat=True).first()
    service_wait_due = min((due for due in (service_wait_due, service_open_due)
                            if due is not None), default=None)
    if service_wait_due is not None:
        next_due = min([due for due in (next_due, service_wait_due) if due is not None])
    if V3RestaurantOrder.objects.filter(
        run=run, status__in=(V3RestaurantOrder.Status.TRAVELLING,
                            V3RestaurantOrder.Status.WAIT_CHOICE,
                            V3RestaurantOrder.Status.WAITING),
    ).exists():
        from world.v3.meal_schedule import next_meal_service_close_after

        service_close = next_meal_service_close_after(run, run.simulation_time)
        if service_close is not None:
            next_due = min([due for due in (next_due, service_close) if due is not None])
    scheduled_arrival_due = run.v3_scheduled_guest_arrivals.filter(
        status="pending", due_at__gte=run.simulation_time,
    ).order_by("due_at", "arrival_order").values_list("due_at", flat=True).first()
    if scheduled_arrival_due is not None:
        next_due = min([due for due in (next_due, scheduled_arrival_due) if due is not None])
    checkin_prompt_due = run.v3_scheduled_guest_arrivals.filter(
        status="arrived", next_checkin_prompt_at__gte=run.simulation_time,
    ).order_by("next_checkin_prompt_at", "arrival_order").values_list(
        "next_checkin_prompt_at", flat=True,
    ).first()
    if checkin_prompt_due is not None:
        next_due = min([due for due in (next_due, checkin_prompt_due) if due is not None])
    staff_meal_opportunity_due = next_staff_meal_opportunity_boundary(run)
    if staff_meal_opportunity_due is not None:
        next_due = min([due for due in (next_due, staff_meal_opportunity_due) if due is not None])
    seated_kitchen_demand = V3RestaurantOrder.objects.filter(
        run=run, status=V3RestaurantOrder.Status.SEATED,
        person__location__code="restaurant",
    ).exists()
    if seated_kitchen_demand and eligible_cook_for_run(run) is None:
        cook_boundary = next_cook_work_boundary(run)
        if cook_boundary is not None:
            next_due = min([due for due in (next_due, cook_boundary) if due is not None])
    from world.v3.work_dispatch import next_off_duty_kitchen_offer_boundary
    off_duty_kitchen_boundary = next_off_duty_kitchen_offer_boundary(run)
    if off_duty_kitchen_boundary is not None:
        next_due = min([due for due in (next_due, off_duty_kitchen_boundary) if due is not None])
    for status, patience_deadline, service_due_at, travel_due_at, receptionist_id, commitment in (
        run.v3_guest_checkins.filter(
            status__in=(V3GuestCheckIn.Status.WAITING, V3GuestCheckIn.Status.SERVICING,
                        V3GuestCheckIn.Status.PAUSED, V3GuestCheckIn.Status.TRAVELLING),
        ).values_list("status", "patience_deadline", "service_due_at", "travel_due_at",
                      "receptionist_id", "service_commitment")
    ):
        if status == V3GuestCheckIn.Status.WAITING:
            due = patience_deadline
        elif status == V3GuestCheckIn.Status.PAUSED:
            due = None
        elif status == V3GuestCheckIn.Status.TRAVELLING:
            due = travel_due_at
        else:
            due = service_due_at
            receptionist = Person.objects.get(pk=receptionist_id)
            from world.codex import StaffDutyStateName, staff_duty_context
            schedule, duty, remaining = staff_duty_context(
                receptionist.staff_schedule_code, run.simulation_time,
            )
            voluntary = commitment == V3GuestCheckIn.ServiceCommitment.VOLUNTARY
            if not voluntary and duty != StaffDutyStateName.OFF_SHIFT and remaining:
                shift_end = run.simulation_time + remaining
                due = min(due, shift_end)
                if duty == StaffDutyStateName.ON_SHIFT:
                    clock_time = run.simulation_time % 86_400
                    seconds_to_break = (
                        schedule.break_start_seconds - clock_time
                    ) % 86_400
                    if seconds_to_break:
                        due = min(due, run.simulation_time + seconds_to_break)
        if due is not None:
            next_due = min([value for value in (next_due, due)
                            if value is not None])
    if run.v3_guest_checkins.filter(
            status__in=(V3GuestCheckIn.Status.WAITING, V3GuestCheckIn.Status.PAUSED),
    ).exists() and not run.v3_guest_checkins.filter(
            status=V3GuestCheckIn.Status.SERVICING,
    ).exists():
        from world.codex import (
            StaffDutyStateName, StaffScheduleName, STAFF_SCHEDULE_DEFINITIONS,
            next_staff_shift_start, staff_duty_context,
        )
        for receptionist in run.people.filter(job_code="receptionist").only(
                "staff_schedule_code"):
            _, duty, _ = staff_duty_context(receptionist.staff_schedule_code, run.simulation_time)
            if duty == StaffDutyStateName.OFF_SHIFT:
                shift_start = next_staff_shift_start(
                    receptionist.staff_schedule_code, run.simulation_time,
                )
                next_due = min([value for value in (next_due, shift_start)
                                if value is not None])
            elif duty == StaffDutyStateName.BREAK_AVAILABLE:
                schedule = STAFF_SCHEDULE_DEFINITIONS[
                    StaffScheduleName(receptionist.staff_schedule_code)
                ]
                break_end = (run.simulation_time - run.simulation_time % 86_400
                             + schedule.break_end_seconds)
                if break_end <= run.simulation_time:
                    break_end += 86_400
                next_due = min([value for value in (next_due, break_end)
                                if value is not None])
    housekeeping_due = [
        V3HousekeepingVisit.objects.filter(
            run=run, status=V3HousekeepingVisit.Status.TRAVELLING,
        ).order_by("arrived_at").values_list("arrived_at", flat=True).first(),
        V3HousekeepingVisit.objects.filter(
            run=run, status=V3HousekeepingVisit.Status.ACCESS_PENDING,
        ).order_by("access_deadline_at").values_list("access_deadline_at", flat=True).first(),
        V3HousekeepingVisit.objects.filter(
            run=run, status=V3HousekeepingVisit.Status.ENTRY_PERMISSION_PENDING,
        ).order_by("entry_response_deadline_at").values_list(
            "entry_response_deadline_at", flat=True,
        ).first(),
        V3HousekeepingVisit.objects.filter(
            run=run, status=V3HousekeepingVisit.Status.CLEANING,
        ).order_by("cleaning_due_at").values_list("cleaning_due_at", flat=True).first(),
        V3HousekeepingVisit.objects.filter(
            run=run, status__in=(V3HousekeepingVisit.Status.EXITING,
                                 V3HousekeepingVisit.Status.DND_EXITING),
        ).order_by("exit_due_at").values_list("exit_due_at", flat=True).first(),
    ]
    housekeeping_due = [due for due in housekeeping_due if due is not None]
    if housekeeping_due:
        next_due = min([due for due in (next_due, *housekeeping_due) if due is not None])
    if runtime.next_person_hunger_due_at is not None:
        next_due = min([due for due in (next_due, runtime.next_person_hunger_due_at)
                        if due is not None])
    if runtime.next_meal_service_wait_due_at is not None:
        next_due = min([due for due in (next_due, runtime.next_meal_service_wait_due_at)
                        if due is not None])
    if runtime.next_person_fatigue_due_at is not None:
        next_due = min([due for due in (next_due, runtime.next_person_fatigue_due_at)
                        if due is not None])
    if runtime.next_person_thirst_due_at is not None:
        next_due = min([due for due in (next_due, runtime.next_person_thirst_due_at)
                        if due is not None])
    if runtime.next_person_recreation_due_at is not None:
        next_due = min([due for due in (next_due, runtime.next_person_recreation_due_at)
                        if due is not None])
    from world.v3.choices import next_guest_meal_opportunity_boundary
    meal_opportunity_due = next_guest_meal_opportunity_boundary(run)
    if meal_opportunity_due is not None:
        next_due = min([due for due in (next_due, meal_opportunity_due) if due is not None])
    if runtime.next_water_journey_due_at is not None:
        next_due = min([due for due in (next_due, runtime.next_water_journey_due_at)
                        if due is not None])
    if runtime.next_sleep_due_at is not None:
        next_due = min([due for due in (next_due, runtime.next_sleep_due_at)
                        if due is not None])
    recreation_due = run.v3_recreation_episodes.filter(
        status__in=("travelling", "watching", "reading"),
    ).values_list("status", "arrival_due_at", "activity_due_at")
    for status, arrival_due_at, activity_due_at in recreation_due:
        due = arrival_due_at if status == "travelling" else activity_due_at
        if due is None:
            raise DecisionError("recreation_deadline_missing", "Active recreation has no saved deadline")
        next_due = min([value for value in (next_due, due) if value is not None])
    for person in run.people.filter(role=Person.Role.GUEST).only("pressure_deferrals"):
        review_at = (person.pressure_deferrals or {}).get("recreation", {}).get("review_at")
        if review_at is not None and review_at >= run.simulation_time:
            next_due = min([value for value in (next_due, int(review_at)) if value is not None])
    if run.observation_end_seconds is not None:
        if next_due is None or run.observation_end_seconds < next_due:
            next_due = run.observation_end_seconds
    if next_due is None:
        raise DecisionError("no_v3_timed_work", "The v3 Run has no scheduled preparation boundary")
    runtime.advance_to(next_due)
    attended = V3RestaurantOrder.objects.filter(
        run=run, status=V3RestaurantOrder.Status.PREPARING,
        preparation_due_at=next_due, cook__location__code="kitchen",
    ).values_list("pk", flat=True)
    result = commit_preparation_boundary(
        run.pk, runtime, next_due, owner_id=owner_id,
        fencing_generation=fencing_generation, command_id=command_id,
        attended_order_ids=attended,
    )
    return runtime, result


def resolve_staff_work_offer_one(run: Run, *, owner_id, fencing_generation,
                                 command_id: int):
    """Resolve one already delivered v3 manager offer for its named recipient."""
    from world.models import V3StaffWorkOffer

    choices = V3ChoiceRequest.objects.filter(
        run=run, person__role=Person.Role.STAFF,
        status__in=(V3ChoiceRequest.Status.FROZEN, V3ChoiceRequest.Status.ANSWERED),
        source_revision=run.revision,
    ).order_by("created_at", "person__code")
    choice = next((item for item in choices
                   if any(option.get("kind") == "v3_staff_work_offer"
                          and option.get("action") in ("accept", "decline")
                          and option.get("offer_id")
                          for option in item.packet.get("options", ()))), None)
    if choice is None:
        offers = V3StaffWorkOffer.objects.filter(
            run=run, status=V3StaffWorkOffer.Status.PENDING,
            response_choice__isnull=True,
        ).order_by("created_at", "offered_to__code")
        offer = None
        for pending in offers:
            if V3ChoiceRequest.objects.filter(
                    run=run, person_id=pending.offered_to_id,
                    source_revision=run.revision,
                    status__in=(V3ChoiceRequest.Status.FROZEN,
                                V3ChoiceRequest.Status.ANSWERED),
            ).exists():
                continue
            offer = pending
            break
        if offer is None:
            return None
        try:
            choice = freeze_staff_work_offer_response(
                run.pk, offer.pk, owner_id=owner_id,
                fencing_generation=fencing_generation,
            )
        except DecisionError as error:
            if error.code == "staff_personal_choice_due":
                return None
            raise
    resolved = (resolve_frozen_choice(choice.pk, owner_id=owner_id,
                                      fencing_generation=fencing_generation)
                if choice.status == V3ChoiceRequest.Status.FROZEN else choice)
    _, _, result = apply_staff_work_offer_response(
        resolved.pk, owner_id=owner_id, fencing_generation=fencing_generation,
        command_id=command_id,
    )
    return None, result


def dispatch_staff_work_offer_one(run: Run, *, owner_id, fencing_generation,
                                  command_id: int):
    """Dispatch one deterministic management work offer without a manager choice."""
    from world.v3.work_dispatch import dispatch_one

    return dispatch_one(
        run.pk, owner_id=owner_id, fencing_generation=fencing_generation,
        command_id=command_id,
    )


def resolve_cook_one(run: Run, *, runtime: RunRuntime | None, owner_id,
                     fencing_generation, command_id: int):
    """Resolve one cook's frozen D1 work choice and deliver its committed timer."""
    choice = V3ChoiceRequest.objects.filter(
        run=run, person__job_code="cook",
        status__in=(V3ChoiceRequest.Status.FROZEN, V3ChoiceRequest.Status.ANSWERED),
        source_revision=run.revision,
    ).order_by("created_at", "person__code").first()
    if choice is None:
        cook = eligible_cook_for_run(run)
        if cook is None:
            raise DecisionError("no_eligible_cook", "There is no on-duty cook in the kitchen")
        choice = freeze_cook_choice(run.pk, cook.pk)
    resolved = (resolve_frozen_choice(choice.pk, owner_id=owner_id, fencing_generation=fencing_generation)
                if choice.status == V3ChoiceRequest.Status.FROZEN else choice)
    applied, order, result = apply_cook_choice(
        resolved.pk, owner_id=owner_id, fencing_generation=fencing_generation,
        command_id=command_id,
    )
    if runtime is None or runtime.invalidated or runtime.env.now != run.simulation_time:
        runtime = runtime_from_sql_snapshot(
            run.pk, owner_id=owner_id, fencing_generation=fencing_generation,
        )
    else:
        try:
            from world.v3.restaurant_runtime import sync_restaurant_timers

            sync_restaurant_timers(runtime, Run.objects.get(pk=run.pk))
            runtime.identity = RunIdentity(
                run.pk, result["revision"], str(owner_id), fencing_generation,
                result["decision_state_version"],
            )
        except Exception:
            runtime.invalidate()
            runtime = runtime_from_sql_snapshot(
                run.pk, owner_id=owner_id, fencing_generation=fencing_generation,
            )
    return runtime, result


def resolve_guest_one(run: Run, *, runtime: RunRuntime | None, owner_id,
                      fencing_generation, command_id: int):
    """Resolve one guest's due personal action, arrival, or reception choice."""
    choice = V3ChoiceRequest.objects.filter(
        run=run, person__role=Person.Role.GUEST,
        status__in=(V3ChoiceRequest.Status.FROZEN, V3ChoiceRequest.Status.ANSWERED),
        source_revision=run.revision,
    ).order_by("created_at", "person__code").first()
    if choice is None:
        from world.models import V3ScheduledGuestArrival
        from world.scenarios.manifest import run_supports_first_hotel_checkin
        if run_supports_first_hotel_checkin(run):
            arrivals = V3ScheduledGuestArrival.objects.filter(
                run=run, status=V3ScheduledGuestArrival.Status.ARRIVED,
                person__v3_room_assignment__isnull=True,
            ).select_related("person", "person__location").order_by("arrival_order")
            active_guest_ids = set(V3GuestCheckIn.objects.filter(
                run=run,
                status__in=(V3GuestCheckIn.Status.WAITING, V3GuestCheckIn.Status.SERVICING,
                            V3GuestCheckIn.Status.PAUSED, V3GuestCheckIn.Status.TRAVELLING),
            ).values_list("guest_id", flat=True))
            active_water_guest_ids = set(run.v3_water_journeys.filter(
                status__in=("travelling", "drinking"),
            ).values_list("active_person_id", flat=True))
            pending_communication_guest_ids = set(
                run.v3_guest_meal_schedule_questions.filter(status="pending")
                .values_list("guest_id", flat=True)
            )
            arrival = next((item for item in arrivals
                            if item.person_id not in active_guest_ids
                            and item.person_id not in active_water_guest_ids
                            and item.person_id not in pending_communication_guest_ids
                            and (item.next_checkin_prompt_at is None
                                 or item.next_checkin_prompt_at <= run.simulation_time)), None)
            if arrival is not None:
                choice = freeze_arriving_guest_choice(
                    run.pk, arrival.person_id, owner_id=owner_id,
                    fencing_generation=fencing_generation,
                )
    if choice is None:
        seated_review = V3RestaurantOrder.objects.filter(
            run=run, status__in=(V3RestaurantOrder.Status.SEATED,
                                V3RestaurantOrder.Status.PREPARING),
            seated_wait_review_at__lte=run.simulation_time,
            person__location__code="restaurant",
        ).exclude(
            status=V3RestaurantOrder.Status.PREPARING,
            preparation_due_at__lte=run.simulation_time,
        ).order_by("seated_wait_review_at", "arrival_order", "person__code").first()
        if seated_review is not None:
            from world.v3.choices import freeze_seated_meal_wait_choice

            choice = freeze_seated_meal_wait_choice(
                run.pk, seated_review.pk, owner_id=owner_id,
                fencing_generation=fencing_generation,
            )
    if choice is None:
        wait_order = V3RestaurantOrder.objects.filter(
            run=run, status=V3RestaurantOrder.Status.WAIT_CHOICE,
        ).order_by("arrival_order", "person__code").first()
        if wait_order is not None:
            from world.v3.choices import freeze_restaurant_wait_choice

            choice = freeze_restaurant_wait_choice(
                run.pk, wait_order.pk, owner_id=owner_id,
                fencing_generation=fencing_generation,
            )
    if choice is None:
        pending_staff = V3ChoiceRequest.objects.filter(
            run=run, person__role=Person.Role.STAFF,
            status__in=(V3ChoiceRequest.Status.FROZEN, V3ChoiceRequest.Status.ANSWERED),
            source_revision=run.revision,
        ).order_by("created_at", "person__code")
        choice = next((candidate for candidate in pending_staff
                       if candidate.packet.get("decision_envelope", {}).get("phase")
                       == "intention"
                       or any(item.get("kind") in {
                                  "sleep_choice", "pressure_deferral", "local_pressure_action",
                                  "travel_to_water", "restaurant_consume_choice",
                              }
                              for item in candidate.packet.get("options", ()))), None)
    if choice is None:
        ready_order = V3RestaurantOrder.objects.filter(
            run=run, status=V3RestaurantOrder.Status.READY,
            person__location__code="restaurant",
        ).select_related("person", "person__location").order_by(
            "arrival_order", "person__code",
        ).first()
        if ready_order is not None:
            from world.scenarios.manifest import run_supports_first_hotel_restaurant_lifecycle
            if (run_supports_first_hotel_restaurant_lifecycle(run)
                    and ready_meal_has_competing_choice(run, ready_order)):
                if ready_order.person.role == Person.Role.GUEST:
                    choice = freeze_guest_choice(
                        run.pk, ready_order.person_id, owner_id=owner_id,
                        fencing_generation=fencing_generation,
                    )
                else:
                    choice = freeze_staff_personal_choice(
                        run.pk, ready_order.person_id, owner_id=owner_id,
                        fencing_generation=fencing_generation,
                    )
            elif not run_supports_first_hotel_restaurant_lifecycle(run):
                choice = freeze_ready_meal_choice(
                    run.pk, ready_order.person_id, owner_id=owner_id,
                    fencing_generation=fencing_generation,
                )
    if choice is None:
        guests = Person.objects.filter(
            run=run, role=Person.Role.GUEST, v3_room_assignment__isnull=False,
        ).select_related("v3_room_assignment", "location").order_by("code")
        active_sleepers = set(run.v3_sleep_episodes.filter(
            status__in=("travelling", "sleeping"),
        ).values_list("person_id", flat=True))
        active_water_people = set(run.v3_water_journeys.filter(
            status__in=("travelling", "drinking"),
        ).values_list("active_person_id", flat=True))
        active_checkin_guests = set(run.v3_guest_checkins.filter(
            status__in=(V3GuestCheckIn.Status.SERVICING, V3GuestCheckIn.Status.TRAVELLING),
        ).values_list("guest_id", flat=True))

        guest = next((person for person in guests
                      if person.pk not in active_sleepers and person.pk not in active_water_people
                      and person.pk not in active_checkin_guests
                      and _guest_choice_due(person, run)
                      and (_guest_can_stop_cleaning(person, run)
                           or not V3RestaurantOrder.objects.filter(
                               run=run, person=person,
                               status__in=(V3RestaurantOrder.Status.TRAVELLING,
                                           V3RestaurantOrder.Status.RETURNING,
                                           V3RestaurantOrder.Status.WAIT_CHOICE,
                                           V3RestaurantOrder.Status.WAITING,
                                           V3RestaurantOrder.Status.SEATED,
                                           V3RestaurantOrder.Status.PREPARING,
                                           V3RestaurantOrder.Status.READY,
                                           V3RestaurantOrder.Status.EATING),
                           ).exists())), None)
        if guest is None:
            staff = next((person for person in Person.objects.filter(
                run=run, role=Person.Role.STAFF,
            ).select_related("location").order_by("code")
                          if staff_personal_choice_due(person, run.simulation_time)), None)
            if staff is None:
                return None
            choice = freeze_staff_personal_choice(
                run.pk, staff.pk, owner_id=owner_id,
                fencing_generation=fencing_generation,
            )
        else:
            choice = freeze_guest_choice(
                run.pk, guest.pk, owner_id=owner_id,
                fencing_generation=fencing_generation,
            )
    resolved = (resolve_frozen_choice(choice.pk, owner_id=owner_id, fencing_generation=fencing_generation)
                if choice.status == V3ChoiceRequest.Status.FROZEN else choice)
    selected_option_id = (resolved.answer or {}).get("answer", {}).get("option_id")
    selected_option = next((option for option in resolved.packet.get("options", ())
                            if option.get("id") == selected_option_id), None)
    is_checkin_choice = selected_option is not None and selected_option.get("kind") == "guest_checkin"
    is_cook_work_choice = (selected_option is not None
                           and selected_option.get("kind") == "task"
                           and selected_option.get("task_code") == "kitchen_preparation")
    if is_checkin_choice:
        applied, checkin, result = apply_guest_checkin_choice(
            resolved.pk, owner_id=owner_id, fencing_generation=fencing_generation,
            command_id=command_id,
        )
    elif is_cook_work_choice:
        applied, order, result = apply_cook_choice(
            resolved.pk, owner_id=owner_id, fencing_generation=fencing_generation,
            command_id=command_id,
        )
    else:
        is_consumption = selected_option_id.startswith("consume:")
        if is_consumption:
            applied, order, result = apply_ready_meal_choice(
                resolved.pk, owner_id=owner_id, fencing_generation=fencing_generation,
                command_id=command_id,
            )
        elif any(option.get("id", "").startswith("sleep:")
                 for option in resolved.packet.get("options", ())):
            selected_id = resolved.answer["answer"]["option_id"]
            if selected_id.startswith("sleep:"):
                from world.v3.sleep import apply_sleep_choice
                applied, episode, result = apply_sleep_choice(
                    resolved.pk, owner_id=owner_id, generation=fencing_generation,
                    command_id=command_id,
                )
                order = None
            else:
                applied, order, result = apply_guest_choice(
                    resolved.pk, owner_id=owner_id, fencing_generation=fencing_generation,
                    command_id=command_id,
                )
        else:
            applied, order, result = apply_guest_choice(
                resolved.pk, owner_id=owner_id, fencing_generation=fencing_generation,
                command_id=command_id,
            )
    if runtime is None or runtime.invalidated or runtime.env.now != run.simulation_time:
        runtime = runtime_from_sql_snapshot(
            run.pk, owner_id=owner_id, fencing_generation=fencing_generation,
        )
    else:
        runtime.identity = RunIdentity(
            run.pk, result["revision"], str(owner_id), fencing_generation,
            result["decision_state_version"],
        )
    from world.v3.restaurant_runtime import sync_restaurant_timers

    current_run = Run.objects.get(pk=run.pk)
    sync_restaurant_timers(runtime, current_run)
    from world.v3.housekeeping import sync_housekeeping_timers

    sync_housekeeping_timers(runtime, current_run)
    sync_person_hunger_timers(runtime, current_run)
    from world.v3.recreation_pressure import sync_person_recreation_timers
    sync_person_recreation_timers(runtime, current_run)
    from world.v3.sleep import sync_person_fatigue_timers
    from world.v3.thirst import sync_person_thirst_timers
    from world.v3.sleep import sync_sleep_timers
    sync_person_fatigue_timers(runtime, current_run)
    sync_person_thirst_timers(runtime, current_run)
    sync_sleep_timers(runtime, current_run)
    from world.v3.water import sync_water_timers
    sync_water_timers(runtime, current_run)
    return runtime, result


def resolve_receptionist_one(run: Run, *, runtime: RunRuntime | None, owner_id,
                             fencing_generation, command_id: int):
    """Resolve one voluntary Receptionist decision for an open check-in."""
    from world.scenarios.manifest import run_supports_first_hotel_checkin
    if not run_supports_first_hotel_checkin(run):
        return None

    from world.scenarios.manifest import run_supports_first_hotel_direct_reception_communication
    if run_supports_first_hotel_direct_reception_communication(run):
        question = run.v3_guest_meal_schedule_questions.filter(
            status="pending",
        ).select_related("guest", "receptionist").order_by("requested_at", "pk").first()
        if question is not None:
            from world.v3.reception_communication import (
                apply_meal_schedule_response, freeze_meal_schedule_response,
            )
            choice = freeze_meal_schedule_response(
                run.pk, question.pk, owner_id=owner_id,
                fencing_generation=fencing_generation,
            )
            if choice is not None:
                resolved = (resolve_frozen_choice(
                    choice.pk, owner_id=owner_id, fencing_generation=fencing_generation,
                ) if choice.status == V3ChoiceRequest.Status.FROZEN else choice)
                _, evidence, result = apply_meal_schedule_response(
                    resolved.pk, owner_id=owner_id,
                    fencing_generation=fencing_generation, command_id=command_id,
                )
                return runtime_from_sql_snapshot(
                    run.pk, owner_id=owner_id, fencing_generation=fencing_generation,
                ), result

    active = V3GuestCheckIn.objects.filter(
        run=run,
        status__in=(V3GuestCheckIn.Status.WAITING, V3GuestCheckIn.Status.PAUSED),
    ).exists()
    service_active = V3GuestCheckIn.objects.filter(
        run=run, status=V3GuestCheckIn.Status.SERVICING,
    ).exists()
    if not active or service_active:
        return None

    receptionist_choices = V3ChoiceRequest.objects.filter(
        run=run, person__job_code="receptionist",
        status__in=(V3ChoiceRequest.Status.FROZEN, V3ChoiceRequest.Status.ANSWERED),
        source_revision=run.revision,
    ).order_by("created_at", "person__code")
    choice = next((candidate for candidate in receptionist_choices
                   if any(
                       option.get("kind") == "task"
                       and option.get("task_code") == "reception_service"
                       and option.get("id", "").startswith((
                           "accept-checkin:", "resume-checkin:",
                       ))
                       for option in candidate.packet.get("options", ())
                   )), None)
    if choice is None:
        receptionist = next(iter(eligible_receptionists_for_checkin(run)), None)
        if receptionist is None:
            return None
        choice = freeze_receptionist_checkin_choice(
            run.pk, receptionist.pk, owner_id=owner_id,
            fencing_generation=fencing_generation,
        )

    resolved = (resolve_frozen_choice(choice.pk, owner_id=owner_id,
                                      fencing_generation=fencing_generation)
                if choice.status == V3ChoiceRequest.Status.FROZEN else choice)
    selected_id = resolved.answer["answer"]["option_id"]
    selected = next((option for option in resolved.packet.get("options", ())
                     if option.get("id") == selected_id), None)
    if (selected is not None and selected.get("kind") == "task"
            and selected.get("task_code") == "reception_service"):
        _, checkin, result = apply_receptionist_checkin_choice(
            resolved.pk, owner_id=owner_id, fencing_generation=fencing_generation,
            command_id=command_id,
        )
    elif selected is not None and selected.get("kind") == "sleep_choice":
        from world.v3.sleep import apply_sleep_choice
        _, _, result = apply_sleep_choice(
            resolved.pk, owner_id=owner_id, generation=fencing_generation,
            command_id=command_id,
        )
        checkin = None
    else:
        from world.v3.choices import apply_guest_choice
        _, _, result = apply_guest_choice(
            resolved.pk, owner_id=owner_id, fencing_generation=fencing_generation,
            command_id=command_id,
        )
        checkin = None
    if runtime is None or runtime.invalidated or runtime.env.now != run.simulation_time:
        runtime = runtime_from_sql_snapshot(
            run.pk, owner_id=owner_id, fencing_generation=fencing_generation,
        )
    else:
        runtime.identity = RunIdentity(
            run.pk, result["revision"], str(owner_id), fencing_generation,
            result["decision_state_version"],
        )
    from world.v3.restaurant_runtime import sync_restaurant_timers
    from world.v3.housekeeping import sync_housekeeping_timers
    from world.v3.sleep import sync_person_fatigue_timers
    from world.v3.thirst import sync_person_thirst_timers
    from world.v3.water import sync_water_timers
    current_run = Run.objects.get(pk=run.pk)
    sync_restaurant_timers(runtime, current_run)
    sync_housekeeping_timers(runtime, current_run)
    sync_person_hunger_timers(runtime, current_run)
    sync_person_fatigue_timers(runtime, current_run)
    sync_person_thirst_timers(runtime, current_run)
    from world.v3.recreation_pressure import sync_person_recreation_timers
    sync_person_recreation_timers(runtime, current_run)
    sync_water_timers(runtime, current_run)
    from world.v3.sleep import sync_sleep_timers
    sync_sleep_timers(runtime, current_run)
    return runtime, result


def _guest_choice_due(person: Person, run: Run) -> bool:
    from world.v3.choices import (
        _guest_meal_choice_location_available, _guest_meal_opportunity_due,
        _meal_choice_available_for_due_hunger, _water_options,
        guest_recreation_choice_due,
    )
    if run.v3_meal_service_waits.filter(
            person=person,
            status__in=(V3MealServiceWait.Status.TRAVELLING,
                        V3MealServiceWait.Status.WAITING),
    ).exists():
        return False
    if run.v3_water_journeys.filter(
            active_person=person, status__in=("travelling", "drinking"),
    ).exists():
        return False
    recreation_status = run.v3_recreation_episodes.filter(
        person=person,
        status__in=(V3RecreationEpisode.Status.TRAVELLING,
                    V3RecreationEpisode.Status.WATCHING,
                    V3RecreationEpisode.Status.READING),
    ).values_list("status", flat=True).first()
    if recreation_status is not None:
        return (
            recreation_status in (V3RecreationEpisode.Status.WATCHING,
                                  V3RecreationEpisode.Status.READING)
            and _guest_can_stop_cleaning(person, run)
        )
    if (_guest_meal_choice_location_available(run, person)
            and guest_hunger_choice_due(person, run.simulation_time)
            and _meal_choice_available_for_due_hunger(run, person)):
        return True
    if _guest_meal_opportunity_due(run, person):
        return True
    if (sleep_choice_due(person, run.simulation_time)
            and sleep_route_available(person)):
        return True
    if _water_options(run, person)[0]:
        return True
    if guest_recreation_choice_due(run, person):
        return True
    return _guest_can_stop_cleaning(person, run)


def _guest_can_stop_cleaning(person: Person, run: Run) -> bool:
    from world.v3.housekeeping import active_housekeeping_visit_for_occupant

    return active_housekeeping_visit_for_occupant(run, person) is not None


def resolve_housekeeper_one(run: Run, *, runtime: RunRuntime | None, owner_id,
                            fencing_generation, command_id: int):
    """Resolve an on-shift housekeeper's room choice through D1 and start travel."""
    choice = V3ChoiceRequest.objects.filter(
        run=run, person__job_code="housekeeper",
        status__in=(V3ChoiceRequest.Status.FROZEN, V3ChoiceRequest.Status.ANSWERED),
        source_revision=run.revision,
    ).order_by("created_at", "person__code").first()
    if choice is None:
        from world.v3.housekeeping import housekeeper_can_start_work

        staff = Person.objects.filter(
            run=run, role=Person.Role.STAFF, job_code="housekeeper",
        ).select_related("location").order_by("code")
        active_owners = set(V3HousekeepingVisit.objects.filter(
            run=run,
            status__in=(V3HousekeepingVisit.Status.TRAVELLING,
                        V3HousekeepingVisit.Status.ACCESS_PENDING,
                        V3HousekeepingVisit.Status.ENTRY_PERMISSION_PENDING,
                        V3HousekeepingVisit.Status.CLEANING,
                        V3HousekeepingVisit.Status.EXITING,
                        V3HousekeepingVisit.Status.DND_EXITING),
        ).values_list("housekeeper_id", flat=True))
        active_owners.update(run.v3_water_journeys.filter(
            status__in=("travelling", "drinking"),
        ).values_list("active_person_id", flat=True))
        housekeeper = next((person for person in staff if person.pk not in active_owners
                            and housekeeper_can_start_work(person, run.simulation_time)), None)
        if housekeeper is None:
            raise DecisionError("no_eligible_housekeeper", "No housekeeper is on shift")
        choice = freeze_housekeeper_choice(run.pk, housekeeper.pk)
    resolved = (resolve_frozen_choice(choice.pk, owner_id=owner_id,
                                      fencing_generation=fencing_generation)
                if choice.status == V3ChoiceRequest.Status.FROZEN else choice)
    applied, visit, result = apply_housekeeper_choice(
        resolved.pk, owner_id=owner_id, fencing_generation=fencing_generation,
        command_id=command_id,
    )
    if runtime is None or runtime.invalidated or runtime.env.now != run.simulation_time:
        runtime = runtime_from_sql_snapshot(
            run.pk, owner_id=owner_id, fencing_generation=fencing_generation,
        )
    else:
        runtime.identity = RunIdentity(
            run.pk, result["revision"], str(owner_id), fencing_generation,
            result["decision_state_version"],
        )
    from world.v3.housekeeping import sync_housekeeping_timers
    sync_housekeeping_timers(runtime, Run.objects.get(pk=run.pk))
    return runtime, result


def housekeeping_command_one(run: Run, *, runtime: RunRuntime | None, owner_id,
                             fencing_generation, command_id: int, payload: dict):
    """Commit one occupant response to a delivered housekeeping access request."""
    from world.v3.housekeeping import (
        respond_to_visit, sync_housekeeping_timers,
    )

    with transaction.atomic():
        current = Run.objects.select_for_update().get(pk=run.pk)
        assert_run_lease_locked(current.pk, owner_id, fencing_generation)
        visit = respond_to_visit(
            payload["visit_id"], payload["person_id"], payload["response"],
            current.simulation_time,
        )
        detail = {"visit_id": visit.pk, "visit_status": visit.status,
                  "cleaning_due_at": visit.cleaning_due_at,
                  "exit_due_at": visit.exit_due_at}
        current.revision += 1
        current.save(update_fields=["revision"])
        result = {"id": current.pk, "revision": current.revision,
                  "decision_state_version": current.decision_state_version,
                  "simulation_time": current.simulation_time, **detail}
        complete_run_command_locked(
            current, command_id, owner_id, fencing_generation, result,
        )
    if runtime is None or runtime.invalidated or runtime.env.now != run.simulation_time:
        runtime = runtime_from_sql_snapshot(
            run.pk, owner_id=owner_id, fencing_generation=fencing_generation,
        )
    else:
        runtime.identity = RunIdentity(
            run.pk, result["revision"], str(owner_id), fencing_generation,
            result["decision_state_version"],
        )
    sync_housekeeping_timers(runtime, Run.objects.get(pk=run.pk))
    return runtime, result


def depart_restaurant_one(run: Run, *, runtime: RunRuntime | None, owner_id,
                          fencing_generation, command_id: int, order_id: int,
                          person_id: int):
    """Return a diner to their assigned room while preparation keeps its timer."""
    from world.v3.restaurant import leave

    with transaction.atomic():
        current = Run.objects.select_for_update().get(pk=run.pk)
        assert_run_lease_locked(current.pk, owner_id, fencing_generation)
        order = V3RestaurantOrder.objects.select_for_update().select_related(
            "person__v3_room_assignment",
        ).get(pk=order_id, run=current, person_id=person_id)
        if (order.status != V3RestaurantOrder.Status.PREPARING
                or order.person.v3_room_assignment.run_id != current.pk):
            raise DecisionError("restaurant_order_unavailable",
                                "Guest has no active preparation or assigned room")
        guest = Person.objects.select_for_update().get(pk=person_id, run=current)
        guest.location_id = order.person.v3_room_assignment.room_id
        guest.save(update_fields=["location"])
        leave(order.pk, current.simulation_time)
        current.revision += 1
        current.save(update_fields=["revision"])
        result = {"id": current.pk, "revision": current.revision,
                  "decision_state_version": current.decision_state_version,
                  "simulation_time": current.simulation_time,
                  "departed_person_id": guest.pk, "order_id": order.pk,
                  "preparation_due_at": order.preparation_due_at,
                  "table_released": True}
        complete_run_command_locked(
            current, command_id, owner_id, fencing_generation, result,
        )
    if runtime is None or runtime.invalidated or runtime.env.now != run.simulation_time:
        runtime = runtime_from_sql_snapshot(
            run.pk, owner_id=owner_id, fencing_generation=fencing_generation,
        )
    else:
        runtime.identity = RunIdentity(
            run.pk, result["revision"], str(owner_id), fencing_generation,
            result["decision_state_version"],
        )
    return runtime, result

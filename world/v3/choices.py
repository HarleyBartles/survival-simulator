"""Frozen owner-scoped D1 choice persistence for v3 Runs."""

from asgiref.sync import async_to_sync
from django.db import transaction
from django.db.models import F
import inspect

from uuid import uuid4

from world.codex import (
    ActivityName,
    ACTIVITY_DEFINITIONS,
    CODEX,
    CONDITION_DEFINITIONS,
    CONTRACT_ID,
    CONTRACT_VERSION,
    INTENTION_DEFINITIONS,
    MEAL_SERVICE_WINDOWS,
    PRESSURE_DEFINITIONS,
    PRESSURE_DEFERRAL_POLICY,
    SETTING_DEFINITIONS,
    STAFF_JOB_DEFINITIONS,
    STAFF_SCHEDULE_DEFINITIONS,
    STAFF_WORK_DEFINITIONS,
    TRAIT_DEFINITIONS,
    DecisionEnvelope,
    DecisionOption,
    DecisionPacket,
    DecisionPhaseName,
    IntentionName,
    PressureName,
    PersonState,
    StaffDutyStateName,
    StaffJobName,
    StaffProfile,
    StaffSupervisor,
    StaffWorkActionName,
    StaffWorkCommitmentName,
    StaffWorkName,
    StaffWorkStatusName,
    StaffWorkOption,
    SettingName,
    StaffScheduleName,
    TraitName,
)
from world.decision import DecisionError, provider_for
from world.models import (
    Person, Run, V3ChoiceRequest, V3RestaurantOrder,
    V3HousekeepingObligation, V3HousekeepingVisit,
)
from world.run_runtime_commands import assert_run_lease_locked, complete_run_command_locked
from world.v3.hotel import cook_is_available
from world.v3.restaurant import start_preparation


async def _choose(provider, packet):
    result = provider.choose(packet)
    if inspect.isawaitable(result):
        result = await result
    return result


@transaction.atomic
def freeze_choice(run_id: int, person_id: int, packet_data: dict) -> V3ChoiceRequest:
    run = Run.objects.select_for_update().get(pk=run_id)
    if run.execution_version != Run.ExecutionVersion.V3:
        raise DecisionError("wrong_execution_version", "v3 choices require a v3 Run")
    person = run.people.filter(pk=person_id).first()
    if person is None:
        raise DecisionError("unknown_person", "Choice owner does not belong to this Run")
    packet = DecisionPacket.model_validate(packet_data)
    if packet.person.id != person.code or packet.simulation_time != run.simulation_time:
        raise DecisionError("stale_choice_packet", "Choice packet owner or simulation time is stale")
    return V3ChoiceRequest.objects.create(
        run=run, person=person, source_revision=run.revision,
        packet=packet.model_dump(mode="json"),
    )


def resolve_frozen_choice(choice_id: int) -> V3ChoiceRequest:
    """Call the configured D1 provider outside SQL, then fence the answer save."""
    choice = V3ChoiceRequest.objects.select_related("run").get(pk=choice_id)
    if choice.status != V3ChoiceRequest.Status.FROZEN:
        raise DecisionError("choice_not_frozen", "Choice request is not awaiting a provider")
    packet = DecisionPacket.model_validate(choice.packet)
    answer, evidence = async_to_sync(_choose)(provider_for(choice.run.provider), packet)
    stale = False
    with transaction.atomic():
        run = Run.objects.select_for_update().get(pk=choice.run_id)
        current = V3ChoiceRequest.objects.select_for_update().get(pk=choice_id)
        if (run.execution_version != Run.ExecutionVersion.V3
                or run.revision != current.source_revision
                or current.status != V3ChoiceRequest.Status.FROZEN):
            current.status = V3ChoiceRequest.Status.STALE
            current.save(update_fields=["status"])
            stale = True
        else:
            current.status = V3ChoiceRequest.Status.ANSWERED
            current.answer = {
                "answer": answer.model_dump(mode="json"),
                "provider_evidence": evidence,
            }
            current.save(update_fields=["status", "answer"])
    if stale:
        raise DecisionError("stale_choice_answer", "Run changed while D1 was resolving the choice")
    return current


def next_choice_available(run: Run) -> bool:
    """Report whether a guest, cook, or available housekeeper can make a choice now."""
    if V3ChoiceRequest.objects.filter(
            run=run, source_revision=run.revision,
            status__in=(V3ChoiceRequest.Status.FROZEN, V3ChoiceRequest.Status.ANSWERED),
    ).exists():
        return True
    if Person.objects.filter(
            run=run, role=Person.Role.GUEST,
            location_id=F("v3_room_assignment__room_id"),
            hunger__gte=PRESSURE_DEFINITIONS[PressureName.HUNGER].offers_at,
    ).exclude(v3_restaurant_orders__status__in=(
            V3RestaurantOrder.Status.TRAVELLING, V3RestaurantOrder.Status.WAITING,
            V3RestaurantOrder.Status.SEATED, V3RestaurantOrder.Status.PREPARING,
            V3RestaurantOrder.Status.READY,
    )).exists():
        return True
    if V3RestaurantOrder.objects.filter(
            run=run, status=V3RestaurantOrder.Status.SEATED,
            person__location__code="restaurant",
    ).exists():
        return True
    from world.v3.housekeeping import housekeeper_is_available

    active_housekeepers = set(run.v3_housekeeping_visits.filter(status__in=(
        V3HousekeepingVisit.Status.TRAVELLING,
        V3HousekeepingVisit.Status.ACCESS_PENDING,
        V3HousekeepingVisit.Status.CLEANING,
    )).values_list("housekeeper_id", flat=True))
    if not run.v3_housekeeping_obligations.filter(
            status=V3HousekeepingObligation.Status.AVAILABLE,
            due_at__lte=run.simulation_time,
    ).exists():
        return False
    return any(
        person.pk not in active_housekeepers
        and housekeeper_is_available(person.staff_schedule_code, run.simulation_time)
        for person in run.people.filter(role=Person.Role.STAFF, job_code=StaffJobName.HOUSEKEEPER)
    )


def freeze_cook_choice(run_id: int, cook_id: int) -> V3ChoiceRequest:
    """Freeze eligible kitchen demand for one on-duty cook's D1 decision."""
    run = Run.objects.get(pk=run_id)
    cook = Person.objects.select_related("location", "supervisor").filter(
        pk=cook_id, run=run, role=Person.Role.STAFF, job_code=StaffJobName.COOK.value,
    ).first()
    if cook is None or cook.location.code != "kitchen":
        raise DecisionError("cook_unavailable", "The cook is not available at the kitchen")
    if not cook_is_available(cook.staff_schedule_code, run.simulation_time):
        raise DecisionError("cook_off_shift", "The cook is outside their shift or break")
    pending = list(V3RestaurantOrder.objects.filter(
        run=run, status=V3RestaurantOrder.Status.SEATED,
        person__location__code="restaurant",
    ).order_by("arrival_order", "person__code"))
    if not pending:
        raise DecisionError("no_kitchen_demand", "There are no seated diners awaiting a cook")

    schedule = STAFF_SCHEDULE_DEFINITIONS[StaffScheduleName(cook.staff_schedule_code)]
    shift_end = _shift_end(cook.staff_schedule_code, run.simulation_time)
    remaining_shift = shift_end - run.simulation_time
    job = StaffJobName(cook.job_code)
    job_definition = STAFF_JOB_DEFINITIONS[job]
    supervisor = StaffSupervisor(
        id=cook.supervisor.code, name=cook.supervisor.name,
        job_code=StaffJobName(cook.supervisor.job_code),
    )
    profile = StaffProfile(
        job_code=job, title=job_definition.title, department=job_definition.department,
        reports_to=supervisor, schedule_code=StaffScheduleName(cook.staff_schedule_code),
        shift_code=schedule.shift, duty_state=StaffDutyStateName.ON_SHIFT,
        remaining_shift_seconds=remaining_shift,
        break_start_seconds=schedule.break_start_seconds,
        break_end_seconds=schedule.break_end_seconds,
    )
    state = PersonState(
        id=cook.code, name=cook.name, role="staff", staff_profile=profile,
        age=cook.age, gender=cook.gender if cook.gender != "unspecified" else "nonbinary",
        conditions=cook.conditions, location_id=cook.location.code,
        known_location_codes=sorted(set(cook.known_location_codes + [cook.location.code])),
        needs={"hunger": float(cook.hunger), "thirst": float(cook.thirst),
               "fatigue": float(cook.fatigue), "recreation": float(cook.recreation),
               "danger": float(cook.perceived_danger)},
        traits={trait.value: float(cook.traits.get(trait.value, 0.5))
                for trait in TRAIT_DEFINITIONS},
        pressure_deferrals=cook.pressure_deferrals,
    )
    options = [{
        "id": f"accept-v3-order-{order.pk}", "kind": "task",
        "action": StaffWorkActionName.ACCEPT.value,
        "task_id": f"v3-order:{order.pk}",
        "task_code": StaffWorkName.KITCHEN_PREPARATION.value,
        "task_status": StaffWorkStatusName.AVAILABLE.value,
        "owner_person_id": None,
        "commitment": StaffWorkCommitmentName.SHIFT_DUTY.value,
        "remaining_shift_seconds": remaining_shift,
        "reason": "A diner is seated and waiting for a meal.",
        "label": f"Prepare the meal for {order.person.name}",
        "estimated_duration_seconds": run.meal_preparation_seconds,
    } for order in pending]
    packet = DecisionPacket(
        request_id=str(uuid4()), contract_id=CONTRACT_ID, contract_version=CONTRACT_VERSION,
        decision_envelope=DecisionEnvelope(
            phase=DecisionPhaseName.ACTION, active_intention=IntentionName.DO_WORK.value,
            candidate_ids=[option["id"] for option in options],
            candidate_intentions={option["id"]: IntentionName.DO_WORK.value for option in options},
        ),
        simulation_time=run.simulation_time, terms=CODEX, person=state,
        meal_slot_capacity=run.meal_slot_capacity,
        meal_preparation_seconds=run.meal_preparation_seconds,
        pressure_definitions=PRESSURE_DEFINITIONS,
        pressure_deferral_policy=PRESSURE_DEFERRAL_POLICY,
        meal_service_windows=MEAL_SERVICE_WINDOWS,
        trait_definitions=TRAIT_DEFINITIONS,
        condition_definitions=CONDITION_DEFINITIONS,
        intention_definitions=INTENTION_DEFINITIONS,
        activity_definitions=ACTIVITY_DEFINITIONS,
        setting_definitions=SETTING_DEFINITIONS,
        staff_work_definitions={
            StaffWorkName.KITCHEN_PREPARATION: STAFF_WORK_DEFINITIONS[
                StaffWorkName.KITCHEN_PREPARATION
            ].model_copy(update={"duration_seconds": run.meal_preparation_seconds}),
        },
        known_evidence=[], options=options,
    )
    return freeze_choice(run.pk, cook.pk, packet.model_dump(mode="json"))


def freeze_housekeeper_choice(run_id: int, housekeeper_id: int) -> V3ChoiceRequest:
    """Offer due rooms as a qualified housekeeper's own shift-work choice."""
    from world.v3.housekeeping import eligible_room_obligations, housekeeper_is_available

    run = Run.objects.get(pk=run_id)
    housekeeper = Person.objects.select_related("location", "supervisor").filter(
        pk=housekeeper_id, run=run, role=Person.Role.STAFF,
        job_code=StaffJobName.HOUSEKEEPER.value,
    ).first()
    if housekeeper is None or not housekeeper_is_available(
            housekeeper.staff_schedule_code, run.simulation_time):
        raise DecisionError("housekeeper_unavailable", "Housekeeper is outside their shift or break")
    if V3HousekeepingVisit.objects.filter(
            run=run, housekeeper=housekeeper,
            status__in=(V3HousekeepingVisit.Status.TRAVELLING,
                        V3HousekeepingVisit.Status.ACCESS_PENDING,
                        V3HousekeepingVisit.Status.CLEANING),
    ).exists():
        raise DecisionError("housekeeper_busy", "Housekeeper already has an active room visit")
    obligations = eligible_room_obligations(run.pk, housekeeper.pk, run.simulation_time)
    if not obligations:
        raise DecisionError("no_housekeeping_demand", "There are no due reachable rooms awaiting cleaning")
    schedule = STAFF_SCHEDULE_DEFINITIONS[StaffScheduleName(housekeeper.staff_schedule_code)]
    remaining_shift = _shift_end(housekeeper.staff_schedule_code, run.simulation_time) - run.simulation_time
    supervisor = StaffSupervisor(
        id=housekeeper.supervisor.code, name=housekeeper.supervisor.name,
        job_code=StaffJobName(housekeeper.supervisor.job_code),
    )
    profile = StaffProfile(
        job_code=StaffJobName.HOUSEKEEPER,
        title=STAFF_JOB_DEFINITIONS[StaffJobName.HOUSEKEEPER].title,
        department=STAFF_JOB_DEFINITIONS[StaffJobName.HOUSEKEEPER].department,
        reports_to=supervisor, schedule_code=StaffScheduleName(housekeeper.staff_schedule_code),
        shift_code=schedule.shift, duty_state=StaffDutyStateName.ON_SHIFT,
        remaining_shift_seconds=remaining_shift,
        break_start_seconds=schedule.break_start_seconds,
        break_end_seconds=schedule.break_end_seconds,
    )
    state = PersonState(
        id=housekeeper.code, name=housekeeper.name, role="staff", staff_profile=profile,
        age=housekeeper.age,
        gender=housekeeper.gender if housekeeper.gender != "unspecified" else "nonbinary",
        conditions=housekeeper.conditions, location_id=housekeeper.location.code,
        known_location_codes=sorted(set(housekeeper.known_location_codes + [housekeeper.location.code])),
        needs={"hunger": float(housekeeper.hunger), "thirst": float(housekeeper.thirst),
               "fatigue": float(housekeeper.fatigue), "recreation": float(housekeeper.recreation),
               "danger": float(housekeeper.perceived_danger)},
        traits={trait.value: float(housekeeper.traits.get(trait.value, 0.5))
                for trait in TRAIT_DEFINITIONS if trait != TraitName.COOKING_SKILL},
        pressure_deferrals=housekeeper.pressure_deferrals,
    )
    options = [StaffWorkOption(
        id=f"accept-v3-room-{task.pk}", kind="task", action=StaffWorkActionName.ACCEPT,
        task_id=f"v3-room:{task.pk}", task_code=StaffWorkName.GUEST_ROOM_CLEANING,
        task_status=StaffWorkStatusName.AVAILABLE, owner_person_id=None,
        commitment=StaffWorkCommitmentName.SHIFT_DUTY,
        remaining_shift_seconds=remaining_shift,
        reason=f"{task.room.name} is due for housekeeping.",
        label=f"Clean {task.room.name}", estimated_duration_seconds=run.v3_configuration[
            "effective_settings"]["room_cleaning_seconds"],
    ) for task in obligations]
    packet = DecisionPacket(
        request_id=str(uuid4()), contract_id=CONTRACT_ID, contract_version=CONTRACT_VERSION,
        decision_envelope=DecisionEnvelope(
            phase=DecisionPhaseName.ACTION, active_intention=IntentionName.DO_WORK.value,
            candidate_ids=[option.id for option in options],
            candidate_intentions={option.id: IntentionName.DO_WORK.value for option in options},
        ),
        simulation_time=run.simulation_time, terms=CODEX, person=state,
        meal_slot_capacity=run.meal_slot_capacity,
        meal_preparation_seconds=run.meal_preparation_seconds,
        pressure_definitions=PRESSURE_DEFINITIONS,
        pressure_deferral_policy=PRESSURE_DEFERRAL_POLICY,
        trait_definitions=TRAIT_DEFINITIONS,
        condition_definitions=CONDITION_DEFINITIONS,
        intention_definitions=INTENTION_DEFINITIONS,
        activity_definitions=ACTIVITY_DEFINITIONS,
        staff_work_definitions={StaffWorkName.GUEST_ROOM_CLEANING:
            STAFF_WORK_DEFINITIONS[StaffWorkName.GUEST_ROOM_CLEANING]},
        known_evidence=[], options=options,
    )
    return freeze_choice(run.pk, housekeeper.pk, packet.model_dump(mode="json"))


def freeze_guest_choice(run_id: int, guest_id: int) -> V3ChoiceRequest:
    """Offer a hungry guest distinct meals as choices before a routed journey."""
    run = Run.objects.get(pk=run_id)
    guest = Person.objects.select_related("location", "v3_room_assignment").filter(
        pk=guest_id, run=run, role=Person.Role.GUEST,
    ).first()
    if (guest is None or guest.location_id != guest.v3_room_assignment.room_id
            or guest.hunger < PRESSURE_DEFINITIONS[PressureName.HUNGER].offers_at
            or V3RestaurantOrder.objects.filter(
                run=run, person=guest,
                status__in=(V3RestaurantOrder.Status.TRAVELLING,
                            V3RestaurantOrder.Status.WAITING,
                            V3RestaurantOrder.Status.SEATED,
                            V3RestaurantOrder.Status.PREPARING,
                            V3RestaurantOrder.Status.READY),
            ).exists()):
        raise DecisionError("guest_choice_unavailable", "Guest has no current restaurant journey choice")
    state = PersonState(
        id=guest.code, name=guest.name, role="guest", age=guest.age,
        gender=guest.gender if guest.gender != "unspecified" else "nonbinary",
        conditions=guest.conditions, location_id=guest.location.code,
        known_location_codes=sorted(set(guest.known_location_codes + [guest.location.code])),
        personal_room_code=guest.v3_room_assignment.room.code,
        needs={"hunger": float(guest.hunger), "thirst": float(guest.thirst),
               "fatigue": float(guest.fatigue), "recreation": float(guest.recreation),
               "danger": float(guest.perceived_danger)},
        traits={trait.value: float(guest.traits.get(trait.value, 0.5))
                for trait in TRAIT_DEFINITIONS if trait != TraitName.COOKING_SKILL},
        pressure_deferrals=guest.pressure_deferrals,
    )
    menu = (
        ("stew", "Order the house stew"),
        ("vegetable_plate", "Order the vegetable plate"),
        ("roast_chicken", "Order the roast chicken"),
    )
    options = [DecisionOption(
        id=f"meal:{code}", kind="restaurant_menu_choice",
        target_location_id="restaurant", activity_code=ActivityName.EAT.value,
        service_window="dinner", service_location_code="restaurant",
        intention_code=IntentionName.OBTAIN_FOOD, setting=SettingName.DINING.value,
        reason="Hunger makes restaurant service a current opportunity.",
        label=label, estimated_duration_seconds=0,
    ) for code, label in menu]
    packet = DecisionPacket(
        request_id=str(uuid4()), contract_id=CONTRACT_ID, contract_version=CONTRACT_VERSION,
        decision_envelope=DecisionEnvelope(
            phase=DecisionPhaseName.ACTION, active_intention=IntentionName.OBTAIN_FOOD.value,
            candidate_ids=[option.id for option in options],
            candidate_intentions={option.id: IntentionName.OBTAIN_FOOD.value for option in options},
        ),
        simulation_time=run.simulation_time, terms=CODEX, person=state,
        meal_slot_capacity=run.meal_slot_capacity,
        meal_preparation_seconds=run.meal_preparation_seconds,
        pressure_definitions=PRESSURE_DEFINITIONS,
        pressure_deferral_policy=PRESSURE_DEFERRAL_POLICY,
        intention_definitions={IntentionName.OBTAIN_FOOD:
                               INTENTION_DEFINITIONS[IntentionName.OBTAIN_FOOD]},
        activity_definitions={ActivityName.EAT: ACTIVITY_DEFINITIONS[ActivityName.EAT]},
        setting_definitions={SettingName.DINING: SETTING_DEFINITIONS[SettingName.DINING]},
        known_evidence=[],
        options=options,
    )
    return freeze_choice(run.pk, guest.pk, packet.model_dump(mode="json"))


def apply_guest_choice(choice_id: int, *, owner_id=None, fencing_generation=None,
                       command_id=None) -> tuple[V3ChoiceRequest, V3RestaurantOrder | None, dict]:
    """Commit the guest's meal choice and start a routed journey."""
    from world.v3.restaurant import begin_restaurant_journey

    stale = False
    order = None
    with transaction.atomic():
        choice = V3ChoiceRequest.objects.select_related("person", "run").get(pk=choice_id)
        run = Run.objects.select_for_update().get(pk=choice.run_id)
        if owner_id is not None:
            assert_run_lease_locked(run.pk, owner_id, fencing_generation)
        choice = V3ChoiceRequest.objects.select_for_update().get(pk=choice_id)
        if (run.revision != choice.source_revision
                or choice.status != V3ChoiceRequest.Status.ANSWERED):
            choice.status = V3ChoiceRequest.Status.STALE
            choice.save(update_fields=["status"])
            stale = True
        else:
            packet = DecisionPacket.model_validate(choice.packet)
            option_id = choice.answer["answer"]["option_id"]
            selected = next((option for option in packet.options if option.id == option_id), None)
            if not isinstance(selected, DecisionOption) or not selected.id.startswith("meal:"):
                raise DecisionError("invalid_guest_choice", "Guest answer does not name a frozen meal")
            meal_choice = selected.id.removeprefix("meal:")
            order = begin_restaurant_journey(
                run.pk, choice.person_id, run.simulation_time,
                patience_seconds=600, meal_choice=meal_choice,
            )
            choice.status = V3ChoiceRequest.Status.APPLIED
            choice.save(update_fields=["status"])
            run.revision += 1
            run.save(update_fields=["revision"])
            result = {
                "id": run.pk, "revision": run.revision,
                "simulation_time": run.simulation_time,
                "applied_choice_id": choice.pk,
                "selected_meal": meal_choice,
                "restaurant_order_id": order.pk,
                "arrival_due_at": order.arrival_due_at,
            }
            if command_id is not None:
                complete_run_command_locked(
                    run, command_id, owner_id, fencing_generation, result,
                )
    if stale:
        raise DecisionError("stale_guest_choice", "Run or guest changed before choice application")
    return choice, order, result


def _shift_end(schedule_code: str, at: int) -> int:
    second = at % 86_400
    day_start = at - second
    shift = STAFF_SCHEDULE_DEFINITIONS[StaffScheduleName(schedule_code)].shift
    if shift.value == "day":
        return day_start + 18 * 3600
    return day_start + (6 * 3600 if second < 6 * 3600 else 30 * 3600)


def apply_cook_choice(choice_id: int, *, owner_id=None, fencing_generation=None,
                      command_id=None) -> tuple[V3ChoiceRequest, V3RestaurantOrder, dict]:
    """Revalidate and durably apply the cook's selected seated order."""
    stale = False
    order = None
    result = None
    with transaction.atomic():
        choice = V3ChoiceRequest.objects.select_related("person", "run").get(pk=choice_id)
        run = Run.objects.select_for_update().get(pk=choice.run_id)
        if owner_id is not None:
            assert_run_lease_locked(run.pk, owner_id, fencing_generation)
        choice = V3ChoiceRequest.objects.select_for_update().select_related(
            "person", "person__location",
        ).get(pk=choice_id)
        stale = (run.execution_version != Run.ExecutionVersion.V3
                 or run.revision != choice.source_revision
                 or choice.status != V3ChoiceRequest.Status.ANSWERED)
        if stale:
            choice.status = V3ChoiceRequest.Status.STALE
            choice.save(update_fields=["status"])
        else:
            packet = DecisionPacket.model_validate(choice.packet)
            selected_id = choice.answer["answer"]["option_id"]
            selected = next((option for option in packet.options if option.id == selected_id), None)
            if selected is None or getattr(selected, "task_code", None) != StaffWorkName.KITCHEN_PREPARATION:
                raise DecisionError("invalid_cook_choice", "Cook answer does not name a frozen kitchen task")
            try:
                order_id = int(selected.task_id.removeprefix("v3-order:"))
            except (TypeError, ValueError) as error:
                raise DecisionError("invalid_cook_choice", "Cook answer has an invalid order identity") from error
            order = V3RestaurantOrder.objects.select_for_update().select_related(
                "run", "person__location",
            ).filter(
                pk=order_id, run=run, status=V3RestaurantOrder.Status.SEATED,
                person__location__code="restaurant",
            ).first()
            if order is None:
                choice.status = V3ChoiceRequest.Status.STALE
                choice.save(update_fields=["status"])
                stale = True
            elif (choice.person.location.code != "kitchen"
                  or not cook_is_available(choice.person.staff_schedule_code, run.simulation_time)):
                choice.status = V3ChoiceRequest.Status.STALE
                choice.save(update_fields=["status"])
                stale = True
            else:
                order = start_preparation(
                    order.pk, choice.person_id, run.simulation_time, run.meal_preparation_seconds,
                )
                choice.status = V3ChoiceRequest.Status.APPLIED
                choice.save(update_fields=["status"])
                run.revision += 1
                run.save(update_fields=["revision"])
                result = {
                    "id": run.pk, "revision": run.revision,
                    "simulation_time": run.simulation_time,
                    "applied_choice_id": choice.pk,
                    "prepared_order_id": order.pk,
                    "preparation_due_at": order.preparation_due_at,
                }
                if command_id is not None:
                    complete_run_command_locked(
                        run, command_id, owner_id, fencing_generation, result,
                    )
    if stale:
        raise DecisionError("stale_cook_choice", "Run, cook, or diner changed before application")
    return choice, order, result


def apply_housekeeper_choice(choice_id: int, *, owner_id=None, fencing_generation=None,
                             command_id=None):
    """Commit the selected room task and start the housekeeper's routed visit."""
    from world.v3.housekeeping import start_room_visit

    stale = False
    with transaction.atomic():
        choice = V3ChoiceRequest.objects.select_related("person", "run").get(pk=choice_id)
        run = Run.objects.select_for_update().get(pk=choice.run_id)
        if owner_id is not None:
            assert_run_lease_locked(run.pk, owner_id, fencing_generation)
        choice = V3ChoiceRequest.objects.select_for_update().get(pk=choice_id)
        if (run.revision != choice.source_revision
                or choice.status != V3ChoiceRequest.Status.ANSWERED):
            choice.status = V3ChoiceRequest.Status.STALE
            choice.save(update_fields=["status"])
            stale = True
        else:
            packet = DecisionPacket.model_validate(choice.packet)
            option = next((item for item in packet.options
                           if item.id == choice.answer["answer"]["option_id"]), None)
            if not isinstance(option, StaffWorkOption) or option.task_code != StaffWorkName.GUEST_ROOM_CLEANING:
                raise DecisionError("invalid_housekeeper_choice", "Answer does not name a room-cleaning task")
            try:
                obligation_id = int(option.task_id.removeprefix("v3-room:"))
            except (TypeError, ValueError, AttributeError) as error:
                raise DecisionError("invalid_housekeeper_choice", "Answer has an invalid room task") from error
            task = V3HousekeepingObligation.objects.select_for_update().select_related("room").filter(
                pk=obligation_id, run=run, status=V3HousekeepingObligation.Status.AVAILABLE,
                due_at__lte=run.simulation_time,
            ).first()
            if task is None:
                choice.status = V3ChoiceRequest.Status.STALE
                choice.save(update_fields=["status"])
                stale = True
            else:
                task.status = V3HousekeepingObligation.Status.CLAIMED
                task.owner_id = choice.person_id
                task.claimed_at = run.simulation_time
                task.save(update_fields=["status", "owner", "claimed_at"])
                visit = start_room_visit(task.pk, choice.person_id, run.simulation_time)
                choice.status = V3ChoiceRequest.Status.APPLIED
                choice.save(update_fields=["status"])
                run.revision += 1
                run.save(update_fields=["revision"])
                result = {"id": run.pk, "revision": run.revision,
                          "simulation_time": run.simulation_time,
                          "applied_choice_id": choice.pk, "visit_id": visit.pk,
                          "room_code": task.room.code, "arrived_at": visit.arrived_at}
                if command_id is not None:
                    complete_run_command_locked(run, command_id, owner_id,
                                                fencing_generation, result)
    if stale:
        raise DecisionError("stale_housekeeper_choice", "Run or room demand changed before choice application")
    return choice, visit, result

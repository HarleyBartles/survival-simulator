"""Explicit staff-task fixtures for tests of the shared task lifecycle."""

from django.db.models import Max
from unittest.mock import patch

from world.codex import (ActivityKindName, ActivityName, ActivityStageName, ActivityWaitReasonName,
                         MealRequestStatusName, MealServiceEventName, MealWindowName,
                         StaffDutyStateName, StaffJobName, StaffWorkEventName,
                         StaffWorkName, STAFF_WORK_DEFINITIONS, staff_duty_context)
from world.models import Activity, MealRequest, Person, StaffTask, WorldEvent
from world.scenario import create_storm_hotel_run
from world.services import freeze_decisions


def freeze_legacy_decisions(*args, **kwargs):
    """Use the v39 joint packet for tests of established domain handlers."""
    kwargs["decision_phase_enabled"] = False
    return freeze_decisions(*args, **kwargs)


class LegacyJointChoiceServiceTests:
    """Keep service-triggered follow-up packets on the explicit v39 contract."""

    def setUp(self):
        super().setUp()
        service_patch = patch("world.services.freeze_decisions", new=freeze_legacy_decisions)
        service_patch.start()
        self.addCleanup(service_patch.stop)


def add_kitchen_work_fixture(run, *, code="kitchen_preparation:001"):
    """Insert one explicit order-to-cook fixture; production bootstrap seeds none."""
    definition = STAFF_WORK_DEFINITIONS[StaffWorkName.KITCHEN_PREPARATION]
    guest = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
    restaurant = run.locations.get(code="restaurant")
    guest.location = restaurant
    guest.save(update_fields=["location"])
    activity = Activity.objects.create(
        run=run, person=guest, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
        activity_code=ActivityName.EAT.value, status=Activity.Status.WAITING_RESOURCE,
        origin=restaurant, target=restaurant, route=[], route_index=0,
        stage=ActivityStageName.SERVICE.value, created_sequence=900,
        started_at=run.simulation_time, due_at=run.simulation_time + 600,
        duration_seconds=600, remaining_seconds=600,
        service_window_code=MealWindowName.DINNER.value,
        wait_reason=ActivityWaitReasonName.MEAL_PREPARATION.value,
        open_token=guest.code,
    )
    request_event = WorldEvent.objects.create(
        run=run, sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
        simulation_time=run.simulation_time, kind=MealServiceEventName.ORDER_PLACED.value,
        actors=[guest.code], location=restaurant,
        payload={"activity_id": str(activity.pk), "service_window": MealWindowName.DINNER.value},
    )
    MealRequest.objects.create(
        run=run, person=guest, activity=activity, service_location=restaurant,
        service_window=MealWindowName.DINNER.value, requested_at=run.simulation_time,
        sequence=(run.meal_requests.aggregate(value=Max("sequence"))["value"] or 0) + 1,
        status=MealRequestStatusName.PENDING.value, causal_event=request_event,
    )
    actors = list(run.people.filter(
        role=Person.Role.STAFF,
        job_code__in=[StaffJobName.COOK.value, StaffJobName.HEAD_CHEF.value],
    ).order_by("code"))
    actors = [person for person in actors if person.staff_schedule_code and
              staff_duty_context(person.staff_schedule_code, run.simulation_time)[1]
              != StaffDutyStateName.OFF_SHIFT]
    task = StaffTask.objects.create(
        run=run, code=code, template_code=StaffWorkName.KITCHEN_PREPARATION.value,
        status=StaffTask.Status.AVAILABLE, target=run.locations.get(code=definition.location_code),
        meal_service_location=restaurant,
        meal_service_window=MealWindowName.DINNER.value,
        available_at=run.simulation_time,
        expires_at=run.simulation_time + definition.demand_expiry_seconds,
        causal_event=request_event,
    )
    available_event = WorldEvent.objects.create(
        run=run, sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
        simulation_time=run.simulation_time, kind=StaffWorkEventName.AVAILABLE.value,
        actors=[person.code for person in actors], location=task.target,
        causal_event_sequence=request_event.sequence,
        payload={"task_id": code, "task_code": StaffWorkName.KITCHEN_PREPARATION.value,
                 "meal_service_location_id": restaurant.code,
                 "available_at": run.simulation_time},
    )
    task.causal_event = available_event
    task.save(update_fields=["causal_event"])
    return task


def create_staff_work_run(*, person_count=12, seed=None, provider="scripted"):
    """Create a fixture for legacy joint-packet staff-handler assertions."""
    run = create_storm_hotel_run(person_count=person_count, seed=seed, provider=provider)
    add_kitchen_work_fixture(run)
    freeze_decisions(run, decision_phase_enabled=False)
    return run

"""SQL-authoritative water travel and five-second drinking operations."""

from django.db import transaction

from world.codex import SettingName
from world.knowledge import EvidenceKind, EvidencePredicate, EvidenceSubjectKind
from world.models import (
    Evidence, Person, Run, V3ChoiceRequest, V3GuestRoomAssignment, V3WaterJourney,
)
from world.v3.events import append_event


DRINK_SECONDS = 5


def water_source_setting(location) -> SettingName:
    if location.code.startswith("room-"):
        return SettingName.PRIVATE
    if location.code == "restaurant":
        return SettingName.DINING
    if location.code in {"kitchen", "staffroom"}:
        return SettingName.STAFF_ONLY
    return SettingName.COMMUNAL


def water_source_accessible(person: Person, location) -> bool:
    """Check only the physical offering and access rules for this water source."""
    if ("drink_water" not in location.activities
            or (location.access_roles and person.role not in location.access_roles)):
        return False
    if water_source_setting(location) == SettingName.PRIVATE:
        return (person.role == Person.Role.GUEST and V3GuestRoomAssignment.objects.filter(
            person_id=person.pk, room_id=location.pk,
        ).exists())
    return True


def sync_water_timers(runtime, run: Run) -> None:
    timers = {}
    for journey_id, status, arrival_due_at, drink_due_at in run.v3_water_journeys.filter(
            status__in=(V3WaterJourney.Status.TRAVELLING,
                        V3WaterJourney.Status.DRINKING),
    ).values_list("pk", "status", "arrival_due_at", "drink_due_at"):
        due_at = arrival_due_at if status == V3WaterJourney.Status.TRAVELLING else drink_due_at
        if due_at is None:
            raise ValueError("active water journey is missing its durable deadline")
        timers[journey_id] = due_at
    runtime.replace_water_journey_timers(timers)


@transaction.atomic
def begin_water_travel(run: Run, person: Person, choice: V3ChoiceRequest,
                       selected) -> V3WaterJourney:
    run = Run.objects.select_for_update().get(pk=run.pk)
    person = Person.objects.select_for_update().get(pk=person.pk, run=run)
    if V3WaterJourney.objects.filter(
            run=run, active_person=person,
            status__in=(V3WaterJourney.Status.TRAVELLING, V3WaterJourney.Status.DRINKING),
    ).exists():
        raise ValueError("person already has an active water journey")
    journey = V3WaterJourney.objects.create(
        run=run, person=person, active_person=person,
        source_location=run.locations.get(code=selected.target_location_id),
        choice_request=choice, status=V3WaterJourney.Status.TRAVELLING,
        route=[leg.model_dump(mode="json") for leg in selected.water_route],
        started_at=run.simulation_time,
        arrival_due_at=run.simulation_time + selected.estimated_duration_seconds,
    )
    append_event(
        run, "v3.water.travel_started", at=run.simulation_time,
        person_id=person.pk, actors=(person.code,), location_id=person.location_id,
        payload={"journey_id": journey.pk, "source_location_code": journey.source_location.code,
                 "arrival_due_at": journey.arrival_due_at,
                 "choice_request_id": choice.pk},
    )
    return journey


@transaction.atomic
def begin_local_water_drink(run: Run, person: Person, choice: V3ChoiceRequest,
                            selected) -> V3WaterJourney:
    run = Run.objects.select_for_update().get(pk=run.pk)
    person = Person.objects.select_for_update().get(pk=person.pk, run=run)
    if (person.location.code != selected.target_location_id
            or not water_source_accessible(person, person.location)):
        raise ValueError("local water is no longer offered or accessible")
    journey = V3WaterJourney.objects.select_for_update().filter(
        run=run, person=person, status=V3WaterJourney.Status.ARRIVED,
        source_location=person.location,
    ).order_by("-arrived_at", "-pk").first()
    if journey is None:
        journey = V3WaterJourney.objects.create(
            run=run, person=person, active_person=person,
            source_location=person.location, choice_request=choice,
            status=V3WaterJourney.Status.DRINKING, route=[],
            started_at=run.simulation_time,
            drink_started_at=run.simulation_time,
            drink_due_at=run.simulation_time + DRINK_SECONDS,
            drink_choice_request=choice,
        )
    else:
        journey.status = V3WaterJourney.Status.DRINKING
        journey.active_person = person
        journey.drink_started_at = run.simulation_time
        journey.drink_due_at = run.simulation_time + DRINK_SECONDS
        journey.drink_choice_request = choice
        journey.completed_at = None
        journey.save(update_fields=["status", "drink_started_at", "drink_due_at",
                                    "drink_choice_request", "active_person", "completed_at"])
    append_event(
        run, "v3.water.drink_started", at=run.simulation_time,
        person_id=person.pk, actors=(person.code,), location_id=person.location_id,
        payload={"journey_id": journey.pk, "source_location_code": person.location.code,
                 "drink_due_at": journey.drink_due_at, "choice_request_id": choice.pk},
    )
    return journey


@transaction.atomic
def settle_water_journey(journey_id: int, *, at: int) -> V3WaterJourney:
    initial = V3WaterJourney.objects.select_related("run").get(pk=journey_id)
    run = Run.objects.select_for_update().get(pk=initial.run_id)
    journey = V3WaterJourney.objects.select_for_update().select_related(
        "person", "source_location",
    ).get(pk=journey_id, run=run)
    person = Person.objects.select_for_update().get(pk=journey.person_id, run=run)
    if (journey.status == V3WaterJourney.Status.TRAVELLING
            and journey.arrival_due_at == at):
        if not water_source_accessible(person, journey.source_location):
            journey.status = V3WaterJourney.Status.FAILED
            journey.arrival_due_at = None
            journey.completed_at = at
            journey.active_person = None
            journey.save(update_fields=["status", "arrival_due_at", "completed_at", "active_person"])
            append_event(
                run, "v3.water.travel_failed", at=at, person_id=person.pk,
                actors=(person.code,), location_id=person.location_id,
                payload={"journey_id": journey.pk,
                         "source_location_code": journey.source_location.code,
                         "reason": "source_unavailable"},
            )
            return journey
        person.location = journey.source_location
        person.save(update_fields=["location"])
        journey.status = V3WaterJourney.Status.ARRIVED
        journey.arrival_due_at = None
        journey.arrived_at = at
        journey.active_person = None
        journey.completed_at = at
        journey.save(update_fields=["status", "arrival_due_at", "arrived_at",
                                    "active_person", "completed_at"])
        append_event(
            run, "v3.water.arrived", at=at, person_id=person.pk,
            actors=(person.code,), location_id=person.location_id,
            payload={"journey_id": journey.pk,
                     "source_location_code": journey.source_location.code},
        )
        return journey
    if journey.status == V3WaterJourney.Status.DRINKING and journey.drink_due_at == at:
        person.thirst = 0
        person.thirst_growth_remainder = 0
        person.save(update_fields=["thirst", "thirst_growth_remainder"])
        event = append_event(
            run, "v3.water.drink_completed", at=at, person_id=person.pk,
            actors=(person.code,), location_id=person.location_id,
            payload={"journey_id": journey.pk,
                     "source_location_code": journey.source_location.code,
                     "thirst_after": "0", "choice_request_id": journey.drink_choice_request_id},
        )
        Evidence.objects.create(
            run=run, owner=person, subject_kind=EvidenceSubjectKind.WORLD.value,
            subject_code=journey.source_location.code,
            predicate=EvidencePredicate.WATER_SOURCE_OFFERED.value, value=True,
            kind=EvidenceKind.EXPERIENCED.value, source="completed_water_drink",
            learned_at=at, effective_at=at, event=event,
        )
        from world.v3.choices import clear_active_intention
        clear_active_intention(run, person, reason="water_drunk",
                               choice_id=journey.drink_choice_request_id, at=at)
        journey.status = V3WaterJourney.Status.COMPLETE
        journey.completed_at = at
        journey.drink_due_at = None
        journey.active_person = None
        journey.save(update_fields=["status", "completed_at", "drink_due_at", "active_person"])
        return journey
    raise ValueError("water journey is not due at this boundary")

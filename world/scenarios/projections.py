"""Scenario-specific read projections over materialized Run detail state."""

from collections import Counter

from world.capacity_study import CAPACITY_STUDY_SCENARIO
from world.capacity_study import capacity_study_configuration
from world.codex import (
    DEFAULT_MEAL_PREPARATION_SECONDS,
    DEFAULT_MEAL_SLOT_CAPACITY,
    DEFAULT_STAFF_ROOM_OFFER_RESPONSE_SECONDS,
)
from world.models import Person
from world.restaurant_tables import DEFAULT_RESTAURANT_TABLE_CAPACITIES
from world.scenario import MAX_SUPPORTED_PERSON_COUNT
from world.scenarios.catalog import scenarios_for_audience
from world.scenarios.contracts import (
    DEFAULT_GUEST_ROOM_CLEANING_SECONDS,
    DEFAULT_RECEPTION_SERVICE_CAPACITY,
    GUEST_ROOM_CLEANING_DURATION_OPTIONS_SECONDS,
    MEAL_PREPARATION_DURATION_OPTIONS_SECONDS,
    MEAL_SLOT_CAPACITY_VALUES,
    RECEPTION_SERVICE_CAPACITY_VALUES,
)


def scenario_configuration_payload(audience):
    """Return the validated audience's existing scenario-configuration payload."""
    return {
        "population_guidance": (
            "person_count is total people. 112 is the current technical support ceiling for the "
            "opt-in coverage comparison, not a product population maximum."
        ),
        "scenarios": scenarios_for_audience(audience),
        "profiler_scenarios": [capacity_study_configuration(MAX_SUPPORTED_PERSON_COUNT)],
        "meal_slot_capacity_values": MEAL_SLOT_CAPACITY_VALUES,
        "meal_preparation_duration_seconds": MEAL_PREPARATION_DURATION_OPTIONS_SECONDS,
        "default_meal_slot_capacity": DEFAULT_MEAL_SLOT_CAPACITY,
        "default_meal_preparation_seconds": DEFAULT_MEAL_PREPARATION_SECONDS,
        "guest_room_cleaning_duration_seconds": GUEST_ROOM_CLEANING_DURATION_OPTIONS_SECONDS,
        "default_guest_room_cleaning_seconds": DEFAULT_GUEST_ROOM_CLEANING_SECONDS,
        "reception_service_capacity_values": RECEPTION_SERVICE_CAPACITY_VALUES,
        "default_reception_service_capacity": DEFAULT_RECEPTION_SERVICE_CAPACITY,
        "default_staff_room_offer_response_seconds": DEFAULT_STAFF_ROOM_OFFER_RESPONSE_SECONDS,
        "default_staff_room_count": 0,
        "default_staff_room_time_sharing_enabled": False,
        "default_restaurant_table_capacities": DEFAULT_RESTAURANT_TABLE_CAPACITIES,
    }


def scenario_run_summary(run, people, locations):
    """Return the existing Run-detail summary fields for a supported scenario."""
    if run.scenario == "ratio_staffed_hotel":
        staff_count = sum(person.role == Person.Role.STAFF for person in people)
        guest_people = [person for person in people if person.role == Person.Role.GUEST]
        bedrooms = [
            location for location in locations if location.sleeping_capacity is not None
        ]
        guest_bedrooms = [location for location in bedrooms if location.party_code]
        return {
            "person_count": len(people),
            "staff_count": staff_count,
            "guest_count": len(guest_people),
            "party_count": len(
                {person.party_code for person in guest_people if person.party_code}
            ),
            "guest_room_count": len(guest_bedrooms),
            "total_bedroom_count": len(bedrooms),
            "bedroom_floor_count": max(
                (location.floor for location in bedrooms), default=0
            ),
        }

    if run.scenario == CAPACITY_STUDY_SCENARIO:
        staff = [person for person in people if person.role == Person.Role.STAFF]
        staff_counts = Counter(
            (person.job_code, person.staff_schedule_code) for person in staff
        )
        return {
            "selected_guest_count": run.guest_count,
            "guest_count": sum(person.role == Person.Role.GUEST for person in people),
            "total_count": len(people),
            "staff_count": len(staff),
            "staff_counts_by_job_schedule": [
                {
                    "job_code": job_code,
                    "schedule_code": schedule_code,
                    "count": count,
                }
                for (job_code, schedule_code), count in sorted(staff_counts.items())
            ],
        }
    return {}

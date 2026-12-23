"""Scenario-specific read projections over materialized Run detail state."""

from collections import Counter

from world.capacity_study import CAPACITY_STUDY_SCENARIO
from world.models import Person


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

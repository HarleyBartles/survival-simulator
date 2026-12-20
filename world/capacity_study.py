"""Typed roster rules for the profiler-only Stage 6 capacity configuration."""

from collections import Counter

from world.codex import StaffJobName, StaffScheduleName
from world.people.roster_validation import StaffRosterEntry, analyze_staff_roster


CAPACITY_STUDY_SCENARIO = "capacity_study"
CAPACITY_STUDY_GUEST_COUNTS = (60, 80)

_FIXED_STAFF = (
    (StaffJobName.HOTEL_MANAGER, StaffScheduleName.DAY_MANAGER, 1),
    (StaffJobName.SECURITY_OFFICER, StaffScheduleName.DAY_SECURITY, 1),
    (StaffJobName.SECURITY_OFFICER, StaffScheduleName.OVERNIGHT_SECURITY, 1),
    (StaffJobName.HEAD_CHEF, StaffScheduleName.DAY_HEAD_CHEF, 1),
)
_VARIABLE_STAFF = (
    (StaffJobName.RECEPTIONIST, StaffScheduleName.DAY_RECEPTIONIST),
    (StaffJobName.RECEPTIONIST, StaffScheduleName.OVERNIGHT_RECEPTIONIST),
    (StaffJobName.HOUSEKEEPER, StaffScheduleName.DAY_HOUSEKEEPER),
)
_COOK_BASELINE = Counter({
    (StaffJobName.COOK, StaffScheduleName.DAY_COOK_EARLY): 1,
    (StaffJobName.COOK, StaffScheduleName.OVERNIGHT_COOK_EARLY): 1,
})
_COOK_TREATMENT = Counter({
    (StaffJobName.COOK, StaffScheduleName.DAY_COOK_EARLY): 1,
    (StaffJobName.COOK, StaffScheduleName.DAY_COOK_LATE): 1,
    (StaffJobName.COOK, StaffScheduleName.OVERNIGHT_COOK_EARLY): 1,
    (StaffJobName.COOK, StaffScheduleName.OVERNIGHT_COOK_LATE): 1,
})


def validate_capacity_study_roster(roster, *, guest_count, schedule, population_limit):
    """Validate a supported Stage 6 roster without changing ratio-run rules."""
    if type(guest_count) is not int or guest_count not in CAPACITY_STUDY_GUEST_COUNTS:
        raise ValueError("guest_count must be one of the supported capacity-study values: 60 or 80")
    if not isinstance(roster, list) or not roster:
        raise ValueError("staff_roster must be a nonempty typed Stage 6 roster")
    if any(not isinstance(member, StaffRosterEntry) for member in roster):
        raise ValueError("staff_roster entries must use the typed roster contract")
    if guest_count + len(roster) > population_limit:
        raise ValueError(
            f"guest_count plus staff roster exceeds the current {population_limit}-person support ceiling"
        )

    generated_guest_codes = {f"guest-{number:03d}" for number in range(1, guest_count + 1)}
    if any(member.code in generated_guest_codes for member in roster):
        raise ValueError("staff person codes cannot collide with generated guest codes")

    counts = Counter((member.job_code, member.schedule_code) for member in roster)
    for job_code, schedule_code, expected_count in _FIXED_STAFF:
        if counts.pop((job_code, schedule_code), 0) != expected_count:
            raise ValueError(
                f"capacity-study roster requires exactly {expected_count} "
                f"{job_code.value} on {schedule_code.value}"
            )

    for job_code, schedule_code in _VARIABLE_STAFF:
        count = counts.pop((job_code, schedule_code), 0)
        if count not in (1, 2):
            raise ValueError(
                f"capacity-study roster requires one or two {job_code.value} "
                f"on {schedule_code.value}"
            )

    cook_counts = Counter({key: count for key, count in counts.items()
                           if key[0] == StaffJobName.COOK})
    for key in cook_counts:
        counts.pop(key, None)
    if cook_counts not in (_COOK_BASELINE, _COOK_TREATMENT):
        raise ValueError(
            "capacity-study Cooks must be one early Cook per shift or early and late Cooks per shift"
        )
    if counts:
        raise ValueError("capacity-study roster contains an unsupported role or schedule")

    analysis = analyze_staff_roster(roster, schedule)
    if analysis.structural_errors:
        raise ValueError("staff_roster has structural errors: " + "; ".join(
            error.message for error in analysis.structural_errors
        ))
    return roster


def capacity_study_configuration(population_limit):
    """Describe the profiler-only scenario without adding it to the UI catalog."""
    return {
        "code": CAPACITY_STUDY_SCENARIO,
        "label": "Stage 6 capacity study",
        "guest_count_values": list(CAPACITY_STUDY_GUEST_COUNTS),
        "technical_population_limit": population_limit,
        "population_formula": "guest_count + staff_count",
        "guest_count_derived_from_staff": False,
        "typed_staff_roster_required": True,
        "required_staff_by_schedule": [
            {"job_code": job.value, "schedule_code": schedule.value, "count": count}
            for job, schedule, count in _FIXED_STAFF
        ],
        "variable_staff_by_schedule": [
            {"job_code": job.value, "schedule_code": schedule.value,
             "baseline_count": 1, "count_values": [1, 2]}
            for job, schedule in _VARIABLE_STAFF
        ],
        "cook_roster_shapes": [
            {
                "code": "one_cook_per_shift",
                "staff_by_schedule": [
                    {"job_code": job.value, "schedule_code": schedule.value, "count": count}
                    for (job, schedule), count in sorted(_COOK_BASELINE.items(),
                                                         key=lambda item: item[0][1].value)
                ],
            },
            {
                "code": "two_cooks_per_shift",
                "staff_by_schedule": [
                    {"job_code": job.value, "schedule_code": schedule.value, "count": count}
                    for (job, schedule), count in sorted(_COOK_TREATMENT.items(),
                                                         key=lambda item: item[0][1].value)
                ],
            },
        ],
    }

"""Typed option projection and seeded choice helpers for bootstrap."""

from world.codex import (INTENTION_DEFINITIONS, STAFF_JOB_DEFINITIONS, SETTING_DEFINITIONS,
                         PersonState, SettingName, StaffJobName, StaffProfile,
                         StaffScheduleName, StaffSupervisor, staff_duty_context)
from world.rules import build_options


def build_bootstrap_activity_options(profile, reachable_locations, people, simulation_time):
    """Project one current profile into the existing typed bootstrap options."""
    staff_profile = None
    if profile["role"] == "staff":
        job_code = StaffJobName(profile["job_code"])
        job = STAFF_JOB_DEFINITIONS[job_code]
        supervisor_profile = people.get(profile.get("supervisor_code"))
        supervisor = None
        if supervisor_profile:
            supervisor_job_code = StaffJobName(supervisor_profile["job_code"])
            supervisor = StaffSupervisor(id=supervisor_profile["code"],
                                         name=supervisor_profile["name"],
                                         job_code=supervisor_job_code)
        schedule_code = StaffScheduleName(profile["schedule_code"])
        schedule, duty_state, remaining_shift_seconds = staff_duty_context(schedule_code,
                                                                           int(simulation_time))
        staff_profile = StaffProfile(job_code=job_code, title=job.title,
                                     department=job.department, reports_to=supervisor,
                                     schedule_code=schedule_code, shift_code=schedule.shift,
                                     duty_state=duty_state,
                                     remaining_shift_seconds=remaining_shift_seconds)
    state = PersonState(
        id=profile["code"], name=profile["name"], role=profile["role"],
        staff_profile=staff_profile, party_code=profile.get("party_code") or None,
        age=profile["age"], gender=profile["gender"],
        conditions=profile["conditions"], location_id=profile["location_code"],
        known_location_codes=profile.get("known_location_codes", []),
        needs=profile["needs"], traits=profile["traits"],
    )
    return build_options(state, reachable_locations, simulation_time=int(simulation_time),
                         reachable_location_codes={item["id"] for item in reachable_locations},
                         include_pressure_deferral=False)


def choose_bootstrap_option(profile, options, rng, *, extra=None):
    """Choose from the existing need/social weighted candidates with the caller's RNG."""
    weighted = []
    for option in options:
        pressure_name = INTENTION_DEFINITIONS[option.intention_code].pressure.value
        pressure = profile["needs"].get(pressure_name, 0)
        weight = max(0.02, pressure)
        social_opportunity = SETTING_DEFINITIONS[SettingName(option.setting)].social_opportunity
        social_preference = float(profile["traits"].get("social_preference", 0.5))
        weight *= 1 + (social_preference - 0.5) * 2 * social_opportunity
        weight *= rng.uniform(0.8, 1.2)
        weighted.append((option.id, weight, option))
    if extra:
        weighted.extend(extra)
    if not weighted:
        return None, []
    total = sum(weight for _, weight, _ in weighted)
    pick = rng.random() * total
    selected = weighted[-1]
    for candidate in weighted:
        pick -= candidate[1]
        if pick <= 0:
            selected = candidate
            break
    return selected, [{"id": item[0], "weight": round(item[1], 4)} for item in weighted]


def bootstrap_pair_evidence(options):
    """Serialize the eligible candidate fields used by bootstrap choice events."""
    return [{"id": option.id, "intention_code": option.intention_code.value,
             "activity_code": option.activity_code,
             "target_location_id": option.target_location_id,
             "reason": option.reason}
            for option in options]

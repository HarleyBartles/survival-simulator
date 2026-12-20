"""Pure, deterministic validation and coverage analysis for proposed staff rosters."""

from collections import Counter

from pydantic import Field, StrictBool, StrictInt, StrictStr

from world.codex import (
    STAFF_JOB_FAMILY,
    STAFF_SCHEDULE_DEFINITIONS,
    STAFF_SHIFT_DEFINITIONS,
    MealWindowName,
    StaffFamilyName,
    StaffJobName,
    StaffScheduleName,
    TypedModel,
)
from world.run_schedule import RunSchedule, resolve_run_schedule
from world.scenario_contract import SECONDS_PER_DAY


class StaffRosterEntry(TypedModel):
    code: StrictStr = Field(min_length=1, max_length=80)
    job_code: StaffJobName
    schedule_code: StaffScheduleName
    supervisor_code: StrictStr | None = None


class StaffRosterValidationRequest(TypedModel):
    staff_roster: list[StaffRosterEntry] = Field(min_length=1)
    schedule: dict[StrictStr, object] = Field(default_factory=dict)
    staff_room_count: StrictInt | None = None


class StructuralError(TypedModel):
    code: StrictStr
    message: StrictStr
    person_code: StrictStr | None = None


class FamilyCoverageGap(TypedModel):
    family_code: StaffFamilyName
    start_seconds: StrictInt
    end_seconds: StrictInt


class CookWindowGap(TypedModel):
    meal_code: MealWindowName
    start_seconds: StrictInt
    end_seconds: StrictInt


class RosterAnalysis(TypedModel):
    staff_count: StrictInt
    guest_count: StrictInt
    total_count: StrictInt
    family_counts: dict[StaffFamilyName, StrictInt]
    family_gaps: tuple[FamilyCoverageGap, ...]
    cook_window_gaps: tuple[CookWindowGap, ...]
    structural_errors: tuple[StructuralError, ...]
    current_run_person_limit: StrictInt
    within_current_run_person_limit: StrictBool
    ratio_run_creation_supported: StrictBool = False
    resolved_staff_room_count: StrictInt | None = 0
    ratio_run_creation_reason: StrictStr = (
        "This endpoint validates rosters only; ratio-run and party/room construction "
        "are not implemented."
    )


def _member_value(member, field):
    return getattr(member, field)


def _structural_errors(roster, guest_count):
    errors = []
    code_counts = Counter(_member_value(member, "code") for member in roster)
    by_code = {}
    for member in roster:
        by_code.setdefault(_member_value(member, "code"), member)

    for code in sorted(code for code, count in code_counts.items() if count > 1):
        errors.append(StructuralError(
            code="duplicate_person_code",
            message=f"staff roster person code is duplicated: {code}",
            person_code=code,
        ))

    for member in roster:
        code = _member_value(member, "code")
        if code.startswith("guest-"):
            guest_number_text = code.removeprefix("guest-")
            if guest_number_text.isdecimal():
                guest_number = int(guest_number_text)
                if (1 <= guest_number <= guest_count
                        and code == f"guest-{guest_number:03d}"):
                    errors.append(StructuralError(
                        code="reserved_guest_person_code",
                        message=f"staff person code is reserved for a generated guest: {code}",
                        person_code=code,
                    ))
        job_code = _member_value(member, "job_code")
        schedule_code = _member_value(member, "schedule_code")
        if job_code not in STAFF_JOB_FAMILY:
            errors.append(StructuralError(
                code="unknown_job_code",
                message=f"staff roster contains an unknown job code for {code}",
                person_code=code,
            ))
            continue
        definition = STAFF_SCHEDULE_DEFINITIONS.get(schedule_code)
        if definition is None:
            errors.append(StructuralError(
                code="unknown_schedule_code",
                message=f"staff roster contains an unknown schedule code for {code}",
                person_code=code,
            ))
        elif definition.job_code != job_code:
            errors.append(StructuralError(
                code="job_schedule_mismatch",
                message=f"staff schedule does not match the job for {code}",
                person_code=code,
            ))

    managers = [
        member for member in roster
        if _member_value(member, "job_code") == StaffJobName.HOTEL_MANAGER
    ]
    if len(managers) != 1 or _member_value(managers[0], "supervisor_code") is not None:
        errors.append(StructuralError(
            code="hotel_manager_count",
            message="staff roster must have one unsupervised hotel manager",
        ))

    for member in roster:
        code = _member_value(member, "code")
        supervisor_code = _member_value(member, "supervisor_code")
        if code in {manager.code for manager in managers}:
            continue
        if supervisor_code is None or supervisor_code not in by_code:
            errors.append(StructuralError(
                code="missing_supervisor",
                message=f"staff supervisor is missing for {code}",
                person_code=code,
            ))
        elif supervisor_code == code:
            errors.append(StructuralError(
                code="self_supervisor",
                message=f"staff member cannot supervise themself: {code}",
                person_code=code,
            ))

    reported_cycles = set()
    for member in roster:
        seen = set()
        current = member
        while _member_value(current, "supervisor_code") is not None:
            current_code = _member_value(current, "code")
            if current_code in seen:
                cycle = tuple(sorted(seen))
                if cycle not in reported_cycles:
                    reported_cycles.add(cycle)
                    errors.append(StructuralError(
                        code="reporting_cycle",
                        message="staff reporting graph cannot contain a cycle",
                        person_code=current_code,
                    ))
                break
            seen.add(current_code)
            supervisor = by_code.get(_member_value(current, "supervisor_code"))
            if supervisor is None:
                break
            current = supervisor

    if len(managers) == 1:
        manager = managers[0]
        for member in roster:
            if member is manager:
                continue
            supervisor = by_code.get(_member_value(member, "supervisor_code"))
            if supervisor is None:
                continue
            job_code = _member_value(member, "job_code")
            expected = (StaffJobName.HEAD_CHEF if job_code == StaffJobName.COOK
                        else StaffJobName.HOTEL_MANAGER)
            if _member_value(supervisor, "job_code") != expected:
                code = _member_value(member, "code")
                errors.append(StructuralError(
                    code="invalid_direct_supervisor",
                    message=f"invalid direct supervisor for {code}",
                    person_code=code,
                ))

    return tuple(sorted(errors, key=lambda error: (
        error.code, error.person_code or "", error.message,
    )))


def _on_shift(shift, instant):
    if shift.start_seconds < shift.end_seconds:
        return shift.start_seconds <= instant < shift.end_seconds
    return instant >= shift.start_seconds or instant < shift.end_seconds


def _available(member, instant, run_schedule):
    schedule_code = _member_value(member, "schedule_code")
    definition = STAFF_SCHEDULE_DEFINITIONS[schedule_code]
    shift = STAFF_SHIFT_DEFINITIONS[definition.shift]
    break_window = run_schedule.staff_breaks[schedule_code]
    return (_on_shift(shift, instant)
            and not break_window.start_seconds <= instant < break_window.end_seconds)


def _coverage_gaps(members, run_schedule, start_seconds, end_seconds):
    boundaries = {start_seconds, end_seconds}
    for member in members:
        schedule_code = _member_value(member, "schedule_code")
        definition = STAFF_SCHEDULE_DEFINITIONS[schedule_code]
        shift = STAFF_SHIFT_DEFINITIONS[definition.shift]
        interval = run_schedule.staff_breaks[schedule_code]
        for boundary in (
            shift.start_seconds,
            shift.end_seconds,
            interval.start_seconds,
            interval.end_seconds,
        ):
            if start_seconds < boundary < end_seconds:
                boundaries.add(boundary)

    gaps = []
    current_gap_start = None
    previous_end = None
    points = sorted(boundaries)
    for interval_start, interval_end in zip(points, points[1:]):
        covered = any(_available(member, interval_start, run_schedule) for member in members)
        if not covered:
            if current_gap_start is None:
                current_gap_start = interval_start
            previous_end = interval_end
        elif current_gap_start is not None:
            gaps.append((current_gap_start, previous_end))
            current_gap_start = None
            previous_end = None
    if current_gap_start is not None:
        gaps.append((current_gap_start, previous_end))
    return tuple(gaps)


def analyze_staff_roster(roster, schedule=None, staff_room_count=None):
    """Analyze a proposed roster without reading or writing the database."""
    entries = tuple(roster)
    first_by_code = {}
    for member in entries:
        first_by_code.setdefault(_member_value(member, "code"), member)
    unique_entries = tuple(first_by_code.values())

    staff_count = len(entries)
    guest_count = 4 * staff_count
    total_count = staff_count + guest_count
    structural_errors = _structural_errors(entries, guest_count)
    resolved_staff_room_count = ((staff_count + 2) // 3
                                 if staff_room_count is None else
                                 staff_room_count if type(staff_room_count) is int else None)

    family_counts = {family: 0 for family in StaffFamilyName}
    for member in entries:
        family = STAFF_JOB_FAMILY.get(_member_value(member, "job_code"))
        if family is not None:
            family_counts[family] += 1

    resolved_schedule = schedule if isinstance(schedule, RunSchedule) else resolve_run_schedule(schedule)
    family_gaps = []
    for family in StaffFamilyName:
        family_members = tuple(
            member for member in unique_entries
            if STAFF_JOB_FAMILY.get(_member_value(member, "job_code")) == family
            and _member_value(member, "schedule_code") in STAFF_SCHEDULE_DEFINITIONS
            and STAFF_SCHEDULE_DEFINITIONS[_member_value(member, "schedule_code")].job_code
            == _member_value(member, "job_code")
        )
        family_gaps.extend(
            FamilyCoverageGap(
                family_code=family,
                start_seconds=start,
                end_seconds=end,
            )
            for start, end in _coverage_gaps(
                family_members, resolved_schedule, 0, SECONDS_PER_DAY,
            )
        )

    cook_window_gaps = []
    for meal_code, meal in resolved_schedule.meal_windows.items():
        cooks = tuple(
            member for member in unique_entries
            if _member_value(member, "job_code") == StaffJobName.COOK
            and _member_value(member, "schedule_code") in STAFF_SCHEDULE_DEFINITIONS
            and STAFF_SCHEDULE_DEFINITIONS[_member_value(member, "schedule_code")].job_code
            == StaffJobName.COOK
        )
        cook_window_gaps.extend(
            CookWindowGap(
                meal_code=meal_code,
                start_seconds=start,
                end_seconds=end,
            )
            for start, end in _coverage_gaps(
                cooks, resolved_schedule, meal.start_seconds, meal.end_seconds,
            )
        )

    from world.scenario import MAX_SUPPORTED_PERSON_COUNT

    room_count_fits = (type(resolved_staff_room_count) is int
                       and 0 <= resolved_staff_room_count <= 32767
                       and (guest_count + resolved_staff_room_count + 19) // 20 <= 32767)
    ratio_supported = not structural_errors and room_count_fits
    support_reason = ("Ratio-run construction is supported for this structurally valid roster within the "
                      "stored staff-room and floor field limits; this is not a service-coverage or viability "
                      "claim." if ratio_supported else
                      "The roster has structural errors or its requested derived room inventory exceeds an "
                      "existing stored field limit.")
    return RosterAnalysis(
        staff_count=staff_count,
        guest_count=guest_count,
        total_count=total_count,
        family_counts=family_counts,
        family_gaps=tuple(sorted(
            family_gaps,
            key=lambda gap: (gap.family_code.value, gap.start_seconds, gap.end_seconds),
        )),
        cook_window_gaps=tuple(sorted(
            cook_window_gaps,
            key=lambda gap: (gap.meal_code.value, gap.start_seconds, gap.end_seconds),
        )),
        structural_errors=structural_errors,
        current_run_person_limit=MAX_SUPPORTED_PERSON_COUNT,
        within_current_run_person_limit=total_count <= MAX_SUPPORTED_PERSON_COUNT,
        ratio_run_creation_supported=ratio_supported,
        resolved_staff_room_count=resolved_staff_room_count,
        ratio_run_creation_reason=support_reason,
    )


def _staff_roster_analysis_payload(analysis):
    payload = analysis.model_dump(mode="json")
    payload.update({
        "structural_valid": not analysis.structural_errors,
        "family_post_coverage_complete": not analysis.family_gaps,
        "cook_meal_coverage_complete": not analysis.cook_window_gaps,
        "coverage_scope": (
            "scheduled presence only; does not establish duty completion, service throughput, "
            "or operational viability"
        ),
    })
    return payload

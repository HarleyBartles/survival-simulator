from world.codex import StaffJobName, StaffScheduleName
from world.people.roster_validation import StaffRosterEntry


def roster_fixture(*, omit=None, extra_staff=0):
    people = []

    def add(code, job, schedule, supervisor=None):
        if code != omit:
            people.append(StaffRosterEntry(
                code=code,
                job_code=job,
                schedule_code=schedule,
                supervisor_code=supervisor,
            ))

    add("manager", StaffJobName.HOTEL_MANAGER,
        StaffScheduleName.R_DAY_HOTEL_MANAGER)
    add("deputy-swing", StaffJobName.DEPUTY_MANAGER,
        StaffScheduleName.R_SWING_DEPUTY, "manager")
    add("deputy-night", StaffJobName.DEPUTY_MANAGER,
        StaffScheduleName.R_NIGHT_DEPUTY, "manager")

    add("chef-night", StaffJobName.HEAD_CHEF,
        StaffScheduleName.R_OVERNIGHT_HEAD_CHEF, "manager")
    add("cook-day-early", StaffJobName.COOK,
        StaffScheduleName.DAY_COOK_EARLY, "chef-night")
    add("cook-day-late", StaffJobName.COOK,
        StaffScheduleName.DAY_COOK_LATE, "chef-night")
    add("cook-night", StaffJobName.COOK,
        StaffScheduleName.R_OVERNIGHT_COOK, "chef-night")

    groups = (
        ("reception", StaffJobName.RECEPTIONIST, StaffScheduleName.R_DAY_RECEPTION,
         StaffScheduleName.R_SWING_RECEPTION, StaffScheduleName.R_NIGHT_RECEPTION),
        ("restbar", StaffJobName.RESTAURANT_BAR_ATTENDANT,
         StaffScheduleName.R_DAY_RESTBAR, StaffScheduleName.R_SWING_RESTBAR,
         StaffScheduleName.R_NIGHT_RESTBAR),
        ("housekeeping", StaffJobName.HOUSEKEEPER,
         StaffScheduleName.R_DAY_HOUSEKEEPER, StaffScheduleName.R_SWING_HOUSEKEEPER,
         StaffScheduleName.R_NIGHT_HOUSEKEEPER),
        ("maintenance", StaffJobName.MAINTENANCE_TECHNICIAN,
         StaffScheduleName.R_DAY_MAINTENANCE, StaffScheduleName.R_SWING_MAINTENANCE,
         StaffScheduleName.R_NIGHT_MAINTENANCE),
        ("security", StaffJobName.SECURITY_OFFICER,
         StaffScheduleName.R_DAY_SECURITY, StaffScheduleName.R_SWING_SECURITY,
         StaffScheduleName.R_NIGHT_SECURITY),
        ("firstaid", StaffJobName.FIRST_AID_ATTENDANT,
         StaffScheduleName.R_DAY_FIRSTAID, StaffScheduleName.R_SWING_FIRSTAID,
         StaffScheduleName.R_NIGHT_FIRSTAID),
    )
    for family, job, day, swing, night in groups:
        add(f"{family}-day", job, day, "manager")
        add(f"{family}-swing", job, swing, "manager")
        add(f"{family}-night", job, night, "manager")

    for index in range(extra_staff):
        people.append(StaffRosterEntry(
            code=f"firstaid-extra-{index}",
            job_code=StaffJobName.FIRST_AID_ATTENDANT,
            schedule_code=StaffScheduleName.R_DAY_FIRSTAID,
            supervisor_code="manager",
        ))
    return people

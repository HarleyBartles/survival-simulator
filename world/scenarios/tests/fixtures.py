from world.codex import StaffJobName, StaffScheduleName


def capacity_study_roster(*, cook_treatment=False, reception_treatment=False,
                          housekeeping_treatment=False):
    manager = "staff-manager"
    head_chef = "staff-head-chef"
    roster = [
        {"code": manager, "job_code": StaffJobName.HOTEL_MANAGER.value,
         "schedule_code": StaffScheduleName.DAY_MANAGER.value, "supervisor_code": None},
        {"code": "staff-reception-day", "job_code": StaffJobName.RECEPTIONIST.value,
         "schedule_code": StaffScheduleName.DAY_RECEPTIONIST.value, "supervisor_code": manager},
        {"code": "staff-reception-night", "job_code": StaffJobName.RECEPTIONIST.value,
         "schedule_code": StaffScheduleName.OVERNIGHT_RECEPTIONIST.value, "supervisor_code": manager},
        {"code": "staff-security-day", "job_code": StaffJobName.SECURITY_OFFICER.value,
         "schedule_code": StaffScheduleName.DAY_SECURITY.value, "supervisor_code": manager},
        {"code": "staff-security-night", "job_code": StaffJobName.SECURITY_OFFICER.value,
         "schedule_code": StaffScheduleName.OVERNIGHT_SECURITY.value, "supervisor_code": manager},
        {"code": "staff-housekeeper-day", "job_code": StaffJobName.HOUSEKEEPER.value,
         "schedule_code": StaffScheduleName.DAY_HOUSEKEEPER.value, "supervisor_code": manager},
        {"code": head_chef, "job_code": StaffJobName.HEAD_CHEF.value,
         "schedule_code": StaffScheduleName.DAY_HEAD_CHEF.value, "supervisor_code": manager},
        {"code": "staff-cook-day-early", "job_code": StaffJobName.COOK.value,
         "schedule_code": StaffScheduleName.DAY_COOK_EARLY.value, "supervisor_code": head_chef},
        {"code": "staff-cook-night-early", "job_code": StaffJobName.COOK.value,
         "schedule_code": StaffScheduleName.OVERNIGHT_COOK_EARLY.value,
         "supervisor_code": head_chef},
    ]
    if cook_treatment:
        roster.extend([
            {"code": "staff-cook-day-late", "job_code": StaffJobName.COOK.value,
             "schedule_code": StaffScheduleName.DAY_COOK_LATE.value,
             "supervisor_code": head_chef},
            {"code": "staff-cook-night-late", "job_code": StaffJobName.COOK.value,
             "schedule_code": StaffScheduleName.OVERNIGHT_COOK_LATE.value,
             "supervisor_code": head_chef},
        ])
    if reception_treatment:
        for code, schedule_code in (
            ("staff-reception-day-2", StaffScheduleName.DAY_RECEPTIONIST),
            ("staff-reception-night-2", StaffScheduleName.OVERNIGHT_RECEPTIONIST),
        ):
            roster.append({"code": code, "job_code": StaffJobName.RECEPTIONIST.value,
                           "schedule_code": schedule_code.value, "supervisor_code": manager})
    if housekeeping_treatment:
        roster.append({"code": "staff-housekeeper-day-2",
                       "job_code": StaffJobName.HOUSEKEEPER.value,
                       "schedule_code": StaffScheduleName.DAY_HOUSEKEEPER.value,
                       "supervisor_code": manager})
    return roster

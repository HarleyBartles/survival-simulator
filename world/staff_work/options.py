"""Pure projection of owner-visible staff-work decision options."""

from world.codex import (
    NOTICE_CLAIM_BUNDLES, NOTICE_INTENT_LABELS, STAFF_WORK_DEFINITIONS,
    StaffDutyStateName, StaffJobName, StaffTaskOfferActionName, StaffTaskOfferOption,
    StaffWorkActionName, StaffWorkCommitmentName, StaffWorkName, StaffWorkOfferStatusName,
    StaffWorkOption, StaffWorkStatusName, staff_work_fits_shift,
)
from world.staff_work.eligibility import staff_task_fits_schedule_window


def _value(item, key):
    return getattr(item, key) if hasattr(item, key) else item[key]


def _active_role_work_obligation(person, staff_tasks, simulation_time, staff_break_windows=None):
    staff_profile = person.staff_profile
    return bool(
        person.role == "staff" and staff_profile is not None
        and staff_profile.duty_state == StaffDutyStateName.ON_SHIFT
        and any(
            task.get("status") == StaffWorkStatusName.AVAILABLE.value
            and task.get("owner_person_id") is None
            and StaffJobName(staff_profile.job_code) in STAFF_WORK_DEFINITIONS[
                StaffWorkName(task["template_code"])
            ].eligible_jobs
            and staff_profile.schedule_code is not None
            and staff_work_fits_shift(
                staff_profile.schedule_code, simulation_time,
                task.get("travel_seconds", 0),
                task.get("service_seconds",
                         STAFF_WORK_DEFINITIONS[StaffWorkName(task["template_code"])].duration_seconds),
                staff_break_windows,
            )
            for task in staff_tasks or []
        )
    )


def staff_work_option_projection(
        *, person, locations, reachable_location_codes, simulation_time,
        staff_tasks=None, direct_reports=None, staff_work_offers=None, interruption=None,
        current_activity_interruptible=False, active_role_work_obligation=False,
        has_prior_options=False):
    """Build the ordered staff-work option group from caller-projected facts."""
    task_options = []
    room_cleaning_candidates = []
    if person.role == "staff" and person.staff_profile is not None:
        locations_by_code = {location["id"]: location for location in locations}
        owns_paused_task = any(
            task["status"] == StaffWorkStatusName.PAUSED.value
            and task.get("owner_person_id") == person.id
            for task in staff_tasks or []
        )
        for task in sorted(staff_tasks or [], key=lambda item: item["code"]):
            task_code = StaffWorkName(task["template_code"])
            definition = STAFF_WORK_DEFINITIONS[task_code]
            if person.staff_profile.job_code not in definition.eligible_jobs:
                continue
            target = locations_by_code.get(task["target_location_id"])
            if (target is None or task["target_location_id"] not in reachable_location_codes
                    or task["target_location_id"] not in person.known_location_codes
                    or person.role not in target.get("access_roles", ["guest", "staff"])):
                continue
            status = StaffWorkStatusName(task["status"])
            owner_id = task.get("owner_person_id")
            actions = []
            task_service_seconds = task.get("service_seconds", definition.duration_seconds)
            task_travel_seconds = task.get("travel_seconds", 0)
            reception_deadline = task.get("reception_deadline_at")
            if (reception_deadline is not None
                    and simulation_time + task_travel_seconds >= reception_deadline):
                continue
            duty_state = person.staff_profile.duty_state
            task_duty_state = (StaffDutyStateName.ON_SHIFT
                               if task.get("rostered_meal_window_duty") else duty_state)
            task_fits_shift = (
                task_duty_state == StaffDutyStateName.ON_SHIFT
                and person.staff_profile.schedule_code is not None
                and (bool(task.get("rostered_meal_window_duty"))
                     or staff_task_fits_schedule_window(
                         person.staff_profile.schedule_code, simulation_time,
                         task_travel_seconds, task_service_seconds, task_code))
            )
            can_volunteer = (
                task_duty_state == StaffDutyStateName.OFF_SHIFT
                and definition.allow_off_shift_volunteer
                and task.get("expires_at", simulation_time) > simulation_time
            )
            can_fit_shift = task_fits_shift or can_volunteer
            can_interrupt = interruption is None or current_activity_interruptible
            if (status == StaffWorkStatusName.AVAILABLE and owner_id is None and not owns_paused_task
                    and can_fit_shift and can_interrupt):
                actions = [StaffWorkActionName.ACCEPT]
            elif status == StaffWorkStatusName.PAUSED and owner_id == person.id:
                actions = ([StaffWorkActionName.RESUME] if can_fit_shift else [])
                actions.append(StaffWorkActionName.RELEASE)
                if not has_prior_options:
                    actions.append(StaffWorkActionName.DEFER)
            elif (status == StaffWorkStatusName.OFFERED
                  and task.get("offered_to_person_id") == person.id
                  and task.get("offer_expires_at") is not None
                  and task["offer_expires_at"] > 0):
                actions = ([StaffTaskOfferActionName.DECLINE] if owns_paused_task or not can_fit_shift
                           or interruption is not None else
                           [StaffTaskOfferActionName.ACCEPT, StaffTaskOfferActionName.DECLINE])
            task_actions = [
                (action, intent)
                for action in actions
                for intent in (tuple(NOTICE_INTENT_LABELS)
                               if task_code == StaffWorkName.GUEST_NOTICE_POSTING
                               and action == StaffWorkActionName.ACCEPT else (None,))
            ]
            if (task_code == StaffWorkName.GUEST_ROOM_CLEANING
                    and status == StaffWorkStatusName.AVAILABLE and owner_id is None
                    and actions == [StaffWorkActionName.ACCEPT]):
                room_cleaning_candidates.append((task, task_travel_seconds + task_service_seconds))
                continue
            for action, communication_intent in task_actions:
                if isinstance(action, StaffTaskOfferActionName):
                    target_location_name = task["target_location_name"]
                    commitment = (
                        StaffWorkCommitmentName.VOLUNTARY if action == StaffTaskOfferActionName.ACCEPT
                        and can_volunteer else
                        StaffWorkCommitmentName.SHIFT_DUTY if action == StaffTaskOfferActionName.ACCEPT
                        else None
                    )
                    commitment_reason = (
                        " This is voluntary off-shift help and does not count toward scheduled coverage."
                        if commitment == StaffWorkCommitmentName.VOLUNTARY else ""
                    )
                    action_label = (
                        "Accept voluntary help" if commitment == StaffWorkCommitmentName.VOLUNTARY
                        else action.value.title()
                    )
                    task_options.append(StaffTaskOfferOption(
                        id=f"task-offer:{task['code']}:{action.value}", kind="staff_task_offer",
                        action=action, task_id=task["code"], task_code=task_code,
                        task_status=status, commitment=commitment,
                        owner_person_id=None, target_person_id=person.id,
                        target_location_id=task["target_location_id"],
                        target_location_name=target_location_name,
                        offered_by_person_id=task.get("offered_by_person_id"),
                        offer_expires_at=task.get("offer_expires_at"),
                        reason=(f"Your direct supervisor offered this {definition.meaning} task at "
                                f"{target_location_name}; the offer expires at simulated second "
                                f"{task['offer_expires_at']}.{commitment_reason}"),
                        label=f"{action_label}: {definition.meaning} at {target_location_name}",
                        estimated_duration_seconds=task_travel_seconds + task_service_seconds,
                    ))
                    continue
                duty_reason = (
                    " You are on shift and this suitable work is currently due, so it takes priority over leisure."
                    if active_role_work_obligation and action == StaffWorkActionName.ACCEPT else ""
                )
                meal_demand = task.get("meal_demand")
                demand_reason = (
                    f" There are {meal_demand['pending_orders']} unassigned meal orders and "
                    f"{meal_demand['orders_in_preparation']} already in preparation; this cook has "
                    f"{meal_demand['free_slots']} of {meal_demand['slot_capacity']} slots free. "
                    f"Each order takes {meal_demand['preparation_seconds']} simulated seconds, and the oldest "
                    f"unassigned order has waited {meal_demand['oldest_wait_seconds']} seconds."
                    if meal_demand else ""
                )
                intent_suffix = f":{communication_intent.value}" if communication_intent else ""
                intent_text = (f" Selected claims: {', '.join(
                    claim.value for claim in NOTICE_CLAIM_BUNDLES[communication_intent])}."
                    if communication_intent else "")
                base_label = {StaffWorkActionName.ACCEPT: (
                                  f"Volunteer: {definition.meaning}" if can_volunteer
                                  else f"Accept: {definition.meaning}"),
                              StaffWorkActionName.RESUME: f"Resume: {definition.meaning}",
                              StaffWorkActionName.RELEASE: f"Release: {definition.meaning}",
                              StaffWorkActionName.DEFER: f"Defer: {definition.meaning}"}[action]
                if communication_intent is not None:
                    base_label += f" ({NOTICE_INTENT_LABELS[communication_intent]})"
                task_options.append(StaffWorkOption(
                    id=f"task:{task['code']}:{action.value}{intent_suffix}", kind="task", action=action,
                    task_id=task["code"], task_code=task_code, task_status=status,
                    communication_intent=communication_intent,
                    owner_person_id=owner_id,
                    commitment=(StaffWorkCommitmentName.SHIFT_DUTY
                                if action == StaffWorkActionName.ACCEPT
                                and task_duty_state == StaffDutyStateName.ON_SHIFT else
                                StaffWorkCommitmentName.VOLUNTARY
                                if action == StaffWorkActionName.ACCEPT and can_volunteer else None),
                    rostered_meal_window_duty=bool(task.get("rostered_meal_window_duty")),
                    meal_demand=meal_demand,
                    remaining_shift_seconds=(person.staff_profile.remaining_shift_seconds
                            if person.staff_profile.duty_state == StaffDutyStateName.ON_SHIFT
                                             else None),
                    interrupts_activity=(interruption if action == StaffWorkActionName.ACCEPT
                                         and interruption is not None else None),
                    reason=(f"{definition.meaning} This task is {status.value}, targets the "
                            f"{task['target_location_id']}, and is eligible for the {task_code.value} job group."
                            + demand_reason
                            + (" Accepting is voluntary and does not count toward scheduled coverage."
                               if action == StaffWorkActionName.ACCEPT and can_volunteer else "")
                            + (" This meal-window cook duty remains scheduled until its valid pre-close queue clears."
                               if task.get("rostered_meal_window_duty")
                               and person.staff_profile.duty_state == StaffDutyStateName.OFF_SHIFT
                               else "")
                            + duty_reason
                            + intent_text
                            + (f" Accepting it interrupts your current {interruption.activity_code.value} "
                               f"activity and preserves {interruption.remaining_seconds} seconds remaining."
                               if action == StaffWorkActionName.ACCEPT and interruption is not None else "")),
                    label=base_label,
                    estimated_duration_seconds=task_travel_seconds + task_service_seconds,
                ))
        if room_cleaning_candidates:
            candidate_ids = sorted(task["code"] for task, _ in room_cleaning_candidates)
            definition = STAFF_WORK_DEFINITIONS[StaffWorkName.GUEST_ROOM_CLEANING]
            on_shift = person.staff_profile.duty_state == StaffDutyStateName.ON_SHIFT
            can_volunteer = (person.staff_profile.duty_state == StaffDutyStateName.OFF_SHIFT
                             and definition.allow_off_shift_volunteer)
            commitment = (StaffWorkCommitmentName.SHIFT_DUTY if on_shift else
                          StaffWorkCommitmentName.VOLUNTARY if can_volunteer else None)
            if commitment is not None:
                task_options.append(StaffWorkOption(
                    id=f"task-category:{StaffWorkName.GUEST_ROOM_CLEANING.value}:accept",
                    kind="task", action=StaffWorkActionName.ACCEPT, task_id=None,
                    candidate_task_ids=candidate_ids,
                    task_code=StaffWorkName.GUEST_ROOM_CLEANING,
                    task_status=StaffWorkStatusName.AVAILABLE, owner_person_id=None,
                    commitment=commitment,
                    remaining_shift_seconds=(person.staff_profile.remaining_shift_seconds
                                             if on_shift else None),
                    interrupts_activity=(interruption if interruption is not None else None),
                    reason=(f"{len(candidate_ids)} room-cleaning tasks are due, reachable and eligible for "
                            "your housekeeping role. The engine will assign a concrete room after acceptance."
                            + (" Accepting is voluntary and does not count toward scheduled coverage."
                               if can_volunteer else "")
                            + (f" Accepting interrupts your current {interruption.activity_code.value} activity "
                               f"and preserves {interruption.remaining_seconds} seconds remaining."
                               if interruption is not None else "")),
                    label=("Volunteer: clean an eligible guest room" if can_volunteer
                           else "Accept: clean an eligible guest room"),
                    estimated_duration_seconds=max(seconds for _, seconds in room_cleaning_candidates),
                ))
        reports = sorted(direct_reports or [], key=lambda item: _value(item, "id"))
        category_offer_candidates = {}
        for task in sorted(staff_tasks or [], key=lambda item: item["code"]):
            if (task["status"] != StaffWorkStatusName.AVAILABLE.value
                    or task.get("owner_person_id") is not None):
                continue
            task_code = StaffWorkName(task["template_code"])
            definition = STAFF_WORK_DEFINITIONS[task_code]
            if person.staff_profile.duty_state == StaffDutyStateName.OFF_SHIFT:
                continue
            for report in reports:
                report_id = _value(report, "id")
                report_job = StaffJobName(_value(report, "job_code"))
                if (report_job not in definition.eligible_jobs or report_id == person.id
                        or ("eligible_task_codes" in report
                            and task["code"] not in report["eligible_task_codes"])):
                    continue
                if task_code == StaffWorkName.GUEST_ROOM_CLEANING:
                    if report.get("has_open_task", False):
                        continue
                    category_offer_candidates.setdefault((report_id, task_code), []).append(task)
                    continue
                target_location_name = task["target_location_name"]
                task_options.append(StaffTaskOfferOption(
                    id=f"task-offer:{task['code']}:offer:{report_id}", kind="staff_task_offer",
                    action=StaffTaskOfferActionName.OFFER, task_id=task["code"], task_code=task_code,
                    task_status=StaffWorkStatusName.AVAILABLE, owner_person_id=None,
                    target_person_id=report_id,
                    target_location_id=task["target_location_id"],
                    target_location_name=target_location_name,
                    reason=(f"{definition.meaning} This task is available at {target_location_name} and "
                            f"{_value(report, 'name')} is a direct report whose job is eligible for this work."),
                    label=f"Offer {definition.meaning} at {target_location_name} to {_value(report, 'name')}",
                    estimated_duration_seconds=report.get("report_estimates", {}).get(
                        task["code"], definition.duration_seconds),
                ))
        for (report_id, task_code), candidates in sorted(
                category_offer_candidates.items(), key=lambda item: (item[0][0], item[0][1].value)):
            report = next(item for item in reports if _value(item, "id") == report_id)
            candidate_ids = sorted(task["code"] for task in candidates)
            definition = STAFF_WORK_DEFINITIONS[task_code]
            estimates = report.get("report_estimates", {})
            task_options.append(StaffTaskOfferOption(
                id=f"task-category-offer:{task_code.value}:{report_id}", kind="staff_task_offer",
                action=StaffTaskOfferActionName.OFFER, task_id=None, candidate_task_ids=candidate_ids,
                task_code=task_code, task_status=StaffWorkStatusName.AVAILABLE,
                owner_person_id=None, target_person_id=report_id,
                reason=(f"{_value(report, 'name')} is your direct report and is eligible for "
                        f"{len(candidate_ids)} room-cleaning tasks. The housekeeper will receive a concrete "
                        "room only after accepting."),
                label=f"Offer room-cleaning work to {_value(report, 'name')}",
                estimated_duration_seconds=max(
                    (estimates.get(task_id, definition.duration_seconds) for task_id in candidate_ids),
                    default=definition.duration_seconds,
                ),
            ))
        for offer in sorted(staff_work_offers or [], key=lambda item: _value(item, "code")):
            if (_value(offer, "status") != StaffWorkOfferStatusName.PENDING.value
                    or _value(offer, "offered_to_person_id") != person.id
                    or _value(offer, "expires_at") <= simulation_time):
                continue
            task_code = StaffWorkName(_value(offer, "template_code"))
            definition = STAFF_WORK_DEFINITIONS[task_code]
            duty_state = person.staff_profile.duty_state
            commitment = (StaffWorkCommitmentName.SHIFT_DUTY
                          if duty_state == StaffDutyStateName.ON_SHIFT else
                          StaffWorkCommitmentName.VOLUNTARY
                          if duty_state == StaffDutyStateName.OFF_SHIFT
                          and definition.allow_off_shift_volunteer else None)
            can_interrupt = interruption is None or current_activity_interruptible
            already_owns_task = any(task.get("owner_person_id") == person.id
                                    for task in staff_tasks or [])
            actions = ([StaffTaskOfferActionName.ACCEPT, StaffTaskOfferActionName.DECLINE]
                       if commitment is not None and can_interrupt and not already_owns_task else
                       [StaffTaskOfferActionName.DECLINE])
            for action in actions:
                task_options.append(StaffTaskOfferOption(
                    id=f"work-offer:{_value(offer, 'code')}:{action.value}",
                    kind="staff_task_offer", action=action, task_id=None,
                    offer_id=_value(offer, "code"), task_code=task_code,
                    task_status=StaffWorkStatusName.OFFERED, owner_person_id=None,
                    target_person_id=person.id, offered_by_person_id=_value(offer, "offered_by_person_id"),
                    offer_expires_at=_value(offer, "expires_at"), commitment=(commitment
                                                                                if action == StaffTaskOfferActionName.ACCEPT
                                                                                else None),
                    reason=(f"Your direct supervisor offered room-cleaning work until simulated second "
                            f"{_value(offer, 'expires_at')}. The engine will choose an eligible room only "
                            "after you accept."),
                    label=("Accept room-cleaning offer" if action == StaffTaskOfferActionName.ACCEPT
                           else "Decline room-cleaning offer"),
                    estimated_duration_seconds=definition.duration_seconds,
                ))
    return tuple(task_options)

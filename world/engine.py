"""SimPy advancement over JSON-serializable semantic activities."""

from copy import deepcopy

import simpy

from world.codex import (ACTIVITY_DEFINITIONS, INTENTION_DEFINITIONS, PRESSURE_DEFINITIONS,
                         ActivityEventName, ActivityFailureReason, ActivityStageName,
                         ActivityStatusName, PressureName, PressureDeferralEventName,
                         StaffWorkEventName,
                         RoomVisitEventName, StaffTaskOfferExpiryOutcomeName,
                         StaffScheduleEventName, StaffScheduleName, StaffWorkName,
                         StaffWorkStatusName, STAFF_SCHEDULE_DEFINITIONS, STAFF_SHIFT_DEFINITIONS,
                         STAFF_WORK_DEFINITIONS, staff_duty_context, StaffDutyStateName)
from world.pressures import clamp_pressure, integrate_pressure, seconds_to_threshold
from world.scenario_contract import SECONDS_PER_DAY


NEED_RATES_PER_HOUR = {
    name.value: definition.growth_per_hour
    for name, definition in PRESSURE_DEFINITIONS.items() if definition.growth_per_hour > 0
}
ACTIVITY_EFFECTS = {
    activity.value: {need.value: amount for need, amount in definition.effect.items()}
    for activity, definition in ACTIVITY_DEFINITIONS.items()
}
ACTIVITY_ONGOING_EFFECTS = {
    activity.value: {need.value: amount for need, amount in definition.ongoing_effects_per_hour.items()}
    for activity, definition in ACTIVITY_DEFINITIONS.items()
}
NEED_THRESHOLDS = {
    name.value: definition.offers_at for name, definition in PRESSURE_DEFINITIONS.items()
    if name != PressureName.DANGER
}


def _resource_key(activity):
    return f"{activity['target_location_id']}:{activity['activity_code']}"


def _staff_schedule_transitions(people, now):
    day_start = now - (now % SECONDS_PER_DAY)
    transitions = []
    for person in people:
        if person.get("role") != "staff" or not person.get("staff_schedule_code"):
            continue
        schedule = STAFF_SCHEDULE_DEFINITIONS[StaffScheduleName(person["staff_schedule_code"])]
        shift = STAFF_SHIFT_DEFINITIONS[schedule.shift]
        daily_transitions = (
            (shift.end_seconds, StaffScheduleEventName.SHIFT_ENDED),
            (schedule.break_end_seconds, StaffScheduleEventName.BREAK_CLOSED),
            (shift.start_seconds, StaffScheduleEventName.SHIFT_STARTED),
            (schedule.break_start_seconds, StaffScheduleEventName.BREAK_OPENED),
        )
        for clock_time, event_name in daily_transitions:
            due_at = day_start + clock_time
            if due_at <= now:
                due_at += SECONDS_PER_DAY
            transitions.append((due_at, person["id"], event_name.value,
                                person["staff_schedule_code"]))
    return transitions


def _staff_is_on_shift(person, simulation_time):
    schedule_code = person.get("staff_schedule_code")
    if person.get("role") != "staff" or not schedule_code:
        return False
    _, duty_state, _ = staff_duty_context(schedule_code, simulation_time)
    return duty_state != StaffDutyStateName.OFF_SHIFT


def advance_to_next_boundary(snapshot):
    """Rebuild a fresh SimPy environment and advance to its next meaningful event.

    The function mutates only its copy and returns serializable semantic state.
    It deliberately does not persist SimPy Environment or Process instances.
    """
    state = deepcopy(snapshot)
    now = state["simulation_time"]
    env = simpy.Environment(initial_time=now)
    people = {person["id"]: person for person in state["people"]}
    locations = {location["id"]: location for location in state["locations"]}
    work_tasks = {task["id"]: task for task in state.get("staff_tasks", [])}
    room_visits = state.get("room_visit_requests", [])
    state["events"] = []
    resources = {}
    for location in state["locations"]:
        for activity_code in location.get("activities", []):
            key = f"{location['id']}:{activity_code}"
            resources[key] = simpy.Resource(env, capacity=max(1, location.get("capacities", {}).get(activity_code, 1)))

    active = [activity for activity in state["activities"]
              if activity["status"] in (ActivityStatusName.RUNNING.value,
                                         ActivityStatusName.WAITING_RESOURCE.value)]
    processes = {}
    completed_activities = []

    def work(activity):
        person = people[activity["person_id"]]
        target = locations.get(activity["target_location_id"])
        staff_task = work_tasks.get(activity.get("staff_task_id"))
        work_definition = (STAFF_WORK_DEFINITIONS[StaffWorkName(staff_task["template_code"])]
                           if staff_task else None)
        if target is None:
            raise ValueError(
                f"Activity {activity['id']} refers to missing target {activity['target_location_id']!r}"
            )
        route = activity.get("route", [])
        request = None
        try:
            while (activity["stage"] == ActivityStageName.TRAVEL.value
                   and activity["route_index"] < len(route)):
                segment = route[activity["route_index"]]
                duration = activity.get("remaining_seconds") or segment["seconds"]
                activity["remaining_seconds"] = duration
                activity["_stage_started_at"] = env.now
                activity["_stage_due_at"] = env.now + duration
                yield env.timeout(duration)
                person["location_id"] = segment["to"]
                activity["route_index"] += 1
                activity["remaining_seconds"] = 0
                state["events"].append({"kind": "person_arrived", "time": env.now,
                                        "person_id": person["id"], "location_id": segment["to"],
                                        "activity_id": activity["id"]})
                if activity["route_index"] < len(route):
                    activity["remaining_seconds"] = route[activity["route_index"]]["seconds"]
                else:
                    activity["stage"] = (ActivityStageName.ACCESS_CHECK.value
                                          if (staff_task
                                              and staff_task["template_code"]
                                              == StaffWorkName.GUEST_ROOM_CLEANING.value
                                              and target.get("party_code"))
                                          else ActivityStageName.SERVICE.value)

            if (staff_task and staff_task["template_code"] == StaffWorkName.GUEST_ROOM_CLEANING.value
                    and activity["stage"] == ActivityStageName.ACCESS_CHECK.value):
                activity["status"] = ActivityStatusName.WAITING_ACCESS.value
                activity["remaining_seconds"] = activity["duration_seconds"]
                state["events"].append({
                    "kind": RoomVisitEventName.ARRIVED.value, "time": env.now,
                    "person_id": person["id"], "activity_id": activity["id"],
                    "task_id": staff_task["id"], "location_id": activity["target_location_id"],
                })
                return

            if not staff_task and activity["activity_code"] not in target.get("activities", []):
                activity["status"] = ActivityStatusName.FAILED.value
                activity["remaining_seconds"] = 0
                activity["resource_requested_at"] = None
                state["events"].append({
                    "kind": ActivityEventName.FAILED.value, "time": env.now, "person_id": person["id"],
                    "activity_id": activity["id"], "activity_code": activity["activity_code"],
                    "location_id": activity["target_location_id"],
                    "reason_code": ActivityFailureReason.OFFERING_UNAVAILABLE.value,
                })
                return

            resource = None if staff_task else resources.get(_resource_key(activity))
            if resource is not None:
                if activity.get("resource_requested_at") is None:
                    activity["resource_requested_at"] = env.now
                request = resource.request()
                if not request.triggered:
                    activity["status"] = ActivityStatusName.WAITING_RESOURCE.value
                yield request

            activity["status"] = ActivityStatusName.RUNNING.value
            duration = activity.get("remaining_seconds") or activity["duration_seconds"]
            activity["remaining_seconds"] = duration
            activity["_stage_started_at"] = env.now
            activity["_stage_due_at"] = env.now + duration
            yield env.timeout(duration)
            activity["status"] = ActivityStatusName.COMPLETE.value
            activity["remaining_seconds"] = 0
            activity["completed_at"] = env.now
            activity["resource_requested_at"] = None
            person["location_id"] = activity["target_location_id"]
            completed_activities.append(activity)
            if staff_task:
                staff_task["status"] = StaffWorkStatusName.COMPLETE.value
                staff_task["owner_person_id"] = None
                staff_task["completed_at"] = env.now
                staff_task["review_at"] = None
                staff_task["review_decision_id"] = None
                state["events"].append({"kind": StaffWorkEventName.COMPLETED.value, "time": env.now,
                                        "person_id": person["id"], "activity_id": activity["id"],
                                        "task_id": staff_task["id"],
                                        "task_code": staff_task["template_code"],
                                        "outcome": work_definition.completion_outcome,
                                        "location_id": activity["target_location_id"]})
            else:
                state["events"].append({"kind": ActivityEventName.COMPLETED.value, "time": env.now,
                                        "person_id": person["id"], "activity_id": activity["id"],
                                        "activity_code": activity["activity_code"],
                                        "location_id": activity["target_location_id"]})
        except simpy.Interrupt as interrupted:
            activity["resource_requested_at"] = None
            if activity["status"] == ActivityStatusName.WAITING_RESOURCE.value:
                activity["remaining_seconds"] = activity["duration_seconds"]
            else:
                due_at = activity.get("_stage_due_at", env.now)
                activity["remaining_seconds"] = max(0, due_at - env.now)
            activity["status"] = ActivityStatusName.INTERRUPTED.value
            activity["interrupted_at"] = env.now
            if staff_task:
                staff_task["status"] = StaffWorkStatusName.PAUSED.value
                staff_task["review_at"] = None
                staff_task["review_decision_id"] = None
            state["events"].append({"kind": ActivityEventName.INTERRUPTED.value, "time": env.now,
                                    "person_id": person["id"], "activity_id": activity["id"],
                                    "reason": str(interrupted.cause)})
            if staff_task:
                state["events"].append({"kind": StaffWorkEventName.PAUSED.value, "time": env.now,
                                        "person_id": person["id"], "activity_id": activity["id"],
                                        "task_id": staff_task["id"],
                                        "task_code": staff_task["template_code"],
                                        "reason": str(interrupted.cause),
                                        "location_id": person["location_id"]})
        finally:
            if request is not None:
                if request.triggered:
                    resources[_resource_key(activity)].release(request)
                else:
                    request.cancel()

    active_resource_requests = [
        activity for activity in active
        if activity["stage"] == ActivityStageName.SERVICE.value
        and activity.get("staff_task_id") is None
        and _resource_key(activity) in resources
    ]
    active_resource_request_ids = {activity["id"] for activity in active_resource_requests}
    active_resource_requests.sort(key=lambda item: (
        item.get("resource_requested_at") is None,
        item.get("resource_requested_at") if item.get("resource_requested_at") is not None else now,
        item["created_sequence"], item["id"],
    ))
    other_active = sorted((item for item in active if item["id"] not in active_resource_request_ids),
                          key=lambda item: (item["created_sequence"], item["id"]))
    for activity in (*active_resource_requests, *other_active):
        processes[activity["person_id"]] = env.process(work(activity))

    for interrupt in sorted(state.get("interruptions", []), key=lambda item: (item["time"], item["sequence"])):
        def interrupt_at(item=interrupt):
            yield env.timeout(max(0, item["time"] - now))
            process = processes.get(item["person_id"])
            if process is not None and process.is_alive:
                process.interrupt(item["reason"])
        env.process(interrupt_at())

    while env.peek() == now:
        env.step()

    if any(event["kind"] == RoomVisitEventName.ARRIVED.value and event["time"] == now
           for event in state["events"]):
        for activity in active:
            if activity["status"] == ActivityStatusName.RUNNING.value:
                activity["remaining_seconds"] = max(0, activity.get("_stage_due_at", now) - now)
            activity.pop("_stage_started_at", None)
            activity.pop("_stage_due_at", None)
        state.pop("interruptions", None)
        return state

    if any(event["kind"] == ActivityEventName.FAILED.value and event["time"] == now
           for event in state["events"]):
        for activity in active:
            if activity["status"] == ActivityStatusName.RUNNING.value:
                activity["remaining_seconds"] = max(0, activity.get("_stage_due_at", now) - now)
            activity.pop("_stage_started_at", None)
            activity.pop("_stage_due_at", None)
        state.pop("interruptions", None)
        return state

    # Capture rates only after all zero-time starts at this boundary have settled.
    interval_rates = {}
    for person in state["people"]:
        activity = next((item for item in active
                         if item["person_id"] == person["id"]
                         and item["status"] == ActivityStatusName.RUNNING.value
                         and item["stage"] == ActivityStageName.SERVICE.value), None)
        ongoing = ACTIVITY_ONGOING_EFFECTS.get(activity["activity_code"], {}) if activity else {}
        interval_rates[person["id"]] = {
            name.value: NEED_RATES_PER_HOUR.get(name.value, 0) + ongoing.get(name.value, 0)
            for name in PRESSURE_DEFINITIONS
        }

    physical_next_time = env.peek()
    task_deadlines = []
    for task in state.get("staff_tasks", []):
        if task["status"] == StaffWorkStatusName.SCHEDULED.value and task["available_at"] > now:
            task_deadlines.append(task["available_at"])
        elif (task["status"] == StaffWorkStatusName.AVAILABLE.value
              and task["owner_person_id"] is None and task["expires_at"] > now):
            task_deadlines.append(task["expires_at"])
        elif (task["status"] == StaffWorkStatusName.OFFERED.value
              and task.get("offer_expires_at") is not None and task["offer_expires_at"] > now):
            task_deadlines.append(task["offer_expires_at"])
        if task["status"] == StaffWorkStatusName.PAUSED.value and task.get("review_at", None) is not None:
            if task["review_at"] > now:
                task_deadlines.append(task["review_at"])
        if task["status"] == StaffWorkStatusName.AVAILABLE.value:
            task_deadlines.extend(response["deferred_until"] for response in task.get("responses", [])
                                  if response["deferred_until"] > now)
    threshold_deadlines = []
    pressure_deferral_deadlines = []
    for person in state["people"]:
        for need, threshold in NEED_THRESHOLDS.items():
            deadline = seconds_to_threshold(
                person["needs"].get(need, 0), threshold,
                interval_rates[person["id"]].get(need, 0),
            )
            if deadline is not None:
                threshold_deadlines.append((now + deadline, person["id"], need))
        for pressure, deferral in person.get("pressure_deferrals", {}).items():
            review_at = deferral.get("review_at")
            if review_at is not None and review_at > now:
                pressure_deferral_deadlines.append((review_at, person["id"], pressure,
                                                    deferral.get("causal_decision_id")))
    earliest_threshold = min((item[0] for item in threshold_deadlines), default=float("inf"))
    earliest_deferral = min((item[0] for item in pressure_deferral_deadlines), default=float("inf"))
    earliest_task_time = min(task_deadlines, default=float("inf"))
    visit_deadlines = [(request["deadline_at"], request) for request in room_visits
                       if request["status"] == "pending" and request["deadline_at"] >= now]
    earliest_visit_time = min((item[0] for item in visit_deadlines), default=float("inf"))
    next_time = min(physical_next_time, earliest_threshold, earliest_deferral,
                    earliest_task_time, earliest_visit_time)
    staff_transitions = _staff_schedule_transitions(state["people"], now)
    earliest_staff_transition = min((item[0] for item in staff_transitions), default=float("inf"))
    next_time = min(next_time, earliest_staff_transition)
    if next_time == float("inf"):
        state["no_future_work"] = True
        return state
    while env.peek() <= next_time:
        env.step()
    elapsed = next_time - now
    state["simulation_time"] = next_time
    for person in state["people"]:
        for need, rate in interval_rates[person["id"]].items():
            person["needs"][need] = integrate_pressure(person["needs"].get(need, 0), rate, elapsed)

    for activity in completed_activities:
        person = people[activity["person_id"]]
        if activity.get("staff_task_id") is not None:
            continue
        for need, effect in ACTIVITY_EFFECTS.get(activity["activity_code"], {}).items():
            person["needs"][need] = clamp_pressure(person["needs"].get(need, 0) + effect)
        intention_code = person.get("intention")
        if intention_code:
            definition = INTENTION_DEFINITIONS.get(intention_code)
            if definition is None:
                raise ValueError(f"Person {person['id']} has undeclared intention {intention_code!r}")
            pressure = definition.pressure.value
            threshold = PRESSURE_DEFINITIONS[definition.pressure].offers_at
            if person["needs"].get(pressure, 0) < threshold:
                person["intention"] = None
                state["events"].append({
                    "kind": "intention_completed", "time": next_time,
                    "person_id": person["id"], "activity_id": activity["id"],
                    "intention": intention_code, "pressure": pressure,
                    "pressure_value": person["needs"].get(pressure, 0),
                    "threshold": threshold,
                })

    for task in sorted(state.get("staff_tasks", []), key=lambda item: (item["available_at"], item["id"])):
        if (task["status"] == StaffWorkStatusName.OFFERED.value
                and task.get("offer_expires_at") == next_time):
            offerer_id = task.get("offered_by_person_id")
            recipient_id = task.get("offered_to_person_id")
            task_expired = task["expires_at"] <= next_time
            task["status"] = (StaffWorkStatusName.EXPIRED.value if task_expired
                              else StaffWorkStatusName.AVAILABLE.value)
            task["offered_by_person_id"] = None
            task["offered_to_person_id"] = None
            task["offer_expires_at"] = None
            state["events"].append({
                "kind": StaffWorkEventName.OFFER_EXPIRED.value, "time": next_time,
                "person_id": recipient_id,
                "actor_ids": sorted(person_id for person_id in (offerer_id, recipient_id) if person_id),
                "task_id": task["id"], "task_code": task["template_code"],
                "offered_by_person_id": offerer_id, "offered_to_person_id": recipient_id,
                "outcome": (StaffTaskOfferExpiryOutcomeName.TASK_EXPIRED.value if task_expired
                            else StaffTaskOfferExpiryOutcomeName.RETURNED_TO_AVAILABLE.value),
                "causal_event_sequence": task.get("causal_event_sequence"),
                "offer_decision_id": task.get("offer_decision_id"),
                "location_id": task["target_location_id"],
            })

    for task in sorted(state.get("staff_tasks", []), key=lambda item: (item["available_at"], item["id"])):
        if (task["status"] == StaffWorkStatusName.AVAILABLE.value and task["owner_person_id"] is None
                and task["expires_at"] == next_time):
            task["status"] = StaffWorkStatusName.EXPIRED.value
            state["events"].append({"kind": StaffWorkEventName.EXPIRED.value, "time": next_time,
                                    "task_id": task["id"], "task_code": task["template_code"],
                                    "location_id": task["target_location_id"]})
    for task in sorted(state.get("staff_tasks", []), key=lambda item: (item["available_at"], item["id"])):
        if task["status"] == StaffWorkStatusName.PAUSED.value and task.get("review_at") == next_time:
            task["review_at"] = None
            state["events"].append({"kind": StaffWorkEventName.REVIEW_DUE.value, "time": next_time,
                                    "person_id": task["owner_person_id"], "task_id": task["id"],
                                    "task_code": task["template_code"],
                                    "causal_decision_id": task.get("review_decision_id"),
                                    "location_id": task["target_location_id"]})
            task["review_decision_id"] = None
    for task in sorted(state.get("staff_tasks", []), key=lambda item: (item["available_at"], item["id"])):
        if task["status"] != StaffWorkStatusName.AVAILABLE.value:
            continue
        for response in task.get("responses", []):
            if response["deferred_until"] == next_time:
                state["events"].append({"kind": StaffWorkEventName.REVIEW_DUE.value, "time": next_time,
                                        "person_id": response["person_id"], "task_id": task["id"],
                                        "task_code": task["template_code"],
                                        "causal_decision_id": response.get("causal_decision_id"),
                                        "location_id": task["target_location_id"]})

    due_thresholds = sorted(item for item in threshold_deadlines if item[0] == next_time)
    for _, person_id, pressure in due_thresholds:
        threshold = NEED_THRESHOLDS[pressure]
        if people[person_id]["needs"].get(pressure, 0) >= threshold:
            state["events"].append({"kind": "pressure_threshold_reached", "time": next_time,
                                    "person_id": person_id, "pressure": pressure})
    for _, person_id, pressure, causal_decision_id in sorted(
            item for item in pressure_deferral_deadlines if item[0] == next_time):
        person = people[person_id]
        deferral = person.get("pressure_deferrals", {}).get(pressure)
        if deferral is None or deferral.get("review_at") != next_time:
            continue
        threshold = NEED_THRESHOLDS[pressure]
        if person["needs"].get(pressure, 0) >= threshold:
            deferral["review_at"] = None
            state["events"].append({"kind": PressureDeferralEventName.REVIEW_DUE.value,
                                    "time": next_time, "person_id": person_id, "pressure": pressure,
                                    "repeat_count": deferral.get("repeat_count", 0),
                                    "causal_decision_id": causal_decision_id})
        else:
            person["pressure_deferrals"].pop(pressure, None)
            state["events"].append({"kind": PressureDeferralEventName.CLEARED.value,
                                    "time": next_time, "person_id": person_id, "pressure": pressure,
                                    "cleared_because": "pressure_below_offer_threshold",
                                    "causal_decision_id": causal_decision_id})
    for deadline, request in sorted(visit_deadlines, key=lambda item: (item[0], item[1]["id"])):
        if deadline == next_time:
            state["events"].append({
                "kind": RoomVisitEventName.DEADLINE_REACHED.value, "time": next_time,
                "person_id": request["requester_id"], "activity_id": request["activity_id"],
                "task_id": request["task_id"], "request_id": request["id"],
                "location_id": request["target_location_id"],
                "causal_event_sequence": request["causal_event_sequence"],
            })

    due_staff_transitions = [item for item in staff_transitions if item[0] == next_time]
    transition_phase = {
        StaffScheduleEventName.SHIFT_ENDED.value: 0,
        StaffScheduleEventName.BREAK_CLOSED.value: 0,
        StaffScheduleEventName.SHIFT_STARTED.value: 1,
        StaffScheduleEventName.BREAK_OPENED.value: 1,
    }
    for due_at, person_id, event_name, schedule_code in sorted(
            due_staff_transitions, key=lambda item: (transition_phase[item[2]], item[1])):
        state["events"].append({"kind": event_name, "time": next_time, "person_id": person_id,
                                "schedule_code": schedule_code})

    for task in sorted(state.get("staff_tasks", []), key=lambda item: (item["available_at"], item["id"])):
        if task["status"] == StaffWorkStatusName.SCHEDULED.value and task["available_at"] == next_time:
            task["status"] = StaffWorkStatusName.AVAILABLE.value
            definition = STAFF_WORK_DEFINITIONS[StaffWorkName(task["template_code"])]
            eligible = [person["id"] for person in state["people"]
                        if _staff_is_on_shift(person, next_time)
                        and person.get("job_code") in {job.value for job in definition.eligible_jobs}]
            supervisors = [person["supervisor_id"] for person in state["people"]
                           if person["id"] in eligible and person.get("supervisor_id") in people
                           and _staff_is_on_shift(people[person["supervisor_id"]], next_time)]
            state["events"].append({"kind": StaffWorkEventName.AVAILABLE.value, "time": next_time,
                                    "task_id": task["id"], "task_code": task["template_code"],
                                    "actor_ids": sorted(set(eligible) | set(supervisors)),
                                    "location_id": task["target_location_id"]})

    for activity in active:
        if activity["status"] == ActivityStatusName.RUNNING.value:
            activity["remaining_seconds"] = max(0, activity.get("_stage_due_at", next_time) - next_time)
        activity.pop("_stage_started_at", None)
        activity.pop("_stage_due_at", None)
    state.pop("interruptions", None)
    return state

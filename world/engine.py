"""SimPy advancement over JSON-serializable semantic activities."""

import math
from copy import deepcopy

import simpy

from world.codex import ACTIVITY_DEFINITIONS, ActivityName, PRESSURE_DEFINITIONS, PressureName


NEED_RATES_PER_SECOND = {
    name.value: definition["growth_per_hour"] / 3_600
    for name, definition in PRESSURE_DEFINITIONS.items() if definition["growth_per_hour"] > 0
}
ACTIVITY_EFFECTS = {
    activity.value: {need.value: amount for need, amount in definition["effect"].items()}
    for activity, definition in ACTIVITY_DEFINITIONS.items()
}
NEED_THRESHOLDS = {
    name.value: definition["offers_at"] for name, definition in PRESSURE_DEFINITIONS.items()
    if name != PressureName.DANGER
}


def _clamp(value):
    return round(max(0.0, min(1.0, value)), 3)


def _resource_key(activity):
    return f"{activity['target_location_id']}:{activity['activity_code']}"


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
    state["events"] = []
    resources = {}
    for location in state["locations"]:
        for activity_code in location.get("activities", []):
            key = f"{location['id']}:{activity_code}"
            resources[key] = simpy.Resource(env, capacity=max(1, location.get("capacities", {}).get(activity_code, 1)))

    active = [activity for activity in state["activities"]
              if activity["status"] in ("running", "waiting_resource")]
    processes = {}

    def work(activity):
        person = people[activity["person_id"]]
        route = activity.get("route", [])
        request = None
        try:
            while activity["stage"] == "travel" and activity["route_index"] < len(route):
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
                    activity["stage"] = "service"

            resource = resources.get(_resource_key(activity))
            if resource is not None:
                request = resource.request()
                if not request.triggered:
                    activity["status"] = "waiting_resource"
                yield request

            activity["status"] = "running"
            duration = activity.get("remaining_seconds") or activity["duration_seconds"]
            activity["remaining_seconds"] = duration
            activity["_stage_started_at"] = env.now
            activity["_stage_due_at"] = env.now + duration
            yield env.timeout(duration)
            activity["status"] = "complete"
            activity["remaining_seconds"] = 0
            activity["completed_at"] = env.now
            person["location_id"] = activity["target_location_id"]
            for need, effect in ACTIVITY_EFFECTS.get(activity["activity_code"], {}).items():
                person["needs"][need] = _clamp(person["needs"].get(need, 0) + effect)
            state["events"].append({"kind": "activity_completed", "time": env.now,
                                    "person_id": person["id"], "activity_id": activity["id"],
                                    "activity_code": activity["activity_code"],
                                    "location_id": activity["target_location_id"]})
        except simpy.Interrupt as interrupted:
            due_at = activity.get("_stage_due_at", env.now)
            activity["remaining_seconds"] = max(0, due_at - env.now)
            activity["status"] = "interrupted"
            activity["interrupted_at"] = env.now
            state["events"].append({"kind": "activity_interrupted", "time": env.now,
                                    "person_id": person["id"], "activity_id": activity["id"],
                                    "reason": str(interrupted.cause)})
        finally:
            if request is not None:
                if request.triggered:
                    resources[_resource_key(activity)].release(request)
                else:
                    request.cancel()

    for activity in sorted(active, key=lambda item: (item["created_sequence"], item["id"])):
        processes[activity["person_id"]] = env.process(work(activity))

    for interrupt in sorted(state.get("interruptions", []), key=lambda item: (item["time"], item["sequence"])):
        def interrupt_at(item=interrupt):
            yield env.timeout(max(0, item["time"] - now))
            process = processes.get(item["person_id"])
            if process is not None and process.is_alive:
                process.interrupt(item["reason"])
        env.process(interrupt_at())

    threshold_deadlines = []
    for person in state["people"]:
        for need, threshold in NEED_THRESHOLDS.items():
            current = person["needs"].get(need, 0)
            rate = NEED_RATES_PER_SECOND[need]
            if current < threshold:
                threshold_deadlines.append((now + max(1, math.ceil((threshold - current) / rate)),
                                            person["id"], need))
    if threshold_deadlines:
        earliest_time = min(item[0] for item in threshold_deadlines)
        due_thresholds = sorted(item for item in threshold_deadlines if item[0] == earliest_time)

        def need_thresholds():
            yield env.timeout(earliest_time - now)
            for _, person_id, pressure in due_thresholds:
                state["events"].append({"kind": "pressure_threshold_reached", "time": env.now,
                                        "person_id": person_id, "pressure": pressure})

        env.process(need_thresholds())

    while env.peek() == now:
        env.step()
    next_time = env.peek()
    if next_time == float("inf"):
        state["no_future_work"] = True
        return state
    while env.peek() <= next_time:
        env.step()
    elapsed = next_time - now
    state["simulation_time"] = next_time
    for person in state["people"]:
        person_activity = next((activity for activity in active
                                if activity["person_id"] == person["id"] and activity["status"] == "running"), None)
        for need, rate in NEED_RATES_PER_SECOND.items():
            actual_rate = -rate * 3.0 if (person_activity and person_activity["stage"] == "service"
                                          and person_activity["activity_code"] == ActivityName.REST.value
                                          and need == PressureName.FATIGUE.value) else rate
            person["needs"][need] = _clamp(person["needs"].get(need, 0) + actual_rate * elapsed)
    for activity in active:
        if activity["status"] == "running":
            activity["remaining_seconds"] = max(0, activity.get("_stage_due_at", next_time) - next_time)
        activity.pop("_stage_started_at", None)
        activity.pop("_stage_due_at", None)
    state.pop("interruptions", None)
    return state

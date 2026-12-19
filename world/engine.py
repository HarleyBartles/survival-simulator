"""SimPy advancement over JSON-serializable semantic activities."""

from copy import deepcopy
from collections import defaultdict
from heapq import heapify, heappop, heappush

import simpy

from world.codex import (ACTIVITY_DEFINITIONS, INTENTION_DEFINITIONS, PRESSURE_DEFINITIONS,
                         ActivityEventName, ActivityName, ActivityFailureReason,
                         PersonHistoryEventName,
                         ActivityKindName, ReceptionServiceEventName,
                         ActivityInterruptionReasonName, ActivityStageName,
                         ActivityStatusName, ActivityWaitReasonName, MealRequestStatusName,
                         MealPreparationStatusName, MealServiceEventName, MealWindowName, PressureName, PressureDeferralEventName,
                         ReceptionServiceRequestStatusName, StaffAccommodationEventName,
                         StaffWorkEventName,
                         StaffWorkOfferStatusName,
                         RoomVisitEventName, StaffTaskOfferExpiryOutcomeName,
                         StaffScheduleEventName, StaffScheduleName, StaffWorkName,
                         StaffWorkStatusName, STAFF_SCHEDULE_DEFINITIONS, STAFF_SHIFT_DEFINITIONS,
                         ScenarioEventName,
                         HousekeepingDemandEventName,
                         NoticeEventName,
                         STAFF_WORK_DEFINITIONS, MEAL_SERVICE_WINDOWS, staff_duty_context,
                         StaffDutyStateName, meal_seat_wait_seconds)
from world.pressures import clamp_pressure, integrate_pressure, seconds_to_threshold
from world.map_layout import doorway_between
from world.room_use import personal_room_use_allowed
from world.restaurant import RestaurantTableAllocator, meal_occurrence_opening_at
from world.scenario_contract import SECONDS_PER_DAY


NEED_RATES_PER_HOUR = {
    name.value: definition.growth_per_hour
    for name, definition in PRESSURE_DEFINITIONS.items() if definition.growth_per_hour > 0
}
PHYSICAL_EXPOSURE_RECIPIENTS_KEY = "_physical_exposure_recipients_by_event_index"
PHYSICAL_EXPOSURE_CONTRACT_VERSION_KEY = "_physical_exposure_candidate_contract_version"
PHYSICAL_EXPOSURE_CONTRACT_VERSION = 2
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


def _stable_same_time_event_order(events, destination_arrival_priorities):
    """Keep actor order while applying each destination's meaningful arrival order."""
    outgoing = [set() for _ in events]
    incoming = [0 for _ in events]

    def add_order(before, after):
        if before != after and after not in outgoing[before]:
            outgoing[before].add(after)
            incoming[after] += 1

    actor_events = defaultdict(list)
    for index, event in enumerate(events):
        actors = set(event.get("actor_ids", []))
        if event.get("person_id") is not None:
            actors.add(event["person_id"])
        for actor in actors:
            actor_events[actor].append(index)
    for indices in actor_events.values():
        for before, after in zip(indices, indices[1:]):
            add_order(before, after)

    for indices in destination_arrival_priorities:
        for before, after in zip(indices, indices[1:]):
            add_order(before, after)

    ready = [index for index, degree in enumerate(incoming) if degree == 0]
    heapify(ready)
    ordered_indices = []
    while ready:
        current = heappop(ready)
        ordered_indices.append(current)
        for following in outgoing[current]:
            incoming[following] -= 1
            if incoming[following] == 0:
                heappush(ready, following)
    if len(ordered_indices) != len(events):
        raise RuntimeError("Same-time actor and destination ordering constraints conflict")
    return ordered_indices


def _retain_future_interruptions(state, boundary_time):
    pending = [item for item in state.get("interruptions", [])
               if item["time"] > boundary_time]
    if pending:
        state["interruptions"] = pending
    else:
        state.pop("interruptions", None)


def _is_personal_room_occupant(person, location):
    """A physical bedroom presence consumes a personal slot only with personal entry context."""
    if (person.get("location_id") != location.get("id")
            or person.get("room_entry_activity_kind") == ActivityKindName.STAFF_WORK.value):
        return False
    if person.get("role") == "guest":
        return bool(location.get("party_code")
                    and person.get("party_code") == location.get("party_code"))
    return (person.get("role") == "staff"
            and person.get("personal_room_code") == location.get("id"))


def _record_seat_queue_observations(state, activities, boundary_time):
    for activity in activities:
        observation = activity.pop("_seat_queue_observation", None)
        if observation is None or activity["status"] != ActivityStatusName.WAITING_RESOURCE.value:
            continue
        state["events"].append({
            "kind": MealServiceEventName.SEAT_QUEUE_JOINED.value,
            "time": boundary_time, "person_id": activity["person_id"],
            "activity_id": activity["id"],
            "location_id": activity["target_location_id"],
            "people_ahead": observation["people_ahead"],
            "requested_at": activity["resource_requested_at"],
        })


def _seat_wait_expired_event(person, activity, requested_at, deadline_at, simulation_time):
    return {
        "kind": MealServiceEventName.SEAT_WAIT_EXPIRED.value,
        "time": simulation_time,
        "person_id": person["id"],
        "activity_id": activity["id"],
        "location_id": activity["target_location_id"],
        "requested_at": requested_at,
        "deadline_at": deadline_at,
        "service_window_code": activity.get("service_window_code"),
        "reason_code": ActivityInterruptionReasonName.MEAL_SEAT_PATIENCE_EXPIRED.value,
    }


def _resource_key(activity):
    try:
        definition = ACTIVITY_DEFINITIONS.get(ActivityName(activity["activity_code"]))
    except ValueError:
        return None
    if definition is None:
        return None
    resource = definition.shared_resource
    return f"{activity['target_location_id']}:{resource.value}" if resource is not None else None


def _meal_window_close_at(person, activity, meal_windows=None, staff_break_windows=None):
    started_at = activity.get("started_at")
    if started_at is None:
        started_at = activity.get("_engine_now", 0)
    day_start = started_at - started_at % SECONDS_PER_DAY
    window_name = MealWindowName(activity["service_window_code"])
    if window_name == MealWindowName.STAFF_BREAK:
        schedule_code = person.get("staff_schedule_code")
        if not schedule_code:
            raise ValueError("a staff meal must retain its owner's break schedule")
        schedule = STAFF_SCHEDULE_DEFINITIONS[StaffScheduleName(schedule_code)]
        _, window_end = _break_window(schedule_code, schedule, staff_break_windows)
    else:
        window = (MEAL_SERVICE_WINDOWS if meal_windows is None else meal_windows)[window_name]
        window_end = getattr(window, "end_seconds", window["end_seconds"]
                             if isinstance(window, dict) else None)
    close_at = day_start + window_end
    if close_at <= started_at:
        close_at += SECONDS_PER_DAY
    return close_at


def _break_window(schedule_code, schedule, staff_break_windows=None):
    if staff_break_windows is None:
        return schedule.break_start_seconds, schedule.break_end_seconds
    schedule_name = StaffScheduleName(schedule_code)
    override = staff_break_windows.get(schedule_name, staff_break_windows.get(schedule_name.value))
    if override is None:
        return schedule.break_start_seconds, schedule.break_end_seconds
    if isinstance(override, dict):
        return override["start_seconds"], override["end_seconds"]
    return override.start_seconds, override.end_seconds


def _staff_schedule_transitions(people, now, staff_break_windows=None, include_current=False):
    day_start = now - (now % SECONDS_PER_DAY)
    transitions = []
    for person in people:
        if person.get("role") != "staff" or not person.get("staff_schedule_code"):
            continue
        schedule = STAFF_SCHEDULE_DEFINITIONS[StaffScheduleName(person["staff_schedule_code"])]
        shift = STAFF_SHIFT_DEFINITIONS[schedule.shift]
        break_start, break_end = _break_window(person["staff_schedule_code"], schedule,
                                               staff_break_windows)
        daily_transitions = (
            (shift.end_seconds, StaffScheduleEventName.SHIFT_ENDED),
            (break_end, StaffScheduleEventName.BREAK_CLOSED),
            (shift.start_seconds, StaffScheduleEventName.SHIFT_STARTED),
            (break_start, StaffScheduleEventName.BREAK_OPENED),
        )
        for clock_time, event_name in daily_transitions:
            due_at = day_start + clock_time
            if due_at < now or (due_at == now and not include_current):
                due_at += SECONDS_PER_DAY
            transitions.append((due_at, person["id"], event_name.value,
                                person["staff_schedule_code"]))
    return transitions


def _staff_is_on_shift(person, simulation_time, staff_break_windows=None):
    schedule_code = person.get("staff_schedule_code")
    if person.get("role") != "staff" or not schedule_code:
        return False
    _, duty_state, _ = staff_duty_context(schedule_code, simulation_time, staff_break_windows)
    return duty_state != StaffDutyStateName.OFF_SHIFT


def _engine_boundary_stream(snapshot, *, intention_completion_handler=None, runtime_state=None):
    """Yield serializable semantic state at each meaningful boundary.

    The generator retains its SimPy environment and process graph between yielded
    boundaries. Discard it when SQL state changes outside the generated result.
    """
    state = deepcopy(snapshot)
    for activity in state.get("activities", []):
        route = activity.get("route", [])
        route_index = activity.get("route_index", 0)
        if type(route_index) is not int or not 0 <= route_index <= len(route):
            raise ValueError(
                f"activity {activity.get('id')} route_index must be between 0 and {len(route)}"
            )
    now = state["simulation_time"]
    process_current_deadlines = state.get("observation_boundary_pending_at") == now
    observation_end = state.get("observation_end_seconds")
    if observation_end is not None and (type(observation_end) is not int or observation_end <= now):
        raise ValueError("observation end must be an integer later than the current simulation time")
    meal_windows = state.get("meal_windows")
    staff_break_windows = state.get("staff_breaks")
    env = simpy.Environment(initial_time=now)
    if runtime_state is not None:
        runtime_state["environment"] = env
    people = {person["id"]: person for person in state["people"]}
    locations = {location["id"]: location for location in state["locations"]}
    work_tasks = {task["id"]: task for task in state.get("staff_tasks", [])}
    room_visits = state.get("room_visit_requests", [])
    reception_requests = state.get("reception_service_requests", [])
    meal_requests = {str(item["activity_id"]): item for item in state.get("meal_requests", [])}
    meal_preparations = state.setdefault("meal_preparations", [])
    state["events"] = []
    released_party_cohorts = set()
    state[PHYSICAL_EXPOSURE_RECIPIENTS_KEY] = []
    state[PHYSICAL_EXPOSURE_CONTRACT_VERSION_KEY] = PHYSICAL_EXPOSURE_CONTRACT_VERSION

    def person_is_in_flight(person_id):
        return any(
            activity.get("person_id") == person_id
            and activity.get("status") in (ActivityStatusName.RUNNING.value,
                                            ActivityStatusName.WAITING_RESOURCE.value)
            and activity.get("stage") == ActivityStageName.TRAVEL.value
            and activity.get("route_index", 0) < len(activity.get("route", []))
            for activity in state.get("activities", [])
        )

    arrival_exposure_candidates = []

    def exposure_phase_start():
        locations_at_start = {person_id: person.get("location_id")
                              for person_id, person in people.items()}
        in_flight_at_start = {
            activity["person_id"] for activity in state.get("activities", [])
            if activity.get("status") in (ActivityStatusName.RUNNING.value,
                                            ActivityStatusName.WAITING_RESOURCE.value)
            and activity.get("stage") == ActivityStageName.TRAVEL.value
            and activity.get("route_index", 0) < len(activity.get("route", []))
        }
        return locations_at_start, in_flight_at_start

    def finalize_arrival_exposures(phase_time, phase_start):
        if arrival_exposure_candidates:
            phase_indices = [index for index, event in enumerate(state["events"])
                             if event.get("time") == phase_time]
            local_index_by_global = {global_index: local_index
                                     for local_index, global_index in enumerate(phase_indices)}
            phase_events = [state["events"][index] for index in phase_indices]
            metadata_event_objects = [
                (metadata, state["events"][metadata["event_index"]])
                for metadata in state[PHYSICAL_EXPOSURE_RECIPIENTS_KEY]
                if metadata["event_index"] in local_index_by_global
            ]
            candidates_by_destination = defaultdict(list)
            for candidate in arrival_exposure_candidates:
                candidate["event_object"] = state["events"][candidate["event_index"]]
                candidates_by_destination[candidate["destination"]].append(candidate)
            arrival_priorities = []
            for candidates in candidates_by_destination.values():
                ordered_candidates = sorted(candidates, key=lambda item: (
                    item["created_sequence"], str(item["activity_id"]),
                ))
                arrival_priorities.append([
                    local_index_by_global[item["event_index"]]
                    for item in ordered_candidates
                ])
            ordered_indices = _stable_same_time_event_order(phase_events, arrival_priorities)
            ordered_events = [phase_events[index] for index in ordered_indices]
            for global_index, event in zip(phase_indices, ordered_events):
                state["events"][global_index] = event
            event_index_by_object = {id(event): global_index
                                     for global_index, event in zip(phase_indices, ordered_events)}
            for candidate in arrival_exposure_candidates:
                candidate["event_index"] = event_index_by_object[id(candidate["event_object"])]
                candidate.pop("event_object", None)
            for metadata, event in metadata_event_objects:
                metadata["event_index"] = event_index_by_object[id(event)]

        locations_at_start, in_flight_at_start = phase_start
        departures = defaultdict(list)
        for event_index, event in enumerate(state["events"]):
            if (event.get("kind") == PersonHistoryEventName.DEPARTED.value
                    and event.get("time") == phase_time):
                departures[event.get("person_id")].append((
                    event_index, event.get("from_location_code", event.get("location_id")),
                ))
        ordered = sorted(arrival_exposure_candidates, key=lambda item: (
            item["destination"], item["created_sequence"], str(item["activity_id"]),
        ))
        earlier_arrivals = defaultdict(list)
        for candidate in ordered:
            destination = candidate["destination"]
            arrival_index = candidate["event_index"]
            recipients = {
                person_id for person_id, location_id in locations_at_start.items()
                if location_id == destination and person_id != candidate["person_id"]
                and person_id not in in_flight_at_start
                and not any(departed_location == destination and departure_index < arrival_index
                            for departure_index, departed_location in departures.get(person_id, ()))
            }
            for earlier in earlier_arrivals[destination]:
                if earlier["person_id"] == candidate["person_id"]:
                    continue
                left_before_arrival = any(
                    departed_location == destination and departure_index < arrival_index
                    for departure_index, departed_location in departures.get(earlier["person_id"], ())
                )
                if not left_before_arrival:
                    recipients.add(earlier["person_id"])
            state[PHYSICAL_EXPOSURE_RECIPIENTS_KEY].append({
                "event_index": arrival_index,
                "recipient_codes": sorted(recipients),
            })
            if candidate["final_route_arrival"]:
                earlier_arrivals[destination].append(candidate)
        state[PHYSICAL_EXPOSURE_RECIPIENTS_KEY].sort(key=lambda item: item["event_index"])
        arrival_exposure_candidates.clear()

    connections_by_direction = {
        (item["origin"], item["destination"]): item
        for item in state.get("connections", [])
    }

    def record_activity_change(activity, *, status=None, stage=None, wait_reason=None):
        old_status = activity.get("status")
        old_stage = activity.get("stage")
        old_wait_reason = activity.get("wait_reason", "")
        if status is not None:
            activity["status"] = status
        if stage is not None:
            activity["stage"] = stage
        if wait_reason is not None:
            activity["wait_reason"] = wait_reason
        new_status = activity.get("status")
        new_stage = activity.get("stage")
        new_wait_reason = activity.get("wait_reason", "")
        if (old_status, old_stage, old_wait_reason) == (new_status, new_stage, new_wait_reason):
            return
        # Terminal states have their own typed events below, with outcome-specific
        # fields. Avoid emitting a second generic transition for the same change.
        if new_status in {
                ActivityStatusName.COMPLETE.value,
                ActivityStatusName.FAILED.value,
                ActivityStatusName.CANCELLED.value,
        }:
            return
        person = people.get(activity.get("person_id"))
        transition_kind = (
            ActivityEventName.RESUMED.value
            if old_status != ActivityStatusName.RUNNING.value
            and new_status == ActivityStatusName.RUNNING.value
            else ActivityEventName.STATE_CHANGED.value
        )
        state["events"].append({
            "kind": transition_kind,
            "time": env.now,
            "person_id": person["id"] if person else activity.get("person_id"),
            "activity_id": activity.get("id"),
            "from_status": old_status,
            "to_status": new_status,
            "from_stage": old_stage,
            "to_stage": new_stage,
            "from_wait_reason": old_wait_reason,
            "to_wait_reason": new_wait_reason,
            "activity_kind": activity.get("kind"),
            "activity_code": activity.get("activity_code"),
            "location_id": person.get("location_id") if person else None,
        })

    def set_person_location(person, destination, activity, *, departure_recorded=False):
        origin = person.get("location_id")
        if origin == destination:
            return
        if not departure_recorded:
            state["events"].append({
                "kind": PersonHistoryEventName.DEPARTED.value,
                "time": env.now,
                "person_id": person["id"],
                "activity_id": activity.get("id"),
                "location_id": origin,
                "from_location_code": origin,
                "to_location_code": destination,
                "route_index": activity.get("route_index", 0),
            })
        person["location_id"] = destination
        state["events"].append({
            "kind": PersonHistoryEventName.ARRIVED.value,
            "time": env.now,
            "person_id": person["id"],
            "activity_id": activity.get("id"),
            "location_id": destination,
        })
        event_index = len(state["events"]) - 1
        arrival_exposure_candidates.append({
            "event_index": event_index, "destination": destination,
            "person_id": person["id"], "activity_id": activity.get("id"),
            "created_sequence": activity.get("created_sequence", 0),
            "final_route_arrival": activity.get("route_index", 0) + 1
            >= len(activity.get("route", [])),
        })

    def travel_reaches_destination_at_time(activity, batch_time, destination_id):
        if (activity["status"] not in (ActivityStatusName.RUNNING.value,
                                        ActivityStatusName.WAITING_RESOURCE.value)
                or activity.get("stage") != ActivityStageName.TRAVEL.value
                or activity.get("_stage_due_at") != batch_time):
            return False
        route = activity.get("route", [])
        index = activity.get("route_index", 0)
        for route_position in range(index, len(route)):
            segment = route[route_position]
            if route_position > index and segment.get("seconds") != 0:
                return False
            segment_destination = segment.get("to") or segment.get("destination")
            if segment_destination == destination_id:
                return True
        return False

    def queue_person_location(person, destination, activity, *, departure_recorded=False):
        # Location transitions are synchronous and never wait on arrivals at a
        # different destination. Room capacity has its own ordered admission
        # coordinator; coupling route progress to destination batches can form
        # a cycle with that coordinator on mixed multi-leg routes.
        set_person_location(person, destination, activity, departure_recorded=departure_recorded)

    def inject_scenario_event(event_spec):
        yield env.timeout(max(0, event_spec["time"] - now))
        if event_spec["kind"] in (
                ScenarioEventName.RESTAURANT_ENTRANCE_SECURED.value,
                ScenarioEventName.RESTAURANT_ENTRANCE_REOPENED.value,
                ScenarioEventName.CONNECTION_DOOR_SECURED.value,
                ScenarioEventName.CONNECTION_DOOR_REOPENED.value):
            payload = event_spec.get("payload", {})
            origin = event_spec.get("origin_code", payload.get("origin_code"))
            destination = event_spec.get("destination_code", payload.get("destination_code"))
            if (not isinstance(origin, str) or not origin
                    or not isinstance(destination, str) or not destination or origin == destination):
                raise ValueError("A connection-door state requires two distinct endpoint codes")
            pair = [connections_by_direction.get((origin, destination)),
                    connections_by_direction.get((destination, origin))]
            if any(edge is None for edge in pair):
                raise ValueError("A connection-door state requires exactly two reciprocal connections")
            door_id = event_spec.get("door_id", payload.get("door_id"))
            restaurant_pair = {origin, destination} == {"corridor-f0", "restaurant"}
            is_restaurant_event = event_spec["kind"] in (
                ScenarioEventName.RESTAURANT_ENTRANCE_SECURED.value,
                ScenarioEventName.RESTAURANT_ENTRANCE_REOPENED.value)
            expected_door_id = (
                "restaurant-entrance:corridor-f0:restaurant" if is_restaurant_event
                else f"connection-door:{min(origin, destination)}:{max(origin, destination)}"
            )
            if door_id != expected_door_id or (is_restaurant_event and not restaurant_pair):
                raise ValueError("Connection-door state requires its canonical doorway identity")
            try:
                expected_door = doorway_between(
                    locations[origin]["map_geometry"], locations[destination]["map_geometry"],
                )
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError("Restaurant entrance state requires matching static door geometry") from exc
            if any(edge.get("door") != expected_door for edge in pair):
                raise ValueError("Restaurant entrance state requires matching static door geometry")
            locked = event_spec["kind"] in (
                ScenarioEventName.RESTAURANT_ENTRANCE_SECURED.value,
                ScenarioEventName.CONNECTION_DOOR_SECURED.value)
            expected_prior_state = not locked
            if any(bool(edge.get("is_locked")) != expected_prior_state for edge in pair):
                raise ValueError("Restaurant entrance transition does not match its expected prior state")
            event_key = event_spec.get("event_key", payload.get("event_key"))
            for edge in pair:
                edge["is_locked"] = locked
                edge["lock_source_sequence"] = None
                edge["lock_source_event_key"] = event_key if locked else None
        state["events"].append({
            "kind": event_spec["kind"], "time": event_spec["time"],
            "actor_ids": event_spec.get("actor_ids", []),
            "location_id": event_spec.get("location_id"),
            "causal_event_sequence": event_spec.get("causal_event_sequence"),
            **event_spec.get("payload", {}),
        })

    for event_spec in state.get("scenario_events", []):
        env.process(inject_scenario_event(event_spec))

    resources = {}
    restaurant_tables_by_code = {}
    table_resource_keys = set()
    configured_tables = state.get("restaurant_tables", [])
    for table in configured_tables:
        code = table.get("code")
        capacity = table.get("seat_capacity")
        if (not isinstance(code, str) or not code or type(capacity) is not int or capacity < 1
                or code in restaurant_tables_by_code):
            raise ValueError("Restaurant table inventory requires unique codes and positive integer capacities")
        restaurant_tables_by_code[code] = table
    claimed_table_rows = list(state.get("restaurant_table_claims", []))
    claimed_table_codes = [item.get("table_code") for item in claimed_table_rows]
    if len(claimed_table_codes) != len(set(claimed_table_codes)):
        raise ValueError("A restaurant table cannot have multiple active cohort claims")
    if any(code not in restaurant_tables_by_code for code in claimed_table_codes):
        raise ValueError("An active restaurant table claim must reference configured inventory")
    for location in state["locations"]:
        for activity_code in location.get("activities", []):
            definition = ACTIVITY_DEFINITIONS[ActivityName(activity_code)]
            if definition.shared_resource is None:
                continue
            capacity = location.get("capacities", {}).get(activity_code)
            if type(capacity) is not int or capacity < 1:
                raise ValueError(
                    f"Location {location['id']!r} offers {activity_code!r}, which requires a positive declared capacity"
                )
            key = f"{location['id']}:{definition.shared_resource.value}"
            if key == "restaurant:seat" and restaurant_tables_by_code:
                if sum(table["seat_capacity"] for table in restaurant_tables_by_code.values()) != capacity:
                    raise ValueError("Restaurant seat capacity must equal the fixed table inventory")
                resources[key] = "restaurant-table-allocator"
                table_resource_keys.add(key)
                continue
            if key in resources and resources[key].capacity != capacity:
                raise ValueError(f"Location {location['id']!r} declares conflicting capacities for {key!r}")
            resources[key] = simpy.Resource(env, capacity=capacity)

    restaurant_allocator = None
    if "restaurant:seat" in table_resource_keys:
        restaurant_allocator = RestaurantTableAllocator(
            env, list(restaurant_tables_by_code.values()), claimed_table_rows,
            state.get("party_meal_cohorts", []), state["events"],
        )

    active = [activity for activity in state["activities"]
              if activity["status"] in (ActivityStatusName.RUNNING.value,
                                         ActivityStatusName.WAITING_RESOURCE.value)]
    in_transit_people = {
        activity["person_id"] for activity in active
        if activity.get("stage") == ActivityStageName.TRAVEL.value
        and activity.get("route_index", 0) < len(activity.get("route", []))
    }
    personal_room_occupants = defaultdict(set)
    for person in people.values():
        location = locations.get(person.get("location_id"))
        if location is None or location.get("sleeping_capacity") is None:
            continue
        if (person["id"] not in in_transit_people
                and _is_personal_room_occupant(person, location)):
            personal_room_occupants[location["id"]].add(person["id"])
    bedroom_admission_batches = {}

    def resolve_bedroom_admission_batch(batch_key, batch):
        batch_time, room_id = batch_key
        last_wait_signature = None
        unchanged_waits = 0
        while True:
            yield env.timeout(0)
            queued = [item for item in batch["candidates"] if not item["resolved"]]
            batch_activity_ids = {item["activity"]["id"] for item in batch["candidates"]}
            pending_travel = [
                activity
                for activity in active
                if activity["id"] not in batch_activity_ids
                and activity["status"] in (ActivityStatusName.RUNNING.value,
                                            ActivityStatusName.WAITING_RESOURCE.value)
                and travel_reaches_destination_at_time(activity, batch_time, room_id)
            ]
            pending_keys = [(activity["person_id"], str(activity["id"]))
                            for activity in pending_travel]
            first_pending_key = min(pending_keys, default=None)
            eligible = [item for item in queued
                        if first_pending_key is None
                        or (item["person"]["id"], str(item["activity"]["id"])) < first_pending_key]
            if not eligible:
                if not queued:
                    # A higher-key traveler may reach this room later, but no
                    # queued decision depends on it now. Retire this resolver;
                    # that traveler will start a fresh batch when it arrives.
                    bedroom_admission_batches.pop(batch_key, None)
                    return
                signature = (
                    tuple(sorted((item["person"]["id"], str(item["activity"]["id"]))
                                 for item in queued)),
                    tuple(sorted((activity["person_id"], str(activity["id"]),
                                  activity.get("route_index"), activity.get("status"),
                                  activity.get("stage"), activity.get("_stage_due_at"),
                                  people[activity["person_id"]].get("location_id"))
                                 for activity in pending_travel)),
                    len(state["events"]),
                )
                if signature == last_wait_signature:
                    unchanged_waits += 1
                else:
                    unchanged_waits = 0
                    last_wait_signature = signature
                if unchanged_waits >= max(8, len(active) * 2):
                    raise RuntimeError(
                        "Bedroom admission stalled while waiting for a lower-priority same-time traveler"
                    )
                continue
            last_wait_signature = None
            unchanged_waits = 0
            for candidate in sorted(eligible, key=lambda item: (
                    item["person"]["id"], str(item["activity"]["id"]))):
                activity = candidate["activity"]
                person = candidate["person"]
                location = candidate["location"]
                occupants = personal_room_occupants[location["id"]]
                if len(occupants) >= location["occupant_capacity"]:
                    record_activity_change(activity, status=ActivityStatusName.FAILED.value)
                    activity["remaining_seconds"] = 0
                    activity["resource_requested_at"] = None
                    activity["open_token"] = None
                    state["events"].append({
                        "kind": ActivityEventName.FAILED.value, "time": batch_time,
                        "person_id": person["id"], "activity_id": activity["id"],
                        "activity_code": activity["activity_code"],
                        "location_id": location["id"],
                        "reason_code": ActivityFailureReason.BEDROOM_OCCUPANCY_FULL.value,
                    })
                    candidate["admitted"] = False
                else:
                    occupants.add(person["id"])
                    candidate["admitted"] = True
                candidate["resolved"] = True
                candidate["done"].succeed()

    def queue_bedroom_admission(person, activity, location):
        batch_time = env.now
        batch_key = (batch_time, location["id"])
        batch = bedroom_admission_batches.get(batch_key)
        if batch is None:
            batch = {"candidates": []}
            bedroom_admission_batches[batch_key] = batch
            env.process(resolve_bedroom_admission_batch(batch_key, batch))
        candidate = {"person": person, "activity": activity, "location": location,
                     "admitted": None, "resolved": False, "done": env.event()}
        batch["candidates"].append(candidate)
        yield candidate["done"]
        return candidate["admitted"]

    processes = {}
    completed_activities = []
    meal_ready_events = {
        str(activity_id): env.event()
        for activity_id, meal_request in meal_requests.items()
        if meal_request["status"] != MealRequestStatusName.READY.value
    }
    meal_window_closes = {}
    for activity in active:
        if (activity.get("staff_task_id") is None
                and activity["activity_code"] in {ActivityName.EAT.value,
                                                   ActivityName.PRE_SERVICE_MEAL_WAIT.value}
                and str(activity["id"]) not in meal_requests):
            activity["_engine_now"] = now
            target = locations.get(activity["target_location_id"])
            if target and (activity["activity_code"] in target.get("activities", [])
                           or (activity["activity_code"] == ActivityName.PRE_SERVICE_MEAL_WAIT.value
                               and ActivityName.EAT.value in target.get("activities", []))):
                meal_window_closes[activity["id"]] = _meal_window_close_at(
                    people[activity["person_id"]], activity, meal_windows, staff_break_windows,
                )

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
        table_token = None
        table_store = False
        table_cohort_code = None
        try:
            while (activity["stage"] == ActivityStageName.TRAVEL.value
                   and activity["route_index"] < len(route)):
                current_location = locations.get(person.get("location_id"))
                if current_location is not None:
                    personal_room_occupants[current_location["id"]].discard(person["id"])
                segment = route[activity["route_index"]]
                segment_origin = segment.get("from") or segment.get("origin") or person.get("location_id")
                segment_destination = segment.get("to") or segment.get("destination")
                if not segment_destination:
                    raise ValueError("A persisted route leg must identify its destination")
                is_restaurant_entrance = {segment_origin, segment_destination} == {
                    "corridor-f0", "restaurant",
                }
                is_reception_entrance = {segment_origin, segment_destination} == {
                    "lobby", "reception",
                }
                connection = connections_by_direction.get((segment_origin, segment_destination))
                if is_restaurant_entrance:
                    attempt_key = (f"{activity['id']}:{activity['route_index']}"
                                   f":{segment_origin}:{segment_destination}")
                    state["events"].append({
                        "kind": NoticeEventName.PASSAGE_ATTEMPTED.value,
                        "time": env.now, "person_id": person["id"],
                        "activity_id": str(activity["id"]),
                        "route_index": activity["route_index"],
                        "from_location_code": segment_origin,
                        "to_location_code": segment_destination,
                        "attempt_key": attempt_key,
                    })
                if connection is not None and connection.get("is_locked"):
                    record_activity_change(activity, status=ActivityStatusName.FAILED.value)
                    activity["remaining_seconds"] = 0
                    activity["resource_requested_at"] = None
                    activity["open_token"] = None
                    if current_location is not None and _is_personal_room_occupant(person, current_location):
                        personal_room_occupants[current_location["id"]].add(person["id"])
                    default_door_id = (
                        f"connection-door:{min(segment_origin, segment_destination)}:"
                        f"{max(segment_origin, segment_destination)}"
                    )
                    state["events"].append({
                        "kind": ActivityEventName.FAILED.value, "time": env.now,
                        "person_id": person["id"], "activity_id": activity["id"],
                        "activity_code": activity["activity_code"],
                        "location_id": segment_origin,
                        "reason_code": ActivityFailureReason.PHYSICAL_DOOR_LOCKED.value,
                        "from_location_code": segment_origin,
                        "to_location_code": segment_destination,
                        "door_id": (connection.get("door_id") or
                                    ("restaurant-entrance:corridor-f0:restaurant"
                                     if is_restaurant_entrance else default_door_id)),
                        "lock_source_sequence": connection.get("lock_source_sequence"),
                        "lock_source_event_key": connection.get("lock_source_event_key"),
                    })
                    if is_restaurant_entrance or is_reception_entrance:
                        failure_index = len(state["events"]) - 1
                        bystander_codes = sorted(
                            other["id"] for other in people.values()
                            if other["id"] != person["id"]
                            and other.get("location_id") == segment_origin
                            and not person_is_in_flight(other["id"])
                        )
                        state[PHYSICAL_EXPOSURE_RECIPIENTS_KEY].append({
                            "event_index": failure_index,
                            "recipient_codes": bystander_codes,
                        })
                    return
                if activity.get("departure_recorded_route_index") != activity["route_index"]:
                    state["events"].append({
                        "kind": PersonHistoryEventName.DEPARTED.value,
                        "time": env.now,
                        "person_id": person["id"],
                        "activity_id": activity["id"],
                        "location_id": person.get("location_id"),
                        "from_location_code": segment_origin,
                        "to_location_code": segment_destination,
                        "route_index": activity["route_index"],
                    })
                    activity["departure_recorded_route_index"] = activity["route_index"]
                remaining = activity.get("remaining_seconds")
                duration = (remaining if remaining is not None and (remaining > 0 or process_current_deadlines)
                            else segment["seconds"])
                activity["remaining_seconds"] = duration
                activity["_stage_started_at"] = env.now
                activity["_stage_due_at"] = env.now + duration
                yield env.timeout(duration)
                destination = locations.get(segment_destination)
                if (not staff_task and segment_destination == activity["target_location_id"]
                        and destination is not None
                        and destination.get("sleeping_capacity") is not None
                        and not personal_room_use_allowed(
                            role=person["role"], party_code=person.get("party_code"),
                            location=destination,
                            personal_room_code=person.get("personal_room_code"))):
                    record_activity_change(activity, status=ActivityStatusName.FAILED.value)
                    activity["remaining_seconds"] = 0
                    activity["resource_requested_at"] = None
                    activity["open_token"] = None
                    state["events"].append({
                        "kind": ActivityEventName.FAILED.value, "time": env.now,
                        "person_id": person["id"], "activity_id": activity["id"],
                        "activity_code": activity["activity_code"],
                        "location_id": segment_destination,
                        "reason_code": ActivityFailureReason.ROOM_ASSIGNMENT_CHANGED.value,
                    })
                    return
                if (not staff_task and person.get("role") == "staff"
                        and destination is not None
                        and destination.get("sleeping_capacity") is not None
                        and activity["activity_code"] != ActivityName.SLEEP.value):
                    record_activity_change(activity, status=ActivityStatusName.FAILED.value)
                    activity["remaining_seconds"] = 0
                    activity["open_token"] = None
                    state["events"].append({
                        "kind": ActivityEventName.FAILED.value, "time": env.now,
                        "person_id": person["id"], "activity_id": activity["id"],
                        "activity_code": activity["activity_code"],
                        "location_id": segment_destination,
                        "reason_code": ActivityFailureReason.ROOM_ASSIGNMENT_CHANGED.value,
                    })
                    return
                if (not staff_task
                        and activity.get("kind") == ActivityKindName.PERSONAL_ACTIVITY.value
                        and destination is not None
                        and destination.get("sleeping_capacity") is not None):
                    admitted = yield from queue_bedroom_admission(person, activity, destination)
                    if not admitted:
                        return
                queue_person_location(
                    person, segment_destination, activity, departure_recorded=True,
                )
                person["room_entry_activity_kind"] = (
                    activity.get("kind") if destination is not None
                    and destination.get("sleeping_capacity") is not None else None
                )
                activity["route_index"] += 1
                activity["remaining_seconds"] = 0
                if activity["route_index"] < len(route):
                    activity["remaining_seconds"] = route[activity["route_index"]]["seconds"]
                else:
                    record_activity_change(activity, stage=(ActivityStageName.ACCESS_CHECK.value)
                                          if (staff_task
                                              and staff_task["template_code"]
                                              == StaffWorkName.GUEST_ROOM_CLEANING.value
                                              and target.get("party_code"))
                                          else ActivityStageName.SERVICE.value)


            if activity.get("kind") == ActivityKindName.RECEPTION_INQUIRY.value:
                record_activity_change(activity, status=ActivityStatusName.COMPLETE.value)
                record_activity_change(activity, stage=ActivityStageName.SERVICE.value)
                activity["remaining_seconds"] = 0
                activity["open_token"] = None
                state["events"].append({
                    "kind": ReceptionServiceEventName.REQUEST_ARRIVED.value,
                    "time": env.now, "person_id": person["id"],
                    "activity_id": activity["id"],
                    "inquiry_id": activity["reception_inquiry_id"],
                    "location_id": activity["target_location_id"],
                })
                completed_activities.append(activity)
                return

            if (not staff_task
                    and activity["activity_code"] == ActivityName.TRAVEL_TO_WATER_SOURCE.value):
                if (activity["route_index"] != len(route)
                        or activity["stage"] != ActivityStageName.SERVICE.value):
                    raise ValueError("A water-source travel goal can complete only at its final route arrival")
                activity["status"] = ActivityStatusName.COMPLETE.value
                activity["remaining_seconds"] = 0
                activity["completed_at"] = env.now
                activity["resource_requested_at"] = None
                activity["wait_reason"] = ""
                activity["open_token"] = None
                state["events"].append({
                    "kind": ActivityEventName.COMPLETED.value, "time": env.now,
                    "person_id": person["id"], "activity_id": activity["id"],
                    "activity_code": activity["activity_code"],
                    "location_id": activity["target_location_id"],
                })
                completed_activities.append(activity)
                return

            if (staff_task and staff_task["template_code"] == StaffWorkName.GUEST_ROOM_CLEANING.value
                    and activity["stage"] == ActivityStageName.ACCESS_CHECK.value):
                record_activity_change(activity, status=ActivityStatusName.WAITING_ACCESS.value)
                activity["remaining_seconds"] = activity["duration_seconds"]
                state["events"].append({
                    "kind": RoomVisitEventName.ARRIVED.value, "time": env.now,
                    "person_id": person["id"], "activity_id": activity["id"],
                    "task_id": staff_task["id"], "location_id": activity["target_location_id"],
                })
                return

            if (staff_task and staff_task["template_code"] == StaffWorkName.RECEPTION_SERVICE.value
                    and staff_task.get("reception_request_deadline_at") is not None
                    and staff_task["reception_request_deadline_at"] <= env.now):
                from_status = activity["status"]
                record_activity_change(activity, status=ActivityStatusName.CANCELLED.value)
                activity["remaining_seconds"] = 0
                activity["open_token"] = None
                staff_task["status"] = StaffWorkStatusName.EXPIRED.value
                staff_task["owner_person_id"] = None
                state["events"].append({
                    "kind": ActivityEventName.CANCELLED.value,
                    "time": env.now,
                    "person_id": person["id"],
                    "activity_id": activity["id"],
                    "activity_code": activity["activity_code"],
                    "activity_kind": activity["kind"],
                    "request_id": staff_task.get("reception_request_id"),
                    "deadline_at": staff_task["reception_request_deadline_at"],
                    "from_status": from_status,
                    "to_status": ActivityStatusName.CANCELLED.value,
                    "from_stage": activity["stage"],
                    "to_stage": activity["stage"],
                    "from_wait_reason": activity.get("wait_reason", ""),
                    "to_wait_reason": activity.get("wait_reason", ""),
                    "reason_code": "reception_service_deadline",
                    "location_id": person["location_id"],
                })
                return

            offered_here = activity["activity_code"] in target.get("activities", [])
            if (activity["activity_code"] == ActivityName.PRE_SERVICE_MEAL_WAIT.value
                    and ActivityName.EAT.value in target.get("activities", [])):
                offered_here = True
            if not staff_task and not offered_here:
                record_activity_change(activity, status=ActivityStatusName.FAILED.value)
                activity["remaining_seconds"] = 0
                activity["resource_requested_at"] = None
                state["events"].append({
                    "kind": ActivityEventName.FAILED.value, "time": env.now, "person_id": person["id"],
                    "activity_id": activity["id"], "activity_code": activity["activity_code"],
                    "location_id": activity["target_location_id"],
                    "reason_code": ActivityFailureReason.OFFERING_UNAVAILABLE.value,
                })
                return

            meal_request = (meal_requests.get(str(activity["id"]))
                            if not staff_task and activity["activity_code"] == ActivityName.EAT.value else None)
            outage_at = state.get("restaurant_meal_service_unavailable_at")
            if (meal_request is None and not staff_task
                    and activity["activity_code"] == ActivityName.EAT.value
                    and person.get("role") == "guest"
                    and activity["target_location_id"] == "restaurant"
                    and outage_at is not None and env.now >= outage_at):
                record_activity_change(activity, status=ActivityStatusName.FAILED.value)
                activity["remaining_seconds"] = 0
                activity["resource_requested_at"] = None
                record_activity_change(activity, wait_reason="")
                state["events"].append({
                    "kind": ActivityEventName.FAILED.value, "time": env.now,
                    "person_id": person["id"], "activity_id": activity["id"],
                    "activity_code": activity["activity_code"],
                    "location_id": activity["target_location_id"],
                    "reason_code": ActivityFailureReason.MEAL_SERVICE_UNAVAILABLE.value,
                })
                return
            if meal_request is None and activity["id"] in meal_window_closes:
                if env.now >= meal_window_closes[activity["id"]]:
                    record_activity_change(activity, status=ActivityStatusName.FAILED.value)
                    activity["remaining_seconds"] = 0
                    activity["resource_requested_at"] = None
                    record_activity_change(activity, wait_reason="")
                    state["events"].append({
                        "kind": ActivityEventName.FAILED.value, "time": env.now,
                        "person_id": person["id"], "activity_id": activity["id"],
                        "activity_code": activity["activity_code"],
                        "location_id": activity["target_location_id"],
                        "reason_code": ActivityFailureReason.MEAL_WINDOW_CLOSED.value,
                    })
                    return

            resource = None if staff_task else resources.get(_resource_key(activity))
            if resource is not None:
                table_store = _resource_key(activity) in table_resource_keys
                if table_store:
                    activity["_restaurant_service_close_at"] = meal_window_closes.get(activity["id"])
                    activity["meal_occurrence_opening_at"] = meal_occurrence_opening_at(
                        activity, meal_windows,
                    )
                if (table_store and meal_request is not None
                        and meal_request.get("table_code") is not None):
                    table_token = restaurant_tables_by_code.get(meal_request["table_code"])
                    if table_token is None:
                        raise ValueError("An active meal request must retain its configured table")
                    table_cohort_code = meal_request.get("table_claim_code")
                elif table_store:
                    newly_queued_for_seat = False
                    if activity.get("resource_requested_at") is None:
                        activity["resource_requested_at"] = env.now
                        newly_queued_for_seat = (activity["wait_reason"]
                                                 != ActivityWaitReasonName.MEAL_PREPARATION.value)
                    people_ahead = len(restaurant_allocator.queue)
                    request = restaurant_allocator.request(activity)
                    if not request.triggered:
                        record_activity_change(activity, status=ActivityStatusName.WAITING_RESOURCE.value)
                        record_activity_change(activity, wait_reason=ActivityWaitReasonName.SEATING.value)
                        if newly_queued_for_seat:
                            activity["_seat_queue_observation"] = {"people_ahead": people_ahead}
                        patience_deadline = (activity["resource_requested_at"] + meal_seat_wait_seconds(
                            person["traits"]["patience"]))
                        close_at = meal_window_closes.get(activity["id"])
                        if close_at is None or patience_deadline < close_at:
                            remaining_wait = max(0, patience_deadline - env.now)
                            yield request | restaurant_allocator.patience_timeout(remaining_wait)
                            if not request.triggered and request in restaurant_allocator.queue:
                                restaurant_allocator.cancel(request)
                                request = None
                                requested_at = activity["resource_requested_at"]
                                record_activity_change(activity, status=ActivityStatusName.INTERRUPTED.value)
                                activity["interrupted_at"] = env.now
                                activity["resource_requested_at"] = None
                                record_activity_change(activity, wait_reason="")
                                activity["remaining_seconds"] = activity["duration_seconds"]
                                state["events"].append(_seat_wait_expired_event(
                                    person, activity, requested_at, patience_deadline, env.now))
                                return
                    if request is not None:
                        allocation = yield request
                        table_token = allocation["table"]
                        table_cohort_code = allocation["cohort_code"]
                else:
                    newly_queued_for_seat = False
                    if activity.get("resource_requested_at") is None:
                        activity["resource_requested_at"] = env.now
                        newly_queued_for_seat = (activity["activity_code"] == ActivityName.EAT.value
                                                 and activity.get("wait_reason")
                                                 != ActivityWaitReasonName.MEAL_PREPARATION.value)
                    people_ahead = len(resource.get_queue if table_store else resource.queue)
                    request = (resource.get(lambda item: item["seat_capacity"] >= 1)
                               if table_store else resource.request())
                    if not request.triggered:
                        record_activity_change(activity, status=ActivityStatusName.WAITING_RESOURCE.value)
                        if activity["activity_code"] == ActivityName.EAT.value:
                            record_activity_change(activity, wait_reason=ActivityWaitReasonName.SEATING.value)
                            if newly_queued_for_seat:
                                activity["_seat_queue_observation"] = {"people_ahead": people_ahead}
                            patience_deadline = (activity["resource_requested_at"] + meal_seat_wait_seconds(
                                person["traits"]["patience"]))
                            close_at = meal_window_closes.get(activity["id"])
                            if close_at is None or patience_deadline < close_at:
                                remaining_wait = max(0, patience_deadline - env.now)
                                if remaining_wait == 0:
                                    requested_at = activity["resource_requested_at"]
                                    request.cancel()
                                    request = None
                                    record_activity_change(activity, status=ActivityStatusName.INTERRUPTED.value)
                                    activity["interrupted_at"] = env.now
                                    activity["resource_requested_at"] = None
                                    record_activity_change(activity, wait_reason="")
                                    state["events"].append(_seat_wait_expired_event(
                                        person, activity, requested_at, patience_deadline, env.now))
                                    return
                                yield request | env.timeout(remaining_wait)
                                request_pending = (request in resource.get_queue if table_store
                                                  else request not in resource.users)
                                if request_pending and env.now == patience_deadline:
                                    # Let already-due same-time service completions release seats before
                                    # applying the lower-priority patience timeout.
                                    yield env.timeout(0)
                                request_pending = (request in resource.get_queue if table_store
                                                   else request not in resource.users)
                                if not request.triggered and request_pending:
                                    request.cancel()
                                    request = None
                                    requested_at = activity["resource_requested_at"]
                                    record_activity_change(activity, status=ActivityStatusName.INTERRUPTED.value)
                                    activity["interrupted_at"] = env.now
                                    activity["resource_requested_at"] = None
                                    record_activity_change(activity, wait_reason="")
                                    activity["remaining_seconds"] = activity["duration_seconds"]
                                    state["events"].append(_seat_wait_expired_event(
                                        person, activity, requested_at, patience_deadline, env.now))
                                    return
                    if request is not None:
                        yield request
                        if table_store:
                            table_token = request.value

            if (meal_request is None and not staff_task
                    and activity["activity_code"] == ActivityName.EAT.value):
                if env.now >= meal_window_closes[activity["id"]]:
                    record_activity_change(activity, status=ActivityStatusName.FAILED.value)
                    activity["remaining_seconds"] = 0
                    activity["resource_requested_at"] = None
                    record_activity_change(activity, wait_reason="")
                    state["events"].append({
                        "kind": ActivityEventName.FAILED.value, "time": env.now,
                        "person_id": person["id"], "activity_id": activity["id"],
                        "activity_code": activity["activity_code"],
                        "location_id": activity["target_location_id"],
                        "reason_code": ActivityFailureReason.MEAL_WINDOW_CLOSED.value,
                    })
                    return
                service_window = activity.get("service_window_code")
                if service_window not in {item.value for item in MealWindowName}:
                    raise ValueError("an eating activity must retain its selected meal service window")
                queue_entered_at = activity.get("resource_requested_at")
                activity["resource_requested_at"] = env.now
                record_activity_change(activity, status=ActivityStatusName.WAITING_RESOURCE.value)
                record_activity_change(activity, wait_reason=ActivityWaitReasonName.MEAL_PREPARATION.value)
                activity["remaining_seconds"] = activity["duration_seconds"]
                order_event = {
                    "kind": MealServiceEventName.ORDER_PLACED.value,
                    "time": env.now, "person_id": person["id"],
                    "activity_id": activity["id"], "service_window": service_window,
                    "service_location_code": activity["target_location_id"],
                    "seat_claimed_at": env.now, "queue_entered_at": queue_entered_at,
                    "location_id": activity["target_location_id"],
                }
                if table_store:
                    if table_token is None:
                        raise ValueError("A restaurant order must claim a table before it is placed")
                    order_event["table_code"] = table_token["code"]
                    order_event["cohort_code"] = table_cohort_code
                state["events"].append(order_event)
                meal_request = {
                    "activity_id": str(activity["id"]),
                    "person_id": person["id"],
                    "status": MealRequestStatusName.PENDING.value,
                    "service_window": service_window,
                    "service_location_code": activity["target_location_id"],
                    "seat_claimed_at": env.now,
                }
                if table_store:
                    meal_request["table_code"] = table_token["code"]
                    meal_request["table_claim_code"] = table_cohort_code
                meal_requests[str(activity["id"])] = meal_request
                state.setdefault("meal_requests", []).append(meal_request)
                ready_event = env.event()
                meal_ready_events[str(activity["id"])] = ready_event

            if meal_request is not None and meal_request["status"] != MealRequestStatusName.READY.value:
                record_activity_change(activity, status=ActivityStatusName.WAITING_RESOURCE.value)
                record_activity_change(activity, wait_reason=ActivityWaitReasonName.MEAL_PREPARATION.value)
                activity["remaining_seconds"] = (activity.get("remaining_seconds")
                                                  or activity["duration_seconds"])
                ready_event = meal_ready_events.get(str(activity["id"]))
                if ready_event is None:
                    raise ValueError("A seated meal waiting for preparation requires a ready event")
                yield ready_event
                meal_request["status"] = MealRequestStatusName.READY.value

            record_activity_change(activity, status=ActivityStatusName.RUNNING.value)
            record_activity_change(activity, wait_reason="")
            if (staff_task
                    and staff_task["template_code"] == StaffWorkName.KITCHEN_PREPARATION.value
                    and staff_task.get("meal_service_location_id") is not None):
                task_preparations = [item for item in meal_preparations
                                     if item["task_id"] == staff_task["id"]
                                     and item["status"] in (MealPreparationStatusName.PREPARING.value,
                                                             MealPreparationStatusName.PAUSED.value)]
                unassigned_preparations = [item for item in task_preparations
                                           if item.get("cook_person_id") is None]
                task_orders = [item for item in meal_requests.values()
                               if item.get("service_location_code") == staff_task["meal_service_location_id"]
                               and (staff_task.get("meal_service_window") is None
                                    or (item.get("service_window") == staff_task.get("meal_service_window")
                                        and item.get("occurrence_open_at")
                                        == staff_task.get("meal_window_open_at")
                                        and item.get("occurrence_close_at")
                                        == staff_task.get("meal_window_close_at")))
                               and item["status"] == MealRequestStatusName.PENDING.value]
                should_start = (bool(unassigned_preparations)
                                or any(item["status"] == MealPreparationStatusName.PAUSED.value
                                       for item in task_preparations)
                                or (not task_preparations and bool(task_orders)))
                if should_start:
                    state["events"].append({
                        "kind": MealServiceEventName.PREPARATION_STARTED.value, "time": env.now,
                        "person_id": person["id"], "task_id": staff_task["id"],
                        "task_code": staff_task["template_code"],
                        "activity_id": activity["id"],
                        "location_id": activity["target_location_id"],
                        "causal_event_sequence": staff_task.get("causal_event_sequence"),
                    })
                if task_preparations or task_orders:
                    yield env.event()
                    return
            if (staff_task
                    and staff_task["template_code"] == StaffWorkName.RECEPTION_SERVICE.value):
                if staff_task.get("reception_request_status") == ReceptionServiceRequestStatusName.QUEUED.value:
                    state["events"].append({
                        "kind": ReceptionServiceEventName.SERVICE_STARTED.value,
                        "time": env.now, "person_id": person["id"],
                        "task_id": staff_task["id"],
                        "request_id": staff_task.get("reception_request_id"),
                        "activity_id": activity["id"],
                        "location_id": activity["target_location_id"],
                    })
            remaining = activity.get("remaining_seconds")
            if (not staff_task
                    and activity["activity_code"] == ActivityName.PRE_SERVICE_MEAL_WAIT.value):
                opening_at = meal_occurrence_opening_at(activity, meal_windows)
                if opening_at is None:
                    raise ValueError("A pre-service meal wait must retain its scheduled opening")
                duration = max(0, opening_at - env.now)
            else:
                duration = (remaining if remaining is not None
                            and (remaining > 0 or process_current_deadlines)
                            else activity["duration_seconds"])
            activity["remaining_seconds"] = duration
            activity["_stage_started_at"] = env.now
            activity["_stage_due_at"] = env.now + duration
            yield env.timeout(duration)
            record_activity_change(activity, status=ActivityStatusName.COMPLETE.value)
            activity["remaining_seconds"] = 0
            activity["completed_at"] = env.now
            activity["resource_requested_at"] = None
            record_activity_change(activity, wait_reason="")
            if meal_request is not None:
                meal_request["activity_status"] = ActivityStatusName.COMPLETE.value
            queue_person_location(person, activity["target_location_id"], activity)
            completed_activities.append(activity)
            if table_store and table_token is not None:
                if meal_request is None:
                    raise ValueError("A table can only be released after creating its meal request")
                if not str(meal_request["table_claim_code"]).startswith("party-plan-"):
                    restaurant_allocator.release(meal_request["table_claim_code"], [table_token["code"]])
                    state["events"].append({
                        "kind": MealServiceEventName.TABLE_RELEASED.value,
                        "time": env.now, "person_id": person["id"],
                        "activity_id": activity["id"], "table_code": table_token["code"],
                        "cohort_code": meal_request["table_claim_code"],
                        "location_id": activity["target_location_id"],
                    })
                table_token = None
            if staff_task:
                staff_task["status"] = StaffWorkStatusName.COMPLETE.value
                staff_task["owner_person_id"] = None
                staff_task["completed_at"] = env.now
                staff_task["review_at"] = None
                staff_task["review_decision_id"] = None
                completion_event = {
                    "kind": StaffWorkEventName.COMPLETED.value, "time": env.now,
                    "person_id": person["id"], "activity_id": activity["id"],
                    "task_id": staff_task["id"], "task_code": staff_task["template_code"],
                    "outcome": work_definition.completion_outcome,
                    "location_id": activity["target_location_id"],
                }
                if staff_task.get("communication_intent") is not None:
                    completion_event["communication_intent"] = staff_task["communication_intent"]
                state["events"].append(completion_event)
                if staff_task["template_code"] == StaffWorkName.RECEPTION_SERVICE.value:
                    state["events"].append({
                        "kind": ReceptionServiceEventName.SERVICE_COMPLETED.value,
                        "time": env.now, "person_id": person["id"],
                        "task_id": staff_task["id"],
                        "request_id": staff_task.get("reception_request_id"),
                        "activity_id": activity["id"],
                        "location_id": activity["target_location_id"],
                    })
            else:
                state["events"].append({"kind": ActivityEventName.COMPLETED.value, "time": env.now,
                                        "person_id": person["id"], "activity_id": activity["id"],
                                        "activity_code": activity["activity_code"],
                                        "location_id": activity["target_location_id"]})
                if (table_store and meal_request is not None
                        and str(meal_request.get("table_claim_code", "")).startswith("party-plan-")):
                    cohort_code = meal_request["table_claim_code"]
                    cohort_requests = [item for item in meal_requests.values()
                                       if item.get("table_claim_code") == cohort_code]
                    completed_ids = {str(item["id"]) for item in active
                                     if item["status"] == ActivityStatusName.COMPLETE.value}
                    fully_terminal = all(
                        item.get("activity_status") == ActivityStatusName.COMPLETE.value
                        or str(item.get("activity_id")) in completed_ids
                        for item in cohort_requests
                    )
                    if cohort_requests and fully_terminal and cohort_code not in released_party_cohorts:
                        table_codes = sorted(restaurant_allocator.allocated.get(cohort_code, set()))
                        restaurant_allocator.release(cohort_code, table_codes)
                        released_party_cohorts.add(cohort_code)
                        state["events"].append({
                            "kind": MealServiceEventName.TABLE_ALLOCATION_RELEASED.value,
                            "time": env.now, "cohort_code": cohort_code,
                            "table_codes": table_codes,
                            "actor_ids": sorted(item.get("person_id") for item in cohort_requests
                                                 if item.get("person_id")),
                            "location_id": activity["target_location_id"],
                        })
        except simpy.Interrupt as interrupted:
            activity["resource_requested_at"] = None
            record_activity_change(activity, wait_reason="")
            if interrupted.cause == ActivityFailureReason.MEAL_WINDOW_CLOSED.value:
                record_activity_change(activity, status=ActivityStatusName.FAILED.value)
                activity["remaining_seconds"] = 0
                state["events"].append({
                    "kind": ActivityEventName.FAILED.value, "time": env.now,
                    "person_id": person["id"], "activity_id": activity["id"],
                    "activity_code": activity["activity_code"],
                    "location_id": person["location_id"],
                    "reason_code": ActivityFailureReason.MEAL_WINDOW_CLOSED.value,
                })
            elif activity["status"] == ActivityStatusName.WAITING_RESOURCE.value:
                activity["remaining_seconds"] = activity["duration_seconds"]
                record_activity_change(activity, status=ActivityStatusName.INTERRUPTED.value)
                activity["interrupted_at"] = env.now
                state["events"].append({"kind": ActivityEventName.INTERRUPTED.value, "time": env.now,
                                        "person_id": person["id"], "activity_id": activity["id"],
                                        "reason": str(interrupted.cause)})
            else:
                due_at = activity.get("_stage_due_at", env.now)
                activity["remaining_seconds"] = max(0, due_at - env.now)
                record_activity_change(activity, status=ActivityStatusName.INTERRUPTED.value)
                activity["interrupted_at"] = env.now
                state["events"].append({"kind": ActivityEventName.INTERRUPTED.value, "time": env.now,
                                        "person_id": person["id"], "activity_id": activity["id"],
                                        "reason": str(interrupted.cause)})
            if staff_task:
                staff_task["status"] = StaffWorkStatusName.PAUSED.value
                staff_task["review_at"] = None
                staff_task["review_decision_id"] = None
                state["events"].append({"kind": StaffWorkEventName.PAUSED.value, "time": env.now,
                                        "person_id": person["id"], "activity_id": activity["id"],
                                        "task_id": staff_task["id"],
                                        "task_code": staff_task["template_code"],
                                        "reason": str(interrupted.cause),
                                        "location_id": person["location_id"]})
        finally:
            if table_store:
                if (request is not None and not request.triggered
                        and request in restaurant_allocator.queue):
                    restaurant_allocator.cancel(request)
                if table_token is not None and meal_request is None:
                    restaurant_allocator.release(table_cohort_code, [table_token["code"]])
                    table_token = None
            elif request is not None:
                if request.triggered:
                    resources[_resource_key(activity)].release(request)
                elif request in resources[_resource_key(activity)].queue:
                    request.cancel()

    active_resource_requests = [
        activity for activity in active
        if activity["stage"] == ActivityStageName.SERVICE.value
        and activity.get("staff_task_id") is None
        and _resource_key(activity) is not None
        and _resource_key(activity) in resources
    ]
    active_resource_request_ids = {activity["id"] for activity in active_resource_requests}
    active_resource_requests.sort(key=lambda item: (
        str(item["id"]) not in meal_requests,
        item.get("resource_requested_at") is None,
        item.get("resource_requested_at") if item.get("resource_requested_at") is not None else now,
        item["created_sequence"], item["id"],
    ))
    other_active = sorted((item for item in active if item["id"] not in active_resource_request_ids),
                          key=lambda item: (item["created_sequence"], item["id"]))
    for activity in (*active_resource_requests, *other_active):
        processes[activity["person_id"]] = env.process(work(activity))

    active_preparations = [item for item in meal_preparations
                           if item["status"] == MealPreparationStatusName.PREPARING.value]
    for preparation in sorted(active_preparations, key=lambda item: (
            (item["due_at"] if item.get("due_at") is not None
             else now + item.get("remaining_seconds", 0)),
            item.get("sequence", 0), item["id"])):
        def prepare_order(item=preparation):
            remaining = item.get("remaining_seconds")
            if remaining is None:
                remaining = max(0, item["due_at"] - now)
            item["remaining_seconds"] = remaining
            if item.get("due_at") is None:
                item["due_at"] = now + remaining
            yield env.timeout(remaining)

        env.process(prepare_order())

    for interrupt in sorted(state.get("interruptions", []), key=lambda item: (item["time"], item["sequence"])):
        def interrupt_at(item=interrupt):
            yield env.timeout(max(0, item["time"] - now))
            process = processes.get(item["person_id"])
            if process is not None and process.is_alive:
                process.interrupt(item["reason"])
        env.process(interrupt_at())

    close_groups = defaultdict(list)
    active_by_id = {item["id"]: item for item in active}
    for activity_id, close_at in meal_window_closes.items():
        if close_at > now or (process_current_deadlines and close_at == now):
            activity = active_by_id[activity_id]
            close_groups[(close_at, activity["service_window_code"])].append(activity_id)

    for (close_at, service_window), activity_ids in sorted(close_groups.items()):
        def close_meal_window(due=close_at, window=service_window, ids=tuple(sorted(activity_ids))):
            yield env.timeout(due - now)
            waiting_people = [people[active_by_id[activity_id]["person_id"]]["id"]
                              for activity_id in ids
                              if str(activity_id) not in meal_requests]
            if not waiting_people:
                return
            state["events"].append({
                "kind": MealServiceEventName.WINDOW_CLOSED.value, "time": env.now,
                "actor_ids": sorted(waiting_people), "service_window": window,
            })
            for activity_id in ids:
                if str(activity_id) in meal_requests:
                    continue
                process = processes.get(people[active_by_id[activity_id]["person_id"]]["id"])
                if process is not None and process.is_alive:
                    process.interrupt(ActivityFailureReason.MEAL_WINDOW_CLOSED.value)
        env.process(close_meal_window())

    def settle_due_preparations(at):
        due = sorted(
            (item for item in meal_preparations
             if item["status"] == MealPreparationStatusName.PREPARING.value
             and item.get("due_at") is not None and item["due_at"] <= at),
            key=lambda item: (item.get("sequence", 0), item["id"]),
        )
        for item in due:
            task = work_tasks.get(item["task_id"])
            cook = people.get(item.get("cook_person_id")) if item.get("cook_person_id") else None
            activity = next((candidate for candidate in active
                             if candidate.get("staff_task_id") == item["task_id"]
                             and candidate.get("person_id") == item.get("cook_person_id")
                             and candidate.get("status") == ActivityStatusName.RUNNING.value
                             and candidate.get("stage") == ActivityStageName.SERVICE.value
                             and task is not None
                             and candidate.get("target_location_id") == task.get("target_location_id")), None)
            attended = bool(
                cook is not None and task is not None
                and cook.get("location_id") == task.get("target_location_id")
                and task.get("owner_person_id") == cook["id"]
                and task.get("status") == StaffWorkStatusName.CLAIMED.value
                and activity is not None and item.get("slot_number") is not None
            )
            kind = (MealServiceEventName.ORDER_READY.value if attended
                    else MealServiceEventName.PREPARATION_BURNT.value)
            item["status"] = (MealPreparationStatusName.COMPLETE.value if attended
                              else MealPreparationStatusName.FAILED.value)
            item["remaining_seconds"] = 0
            item["completed_at"] = at if attended else None
            meal_request = meal_requests.get(str(item["activity_id"]))
            if attended:
                if meal_request is None:
                    raise ValueError("A meal preparation must identify its durable meal request")
                meal_request["status"] = MealRequestStatusName.READY.value
                ready_event = meal_ready_events.get(str(item["activity_id"]))
                if ready_event is not None and not ready_event.triggered:
                    ready_event.succeed()
            elif meal_request is not None:
                meal_request["status"] = MealRequestStatusName.PENDING.value
            state["events"].append({
                "kind": kind, "time": at,
                "preparation_id": item["id"], "task_id": item["task_id"],
                "request_id": item.get("request_id"), "scheduled_due_at": item.get("due_at"),
                "activity_id": item["activity_id"], "person_id": item["person_id"],
                "location_id": item["location_id"],
                "cook_person_id": item.get("cook_person_id"),
                "slot_number": item.get("slot_number"),
                "causal_event_sequence": item.get("causal_event_sequence"),
            })

    first_boundary = True
    while True:
        now = state["simulation_time"]
        process_current_deadlines = state.get("observation_boundary_pending_at") == now
        housekeeping_resumes_from_exclusive_pause = (
            process_current_deadlines and now - (now % SECONDS_PER_DAY) + 6 * 60 * 60 == now
        )
        state["observation_boundary_pending_at"] = None
        if first_boundary:
            first_boundary = False
        else:
            # The retained restaurant allocator writes to the list supplied
            # when it was created. Preserve that shared list identity across
            # boundaries while clearing the previous boundary's events.
            state["events"].clear()
            state[PHYSICAL_EXPOSURE_RECIPIENTS_KEY] = []
            state.pop("no_future_work", None)
            completed_activities.clear()
        phase_start = exposure_phase_start()
        while env.peek() == now:
            env.step()
        finalize_arrival_exposures(now, phase_start)
        settle_due_preparations(now)

        scenario_event_kinds = {item.value for item in ScenarioEventName}
        scenario_event_kinds.add(HousekeepingDemandEventName.GENERATION_DUE.value)
        scenario_event_at_current_time = any(
            event["kind"] in scenario_event_kinds and event["time"] == now for event in state["events"]
        )

        if not scenario_event_at_current_time:
            _record_seat_queue_observations(state, active, now)

        if (not scenario_event_at_current_time
                and any(event["kind"] in (ReceptionServiceEventName.REQUEST_ARRIVED.value,
                                  ReceptionServiceEventName.SERVICE_STARTED.value,
                                  ReceptionServiceEventName.SERVICE_COMPLETED.value,
                                  RoomVisitEventName.ARRIVED.value,
                                  MealServiceEventName.ORDER_PLACED.value,
                                  MealServiceEventName.PREPARATION_STARTED.value,
                                  MealServiceEventName.ORDER_READY.value,
                                  MealServiceEventName.SEAT_QUEUE_JOINED.value,
                                  MealServiceEventName.SEAT_WAIT_EXPIRED.value) and event["time"] == now
                        for event in state["events"])):
            for activity in active:
                if activity["status"] == ActivityStatusName.RUNNING.value:
                    activity["remaining_seconds"] = max(0, activity.get("_stage_due_at", now) - now)
            _retain_future_interruptions(state, now)
            yield state
            continue

        if (not scenario_event_at_current_time
                and any(event["kind"] == ActivityEventName.FAILED.value and event["time"] == now
                        for event in state["events"])):
            for activity in active:
                if activity["status"] == ActivityStatusName.RUNNING.value:
                    activity["remaining_seconds"] = max(0, activity.get("_stage_due_at", now) - now)
            _retain_future_interruptions(state, now)
            yield state
            continue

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
            if (task["status"] == StaffWorkStatusName.SCHEDULED.value
                    and (task["available_at"] > now
                         or (process_current_deadlines and task["available_at"] == now))):
                task_deadlines.append(task["available_at"])
            elif (task["status"] == StaffWorkStatusName.AVAILABLE.value
                  and task["owner_person_id"] is None
                  and (task["expires_at"] > now
                       or (process_current_deadlines and task["expires_at"] == now))):
                task_deadlines.append(task["expires_at"])
            elif (task["status"] == StaffWorkStatusName.OFFERED.value
                  and task.get("offer_expires_at") is not None
                  and (task["offer_expires_at"] > now
                       or (process_current_deadlines and task["offer_expires_at"] == now))):
                task_deadlines.append(task["offer_expires_at"])
            if task["status"] == StaffWorkStatusName.PAUSED.value and task.get("review_at", None) is not None:
                if task["review_at"] > now or (process_current_deadlines and task["review_at"] == now):
                    task_deadlines.append(task["review_at"])
            if task["status"] == StaffWorkStatusName.AVAILABLE.value:
                task_deadlines.extend(response["deferred_until"] for response in task.get("responses", [])
                                      if response["deferred_until"] > now
                                      or (process_current_deadlines and response["deferred_until"] == now))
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
                elif (process_current_deadlines
                      and (person["id"], need) in {
                          (item["person_id"], item["pressure"])
                          for item in state.get("observation_deferred_thresholds", [])
                      }):
                    threshold_deadlines.append((now, person["id"], need))
            for pressure, deferral in person.get("pressure_deferrals", {}).items():
                review_at = deferral.get("review_at")
                if (review_at is not None and (review_at > now
                                               or (process_current_deadlines and review_at == now))):
                    pressure_deferral_deadlines.append((review_at, person["id"], pressure,
                                                        deferral.get("causal_decision_id")))
        earliest_threshold = min((item[0] for item in threshold_deadlines), default=float("inf"))
        earliest_deferral = min((item[0] for item in pressure_deferral_deadlines), default=float("inf"))
        earliest_task_time = min(task_deadlines, default=float("inf"))
        category_offer_deadlines = [offer["expires_at"] for offer in state.get("staff_work_offers", [])
                                    if offer["status"] == StaffWorkOfferStatusName.PENDING.value
                                    and (offer["expires_at"] > now
                                         or (process_current_deadlines and offer["expires_at"] == now))]
        earliest_category_offer = min(category_offer_deadlines, default=float("inf"))
        room_offer_deadlines = [
            offer["expires_at"] for offer in state.get("staff_room_offers", [])
            if offer["status"] == "pending"
            and (offer["expires_at"] > now
                 or (process_current_deadlines and offer["expires_at"] == now))
        ]
        earliest_room_offer = min(room_offer_deadlines, default=float("inf"))
        coallocation_deadlines = [
            item["response_deadline_at"] for item in state.get("staff_room_coallocation_recipients", [])
            if item["status"] == "delivered"
            and (item["response_deadline_at"] > now
                 or (process_current_deadlines and item["response_deadline_at"] == now))
        ]
        earliest_coallocation = min(coallocation_deadlines, default=float("inf"))
        time_share_response_deadlines = [
            item["response_deadline_at"] for item in state.get("staff_room_time_share_consents", [])
            if item["status"] == "delivered" and item.get("response_deadline_at") is not None
            and (item["response_deadline_at"] > now
                 or (process_current_deadlines and item["response_deadline_at"] == now))
        ]
        earliest_time_share_response = min(time_share_response_deadlines, default=float("inf"))
        time_share_interval_deadlines = [
            item["interval_end_at"] for item in state.get("staff_room_time_share_requests", [])
            if item["status"] in ("pending_holder", "pending_requester", "approved")
            and (item["interval_end_at"] > now
                 or (process_current_deadlines and item["interval_end_at"] == now))
        ]
        earliest_time_share_interval = min(time_share_interval_deadlines, default=float("inf"))
        visit_deadlines = [(request["deadline_at"], request) for request in room_visits
                           if request["status"] == "pending" and request["deadline_at"] >= now]
        earliest_visit_time = min((item[0] for item in visit_deadlines), default=float("inf"))
        reception_deadlines = [max(now, item["deadline_at"]) for item in reception_requests
                               if item["status"] == ReceptionServiceRequestStatusName.QUEUED.value
                               ]
        earliest_reception_deadline = min(reception_deadlines, default=float("inf"))
        housekeeping_due = now - (now % SECONDS_PER_DAY) + 6 * 60 * 60
        if housekeeping_due < now or (housekeeping_due == now and not housekeeping_resumes_from_exclusive_pause):
            housekeeping_due += SECONDS_PER_DAY
        next_time = min(physical_next_time, earliest_threshold, earliest_deferral,
                        earliest_task_time, earliest_category_offer, earliest_room_offer,
                        earliest_coallocation, earliest_time_share_response,
                        earliest_time_share_interval, earliest_visit_time,
                        earliest_reception_deadline, housekeeping_due)
        staff_transitions = _staff_schedule_transitions(
            state["people"], now, staff_break_windows, include_current=process_current_deadlines,
        )
        earliest_staff_transition = min((item[0] for item in staff_transitions), default=float("inf"))
        next_time = min(next_time, earliest_staff_transition)
        if scenario_event_at_current_time:
            # Run same-time pressure, task, threshold, and schedule finalization with the injected event.
            next_time = now
        capped_at_observation_end = observation_end is not None and (
            next_time == float("inf") or observation_end <= next_time
        )
        if capped_at_observation_end:
            next_time = observation_end
        if next_time == float("inf"):
            state["no_future_work"] = True
            yield state
            return
        phase_start = exposure_phase_start()
        while (env.peek() < next_time if capped_at_observation_end else env.peek() <= next_time):
            env.step()
        finalize_arrival_exposures(next_time, phase_start)
        if not capped_at_observation_end and next_time == housekeeping_due:
            state["events"].append({"kind": HousekeepingDemandEventName.GENERATION_DUE.value,
                                    "time": next_time})
        if not capped_at_observation_end:
            _record_seat_queue_observations(state, active, next_time)
        for request in (() if capped_at_observation_end else reception_requests):
            if (request["status"] == ReceptionServiceRequestStatusName.QUEUED.value
                    and request["deadline_at"] <= next_time
                    and not any(event["kind"] == ReceptionServiceEventName.SERVICE_STARTED.value
                                and event.get("request_id") == request["id"]
                                and event["time"] == next_time for event in state["events"])
                    and not any(event["kind"] == ReceptionServiceEventName.SERVICE_COMPLETED.value
                                and event.get("request_id") == request["id"]
                                and event["time"] == next_time for event in state["events"])):
                state["events"].append({
                    "kind": ReceptionServiceEventName.REQUEST_TIMED_OUT.value,
                    "time": next_time, "person_id": request["requester_id"],
                    "request_id": request["id"], "task_id": request["task_id"],
                    "reason_code": "patience_deadline_reached",
                    "location_id": "reception",
                })
        elapsed = next_time - now
        state["simulation_time"] = next_time
        for person in state["people"]:
            for need, rate in interval_rates[person["id"]].items():
                person["needs"][need] = integrate_pressure(person["needs"].get(need, 0), rate, elapsed)
        for preparation in meal_preparations:
            if preparation["status"] == MealPreparationStatusName.PREPARING.value:
                preparation["remaining_seconds"] = max(0, preparation["remaining_seconds"] - elapsed)

        if capped_at_observation_end:
            for activity in active:
                if activity["status"] == ActivityStatusName.RUNNING.value:
                    activity["remaining_seconds"] = max(
                        0, activity.get("_stage_due_at", observation_end) - observation_end,
                    )
            _retain_future_interruptions(state, observation_end)
            deferred_thresholds = [
                {"person_id": person_id, "pressure": pressure}
                for due_at, person_id, pressure in threshold_deadlines
                if due_at == observation_end
            ]
            state["events"].append({
                "kind": "observation_window_ended", "time": observation_end,
                "interval_start_seconds": state.get("observation_interval_start_seconds", now),
                "interval_end_seconds": observation_end,
                "deferred_thresholds": deferred_thresholds,
            })
            state["observation_window_ended"] = True
            yield state
            return

        for activity in completed_activities:
            person = people[activity["person_id"]]
            if activity.get("kind") == ActivityKindName.RECEPTION_INQUIRY.value:
                continue
            if activity.get("staff_task_id") is not None:
                continue
            for need, effect in ACTIVITY_EFFECTS.get(activity["activity_code"], {}).items():
                person["needs"][need] = clamp_pressure(person["needs"].get(need, 0) + effect)
            intention_code = person.get("intention")
            if intention_code:
                if intention_completion_handler is not None:
                    if intention_completion_handler(intention_code, person, activity):
                        person["intention"] = None
                        state["events"].append({
                            "kind": "intention_completed", "time": next_time,
                            "person_id": person["id"], "activity_id": activity["id"],
                            "intention": intention_code,
                            "completion_reason": "domain_completion_policy",
                        })
                    continue
                definition = INTENTION_DEFINITIONS.get(intention_code)
                if definition is None:
                    raise ValueError(f"Person {person['id']} has undeclared intention {intention_code!r}")
                if definition.pressure is None:
                    person["intention"] = None
                    state["events"].append({
                        "kind": "intention_completed", "time": next_time,
                        "person_id": person["id"], "activity_id": activity["id"],
                        "intention": intention_code, "completion_reason": "action_completed",
                    })
                    continue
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
        for offer in sorted(state.get("staff_work_offers", []), key=lambda item: item["id"]):
            if (offer["status"] == StaffWorkOfferStatusName.PENDING.value
                    and offer["expires_at"] == next_time):
                offer["status"] = StaffWorkOfferStatusName.EXPIRED.value
                state["events"].append({
                    "kind": StaffWorkEventName.CATEGORY_OFFER_EXPIRED.value, "time": next_time,
                    "category_offer_id": offer["id"], "task_code": offer["template_code"],
                    "offered_by_person_id": offer["offered_by_person_id"],
                    "offered_to_person_id": offer["offered_to_person_id"],
                    "actor_ids": sorted({offer["offered_by_person_id"], offer["offered_to_person_id"]}),
                    "causal_event_sequence": offer.get("causal_event_sequence"),
                    "causal_decision_id": offer.get("causal_decision_id"),
                })
        if not capped_at_observation_end:
            for recipient in state.get("staff_room_coallocation_recipients", []):
                if (recipient["status"] == "delivered"
                        and recipient["response_deadline_at"] == next_time):
                    recipient["status"] = "expired"
                    state["events"].append({
                        "kind": "staff_room_coallocation_expired", "time": next_time,
                        "recipient_id": recipient["id"], "request_id": recipient["request_id"],
                        "holder_id": recipient["holder_id"], "_skip_persist": True,
                    })
            for consent in state.get("staff_room_time_share_consents", []):
                if (consent["status"] == "delivered"
                        and consent["response_deadline_at"] == next_time):
                    consent["status"] = "expired"
                    for request in state.get("staff_room_time_share_requests", []):
                        if request["request_id"] == consent["request_id"]:
                            request["status"] = "expired"
                    state["events"].append({
                        "kind": "staff_room_time_share_consent_expired", "time": next_time,
                        "consent_id": consent["id"], "request_id": consent["request_id"],
                        "person_id": consent["person_id"], "role": consent["role"],
                        "_skip_persist": True,
                    })
            for request in state.get("staff_room_time_share_requests", []):
                if (request["status"] in ("pending_holder", "pending_requester", "approved")
                        and request["interval_end_at"] == next_time):
                    request["status"] = "expired"
                    state["events"].append({
                        "kind": "staff_room_time_share_interval_expired", "time": next_time,
                        "request_id": request["request_id"], "_skip_persist": True,
                    })
            for offer in sorted(state.get("staff_room_offers", []), key=lambda item: item["id"]):
                if offer["status"] == "pending" and offer["expires_at"] == next_time:
                    offer["status"] = "expired"
                    state["events"].append({
                        "kind": StaffAccommodationEventName.ROOM_EXPIRED.value,
                        "time": next_time,
                        "causal_event_sequence": offer["causal_event_sequence"],
                        "actor_ids": [],
                    })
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
                            if person.get("role") == "staff"
                            and person.get("job_code") in {job.value for job in definition.eligible_jobs}]
                on_shift = {person["id"] for person in state["people"]
                            if person["id"] in eligible and _staff_is_on_shift(
                                person, next_time, staff_break_windows,
                            )}
                supervisors = [person["supervisor_id"] for person in state["people"]
                               if person["id"] in on_shift and person.get("supervisor_id") in people
                               and _staff_is_on_shift(people[person["supervisor_id"]], next_time,
                                                      staff_break_windows)]
                state["events"].append({"kind": StaffWorkEventName.AVAILABLE.value, "time": next_time,
                                        "task_id": task["id"], "task_code": task["template_code"],
                                        "actor_ids": sorted(set(eligible) | set(supervisors)),
                                        "location_id": task["target_location_id"]})

        for activity in active:
            if activity["status"] == ActivityStatusName.RUNNING.value:
                activity["remaining_seconds"] = max(0, activity.get("_stage_due_at", next_time) - next_time)
        finish_phase_start = exposure_phase_start()
        while env.peek() == next_time:
            env.step()
        finalize_arrival_exposures(next_time, finish_phase_start)
        settle_due_preparations(next_time)
        while env.peek() == next_time:
            env.step()
        _retain_future_interruptions(state, next_time)
        yield state
        continue


class EngineRuntime:
    """Single-owner in-memory SimPy environment for one Run projection."""

    def __init__(self, snapshot, *, intention_completion_handler=None):
        from threading import Lock

        self._runtime_state = {}
        self._stream = _engine_boundary_stream(
            snapshot,
            intention_completion_handler=intention_completion_handler,
            runtime_state=self._runtime_state,
        )
        self._advance_lock = Lock()
        self.state = None
        self.closed = False

    @property
    def environment(self):
        return self._runtime_state.get("environment")

    def advance_one_boundary(self):
        if self.closed:
            raise RuntimeError("Run runtime is closed")
        if not self._advance_lock.acquire(blocking=False):
            raise RuntimeError("Run runtime cannot advance concurrently")
        try:
            boundary_state = next(self._stream)
            # Keep process-stage deadlines in the stream's private state across
            # boundaries. A clean snapshot is returned to persistence and callers.
            self.state = deepcopy(boundary_state)
            for activity in self.state.get("activities", []):
                activity.pop("_stage_started_at", None)
                activity.pop("_stage_due_at", None)
        except StopIteration as error:
            self.closed = True
            raise RuntimeError("Run runtime has no further boundaries") from error
        finally:
            self._advance_lock.release()
        if self.state.get("no_future_work") or self.state.get("observation_window_ended"):
            self.closed = True
        return self.state

    def discard(self):
        self.closed = True
        self._stream.close()


def advance_to_next_boundary(snapshot, *, intention_completion_handler=None):
    """Compatibility wrapper for callers that need a one-shot boundary."""
    runtime = EngineRuntime(snapshot, intention_completion_handler=intention_completion_handler)
    try:
        return runtime.advance_one_boundary()
    finally:
        runtime.discard()

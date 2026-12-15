"""Seeded, no-Jev hotel prehistory simulation ending at 18:00 on day one."""

from copy import deepcopy
from enum import StrEnum
from hashlib import sha256
import math
import random

import simpy

from world.codex import (ACTIVITY_DEFINITIONS, INTENTION_DEFINITIONS, PRESSURE_DEFINITIONS,
                         ActivityName,
                         SETTING_DEFINITIONS, IntentionName, PersonState, PressureName, SettingName,
                         DEFAULT_MEAL_PREPARATION_SECONDS, DEFAULT_MEAL_SLOT_CAPACITY,
                         MealServiceEventName, StaffJobName, StaffProfile, StaffScheduleEventName, StaffScheduleName, StaffSupervisor,
                         STAFF_JOB_DEFINITIONS, STAFF_SCHEDULE_DEFINITIONS, STAFF_SHIFT_DEFINITIONS,
                         staff_duty_context)
from world.meal_capacity import normalize_meal_preparation_seconds, normalize_meal_slot_capacity
from world.pressures import clamp_pressure, integrate_pressure, seconds_to_threshold
from world.rules import build_options
from world.scenario_contract import (BOOTSTRAP_MEAL_WINDOWS, BOOTSTRAP_START, LIVE_START, SECONDS_PER_DAY,
                                    STORM_START, STORM_START_EVENT_KEY)


DAY_SECONDS = SECONDS_PER_DAY
OUTSIDE = "offsite"
SLEEP_FATIGUE_EFFECT_PER_HOUR = ACTIVITY_DEFINITIONS[ActivityName.SLEEP].ongoing_effects_per_hour[
    PressureName.FATIGUE]


class BootstrapOpportunityName(StrEnum):
    DAY_OUTING = "day_outing"
    PRE_SHIFT_MEAL = "pre_shift_meal"
    OFFSITE_MEAL = "offsite_meal"
    SKIP_OFFSITE_MEAL = "skip_offsite_meal"


class BootstrapMealWindowName(StrEnum):
    PRE_SHIFT = "pre_shift"


class BootstrapMealEventName(StrEnum):
    REQUESTED = "bootstrap_meal_requested"


class BootstrapChoiceBasisName(StrEnum):
    PRE_SHIFT_HUNGER = "seeded_pre_shift_hunger_choice"

EVENT = {
    "STAY_STARTED": "guest_stay_started",
    "PRIOR_ROUTINE": "prior_day_activity_recorded",
    "CHOICE": "bootstrap_choice_made",
    "ACTIVITY_STARTED": "bootstrap_activity_started",
    "ACTIVITY_COMPLETED": "bootstrap_activity_completed",
    "ACTIVITY_SKIPPED": "bootstrap_activity_skipped",
    "INTENTION_COMPLETED": "bootstrap_intention_completed",
    "INTENTION_UNSUPPORTED": "bootstrap_intention_no_longer_supported",
    "OUTING_STARTED": "guest_day_outing_started",
    "OUTING_RETURNED": "guest_day_outing_returned",
    "CHECKIN_STARTED": "guest_travel_to_hotel_started",
    "CHECKIN_SCHEDULED": "guest_checkin_scheduled",
    "HOTEL_ARRIVAL": "guest_arrived_at_hotel",
    "CHECKIN_COMPLETED": "guest_checkin_completed",
    "STAFF_COMMUTE_STARTED": "staff_commute_started",
    "STAFF_SHIFT_SCHEDULED": "staff_shift_scheduled",
    "STAFF_SHIFT_IN_PROGRESS": "staff_shift_in_progress_at_bootstrap_start",
    "STAFF_HOTEL_ARRIVAL": "staff_arrived_at_hotel",
    "STAFF_OFFSITE_ARRIVAL": "staff_arrived_offsite_after_shift",
    "WEATHER_EXPOSURE": "person_exposed_to_storm_rain",
    "STORM_STARTED": "storm_shelter_started",
    "STAFF_ARRIVED": "staff_arrived_for_shift",
    "STAFF_SHIFT_STARTED": StaffScheduleEventName.SHIFT_STARTED.value,
    "STAFF_SHIFT_ENDED": StaffScheduleEventName.SHIFT_ENDED.value,
    "MEAL_REQUESTED": BootstrapMealEventName.REQUESTED.value,
    "WOKE": "person_woke_for_day",
    "MOVED": "person_moved_during_bootstrap",
}

_RATES_PER_HOUR = {name.value: definition.growth_per_hour
          for name, definition in PRESSURE_DEFINITIONS.items()}
_EFFECTS = {activity.value: {need.value: amount for need, amount in definition.effect.items()}
            for activity, definition in ACTIVITY_DEFINITIONS.items()}
_ONGOING_EFFECTS_PER_HOUR = {
    activity.value: {need.value: amount for need, amount in definition.ongoing_effects_per_hour.items()}
    for activity, definition in ACTIVITY_DEFINITIONS.items()
}
_THRESHOLDS = {name.value: definition.offers_at for name, definition in PRESSURE_DEFINITIONS.items()
               if name != PressureName.DANGER}


def _person_rng(seed, code):
    digest = sha256(f"{seed}:hotel-bootstrap:{code}".encode("utf-8")).digest()
    return random.Random(int.from_bytes(digest[:8], "big"))


def _route(graph, origin, destination):
    if origin == destination:
        return []
    frontier = [(0, origin)]
    costs = {origin: 0}
    previous = {}
    while frontier:
        frontier.sort()
        cost, current = frontier.pop(0)
        if cost != costs[current]:
            continue
        if current == destination:
            break
        for neighbor, seconds in graph.get(current, ()):
            candidate = cost + seconds
            if candidate < costs.get(neighbor, math.inf):
                costs[neighbor] = candidate
                previous[neighbor] = current, seconds
                frontier.append((candidate, neighbor))
    if destination not in previous:
        return None
    result = []
    current = destination
    while current != origin:
        parent, seconds = previous[current]
        result.append({"to": current, "seconds": seconds})
        current = parent
    return list(reversed(result))


def _initial_history(profile, rng, stay_days, events):
    """Create compact prior-day events; needs below are derived from their times."""
    code = profile["code"]
    room = profile.get("room_code", profile.get("post_code", "offsite"))
    public_locations = profile["bootstrap_public_locations"]
    last_at = {}
    last_reference = {}
    stay_started_at = None
    if stay_days:
        stay_started_at = -stay_days * DAY_SECONDS + rng.randint(8 * 3_600, 16 * 3_600)
        stay_key = f"stay:{code}"
        events.append({"key": stay_key, "time": stay_started_at, "kind": EVENT["STAY_STARTED"],
                       "actors": [code], "location": room,
                       "payload": {"nights_before_day_one": stay_days}})
    for day in range(-max(stay_days, 1), 0):
        if stay_days and day < -stay_days:
            continue
        # A compact daily routine records only state-relevant completed activities.
        overnight_staff = False
        if profile["role"] == "staff":
            shift = STAFF_SHIFT_DEFINITIONS[STAFF_SCHEDULE_DEFINITIONS[
                StaffScheduleName(profile["schedule_code"])].shift]
            overnight_staff = shift.start_seconds > shift.end_seconds
        if overnight_staff:
            meal_time = day * DAY_SECONDS + rng.randint(16 * 3_600, 17 * 3_600)
            water_time = day * DAY_SECONDS + rng.randint(22 * 3_600, 23 * 3_600)
            wake_time = day * DAY_SECONDS + rng.randint(11 * 3_600, 14 * 3_600)
            leisure_time = day * DAY_SECONDS + rng.randint(14 * 3_600, 16 * 3_600)
        else:
            meal_time = day * DAY_SECONDS + rng.randint(17 * 3_600, 20 * 3_600)
            water_time = day * DAY_SECONDS + rng.randint(19 * 3_600, 22 * 3_600)
            wake_time = day * DAY_SECONDS + rng.randint(6 * 3_600, 9 * 3_600)
            leisure_time = day * DAY_SECONDS + rng.randint(18 * 3_600, 22 * 3_600)
        if overnight_staff:
            routine_locations = {"food": ["staff-room"], "recreation": [OUTSIDE]}
            water_location = profile["post_code"]
        else:
            routine_locations = (public_locations if stay_days else
                                 {name: [OUTSIDE] for name in ("food", "recreation")})
            water_location = room if stay_days else OUTSIDE
        routine = [
            (meal_time, "meal", rng.choice(routine_locations["food"])),
            (water_time, "water", water_location),
            (wake_time, "wake", room if stay_days else OUTSIDE),
            (leisure_time, "leisure", rng.choice(routine_locations["recreation"])),
        ]
        for at, action, location in sorted(routine):
            if stay_started_at is not None and at < stay_started_at:
                location = OUTSIDE
            key = f"prior:{code}:{day}:{action}"
            events.append({"key": key, "time": at, "kind": EVENT["PRIOR_ROUTINE"],
                           "actors": [code], "location": location,
                           "payload": {"activity": action, "day_offset": day,
                                       "source": "compressed_seeded_daily_routine"}})
            if action in ("meal", "water", "wake", "leisure"):
                last_at[action] = at
                last_reference[action] = key
    if not last_at:
        raise ValueError("bootstrap must generate at least one prior routine day")
    needs = {
        "hunger": integrate_pressure(0, _RATES_PER_HOUR["hunger"],
                                      max(0, BOOTSTRAP_START - last_at["meal"])),
        "thirst": integrate_pressure(0, _RATES_PER_HOUR["thirst"],
                                     max(0, BOOTSTRAP_START - last_at["water"])),
        "fatigue": integrate_pressure(0, _RATES_PER_HOUR["fatigue"],
                                      max(0, BOOTSTRAP_START - last_at["wake"])),
        "recreation": integrate_pressure(0, _RATES_PER_HOUR["recreation"],
                                         max(0, BOOTSTRAP_START - last_at["leisure"])),
        "danger": 0,
    }
    if profile["role"] != "staff" or not overnight_staff:
        # Guests and day staff are asleep at the midnight bootstrap boundary.
        # Overnight staff are already on duty, so their fatigue does not recover.
        needs["fatigue"] = integrate_pressure(needs["fatigue"], SLEEP_FATIGUE_EFFECT_PER_HOUR, 2 * 3_600)
    profile["_last_meal_reference"] = last_reference.get("meal")
    profile["_last_water_reference"] = last_reference.get("water")
    return needs


def simulate_bootstrap_day(profiles, locations, connections, seed,
                           meal_slot_capacity=DEFAULT_MEAL_SLOT_CAPACITY,
                           meal_preparation_seconds=DEFAULT_MEAL_PREPARATION_SECONDS,
                           meal_windows=None):
    """Simulate compressed prior history and day one 00:00-18:00 without Jev.

    `profiles` contain identity, role, assigned room or staff post, and traits.
    The function returns final person state and causally linked event specs for
    persistence by the scenario bootstrap.
    """
    meal_slot_capacity = normalize_meal_slot_capacity(meal_slot_capacity)
    meal_preparation_seconds = normalize_meal_preparation_seconds(meal_preparation_seconds)
    bootstrap_meal_windows = (BOOTSTRAP_MEAL_WINDOWS if meal_windows is None else tuple(
        (name, window) for name, window in meal_windows if window[1] < LIVE_START
    ))
    people = {profile["code"]: deepcopy(profile) for profile in profiles}
    location_by_code = {item["code"]: item for item in locations}
    graph = {}
    for edge in connections:
        graph.setdefault(edge["origin"], []).append((edge["destination"], edge["travel_seconds"]))
    events = []
    rngs = {code: _person_rng(seed, code) for code in people}
    last_updated = {code: BOOTSTRAP_START for code in people}
    outside_cause = {}
    storm_event = None
    storm_start_key = None
    resources = {}
    meal_orders = None

    for profile in people.values():
        rng = rngs[profile["code"]]
        if profile["role"] == "guest":
            stay_days = rng.choices([0, 1, 2, 3], weights=[28, 34, 25, 13], k=1)[0]
            profile["stay_days"] = stay_days
            profile["bootstrap_mode"] = "resident" if stay_days else "same_day_checkin"
            profile["location_code"] = profile["room_code"] if stay_days else OUTSIDE
            profile["day_outing_available"] = bool(stay_days and rng.random() < 0.48)
        else:
            profile["stay_days"] = 0
            profile["bootstrap_mode"] = "staff_shift"
            profile["day_outing_available"] = False
            shift = STAFF_SHIFT_DEFINITIONS[STAFF_SCHEDULE_DEFINITIONS[
                StaffScheduleName(profile["schedule_code"])].shift]
            profile["location_code"] = (profile["post_code"] if shift.start_seconds > shift.end_seconds
                                         else OUTSIDE)
        profile["conditions"] = {"wet": False}
        profile["intention"] = None
        profile["intention_cause_key"] = None
        profile["needs"] = _initial_history(profile, rng, profile["stay_days"], events)
        profile["_traits"] = profile.get("traits", {})
        profile["_returning"] = False

    def emit(time_at, kind, actors, location_code=None, *, key=None, causal_key=None, payload=None):
        event_key = key or f"bootstrap:{len(events) + 1:08}"
        events.append({"key": event_key, "time": int(time_at), "kind": kind, "actors": actors,
                       "location": location_code if location_code in location_by_code else None,
                       "causal_key": causal_key,
                       "payload": payload or {"location_code": location_code}})
        return event_key

    for profile in people.values():
        if profile["bootstrap_mode"] == "same_day_checkin":
            outside_cause[profile["code"]] = emit(
                BOOTSTRAP_START, EVENT["CHECKIN_SCHEDULED"], [profile["code"]], None,
                payload={"reason": "booked_to_arrive_on_day_one"})
        elif profile["role"] == "staff":
            outside_cause[profile["code"]] = emit(
                BOOTSTRAP_START, EVENT["STAFF_SHIFT_SCHEDULED"], [profile["code"]], None,
                payload={"schedule_code": profile["schedule_code"],
                         "shift_code": STAFF_SCHEDULE_DEFINITIONS[
                             StaffScheduleName(profile["schedule_code"])].shift.value})

    def accrue(code, at, ongoing_effects_per_hour=None):
        profile = people[code]
        elapsed = max(0, at - last_updated[code])
        ongoing_effects_per_hour = ongoing_effects_per_hour or {}
        for need, rate in _RATES_PER_HOUR.items():
            effective_rate = rate + ongoing_effects_per_hour.get(need, 0)
            if effective_rate:
                profile["needs"][need] = integrate_pressure(
                    profile["needs"].get(need, 0), effective_rate, elapsed)
        last_updated[code] = at

    def expose_to_rain(code, presence_cause_key):
        profile = people[code]
        if profile["conditions"].get("wet"):
            return profile.get("_weather_exposure_key")
        if storm_start_key is None:
            raise RuntimeError("rain exposure cannot occur before the storm event is recorded")
        profile["conditions"]["wet"] = True
        exposure_key = emit(
            env.now, EVENT["WEATHER_EXPOSURE"], [code], None, causal_key=storm_start_key,
            payload={"condition": "wet", "cause": "outdoors_after_storm_start",
                     "presence_cause_key": presence_cause_key})
        profile["_weather_exposure_key"] = exposure_key
        return exposure_key

    def storm_process():
        nonlocal storm_event, storm_start_key
        yield env.timeout(STORM_START)
        storm_start_key = emit(
            env.now, EVENT["STORM_STARTED"], [], None, key=STORM_START_EVENT_KEY,
            payload={"all_offsite_people_must_return_by": "18:00:00"})
        storm_event.succeed()
        for profile in people.values():
            if profile["location_code"] == OUTSIDE:
                expose_to_rain(profile["code"], outside_cause.get(profile["code"]))

    def activity_options(profile):
        reachable = []
        for item in locations:
            code = item["code"]
            if _route(graph, profile["location_code"], code) is not None:
                reachable.append({"id": code, "name": item["name"], "activities": item["activities"],
                                  "capacities": item["capacities"],
                                  "access_roles": item.get("access_roles", ["guest", "staff"]),
                                  "known_to_roles": item.get("known_to_roles", []),
                                  "party_code": item.get("party_code"), "setting": item.get("setting"),
                                  "sleeping_capacity": item.get("sleeping_capacity")})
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
            schedule, duty_state, remaining_shift_seconds = staff_duty_context(schedule_code, int(env.now))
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
        return build_options(state, reachable, simulation_time=int(env.now),
                             reachable_location_codes={item["id"] for item in reachable},
                             include_pressure_deferral=False)

    def choose_option(profile, options, *, extra=None):
        rng = rngs[profile["code"]]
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

    def pair_evidence(options):
        return [{"id": option.id, "intention_code": option.intention_code.value,
                 "activity_code": option.activity_code,
                 "target_location_id": option.target_location_id,
                 "reason": option.reason}
                for option in options]

    def local_hydration(profile, decision_parent, basis, *, finish_before=None):
        """Complete one due local-water choice using the shared activity catalog."""
        options = [option for option in activity_options(profile)
                   if option.activity_code == ActivityName.DRINK_WATER.value
                   and option.target_location_id in (None, profile["location_code"])
                   and (finish_before is None
                        or env.now + option.estimated_duration_seconds < finish_before)]
        if not options:
            return None
        selected, offered = choose_option(profile, options)
        option = selected[2]
        previous_intention = profile.get("intention")
        profile["intention"] = option.intention_code.value
        choice_key = emit(
            env.now, EVENT["CHOICE"], [profile["code"]], profile["location_code"],
            causal_key=decision_parent,
            payload={"offered": offered, "eligible_pairs": pair_evidence(options),
                     "selected": option.id, "prior_intention": previous_intention,
                     "intention_code": profile["intention"],
                     "activity_code": option.activity_code, "basis": basis})
        resource_key = (profile["location_code"], option.activity_code)
        if resource_key not in resources:
            location = location_by_code[profile["location_code"]]
            capacity = max(1, location.get("capacities", {}).get(option.activity_code, 1))
            resources[resource_key] = simpy.Resource(env, capacity=capacity)
        start_key = emit(
            env.now, EVENT["ACTIVITY_STARTED"], [profile["code"]], profile["location_code"],
            causal_key=choice_key,
            payload={"activity_code": option.activity_code,
                     "last_water_reference": profile.get("_last_water_reference"),
                     "duration_seconds": option.estimated_duration_seconds})
        with resources[resource_key].request() as request:
            yield request
            accrue(profile["code"], env.now)
            yield env.timeout(option.estimated_duration_seconds)
        accrue(profile["code"], env.now)
        need_name = PressureName.THIRST.value
        needs_before = profile["needs"][need_name]
        effect = _EFFECTS[option.activity_code][need_name]
        profile["needs"][need_name] = clamp_pressure(needs_before + effect)
        completion_key = emit(
            env.now, EVENT["ACTIVITY_COMPLETED"], [profile["code"]], profile["location_code"],
            causal_key=start_key,
            payload={"activity_code": option.activity_code,
                     "needs_before": {need_name: needs_before},
                     "needs_after": profile["needs"].copy(),
                     "last_water_reference": profile.get("_last_water_reference")})
        profile["_last_water_reference"] = completion_key
        threshold = PRESSURE_DEFINITIONS[PressureName.THIRST].offers_at
        if profile["needs"][need_name] < threshold:
            emit(env.now, EVENT["INTENTION_COMPLETED"], [profile["code"]], profile["location_code"],
                 causal_key=completion_key,
                 payload={"intention_code": profile["intention"], "pressure": need_name,
                          "pressure_value": profile["needs"][need_name], "threshold": threshold})
            profile["intention"] = None
        return completion_key

    def offsite_meal(profile, meal_window, latest_completion_at, decision_parent):
        """Roll a need-weighted meal choice while the person is outside the hotel."""
        window_start, window_end = dict(bootstrap_meal_windows)[meal_window]
        duration = ACTIVITY_DEFINITIONS[ActivityName.EAT].duration_seconds
        earliest = max(env.now, window_start)
        latest = min(window_end - duration, latest_completion_at - duration)
        if earliest > latest:
            return None
        meal_at = rngs[profile["code"]].randint(earliest, latest)
        if env.now < meal_at:
            yield env.timeout(meal_at - env.now)
            accrue(profile["code"], env.now)
        pressure_name = PressureName.HUNGER.value
        pressure = profile["needs"][pressure_name]
        threshold = PRESSURE_DEFINITIONS[PressureName.HUNGER].offers_at
        if pressure < threshold:
            return None
        meal_weight = max(0.02, pressure)
        skip_weight = max(0.02, 1 - pressure)
        options = [
            {"id": BootstrapOpportunityName.OFFSITE_MEAL.value,
             "activity_code": ActivityName.EAT.value,
             "intention_code": IntentionName.OBTAIN_FOOD.value,
             "weight": round(meal_weight, 4),
             "reason": f"hunger pressure is {pressure:.2f}, above the meal threshold {threshold:.2f}"},
            {"id": BootstrapOpportunityName.SKIP_OFFSITE_MEAL.value,
             "activity_code": None, "intention_code": None,
             "weight": round(skip_weight, 4),
             "reason": "continue the current offsite routine without stopping to eat"},
        ]
        total = meal_weight + skip_weight
        selected = (options[0] if rngs[profile["code"]].random() * total < meal_weight else options[1])
        choice_key = emit(
            env.now, EVENT["CHOICE"], [profile["code"]], OUTSIDE,
            causal_key=decision_parent,
            payload={"offered": [{"id": item["id"], "weight": item["weight"]} for item in options],
                     "eligible_pairs": options,
                     "selected": selected["id"],
                     "intention_code": selected["intention_code"],
                     "activity_code": selected["activity_code"],
                     "meal_window": meal_window,
                     "basis": "offsite_meal_need_pressure_seeded_choice"})
        if selected["id"] == BootstrapOpportunityName.SKIP_OFFSITE_MEAL.value:
            return choice_key
        profile["intention"] = IntentionName.OBTAIN_FOOD.value
        profile["intention_cause_key"] = choice_key
        start_key = emit(
            env.now, EVENT["ACTIVITY_STARTED"], [profile["code"]], OUTSIDE,
            causal_key=choice_key,
            payload={"location_code": OUTSIDE, "activity_code": ActivityName.EAT.value,
                     "meal_window": meal_window, "meal_time": int(env.now),
                     "last_meal_reference": profile.get("_last_meal_reference"),
                     "duration_seconds": duration})
        yield env.timeout(duration)
        accrue(profile["code"], env.now)
        hunger_before = profile["needs"][pressure_name]
        effect = _EFFECTS[ActivityName.EAT.value][pressure_name]
        profile["needs"][pressure_name] = clamp_pressure(hunger_before + effect)
        completion_key = emit(
            env.now, EVENT["ACTIVITY_COMPLETED"], [profile["code"]], OUTSIDE,
            causal_key=start_key,
            payload={"location_code": OUTSIDE, "activity_code": ActivityName.EAT.value,
                     "meal_window": meal_window, "meal_time": int(env.now - duration),
                     "needs_before": {pressure_name: hunger_before},
                     "needs_after": profile["needs"].copy(),
                     "last_meal_reference": profile.get("_last_meal_reference")})
        profile["_last_meal_reference"] = completion_key
        if profile["needs"][pressure_name] < threshold:
            emit(env.now, EVENT["INTENTION_COMPLETED"], [profile["code"]], OUTSIDE,
                 causal_key=completion_key,
                 payload={"intention_code": profile["intention"], "pressure": pressure_name,
                          "pressure_value": profile["needs"][pressure_name], "threshold": threshold})
            profile["intention"] = None
            profile["intention_cause_key"] = None
        return completion_key

    def move_to(profile, destination, cause_key):
        code = profile["code"]
        path = _route(graph, profile["location_code"], destination)
        if path is None:
            return False
        for segment in path:
            yield env.timeout(segment["seconds"])
            accrue(code, env.now)
            origin = profile["location_code"]
            profile["location_code"] = segment["to"]
            emit(env.now, EVENT["MOVED"], [code], profile["location_code"], causal_key=cause_key,
                 payload={"from": origin, "to": profile["location_code"],
                          "travel_seconds": segment["seconds"]})
        return True

    def return_from_outside(profile, cause_key, travel_seconds):
        code = profile["code"]
        travel_started = env.now
        arrival = travel_started + travel_seconds
        if not storm_event.triggered:
            result = yield env.any_of([env.timeout(travel_seconds), storm_event])
            if storm_event in result:
                expose_to_rain(code, cause_key)
                remaining = max(0, arrival - env.now)
                if remaining:
                    yield env.timeout(remaining)
        else:
            expose_to_rain(code, cause_key)
            yield env.timeout(travel_seconds)
        accrue(code, env.now)
        profile["location_code"] = "lobby"
        emit(env.now, EVENT["OUTING_RETURNED"], [code], "lobby", causal_key=cause_key,
             payload={"from": OUTSIDE, "to": "lobby", "travel_seconds": travel_seconds})
        outside_cause.pop(code, None)

    def next_need_review(profile):
        waits = []
        for need, threshold in _THRESHOLDS.items():
            value = profile["needs"].get(need, 0)
            seconds = seconds_to_threshold(value, threshold, _RATES_PER_HOUR.get(need, 0))
            if seconds is not None:
                waits.append(seconds)
        waits.extend(start - env.now for _, (start, _) in bootstrap_meal_windows if start > env.now)
        return min(waits, default=LIVE_START - env.now)

    def meal_window_for(profile, option):
        if option.activity_code != ActivityName.EAT.value:
            return None
        target = option.target_location_id or profile["location_code"]
        path = _route(graph, profile["location_code"], target)
        if path is None:
            return None
        duration = option.estimated_duration_seconds
        travel_seconds = sum(segment["seconds"] for segment in path)
        target_location = location_by_code[target]
        capacity = max(1, target_location.get("capacities", {}).get(ActivityName.EAT.value, 1))
        resource = resources.get((target, ActivityName.EAT.value))
        occupied = (resource.count + len(resource.queue)) if resource is not None else 0
        queue_delay = (occupied // capacity) * duration
        service_start = env.now + travel_seconds + queue_delay
        service_end = service_start + duration
        return next((name for name, (start, end) in bootstrap_meal_windows
                     if start <= service_start and service_end <= end), None)

    def sleep_until_waking(profile, wake_at=None):
        code = profile["code"]
        rng = rngs[code]
        wake_at = rng.randint(6 * 3_600, 9 * 3_600) if wake_at is None else wake_at
        sleep_seconds = max(0, wake_at - env.now)
        if sleep_seconds:
            yield env.timeout(sleep_seconds)
            accrue(code, env.now, {"fatigue": SLEEP_FATIGUE_EFFECT_PER_HOUR})
        wake_key = emit(env.now, EVENT["WOKE"], [code], profile.get("location_code"),
                        payload={"sleep_completed_at": int(env.now)})
        return wake_at, wake_key

    def hotel_routine(profile, decision_parent):
        code = profile["code"]
        while env.now < STORM_START:
            options = activity_options(profile)
            meal_windows = {}
            feasible_options = []
            for option in options:
                if option.activity_code == ActivityName.EAT.value:
                    meal_window = meal_window_for(profile, option)
                    if meal_window is None:
                        continue
                    meal_windows[option.id] = meal_window
                feasible_options.append(option)
            options = feasible_options
            if not options:
                review = min(next_need_review(profile), STORM_START - env.now)
                if review <= 0:
                    return
                yield env.timeout(review)
                accrue(code, env.now)
                continue
            selected, offered = choose_option(profile, options)
            option = selected[2]
            meal_window = meal_windows.get(option.id)
            previous_intention = profile.get("intention")
            profile["intention"] = option.intention_code.value
            choice_payload = {"offered": offered, "eligible_pairs": pair_evidence(options),
                              "selected": option.id,
                              "prior_intention": previous_intention,
                              "intention_code": profile["intention"],
                              "activity_code": option.activity_code,
                              "basis": "need_pressure_weighted_seeded_choice"}
            if meal_window is not None:
                choice_payload["meal_window"] = meal_window
            choice_key = emit(env.now, EVENT["CHOICE"], [code], profile["location_code"],
                              causal_key=decision_parent,
                              payload=choice_payload)
            profile["intention_cause_key"] = choice_key
            target = option.target_location_id or profile["location_code"]
            if option.target_location_id:
                yield from move_to(profile, target, choice_key)
            start_payload = {"activity_code": option.activity_code, "setting": option.setting,
                             "target": target, "duration_seconds": option.estimated_duration_seconds}
            if meal_window is not None:
                start_payload["meal_window"] = meal_window
                start_payload["last_meal_reference"] = profile.get("_last_meal_reference")
            elif option.activity_code == ActivityName.DRINK_WATER.value:
                start_payload["last_water_reference"] = profile.get("_last_water_reference")
            start_key = emit(env.now, EVENT["ACTIVITY_STARTED"], [code], target,
                             causal_key=choice_key, payload=start_payload)
            meal_request_key = None
            preparation_completion_key = None
            preparation_request_keys = []
            if meal_window is not None:
                meal_request_key = f"bootstrap-meal-request:{len(events) + 1:08}"
                meal_request_key = emit(
                    env.now, EVENT["MEAL_REQUESTED"], [code], target, causal_key=start_key,
                    key=meal_request_key,
                    payload={"request_id": meal_request_key, "meal_window": meal_window,
                             "activity_started_key": start_key, "requested_at": int(env.now)},
                )
                request = {"person_code": code, "meal_window": meal_window,
                           "requested_at": int(env.now), "request_key": meal_request_key,
                           "ready": env.event()}
                yield meal_orders.put(request)
                preparation_completion_key, preparation_request_keys = yield request["ready"]
                accrue(code, env.now)
            resource_key = (target, option.activity_code)
            if resource_key not in resources:
                capacity = max(1, location_by_code[target].get("capacities", {}).get(option.activity_code, 1))
                resources[resource_key] = simpy.Resource(env, capacity=capacity)
            with resources[resource_key].request() as request:
                yield request
                accrue(code, env.now)
                meal_time = int(env.now)
                yield env.timeout(option.estimated_duration_seconds)
            accrue(code, env.now, _ONGOING_EFFECTS_PER_HOUR.get(option.activity_code))
            needs_before = {need: profile["needs"].get(need, 0)
                            for need in _EFFECTS.get(option.activity_code, {})}
            for need, effect in _EFFECTS.get(option.activity_code, {}).items():
                profile["needs"][need] = clamp_pressure(profile["needs"].get(need, 0) + effect)
            profile["location_code"] = target
            completion_payload = {"activity_code": option.activity_code, "setting": option.setting,
                                  "target": target, "needs_before": needs_before,
                                  "needs_after": profile["needs"].copy()}
            if meal_window is not None:
                completion_payload["meal_window"] = meal_window
                completion_payload["meal_time"] = meal_time
                completion_payload["last_meal_reference"] = profile.get("_last_meal_reference")
            elif option.activity_code == ActivityName.DRINK_WATER.value:
                completion_payload["last_water_reference"] = profile.get("_last_water_reference")
            completion_key = emit(env.now, EVENT["ACTIVITY_COMPLETED"], [code], target,
                                  causal_key=(preparation_completion_key or start_key),
                                  payload={**completion_payload,
                                           **({"meal_request_key": meal_request_key,
                                               "preparation_request_keys": preparation_request_keys,
                                               "preparation_completion_key": preparation_completion_key}
                                              if meal_window is not None else {})})
            if meal_window is not None:
                profile["_last_meal_reference"] = completion_key
            elif option.activity_code == ActivityName.DRINK_WATER.value:
                profile["_last_water_reference"] = completion_key
            intention_code = profile.get("intention")
            if intention_code:
                intention = INTENTION_DEFINITIONS[IntentionName(intention_code)]
                pressure = intention.pressure.value
                threshold = PRESSURE_DEFINITIONS[intention.pressure].offers_at
                if profile["needs"].get(pressure, 0) < threshold:
                    emit(env.now, EVENT["INTENTION_COMPLETED"], [code], target,
                         causal_key=completion_key,
                         payload={"intention_code": intention_code, "pressure": pressure,
                                  "pressure_value": profile["needs"][pressure], "threshold": threshold})
                    profile["intention"] = None
                    profile["intention_cause_key"] = None
            decision_parent = completion_key

    def guest_process(profile):
        code = profile["code"]
        rng = rngs[code]
        if profile["bootstrap_mode"] == "same_day_checkin":
            _, wake_key = yield from sleep_until_waking(profile)
            # Arrival completes by 17:50, leaving time to enter the assigned room.
            completion = rng.randint(12 * 3_600, 17 * 3_600 + 40 * 60)
            travel = rng.randint(12 * 60, 35 * 60)
            departure = max(env.now, completion - travel - 8 * 60)
            departure_parent = wake_key
            for meal_window, _ in bootstrap_meal_windows:
                meal_key = yield from offsite_meal(profile, meal_window, departure, departure_parent)
                if meal_key is not None:
                    departure_parent = meal_key
                if env.now >= departure:
                    break
            if env.now < departure:
                yield env.timeout(departure - env.now)
            checkin_key = emit(env.now, EVENT["CHECKIN_STARTED"], [code], None,
                               causal_key=departure_parent,
                               payload={"planned_completion": completion, "travel_seconds": travel})
            outside_cause[code] = checkin_key
            arrival_time = env.now + travel
            if not storm_event.triggered:
                result = yield env.any_of([env.timeout(travel), storm_event])
                if storm_event in result:
                    expose_to_rain(code, checkin_key)
                    remaining = max(0, arrival_time - env.now)
                    if remaining:
                        yield env.timeout(remaining)
            else:
                expose_to_rain(code, checkin_key)
                yield env.timeout(travel)
            accrue(code, env.now)
            profile["location_code"] = "lobby"
            outside_cause.pop(code, None)
            emit(env.now, EVENT["HOTEL_ARRIVAL"], [code], "lobby", causal_key=checkin_key,
                 payload={"from": OUTSIDE, "to": "lobby", "travel_seconds": travel})
            yield env.timeout(8 * 60)
            checkin_key = emit(env.now, EVENT["CHECKIN_COMPLETED"], [code], "lobby", causal_key=checkin_key,
                               payload={"room": profile["room_code"]})
            yield from move_to(profile, profile["room_code"], checkin_key)
            if env.now < STORM_START:
                yield from hotel_routine(profile, checkin_key)
            return

        # People are asleep at midnight. Sleeping reduces fatigue until waking.
        profile["location_code"] = profile["room_code"]
        _, wake_key = yield from sleep_until_waking(profile)

        outing_available = profile["day_outing_available"] and env.now < 11 * 3_600
        extras = []
        if outing_available:
            recreation = profile["needs"].get("recreation", 0)
            risk = float(profile["traits"].get("risk_tolerance", 0.5))
            outing_weight = max(0.1, 0.25 + recreation + risk * 0.5)
            extras.append((BootstrapOpportunityName.DAY_OUTING.value, outing_weight, {"kind": "outing"}))
        options = activity_options(profile)
        selected, offered = choose_option(profile, options, extra=extras)
        if selected is not None and isinstance(selected[2], dict) and selected[2].get("kind") == "outing":
            previous_intention = profile.get("intention")
            recreation_pressure = profile["needs"].get(PressureName.RECREATION.value, 0)
            recreation_threshold = PRESSURE_DEFINITIONS[PressureName.RECREATION].offers_at
            profile["intention"] = (IntentionName.RECREATION.value
                                    if recreation_pressure >= recreation_threshold else None)
            choice_key = emit(env.now, EVENT["CHOICE"], [code], profile["room_code"],
                              causal_key=wake_key,
                              payload={"offered": offered,
                                       "eligible_pairs": pair_evidence(options),
                                       "selected": BootstrapOpportunityName.DAY_OUTING.value,
                                       "selected_bootstrap_opportunity": {
                                           "code": BootstrapOpportunityName.DAY_OUTING.value,
                                           "intention_code": profile["intention"],
                                           "recreation_pressure": recreation_pressure,
                                           "recreation_threshold": recreation_threshold,
                                           "reason": ("A day outing is available under the seeded day routine; "
                                                      "recreation pressure and risk tolerance shape its weight."),
                                       },
                                       "prior_intention": previous_intention,
                                       "basis": "seeded_routine_opportunity_and_profile"})
            profile["intention_cause_key"] = choice_key if profile["intention"] else None
            depart_at = max(env.now + 10 * 60, rng.randint(8 * 3_600, 10 * 3_600))
            yield env.timeout(max(0, depart_at - env.now))
            moved = yield from move_to(profile, "lobby", choice_key)
            if not moved:
                return
            profile["location_code"] = OUTSIDE
            planned_return = rng.randint(14 * 3_600, 18 * 3_600 - 30 * 60)
            return_key = emit(env.now, EVENT["OUTING_STARTED"], [code], None,
                              causal_key=choice_key,
                              payload={"home_room": profile["room_code"],
                                       "destination": "offsite_day_activity",
                                       "planned_return_at": planned_return})
            outside_cause[code] = return_key
            meal_parent = return_key
            for meal_window, (window_start, window_end) in bootstrap_meal_windows:
                if planned_return <= window_start or env.now >= window_end:
                    continue
                meal_key = yield from offsite_meal(profile, meal_window, planned_return, meal_parent)
                if meal_key is not None:
                    meal_parent = meal_key
            if planned_return > STORM_START:
                yield storm_event
                expose_to_rain(code, outside_cause.get(code))
                travel = rng.randint(15 * 60, 60 * 60)
            else:
                yield env.timeout(max(0, planned_return - env.now))
                travel = rng.randint(15 * 60, 60 * 60)
            yield from return_from_outside(profile, return_key, travel)
            if env.now < STORM_START:
                yield from hotel_routine(profile, return_key)
            return

        # If no offering is currently eligible, the person remains where they
        # woke until their next pressure crosses its codex threshold.
        if selected is not None:
            # Rebuild options after the outing roll; the selected need option
            # must still be evaluated by the shared codex rules.
            yield from hotel_routine(profile, wake_key)

    def staff_post_until(profile, decision_parent, until, hydration_basis):
        code = profile["code"]
        while env.now < until:
            water_completion_key = yield from local_hydration(
                profile, decision_parent, hydration_basis, finish_before=until)
            if water_completion_key is not None:
                decision_parent = water_completion_key
                profile["_bootstrap_shift_event_key"] = decision_parent
                continue
            remaining = until - env.now
            threshold_wait = seconds_to_threshold(
                profile["needs"][PressureName.THIRST.value],
                PRESSURE_DEFINITIONS[PressureName.THIRST].offers_at,
                _RATES_PER_HOUR[PressureName.THIRST.value],
            )
            wait_seconds = remaining if threshold_wait is None else min(remaining, threshold_wait)
            if wait_seconds <= 0:
                wait_seconds = remaining
            yield env.timeout(wait_seconds)
            accrue(code, env.now)
        return decision_parent

    def day_cook_post_until(profile, decision_parent, until):
        """Serve bootstrap orders in independent per-cook slots with deterministic FIFO."""
        code = profile["code"]
        schedule = STAFF_SCHEDULE_DEFINITIONS[StaffScheduleName(profile["schedule_code"])]
        active_preparations = []

        def begin_preparation(order):
            preparation_id = f"bootstrap-preparation:{len(events) + 1:08}"
            used_slots = {item["slot_number"] for item in active_preparations}
            slot_number = next(slot for slot in range(1, meal_slot_capacity + 1)
                               if slot not in used_slots)
            assigned_key = emit(
                env.now, MealServiceEventName.ORDER_ASSIGNED.value, [code, order["person_code"]], "kitchen",
                causal_key=order["request_key"],
                payload={"preparation_id": preparation_id, "request_id": order["request_key"],
                         "cook_id": code, "slot_number": slot_number},
            )
            started_key = emit(
                env.now, MealServiceEventName.PREPARATION_STARTED.value, [code], "kitchen",
                causal_key=assigned_key,
                payload={"preparation_id": preparation_id, "request_id": order["request_key"],
                         "cook_id": code, "slot_number": slot_number,
                         "duration_seconds": meal_preparation_seconds},
            )
            active_preparations.append({"order": order, "preparation_id": preparation_id,
                                        "started_key": started_key,
                                        "slot_number": slot_number,
                                        "due_at": env.now + meal_preparation_seconds})

        def complete_due_preparations():
            nonlocal decision_parent
            due = [item for item in active_preparations if item["due_at"] <= env.now]
            for preparation in sorted(due, key=lambda item: (item["due_at"], item["preparation_id"])):
                order = preparation["order"]
                ready_key = emit(
                    env.now, MealServiceEventName.ORDER_READY.value,
                    [code, order["person_code"]], "kitchen",
                    causal_key=preparation["started_key"],
                    payload={"preparation_id": preparation["preparation_id"],
                             "request_id": order["request_key"], "cook_id": code,
                             "duration_seconds": meal_preparation_seconds},
                )
                order["ready"].succeed((ready_key, [order["request_key"]]))
                active_preparations.remove(preparation)
                accrue(code, env.now)
                decision_parent = ready_key

        while env.now < until:
            clock_time = int(env.now % SECONDS_PER_DAY)
            if schedule.break_start_seconds <= clock_time < schedule.break_end_seconds:
                wait = schedule.break_end_seconds - clock_time
                paused = []
                for preparation in active_preparations:
                    preparation["remaining_seconds"] = max(0, preparation["due_at"] - env.now)
                    preparation["pause_key"] = emit(
                        env.now, MealServiceEventName.PREPARATION_PAUSED.value, [code], "kitchen",
                        causal_key=preparation["started_key"],
                        payload={"preparation_id": preparation["preparation_id"],
                                 "request_id": preparation["order"]["request_key"],
                                 "remaining_seconds": preparation["remaining_seconds"],
                                 "reason": "scheduled_staff_break"},
                    )
                    paused.append(preparation)
                yield env.timeout(min(wait, until - env.now))
                accrue(code, env.now)
                for preparation in paused:
                    preparation["due_at"] = env.now + preparation["remaining_seconds"]
                    preparation["started_key"] = emit(
                        env.now, MealServiceEventName.PREPARATION_STARTED.value, [code], "kitchen",
                        causal_key=preparation["pause_key"],
                        payload={"preparation_id": preparation["preparation_id"],
                                 "request_id": preparation["order"]["request_key"],
                                 "cook_id": code, "slot_number": preparation["slot_number"],
                                 "remaining_seconds": preparation["remaining_seconds"],
                                 "resumed": True},
                    )
                continue
            complete_due_preparations()
            while len(active_preparations) < meal_slot_capacity and meal_orders.items:
                order = yield meal_orders.get()
                begin_preparation(order)
            if env.now >= until:
                break
            thirst = profile["needs"][PressureName.THIRST.value]
            next_water = seconds_to_threshold(
                thirst, PRESSURE_DEFINITIONS[PressureName.THIRST].offers_at,
                _RATES_PER_HOUR[PressureName.THIRST.value],
            )
            if next_water == 0 and not active_preparations:
                water_key = yield from local_hydration(
                    profile, decision_parent, "local_hydration_during_day_kitchen_work",
                    finish_before=until,
                )
                if water_key is not None:
                    decision_parent = water_key
                continue
            next_completion = min((item["due_at"] for item in active_preparations), default=until)
            next_break = schedule.break_start_seconds
            if next_break <= clock_time:
                next_break += SECONDS_PER_DAY
            wait_seconds = min(until - env.now, next_completion - env.now, next_break - env.now)
            if next_water is not None and next_water > 0:
                wait_seconds = min(wait_seconds, next_water)
            if len(active_preparations) < meal_slot_capacity:
                request_event = meal_orders.get()
                if wait_seconds > 0:
                    timer = env.timeout(wait_seconds)
                    outcome = yield request_event | timer
                    # A store get can be triggered at the same simulation
                    # instant as the timer. If AnyOf resolves from the timer
                    # event first, the get may already have removed its item
                    # even though it is absent from the condition value.
                    if request_event in outcome or request_event.triggered:
                        begin_preparation(request_event.value)
                    else:
                        request_event.cancel()
                else:
                    outcome = yield request_event
                    begin_preparation(outcome)
            elif wait_seconds > 0:
                yield env.timeout(wait_seconds)
            accrue(code, env.now)
            if next_water is not None and env.now < until and seconds_to_threshold(
                    profile["needs"][PressureName.THIRST.value],
                    PRESSURE_DEFINITIONS[PressureName.THIRST].offers_at,
                    _RATES_PER_HOUR[PressureName.THIRST.value]) == 0:
                water_key = yield from local_hydration(
                    profile, decision_parent, "local_hydration_during_day_kitchen_work",
                    finish_before=until,
                )
                if water_key is not None:
                    decision_parent = water_key
        return decision_parent

    def staff_shift_transition_process():
        transition_times = set()
        for profile in people.values():
            if profile["role"] != "staff":
                continue
            schedule = STAFF_SCHEDULE_DEFINITIONS[StaffScheduleName(profile["schedule_code"])]
            shift = STAFF_SHIFT_DEFINITIONS[schedule.shift]
            transition_times.update(clock_time for clock_time in (shift.start_seconds, shift.end_seconds)
                                    if BOOTSTRAP_START < clock_time < LIVE_START)
        transition_times = sorted(transition_times)
        for transition_time in transition_times:
            yield env.timeout(transition_time - env.now)
            ending = []
            starting = []
            for profile in people.values():
                if profile["role"] != "staff":
                    continue
                schedule = STAFF_SCHEDULE_DEFINITIONS[StaffScheduleName(profile["schedule_code"])]
                shift = STAFF_SHIFT_DEFINITIONS[schedule.shift]
                if shift.end_seconds == transition_time:
                    ending.append(profile)
                if shift.start_seconds == transition_time:
                    starting.append(profile)
            for profile in sorted(ending, key=lambda item: item["code"]):
                cause_key = profile.get("_bootstrap_shift_event_key")
                if cause_key is None:
                    raise RuntimeError(f"no prior shift activity recorded for {profile['code']}")
                shift_end_key = emit(
                    env.now, EVENT["STAFF_SHIFT_ENDED"], [profile["code"]], profile["post_code"],
                    causal_key=cause_key,
                    payload={"schedule_code": profile["schedule_code"],
                             "shift_end": transition_time})
                profile["_bootstrap_shift_end_key"] = shift_end_key
                handoff = shift_end_events.get(profile["code"])
                if handoff is not None and not handoff.triggered:
                    handoff.succeed(shift_end_key)
            for profile in sorted(starting, key=lambda item: item["code"]):
                post_ready_key = profile.get("_bootstrap_post_ready_key")
                if post_ready_key is None:
                    raise RuntimeError(f"{profile['code']} did not reach their post before shift start")
                shift_start_key = emit(
                    env.now, EVENT["STAFF_SHIFT_STARTED"], [profile["code"]], profile["post_code"],
                    causal_key=post_ready_key,
                    payload={"schedule_code": profile["schedule_code"],
                             "shift_start": transition_time})
                profile["_bootstrap_shift_start_key"] = shift_start_key
                profile["_bootstrap_shift_event_key"] = shift_start_key

    def staff_process(profile):
        code = profile["code"]
        rng = rngs[code]
        schedule = STAFF_SCHEDULE_DEFINITIONS[StaffScheduleName(profile["schedule_code"])]
        shift = STAFF_SHIFT_DEFINITIONS[schedule.shift]
        overnight = shift.start_seconds > shift.end_seconds
        if overnight:
            hotel_arrival_target = rng.randint(*shift.bootstrap_hotel_arrival_window)
            commute_seconds = hotel_arrival_target - STORM_START
            commute_start = STORM_START
            if shift.bootstrap_wake_window is None:
                raise ValueError(f"overnight shift for {code} has no bootstrap wake window")
            wake_at = rng.randint(*shift.bootstrap_wake_window)
        else:
            hotel_arrival_target = rng.randint(*shift.bootstrap_hotel_arrival_window)
            commute_seconds = rng.randint(15 * 60, 60 * 60)
            commute_start = hotel_arrival_target - commute_seconds
            wake_at = commute_start - rng.randint(30 * 60, 90 * 60)
        meal_location = "staff-room"
        hotel_entry_route = _route(graph, "lobby", meal_location)
        if hotel_entry_route is None:
            raise RuntimeError(f"lobby cannot reach staff meal location for {code}")
        post_route = _route(graph, meal_location, profile["post_code"])
        if post_route is None:
            raise RuntimeError(f"staff meal location cannot reach post for {code}")
        post_travel_seconds = sum(segment["seconds"] for segment in post_route)
        meal_start, meal_end = shift.bootstrap_meal_window
        meal_duration = ACTIVITY_DEFINITIONS[ActivityName.EAT].duration_seconds
        latest_meal_start = min(meal_end - meal_duration,
                                shift.start_seconds - post_travel_seconds - meal_duration - 1)
        earliest_meal_start = max(hotel_arrival_target + sum(segment["seconds"] for segment in hotel_entry_route),
                                  meal_start)
        if earliest_meal_start > latest_meal_start:
            raise ValueError(f"no feasible pre-shift meal window for {code}")
        meal_at = rng.randint(earliest_meal_start, latest_meal_start)
        if wake_at < BOOTSTRAP_START:
            raise ValueError(f"staff bootstrap wake time precedes day one for {code}")
        if overnight:
            profile["location_code"] = profile["post_code"]
            scheduled_key = outside_cause.pop(code)
            shift_in_progress_key = emit(
                BOOTSTRAP_START, EVENT["STAFF_SHIFT_IN_PROGRESS"], [code], profile["post_code"],
                causal_key=scheduled_key,
                payload={"schedule_code": profile["schedule_code"],
                         "scheduled_shift_start": shift.start_seconds - SECONDS_PER_DAY,
                         "shift_end": shift.end_seconds})
            profile["_bootstrap_shift_event_key"] = shift_in_progress_key
            shift_in_progress_key = yield from staff_post_until(
                profile, shift_in_progress_key, shift.end_seconds,
                "local_hydration_during_carried_in_overnight_shift")
            shift_end_key = profile.get("_bootstrap_shift_end_key")
            if shift_end_key is None:
                handoff = shift_end_events.get(code)
                if handoff is not None:
                    shift_end_key = yield handoff
                    profile["_bootstrap_shift_end_key"] = shift_end_key
            if shift_end_key is None:
                raise RuntimeError(f"{code} did not reach the scheduled overnight shift handoff")
            if not (yield from move_to(profile, "lobby", shift_end_key)):
                raise RuntimeError(f"staff post is unreachable from the lobby for {code}")
            home_travel_seconds = rng.randint(15 * 60, 60 * 60)
            home_commute_key = emit(
                env.now, EVENT["STAFF_COMMUTE_STARTED"], [code], None,
                causal_key=shift_end_key,
                payload={"from": "lobby", "to": OUTSIDE,
                         "travel_seconds": home_travel_seconds, "reason": "shift_ended"})
            yield env.timeout(home_travel_seconds)
            accrue(code, env.now)
            profile["location_code"] = OUTSIDE
            outside_cause[code] = emit(
                env.now, EVENT["STAFF_OFFSITE_ARRIVAL"], [code], None,
                causal_key=home_commute_key,
                payload={"from": "lobby", "to": OUTSIDE,
                         "travel_seconds": home_travel_seconds})
        _, wake_key = yield from sleep_until_waking(profile, wake_at)
        if overnight:
            if not storm_event.triggered:
                yield storm_event
            rain_key = expose_to_rain(code, outside_cause.get(code))
            commute_key = emit(
                env.now, EVENT["STAFF_COMMUTE_STARTED"], [code], None, causal_key=rain_key,
                payload={"from": OUTSIDE, "to": "lobby", "travel_seconds": commute_seconds,
                         "planned_hotel_arrival": int(hotel_arrival_target),
                         "reason": "storm_shelter_before_shift"})
            outside_cause[code] = commute_key
            yield env.timeout(commute_seconds)
        else:
            if env.now < commute_start:
                yield env.timeout(commute_start - env.now)
                accrue(code, env.now, {"fatigue": SLEEP_FATIGUE_EFFECT_PER_HOUR})
            commute_key = emit(
                env.now, EVENT["STAFF_COMMUTE_STARTED"], [code], None, causal_key=wake_key,
                payload={"from": OUTSIDE, "to": "lobby", "travel_seconds": commute_seconds,
                         "planned_hotel_arrival": int(hotel_arrival_target)})
            outside_cause[code] = commute_key
            travel_end = env.now + commute_seconds
            if not storm_event.triggered:
                result = yield env.any_of([env.timeout(commute_seconds), storm_event])
                if storm_event in result:
                    expose_to_rain(code, commute_key)
                    remaining = max(0, travel_end - env.now)
                    if remaining:
                        yield env.timeout(remaining)
            else:
                yield env.timeout(commute_seconds)
        accrue(code, env.now)
        profile["location_code"] = "lobby"
        hotel_arrival_key = emit(
            env.now, EVENT["STAFF_HOTEL_ARRIVAL"], [code], "lobby", causal_key=commute_key,
            payload={"from": OUTSIDE, "to": "lobby", "travel_seconds": commute_seconds})
        moved = yield from move_to(profile, meal_location, hotel_arrival_key)
        if not moved:
            raise RuntimeError(f"staff meal location is unreachable for {code}")
        meal_pressure = profile["needs"][PressureName.HUNGER.value]
        meal_threshold = PRESSURE_DEFINITIONS[PressureName.HUNGER].offers_at
        meal_weight = max(0.02, meal_pressure)
        skip_weight = max(0.02, 1 - meal_pressure)
        have_meal = rng.random() * (meal_weight + skip_weight) < meal_weight
        meal_options = [
            {"id": BootstrapOpportunityName.PRE_SHIFT_MEAL.value,
             "weight": round(meal_weight, 4),
             "eligible": meal_pressure >= meal_threshold},
            {"id": BootstrapOpportunityName.SKIP_OFFSITE_MEAL.value,
             "weight": round(skip_weight, 4),
             "eligible": True},
        ]
        have_meal = have_meal and meal_pressure >= meal_threshold
        meal_choice_key = emit(
            env.now, EVENT["CHOICE"], [code], meal_location, causal_key=hotel_arrival_key,
            payload={"offered": [{"id": item["id"], "weight": item["weight"]}
                                 for item in meal_options if item["eligible"]],
                     "eligible_pairs": [
                         {"id": BootstrapOpportunityName.PRE_SHIFT_MEAL.value,
                          "activity_code": ActivityName.EAT.value,
                          "intention_code": IntentionName.OBTAIN_FOOD.value,
                          "meal_window": BootstrapMealWindowName.PRE_SHIFT.value}
                         for item in meal_options if item["eligible"]
                         and item["id"] == BootstrapOpportunityName.PRE_SHIFT_MEAL.value
                     ] + [{"id": BootstrapOpportunityName.SKIP_OFFSITE_MEAL.value,
                           "activity_code": None, "intention_code": None}
                          for item in meal_options if item["eligible"]
                          and item["id"] == BootstrapOpportunityName.SKIP_OFFSITE_MEAL.value],
                     "selected": (BootstrapOpportunityName.PRE_SHIFT_MEAL.value if have_meal
                                  else BootstrapOpportunityName.SKIP_OFFSITE_MEAL.value),
                     "intention_code": IntentionName.OBTAIN_FOOD.value if have_meal else None,
                     "activity_code": ActivityName.EAT.value if have_meal else None,
                     "meal_window": BootstrapMealWindowName.PRE_SHIFT.value if have_meal else None,
                     "meal_time": int(meal_at) if have_meal else None,
                     "hunger_pressure": round(meal_pressure, 4),
                     "hunger_threshold": meal_threshold,
                     "planned_shift_arrival": int(shift.start_seconds),
                     "basis": BootstrapChoiceBasisName.PRE_SHIFT_HUNGER.value})
        pre_shift_ready_key = meal_choice_key
        if have_meal and env.now < meal_at:
            yield env.timeout(meal_at - env.now)
            accrue(code, env.now)
        if not have_meal:
            emit(env.now, EVENT["ACTIVITY_SKIPPED"], [code], meal_location,
                 causal_key=meal_choice_key,
                 payload={"activity_code": ActivityName.EAT.value,
                          "reason": "seeded_hunger_choice_skipped_pre_shift_meal",
                          "hunger_pressure": round(meal_pressure, 4),
                          "hunger_threshold": meal_threshold})
            pre_shift_ready_key = meal_choice_key
        else:
            profile["intention"] = IntentionName.OBTAIN_FOOD.value
            profile["intention_cause_key"] = meal_choice_key
        meal_start_key = emit(
            env.now, EVENT["ACTIVITY_STARTED"], [code], meal_location, causal_key=meal_choice_key,
            payload={"activity_code": ActivityName.EAT.value,
                     "meal_window": BootstrapMealWindowName.PRE_SHIFT.value,
                     "meal_time": int(env.now),
                     "last_meal_reference": profile.get("_last_meal_reference"),
                     "duration_seconds": meal_duration}) if have_meal else None
        if have_meal:
            yield env.timeout(meal_duration)
            accrue(code, env.now)
            hunger_before = profile["needs"][PressureName.HUNGER.value]
            hunger_effect = _EFFECTS[ActivityName.EAT.value][PressureName.HUNGER.value]
            profile["needs"][PressureName.HUNGER.value] = clamp_pressure(hunger_before + hunger_effect)
            meal_completion_key = emit(
                env.now, EVENT["ACTIVITY_COMPLETED"], [code], meal_location, causal_key=meal_start_key,
                payload={"activity_code": ActivityName.EAT.value,
                         "meal_window": BootstrapMealWindowName.PRE_SHIFT.value,
                         "meal_time": int(env.now - meal_duration),
                         "needs_before": {PressureName.HUNGER.value: hunger_before},
                         "needs_after": profile["needs"].copy(),
                         "last_meal_reference": profile.get("_last_meal_reference")})
            profile["_last_meal_reference"] = meal_completion_key
            pre_shift_ready_key = meal_completion_key
            if profile["needs"][PressureName.HUNGER.value] < meal_threshold:
                emit(env.now, EVENT["INTENTION_COMPLETED"], [code], meal_location,
                     causal_key=meal_completion_key,
                     payload={"intention_code": profile["intention"],
                              "pressure": PressureName.HUNGER.value,
                              "pressure_value": profile["needs"][PressureName.HUNGER.value],
                              "threshold": meal_threshold})
                profile["intention"] = None
                profile["intention_cause_key"] = None

        if profile["location_code"] != profile["post_code"]:
            yield from move_to(profile, profile["post_code"], pre_shift_ready_key)
        profile["location_code"] = profile["post_code"]
        post_ready_key = emit(env.now, EVENT["STAFF_ARRIVED"], [code], profile["post_code"],
                              causal_key=pre_shift_ready_key,
                              payload={"job_code": profile["job_code"],
                                       "schedule_code": profile["schedule_code"],
                                       "post_arrival": int(env.now),
                                       "shift_start": shift.start_seconds})
        profile["_bootstrap_post_ready_key"] = post_ready_key
        if env.now < shift.start_seconds:
            yield env.timeout(shift.start_seconds - env.now)
            accrue(code, env.now)
        shift_start_key = profile.get("_bootstrap_shift_start_key")
        if shift_start_key is not None:
            if profile["job_code"] == StaffJobName.COOK.value:
                yield from day_cook_post_until(profile, shift_start_key, shift.end_seconds)
            else:
                yield from staff_post_until(profile, shift_start_key, shift.end_seconds,
                                            "local_hydration_while_on_shift")

    env = simpy.Environment(initial_time=BOOTSTRAP_START)
    meal_orders = simpy.Store(env)
    storm_event = env.event()
    shift_end_events = {
        profile["code"]: env.event()
        for profile in people.values()
        if profile["role"] == "staff"
    }
    env.process(storm_process())
    env.process(staff_shift_transition_process())
    for profile in sorted(people.values(), key=lambda item: item["code"]):
        if profile["role"] == "guest":
            env.process(guest_process(profile))
        else:
            env.process(staff_process(profile))
    env.run(until=LIVE_START)
    shift_end_transitions = []
    shift_start_transitions = []
    for code, profile in people.items():
        accrue(code, LIVE_START)
        if profile["role"] == "staff":
            schedule = STAFF_SCHEDULE_DEFINITIONS[StaffScheduleName(profile["schedule_code"])]
            shift = STAFF_SHIFT_DEFINITIONS[schedule.shift]
            if shift.start_seconds == LIVE_START:
                shift_start_transitions.append((code, profile["post_code"], profile["schedule_code"],
                                                profile.get("_bootstrap_post_ready_key")))
            if shift.end_seconds == LIVE_START:
                shift_end_transitions.append((code, profile["post_code"], profile["schedule_code"],
                                              profile.get("_bootstrap_shift_start_key")))
            profile.pop("_bootstrap_post_ready_key", None)
            profile.pop("_bootstrap_shift_start_key", None)
        if profile["location_code"] == OUTSIDE:
            raise RuntimeError(f"bootstrap left {code} outside the hotel at 18:00")
        intention_code = profile.get("intention")
        if intention_code:
            intention = INTENTION_DEFINITIONS[IntentionName(intention_code)]
            pressure = intention.pressure.value
            threshold = PRESSURE_DEFINITIONS[intention.pressure].offers_at
            if profile["needs"].get(pressure, 0) < threshold:
                emit(LIVE_START, EVENT["INTENTION_UNSUPPORTED"], [code], profile["location_code"],
                     causal_key=profile.get("intention_cause_key"),
                     payload={"intention_code": intention_code, "pressure": pressure,
                              "pressure_value": profile["needs"][pressure], "threshold": threshold})
                profile["intention"] = None
                profile["intention_cause_key"] = None
        profile.pop("_traits", None)
        profile.pop("_returning", None)
        profile.pop("_bootstrap_shift_event_key", None)
        profile.pop("_bootstrap_shift_end_key", None)
        profile.pop("intention_cause_key", None)
        profile.pop("_weather_exposure_key", None)
        profile.pop("_last_meal_reference", None)
        profile.pop("_last_water_reference", None)
        profile.pop("bootstrap_public_locations", None)
    for code, post_code, schedule_code, causal_key in sorted(shift_end_transitions):
        emit(LIVE_START, EVENT["STAFF_SHIFT_ENDED"], [code], post_code,
             causal_key=causal_key,
             payload={"schedule_code": schedule_code, "shift_end": LIVE_START})
    for code, post_code, schedule_code, causal_key in sorted(shift_start_transitions):
        emit(LIVE_START, EVENT["STAFF_SHIFT_STARTED"], [code], post_code,
             causal_key=causal_key,
             payload={"schedule_code": schedule_code, "shift_start": LIVE_START})
    events.sort(key=lambda item: (item["time"], item["key"]))
    return {"people": people, "events": events, "simulation_time": LIVE_START,
            "storm_started_at": STORM_START}

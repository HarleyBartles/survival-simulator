"""Seeded, no-Jev hotel prehistory simulation ending at 18:00 on day one."""

from copy import deepcopy
from enum import StrEnum
from hashlib import sha256
import math
import random

import simpy

from world.codex import (ACTIVITY_DEFINITIONS, INTENTION_DEFINITIONS, PRESSURE_DEFINITIONS,
                         SETTING_DEFINITIONS, IntentionName, PersonState, PressureName, SettingName,
                         StaffJobName, StaffProfile, StaffSupervisor, STAFF_JOB_DEFINITIONS)
from world.pressures import clamp_pressure, integrate_pressure, seconds_to_threshold
from world.rules import build_options
from world.scenario_contract import BOOTSTRAP_START, LIVE_START, STORM_START


DAY_SECONDS = 24 * 60 * 60
OUTSIDE = "offsite"
SLEEP_RECOVERY_PER_HOUR = 0.072


class BootstrapOpportunityName(StrEnum):
    DAY_OUTING = "day_outing"

EVENT = {
    "STAY_STARTED": "guest_stay_started",
    "PRIOR_ROUTINE": "prior_day_activity_recorded",
    "CHOICE": "bootstrap_choice_made",
    "ACTIVITY_STARTED": "bootstrap_activity_started",
    "ACTIVITY_COMPLETED": "bootstrap_activity_completed",
    "INTENTION_COMPLETED": "bootstrap_intention_completed",
    "INTENTION_UNSUPPORTED": "bootstrap_intention_no_longer_supported",
    "OUTING_STARTED": "guest_day_outing_started",
    "OUTING_RETURNED": "guest_day_outing_returned",
    "CHECKIN_STARTED": "guest_travel_to_hotel_started",
    "CHECKIN_SCHEDULED": "guest_checkin_scheduled",
    "HOTEL_ARRIVAL": "guest_arrived_at_hotel",
    "CHECKIN_COMPLETED": "guest_checkin_completed",
    "WEATHER_EXPOSURE": "person_exposed_to_storm_rain",
    "STAFF_ARRIVED": "staff_arrived_for_shift",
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
        meal_time = day * DAY_SECONDS + rng.randint(17 * 3_600, 20 * 3_600)
        water_time = day * DAY_SECONDS + rng.randint(19 * 3_600, 22 * 3_600)
        wake_time = day * DAY_SECONDS + rng.randint(6 * 3_600, 9 * 3_600)
        leisure_time = day * DAY_SECONDS + rng.randint(18 * 3_600, 22 * 3_600)
        routine_locations = (public_locations if stay_days else
                             {name: [OUTSIDE] for name in ("food", "water", "recreation")})
        routine = [
            (meal_time, "meal", rng.choice(routine_locations["food"])),
            (water_time, "water", rng.choice(routine_locations["water"])),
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
    # The person is asleep from midnight. The first night of sleep is already
    # underway at the bootstrap boundary, so subtract its elapsed recovery.
    needs["fatigue"] = integrate_pressure(needs["fatigue"], -SLEEP_RECOVERY_PER_HOUR, 2 * 3_600)
    return needs


def simulate_bootstrap_day(profiles, locations, connections, seed):
    """Simulate compressed prior history and day one 00:00-18:00 without Jev.

    `profiles` contain identity, role, assigned room or staff post, and traits.
    The function returns final person state and causally linked event specs for
    persistence by the scenario bootstrap.
    """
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
    resources = {}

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
            profile["location_code"] = OUTSIDE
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

    def expose_to_rain(code, cause_key):
        profile = people[code]
        if profile["conditions"].get("wet"):
            return
        profile["conditions"]["wet"] = True
        emit(env.now, EVENT["WEATHER_EXPOSURE"], [code], None, causal_key=cause_key,
             payload={"condition": "wet", "cause": "outdoors_after_storm_start"})

    def storm_process():
        nonlocal storm_event
        yield env.timeout(STORM_START)
        storm_event.succeed()
        for profile in people.values():
            if profile["location_code"] == OUTSIDE:
                expose_to_rain(profile["code"], outside_cause.get(profile["code"]))

    def activity_options(profile):
        reachable = []
        for item in locations:
            code = item["code"]
            if code.startswith("room-") and code != profile["room_code"]:
                continue
            if _route(graph, profile["location_code"], code) is not None:
                reachable.append({"id": code, "name": item["name"], "activities": item["activities"],
                                  "capacities": item["capacities"],
                                  "access_roles": item.get("access_roles", ["guest", "staff"]),
                                  "known_to_roles": item.get("known_to_roles", []),
                                  "party_code": item.get("party_code"), "setting": item.get("setting")})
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
            staff_profile = StaffProfile(job_code=job_code, title=job.title,
                                         department=job.department, reports_to=supervisor)
        state = PersonState(
            id=profile["code"], name=profile["name"], role=profile["role"],
            staff_profile=staff_profile, party_code=profile.get("party_code") or None,
            age=profile["age"], gender=profile["gender"],
            conditions=profile["conditions"], location_id=profile["location_code"],
            known_location_codes=profile.get("known_location_codes", []),
            needs=profile["needs"], traits=profile["traits"],
        )
        return build_options(state, reachable,
                             reachable_location_codes={item["id"] for item in reachable})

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
        return min(waits, default=LIVE_START - env.now)

    def sleep_until_waking(profile):
        code = profile["code"]
        rng = rngs[code]
        wake_at = rng.randint(6 * 3_600, 9 * 3_600)
        sleep_seconds = max(0, wake_at - env.now)
        if sleep_seconds:
            yield env.timeout(sleep_seconds)
            accrue(code, env.now, {"fatigue": -SLEEP_RECOVERY_PER_HOUR})
        wake_key = emit(env.now, EVENT["WOKE"], [code], profile.get("location_code"),
                        payload={"sleep_completed_at": int(env.now)})
        return wake_at, wake_key

    def hotel_routine(profile, decision_parent):
        code = profile["code"]
        while env.now < STORM_START:
            options = activity_options(profile)
            if not options:
                review = min(next_need_review(profile), STORM_START - env.now)
                if review <= 0:
                    return
                yield env.timeout(review)
                accrue(code, env.now)
                continue
            selected, offered = choose_option(profile, options)
            option = selected[2]
            previous_intention = profile.get("intention")
            profile["intention"] = option.intention_code.value
            choice_key = emit(env.now, EVENT["CHOICE"], [code], profile["location_code"],
                              causal_key=decision_parent,
                              payload={"offered": offered, "eligible_pairs": pair_evidence(options),
                                       "selected": option.id,
                                       "prior_intention": previous_intention,
                                       "intention_code": profile["intention"],
                                       "activity_code": option.activity_code,
                                       "basis": "need_pressure_weighted_seeded_choice"})
            profile["intention_cause_key"] = choice_key
            target = option.target_location_id or profile["location_code"]
            if option.target_location_id:
                yield from move_to(profile, target, choice_key)
            start_key = emit(env.now, EVENT["ACTIVITY_STARTED"], [code], target,
                             causal_key=choice_key,
                             payload={"activity_code": option.activity_code, "setting": option.setting,
                                      "target": target,
                                      "duration_seconds": option.estimated_duration_seconds})
            resource_key = (target, option.activity_code)
            if resource_key not in resources:
                capacity = max(1, location_by_code[target].get("capacities", {}).get(option.activity_code, 1))
                resources[resource_key] = simpy.Resource(env, capacity=capacity)
            with resources[resource_key].request() as request:
                yield request
                accrue(code, env.now)
                yield env.timeout(option.estimated_duration_seconds)
            accrue(code, env.now, _ONGOING_EFFECTS_PER_HOUR.get(option.activity_code))
            for need, effect in _EFFECTS.get(option.activity_code, {}).items():
                profile["needs"][need] = clamp_pressure(profile["needs"].get(need, 0) + effect)
            profile["location_code"] = target
            completion_key = emit(env.now, EVENT["ACTIVITY_COMPLETED"], [code], target,
                                  causal_key=start_key,
                                  payload={"activity_code": option.activity_code, "setting": option.setting,
                                           "target": target,
                                           "needs_after": profile["needs"]})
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
            yield from sleep_until_waking(profile)
            # Arrival completes by 17:50, leaving time to enter the assigned room.
            completion = rng.randint(12 * 3_600, 17 * 3_600 + 40 * 60)
            travel = rng.randint(12 * 60, 35 * 60)
            departure = max(env.now, completion - travel - 8 * 60)
            if env.now < departure:
                yield env.timeout(departure - env.now)
            checkin_key = emit(env.now, EVENT["CHECKIN_STARTED"], [code], None,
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
            if planned_return > STORM_START:
                yield storm_event
                expose_to_rain(code, return_key)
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

    def staff_process(profile):
        code = profile["code"]
        rng = rngs[code]
        yield from sleep_until_waking(profile)
        arrival = rng.randint(9 * 3_600, 15 * 3_600 + 30 * 60)
        if env.now < arrival:
            yield env.timeout(arrival - env.now)
        profile["location_code"] = profile["post_code"]
        emit(env.now, EVENT["STAFF_ARRIVED"], [code], profile["post_code"],
             payload={"job_code": profile["job_code"], "shift_arrival": int(env.now)})

    env = simpy.Environment(initial_time=BOOTSTRAP_START)
    storm_event = env.event()
    env.process(storm_process())
    for profile in sorted(people.values(), key=lambda item: item["code"]):
        if profile["role"] == "guest":
            env.process(guest_process(profile))
        else:
            env.process(staff_process(profile))
    env.run(until=LIVE_START)
    for code, profile in people.items():
        accrue(code, LIVE_START)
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
        profile.pop("intention_cause_key", None)
        profile.pop("bootstrap_public_locations", None)
    events.sort(key=lambda item: (item["time"], item["key"]))
    return {"people": people, "events": events, "simulation_time": LIVE_START,
            "storm_started_at": STORM_START}

"""Materialize deterministic initial state before setup SimPy processes start."""

from copy import deepcopy
from dataclasses import dataclass
from hashlib import sha256
import random
from typing import Any, Callable

from world.codex import (ACTIVITY_DEFINITIONS, PRESSURE_DEFINITIONS, ActivityName,
                         PressureName, StaffScheduleName, STAFF_SCHEDULE_DEFINITIONS,
                         STAFF_SHIFT_DEFINITIONS)
from world.pressures import integrate_pressure
from world.scenarios.contracts import BOOTSTRAP_START, SECONDS_PER_DAY
from world.scenarios.bootstrap_contract import EVENT


DAY_SECONDS = SECONDS_PER_DAY
OUTSIDE = "offsite"
SLEEP_FATIGUE_EFFECT_PER_HOUR = ACTIVITY_DEFINITIONS[ActivityName.SLEEP].ongoing_effects_per_hour[
    PressureName.FATIGUE]
_RATES_PER_HOUR = {name.value: definition.growth_per_hour
                   for name, definition in PRESSURE_DEFINITIONS.items()}


@dataclass(frozen=True)
class BootstrapInitialState:
    people: dict[str, dict[str, Any]]
    rngs: dict[str, random.Random]
    events: list[dict[str, Any]]
    last_updated: dict[str, int]
    outside_cause: dict[str, str]


def _person_rng(seed, code):
    digest = sha256(f"{seed}:hotel-bootstrap:{code}".encode("utf-8")).digest()
    return random.Random(int.from_bytes(digest[:8], "big"))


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
        needs["fatigue"] = integrate_pressure(
            needs["fatigue"], SLEEP_FATIGUE_EFFECT_PER_HOUR, 2 * 3_600)
    profile["_last_meal_reference"] = last_reference.get("meal")
    profile["_last_water_reference"] = last_reference.get("water")
    return needs


def initialize_bootstrap_state(profiles, seed, *, initial_history_builder: Callable):
    """Create copied person state, seeded streams and initial event specs in input order."""
    people = {profile["code"]: deepcopy(profile) for profile in profiles}
    events = []
    rngs = {code: _person_rng(seed, code) for code in people}
    last_updated = {code: BOOTSTRAP_START for code in people}
    outside_cause = {}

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
        profile["needs"] = initial_history_builder(profile, rng, profile["stay_days"], events)
        profile["_traits"] = profile.get("traits", {})
        profile["_returning"] = False

    def add_scheduled_event(kind, profile, payload):
        event_key = f"bootstrap:{len(events) + 1:08}"
        events.append({"key": event_key, "time": int(BOOTSTRAP_START), "kind": kind,
                       "actors": [profile["code"]], "location": None,
                       "causal_key": None, "payload": payload})
        return event_key

    for profile in people.values():
        if profile["bootstrap_mode"] == "same_day_checkin":
            outside_cause[profile["code"]] = add_scheduled_event(
                EVENT["CHECKIN_SCHEDULED"], profile,
                {"reason": "booked_to_arrive_on_day_one"})
        elif profile["role"] == "staff":
            outside_cause[profile["code"]] = add_scheduled_event(
                EVENT["STAFF_SHIFT_SCHEDULED"], profile,
                {"schedule_code": profile["schedule_code"],
                 "shift_code": STAFF_SCHEDULE_DEFINITIONS[
                     StaffScheduleName(profile["schedule_code"])].shift.value})

    return BootstrapInitialState(people, rngs, events, last_updated, outside_cause)

"""Shared offsite meal process used by bootstrap guest arrival and outing paths."""

from world.codex import ACTIVITY_DEFINITIONS, PRESSURE_DEFINITIONS, ActivityName, IntentionName, PressureName
from world.pressures import clamp_pressure
from world.scenarios.bootstrap_contract import EVENT, BootstrapOpportunityName
from world.scenarios.bootstrap_initial_state import OUTSIDE


def offsite_meal(profile, meal_window, latest_completion_at, decision_parent, *,
                 env, rng, meal_windows, emit, accrue):
    """Yield the existing seeded offsite meal choice and timed outcome sequence."""
    window_start, window_end = dict(meal_windows)[meal_window]
    duration = ACTIVITY_DEFINITIONS[ActivityName.EAT].duration_seconds
    earliest = max(env.now, window_start)
    latest = min(window_end - duration, latest_completion_at - duration)
    if earliest > latest:
        return None
    meal_at = rng.randint(earliest, latest)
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
    selected = options[0] if rng.random() * total < meal_weight else options[1]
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
    effect = ACTIVITY_DEFINITIONS[ActivityName.EAT].effect[PressureName.HUNGER]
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

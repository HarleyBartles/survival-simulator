"""Pure person-scoped D1 projection for travel to known drinking water."""

from world.codex import (
    ACTIVITY_DEFINITIONS,
    PRESSURE_DEFINITIONS,
    ActivityInterruptionContext,
    ActivityName,
    DecisionOption,
    IntentionName,
    PressureName,
    SettingName,
    WaterRouteLeg,
)
from world.room_use import personal_room_use_allowed


def water_source_option_provider(context, offerings):
    """Project this owner's current eligible sources into frozen travel choices."""
    person = context.owner_state
    thirst = PressureName.THIRST
    if (person.needs.get(thirst.value, 0) < PRESSURE_DEFINITIONS[thirst].offers_at
            or person.pressure_deferrals.get(thirst) is not None):
        return ()
    activity = ACTIVITY_DEFINITIONS[ActivityName.TRAVEL_TO_WATER_SOURCE]
    current_activity = context.values.get("current_activity")
    interruption = (ActivityInterruptionContext.model_validate(current_activity)
                    if current_activity is not None else None)
    if interruption is not None and not context.values.get("current_activity_interruptible", False):
        return ()
    if (context.values.get("active_role_work_obligation", False)
            and not activity.may_precede_due_work):
        return ()

    locations = {item["id"]: item for item in context.visible_locations}
    options = []
    drink = ACTIVITY_DEFINITIONS[ActivityName.DRINK_WATER]
    for source in offerings:
        target_code = source["location_id"]
        target = locations.get(target_code)
        if (target is None or target_code == person.location_id
                or target_code not in person.known_location_codes
                or target_code not in context.reachable_location_codes
                or ActivityName.DRINK_WATER.value not in target.get("activities", [])
                or person.role not in target.get("access_roles", ["guest", "staff"])
                or not personal_room_use_allowed(
                    role=person.role, party_code=person.party_code,
                    location=target, personal_room_code=person.personal_room_code)
                or (person.role == "guest" and target.get("party_code")
                    and target["party_code"] != person.party_code)
                or (person.role == "staff" and target.get("sleeping_capacity") is not None)):
            continue
        setting = SettingName(target.get("setting"))
        if not any(item.role == person.role and setting in item.settings
                   for item in drink.eligible_contexts):
            continue
        route = source["route"]
        route_seconds = sum(leg["travel_seconds"] for leg in route)
        if (not route or route[-1]["destination_location_id"] != target_code
                or route[0]["origin_location_id"] != person.location_id or route_seconds <= 0):
            continue
        options.append(DecisionOption(
            id=f"travel-to-water:{target_code}:{source['evidence_id']}",
            kind="travel_to_water", target_location_id=target_code,
            activity_code=ActivityName.TRAVEL_TO_WATER_SOURCE.value,
            interrupts_activity=interruption, intention_code=IntentionName.GET_WATER,
            setting=setting.value,
            water_source_evidence_id=source["evidence_id"],
            water_source_event_sequence=source["event_sequence"],
            water_route=[WaterRouteLeg.model_validate(leg) for leg in route],
            reason=(f"Your thirst pressure is {person.needs[thirst.value]:.2f}; you personally experienced "
                    f"water at {target['name']}, know the location, and can reach and access it. "
                    "Travel will not reduce thirst; you will decide again there."),
            label=f"Travel to {target['name']} for water",
            estimated_duration_seconds=route_seconds,
        ))
    return tuple(options)


def water_source_option_eligible(option, _context, offerings):
    """Require the frozen choice's owner evidence and route to remain current."""
    if not isinstance(option, DecisionOption) or option.kind != "travel_to_water":
        return False
    source = next((item for item in offerings
                   if item["evidence_id"] == option.water_source_evidence_id
                   and item["event_sequence"] == option.water_source_event_sequence
                   and item["location_id"] == option.target_location_id), None)
    return (source is not None and source["route"] == [
        leg.model_dump(mode="json") for leg in option.water_route
    ])

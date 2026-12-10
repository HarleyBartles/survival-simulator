"""Deterministic eligibility rules for person-specific opportunities."""

from world.codex import (ACTIVITY_DEFINITIONS, CODEX, CONDITION_DEFINITIONS, CONTRACT_ID,
                         CONTRACT_VERSION, PRESSURE_DEFINITIONS, SETTING_DEFINITIONS,
                         TRAIT_DEFINITIONS, ActivityName, DecisionOption, SettingName,
                         DecisionPacket, PersonState)
from world.knowledge import EvidenceRecord, KnownEvidence


def project_knowledge(owner_id, evidence, as_of):
    """Return this person's evidence available by a simulation-time boundary."""
    records = [EvidenceRecord.model_validate(item.model_dump() if hasattr(item, "model_dump") else item)
               for item in evidence]
    records = [item for item in records if item.owner_id == owner_id and item.learned_at <= as_of]
    records.sort(key=lambda item: (item.learned_at, item.source, item.subject_id, item.predicate))
    return [KnownEvidence.model_validate(item.model_dump(exclude={"owner_id"}))
            for item in records[-30:]]


def _value(item, key):
    return getattr(item, key) if hasattr(item, key) else item[key]


def build_options(person: PersonState, locations: list[dict]) -> list[DecisionOption]:
    """Match pressures to catalogued activities in accessible, reachable spaces."""
    options = []
    for location in sorted(locations, key=lambda item: item["id"]):
        try:
            setting_name = SettingName(location.get("setting"))
            if setting_name not in SETTING_DEFINITIONS:
                raise ValueError(setting_name.value)
        except ValueError as error:
            raise ValueError(f"Location {location['id']} uses undeclared setting {location.get('setting')!r}") from error
        declared_activities = []
        for activity_code in sorted(set(location.get("activities", []))):
            try:
                activity_name = ActivityName(activity_code)
                if activity_name not in ACTIVITY_DEFINITIONS:
                    raise ValueError(activity_code)
                declared_activities.append((activity_code, activity_name))
            except ValueError as error:
                raise ValueError(f"Location {location['id']} offers undeclared activity {activity_code!r}") from error
        if person.role not in location.get("access_roles", ["guest", "staff"]):
            continue
        if (person.role == "guest" and location.get("party_code")
                and location["party_code"] != person.party_code):
            continue
        for activity_code, activity_name in declared_activities:
            definition = ACTIVITY_DEFINITIONS[activity_name]
            pressure_name = definition.pressure
            threshold = PRESSURE_DEFINITIONS[pressure_name].offers_at
            pressure = person.needs.get(pressure_name)
            if pressure is None or not threshold <= pressure <= 1:
                continue
            same_location = location["id"] == person.location_id
            if same_location:
                label = definition.local_label
                option_kind = activity_name.value
                target = None
            else:
                label = definition.remote_label.format(location=location["name"])
                option_kind = "go_to_activity"
                target = location["id"]
            setting = setting_name.value
            setting_definition = SETTING_DEFINITIONS[setting_name]
            label = f"{label} ({setting_definition.meaning})"
            options.append(DecisionOption(
                id=f"{activity_name.value}:{target or location['id']}",
                kind=option_kind,
                target_location_id=target,
                activity_code=activity_name.value,
                setting=setting,
                reason=(f"{pressure_name.value} pressure is {pressure:.2f}, meeting threshold {threshold:.2f}; "
                        f"{activity_name.value} is offered in the {setting} setting"),
                label=label,
                estimated_duration_seconds=definition.duration_seconds,
            ))
    return options


def build_packet(request_id, simulation_time, person, locations, evidence):
    options = build_options(person, locations)
    if not options:
        raise ValueError("a person without an eligible opportunity has no decision packet")
    return DecisionPacket(
        request_id=request_id,
        contract_id=CONTRACT_ID,
        contract_version=CONTRACT_VERSION,
        simulation_time=simulation_time,
        terms=CODEX,
        person=person,
        pressure_definitions=PRESSURE_DEFINITIONS,
        trait_definitions=TRAIT_DEFINITIONS,
        condition_definitions=CONDITION_DEFINITIONS,
        activity_definitions={ActivityName(option.activity_code): ACTIVITY_DEFINITIONS[ActivityName(option.activity_code)]
                              for option in options},
        setting_definitions={SettingName(option.setting): SETTING_DEFINITIONS[SettingName(option.setting)]
                             for option in options},
        known_evidence=project_knowledge(person.id, evidence, as_of=simulation_time),
        options=options,
    )

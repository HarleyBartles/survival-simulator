"""Initial event, evidence, and task specifications for a constructed Run."""

from collections import defaultdict

from world.codex import (
    PersonHistoryEventName,
    PartyMealEventName,
    ScenarioEventName,
    STAFF_WORK_DEFINITIONS,
    StaffDutyStateName,
    StaffJobName,
    StaffWorkCreationModeName,
    StaffWorkEventName,
    StaffWorkStatusName,
    StaffWorkTargetScopeName,
    staff_duty_context,
)
from world.knowledge import EvidenceKind, EvidencePredicate
from world.models import Person
from world.scenarios.bootstrap_events import _remap_bootstrap_event_references
from world.scenarios.contracts import STORM_START_EVENT_KEY
from world.bootstrap import EVENT as BOOTSTRAP_EVENT


def build_initial_world_fact_specs(*, bootstrap_events, bootstrap_event_key_maps,
                                   people_by_code, locations, resolved_schedule,
                                   bootstrap_ruleset, ratio_scenario, start_time, storm_time):
    """Assemble persisted fact specs from already-materialized scenario state."""
    event_specs = []
    evidence_specs = []
    for generated in bootstrap_events:
        priority = 0 if generated["key"] == STORM_START_EVENT_KEY else 2
        spec = {**generated, "priority": priority}
        event_specs.append(spec)
        if generated["actors"] and generated["kind"] in {
                BOOTSTRAP_EVENT["STAY_STARTED"], BOOTSTRAP_EVENT["PRIOR_ROUTINE"],
                BOOTSTRAP_EVENT["CHOICE"], BOOTSTRAP_EVENT["ACTIVITY_COMPLETED"],
                BOOTSTRAP_EVENT["INTENTION_COMPLETED"], BOOTSTRAP_EVENT["INTENTION_UNSUPPORTED"],
                BOOTSTRAP_EVENT["OUTING_STARTED"], BOOTSTRAP_EVENT["OUTING_RETURNED"],
                BOOTSTRAP_EVENT["HOTEL_ARRIVAL"], BOOTSTRAP_EVENT["CHECKIN_COMPLETED"],
                BOOTSTRAP_EVENT["STAFF_SHIFT_SCHEDULED"], BOOTSTRAP_EVENT["STAFF_SHIFT_IN_PROGRESS"],
                BOOTSTRAP_EVENT["STAFF_SHIFT_STARTED"], BOOTSTRAP_EVENT["STAFF_SHIFT_ENDED"],
                BOOTSTRAP_EVENT["STAFF_COMMUTE_STARTED"],
                BOOTSTRAP_EVENT["STAFF_HOTEL_ARRIVAL"], BOOTSTRAP_EVENT["STAFF_OFFSITE_ARRIVAL"],
                BOOTSTRAP_EVENT["WEATHER_EXPOSURE"],
                BOOTSTRAP_EVENT["WOKE"]}:
            actor = generated["actors"][0]
            if actor in people_by_code:
                generated_payload = generated["payload"]
                if bootstrap_event_key_maps is not None:
                    lane = ("guest" if people_by_code[actor].role == Person.Role.GUEST else "staff")
                    lane_key_map = bootstrap_event_key_maps[lane]
                    if generated["key"] not in lane_key_map.values():
                        raise ValueError("Bootstrap event evidence has an unmapped event key")
                    generated_payload = _remap_bootstrap_event_references(
                        generated_payload, lane_key_map)
                evidence_specs.append({"event_key": generated["key"], "owner": people_by_code[actor],
                                      "subject_kind": "event", "subject_code": generated["key"],
                                      "predicate": generated["kind"], "value": generated_payload,
                                      "kind": EvidenceKind.EXPERIENCED.value,
                                      "source": "seeded_bootstrap_simulation",
                                      "learned_at": generated["time"],
                                      "effective_at": generated["time"]})

    guest_parties = defaultdict(list)
    for person in people_by_code.values():
        if person.role == Person.Role.GUEST and person.party_code:
            guest_parties[person.party_code].append(person)
    meal_schedule = {name.value: {"opens_at_seconds": window.start_seconds,
                                  "closes_at_seconds": window.end_seconds}
                     for name, window in resolved_schedule.meal_windows.items()}
    for party_code, members in sorted(guest_parties.items()):
        members.sort(key=lambda person: person.code)
        member_codes = [person.code for person in members]
        event_key = f"guest-checkin-information:{party_code}"
        event_specs.append({"key": event_key, "time": start_time, "priority": 7,
                            "kind": PartyMealEventName.CHECKIN_INFORMATION_PROVIDED.value,
                            "actors": member_codes,
                            "location": None,
                            "payload": {"party_code": party_code, "party_member_codes": member_codes,
                                        "meal_service_schedule": meal_schedule,
                                        "source": "hotel_checkin_information"}})
        for person in members:
            evidence_specs.extend((
                {"event_key": event_key, "owner": person,
                 "subject_kind": "world", "subject_code": party_code,
                 "predicate": EvidencePredicate.PARTY_ROSTER.value,
                 "value": {"member_codes": member_codes},
                 "kind": EvidenceKind.REPORTED.value, "source": "hotel_checkin_information",
                 "learned_at": start_time, "effective_at": start_time},
                {"event_key": event_key, "owner": person,
                 "subject_kind": "world", "subject_code": "hotel",
                 "predicate": EvidencePredicate.MEAL_SERVICE_SCHEDULE.value,
                 "value": meal_schedule,
                 "kind": EvidenceKind.REPORTED.value, "source": "hotel_checkin_information",
                 "learned_at": start_time, "effective_at": start_time},
            ))

    manager = (next(person for person in people_by_code.values()
                    if person.job_code == StaffJobName.HOTEL_MANAGER.value)
               if ratio_scenario else people_by_code["staff-manager"])
    staff = [person for person in people_by_code.values()
             if person.role == Person.Role.STAFF and person != manager]
    accommodation_policy_key = "staff-accommodation-policy"
    event_specs.append({
        "key": accommodation_policy_key, "time": start_time, "priority": 7,
        "kind": ScenarioEventName.STAFF_ACCOMMODATION_POLICY_PROVIDED.value,
        "actors": sorted(person.code for person in people_by_code.values()
                          if person.role == Person.Role.STAFF),
        "location": None,
        "payload": {"service": "staff_accommodation", "location_code": "reception",
                    "source": "hotel_staff_accommodation_policy"},
    })
    for person in people_by_code.values():
        if person.role == Person.Role.STAFF:
            evidence_specs.append({
                "event_key": accommodation_policy_key, "owner": person,
                "subject_kind": "world", "subject_code": "hotel",
                "predicate": EvidencePredicate.STAFF_ACCOMMODATION_POLICY.value,
                "value": {"service": "staff_accommodation", "location_code": "reception"},
                "kind": EvidenceKind.REPORTED.value,
                "source": "hotel_staff_accommodation_policy",
                "learned_at": start_time, "effective_at": start_time,
            })
    task_specs = []
    for template_code, definition in STAFF_WORK_DEFINITIONS.items():
        if definition.creation_mode == StaffWorkCreationModeName.DEMAND_DRIVEN:
            continue
        eligible_people = [person for person in people_by_code.values()
                           if person.job_code in {job.value for job in definition.eligible_jobs}]
        eligible_people.sort(key=lambda person: person.code)
        if not eligible_people and not ratio_scenario:
            raise ValueError(f"Staff work {template_code.value!r} has no eligible staff in this scenario")
        if definition.target_scope == StaffWorkTargetScopeName.FIXED_LOCATION:
            target_codes = [definition.location_code]
        elif definition.target_scope == StaffWorkTargetScopeName.GUEST_ROOMS:
            target_codes = sorted(location.code for location in locations.values() if location.party_code)
        else:
            raise ValueError(f"Unsupported staff work target scope {definition.target_scope!r}")
        if not target_codes:
            raise ValueError(f"Staff work {template_code.value!r} resolved no target locations")
        for target_code in target_codes:
            for occurrence in range(definition.occurrence_count):
                task_code = (f"{template_code.value}:{occurrence + 1:03}"
                             if definition.target_scope == StaffWorkTargetScopeName.FIXED_LOCATION else
                             f"{template_code.value}:{target_code}:{occurrence + 1:03}")
                available_at = definition.first_available_at + occurrence * definition.recurrence_interval_seconds
                expires_at = available_at + definition.recurrence_interval_seconds
                event_key = f"task-available:{task_code}" if available_at == start_time else None
                status = (StaffWorkStatusName.AVAILABLE.value if available_at <= start_time
                          else StaffWorkStatusName.SCHEDULED.value)
                task_specs.append({"code": task_code, "template_code": template_code.value,
                                   "status": status, "target": target_code,
                                   "available_at": available_at, "expires_at": expires_at,
                                   "event_key": event_key})
                if event_key:
                    active_workers = [person for person in eligible_people
                                      if staff_duty_context(person.staff_schedule_code, available_at)[1]
                                      != StaffDutyStateName.OFF_SHIFT]
                    active_worker_codes = {person.code for person in active_workers}
                    active_supervisor_codes = {
                        person.supervisor.code for person in active_workers if person.supervisor_id
                        and staff_duty_context(person.supervisor.staff_schedule_code, available_at)[1]
                        != StaffDutyStateName.OFF_SHIFT
                    }
                    event_specs.append({"key": event_key, "time": available_at, "priority": 8,
                                        "kind": StaffWorkEventName.AVAILABLE.value,
                                        "actors": sorted(active_worker_codes | active_supervisor_codes),
                                        "location": target_code,
                                        "payload": {"task_id": task_code, "task_code": template_code.value,
                                                    "available_at": available_at}})
    road_report_key = "road-closure-report"
    event_specs.append({"key": road_report_key, "time": storm_time, "priority": 1,
                        "kind": "road_closure_report_received", "actors": [manager.code],
                        "location": "manager-office",
                        "payload": {"road_status": "closed", "source": "weather_service"}})
    evidence_specs.append({"event_key": road_report_key, "owner": manager, "subject_kind": "world",
                           "subject_code": "road", "predicate": "status", "value": "closed",
                           "kind": EvidenceKind.REPORTED.value, "source": "weather_service_update",
                           "learned_at": storm_time, "effective_at": storm_time})
    staff_arrival_times = {
        event["actors"][0]: event["time"] for event in bootstrap_events
        if event["kind"] == BOOTSTRAP_EVENT["STAFF_HOTEL_ARRIVAL"]
    }
    briefing_key = "manager-staff-road-briefing"
    briefing_time = max(storm_time + 300, max(staff_arrival_times.values()))
    event_specs.append({"key": briefing_key, "time": briefing_time, "priority": 3,
                        "kind": "manager_shared_road_closure_internally",
                        "actors": [manager.code, *(person.code for person in staff)],
                        "location": None, "causal_key": road_report_key,
                        "payload": {"road_status": "closed", "recipients": [person.code for person in staff]}})
    for person in staff:
        evidence_specs.append({"event_key": briefing_key, "owner": person, "subject_kind": "world",
                               "subject_code": "road", "predicate": "status", "value": "closed",
                               "kind": EvidenceKind.REPORTED.value, "source": "manager_internal_briefing",
                               "learned_at": briefing_time, "effective_at": storm_time})
    event_specs.append({"key": "simulation-start", "time": start_time, "priority": 9,
                        "kind": "simulation_started", "actors": [], "location": None,
                        "payload": {"clock": "18:00:00", "storm_shelter": True,
                                    "bootstrap_ruleset": bootstrap_ruleset}})
    for person in people_by_code.values():
        event_specs.append({
            "key": f"person-state-init:{person.code}", "time": start_time, "priority": 8,
            "kind": PersonHistoryEventName.INITIALIZED.value, "actors": [person.code],
            "location": person.location.code, "person": person,
            "payload": {"activity_state": "none"},
        })

    return event_specs, evidence_specs, task_specs

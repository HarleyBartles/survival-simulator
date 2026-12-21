"""Persist bootstrap people, history, tasks and evidence in established order."""

from world.codex import StaffJobName
from world.models import Evidence, MealCookSlot, Person, StaffTask, WorldEvent
from world.scenarios.contracts import LIVE_START, STORM_START
from world.scenarios.initial_world_facts import build_initial_world_fact_specs


def persist_bootstrap(run, inputs, layout, bootstrap_result, *, ordered_event_specs, event_builder):
    locations = layout["locations"]
    bootstrap = bootstrap_result["bootstrap"]
    bootstrap_event_key_maps = bootstrap_result["bootstrap_event_key_maps"]
    people_by_code = {}
    for profile in bootstrap_result["profiles"]:
        state = bootstrap["people"][profile["code"]]
        supervisor = people_by_code.get(profile.get("supervisor_code"))
        people_by_code[profile["code"]] = Person.objects.create(
            run=run, code=profile["code"], party_code=profile["party_code"], name=profile["name"],
            role=profile["role"], job_code=profile["job_code"], supervisor=supervisor, age=profile["age"],
            staff_schedule_code=profile.get("schedule_code"),
            gender=profile["gender"], location=locations[state["location_code"]],
            known_location_codes=profile["known_location_codes"],
            conditions=state["conditions"], hunger=state["needs"]["hunger"],
            thirst=state["needs"]["thirst"], fatigue=state["needs"]["fatigue"],
            recreation=state["needs"]["recreation"], perceived_danger=state["needs"]["danger"],
            traits=profile["traits"], intention=state.get("intention") or "",
        )
    MealCookSlot.objects.bulk_create([
        MealCookSlot(run=run, cook=person, slot_number=slot_number)
        for person in people_by_code.values() if person.job_code == StaffJobName.COOK.value
        for slot_number in range(1, run.meal_slot_capacity + 1)
    ])
    event_specs, evidence_specs, task_specs = build_initial_world_fact_specs(
        bootstrap_events=bootstrap["events"], bootstrap_event_key_maps=bootstrap_event_key_maps,
        people_by_code=people_by_code, locations=locations, resolved_schedule=inputs.resolved_schedule,
        bootstrap_ruleset=run.bootstrap_ruleset,
        ratio_scenario=inputs.ratio_scenario,
        start_time=run.simulation_time,
        storm_time=STORM_START,
    )
    event_specs = ordered_event_specs(event_specs)
    sequence_by_key = {item["key"]: sequence for sequence, item in enumerate(event_specs, start=1)}
    if bootstrap_event_key_maps is not None:
        mapped_bootstrap_keys = {
            key for lane_key_map in bootstrap_event_key_maps.values()
            for key in lane_key_map.values()
        }
        if not mapped_bootstrap_keys.issubset(sequence_by_key):
            raise ValueError("Capacity-study bootstrap event-key map is incomplete after merge")
    WorldEvent.objects.bulk_create([event_builder(run, item, sequence_by_key, locations)
                                    for item in event_specs])
    coverage_sequence = max(
        item.sequence for item in run.events.filter(simulation_time=LIVE_START)
    )
    run.history_contract_version = 1
    run.history_coverage_from = LIVE_START
    run.history_coverage_through = LIVE_START
    run.history_coverage_through_sequence = coverage_sequence
    run.save(update_fields=["history_contract_version", "history_coverage_from",
                            "history_coverage_through", "history_coverage_through_sequence"])
    persisted_events = {event.sequence: event for event in run.events.all()}
    event_by_key = {key: persisted_events[sequence] for key, sequence in sequence_by_key.items()}
    StaffTask.objects.bulk_create([
        StaffTask(run=run, code=item["code"], template_code=item["template_code"], status=item["status"],
                  target=locations[item["target"]], available_at=item["available_at"],
                  expires_at=item["expires_at"],
                  causal_event=event_by_key.get(item["event_key"]))
        for item in task_specs
    ])
    Evidence.objects.bulk_create([
        Evidence(run=run, owner=item["owner"], event=event_by_key[item["event_key"]],
                 subject_kind=item["subject_kind"], subject_code=item["subject_code"],
                 predicate=item["predicate"], value=item["value"], kind=item["kind"],
                 source=item["source"], learned_at=item["learned_at"], effective_at=item["effective_at"])
        for item in evidence_specs
    ])
    return run

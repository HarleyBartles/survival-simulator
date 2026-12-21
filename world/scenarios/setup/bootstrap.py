"""Build initial profiles and bootstrap state without changing lane semantics."""

from world.models import Person
from world.scenarios.bootstrap_inputs import build_scenario_bootstrap_inputs


def build_bootstrap(inputs, layout, *, scenario, bootstrap_simulator, supervisor_first_roster):
    parties = layout["parties"]
    locations = layout["locations"]
    public_locations = {"food": ["restaurant"], "recreation": ["lounge"]}
    bootstrap_inputs = build_scenario_bootstrap_inputs(
        parties=parties,
        profile_roster=(supervisor_first_roster(inputs.roster)
                        if inputs.ratio_scenario else inputs.roster),
        locations=locations,
        layout_connections=layout["layout_specs"]["connections"],
        profile_rng=layout["profile_rng"],
        fake=layout["fake"],
        seed=inputs.seed,
        ratio_scenario=inputs.ratio_scenario,
        capacity_study_scenario=inputs.capacity_study_scenario,
        public_locations=public_locations,
        meal_window_items=inputs.resolved_schedule.meal_windows.items(),
    )
    profiles = bootstrap_inputs["profiles"]
    profile_inputs = bootstrap_inputs["profile_inputs"]
    bootstrap_locations = bootstrap_inputs["bootstrap_locations"]
    bootstrap_connections = bootstrap_inputs["bootstrap_connections"]
    meal_windows = bootstrap_inputs["meal_windows"]

    def simulate_bootstrap(profiles_to_bootstrap):
        return bootstrap_simulator(
            profiles_to_bootstrap, bootstrap_locations, bootstrap_connections, inputs.seed,
            meal_slot_capacity=inputs.meal_slot_capacity,
            meal_preparation_seconds=inputs.meal_preparation_seconds,
            meal_windows=meal_windows,
        )

    if inputs.capacity_study_scenario:
        guest_bootstrap = simulate_bootstrap([
            profile for profile in profile_inputs if profile["role"] == Person.Role.GUEST
        ])
        staff_bootstrap = simulate_bootstrap([
            profile for profile in profile_inputs if profile["role"] == Person.Role.STAFF
        ])
        from world.scenarios.bootstrap_events import _merge_capacity_study_bootstrap_lanes
        bootstrap, bootstrap_event_key_maps = _merge_capacity_study_bootstrap_lanes(
            guest_bootstrap, staff_bootstrap)
    else:
        bootstrap = simulate_bootstrap(profile_inputs)
        bootstrap_event_key_maps = None
    return {
        "profiles": profiles,
        "bootstrap": bootstrap,
        "bootstrap_event_key_maps": bootstrap_event_key_maps,
    }

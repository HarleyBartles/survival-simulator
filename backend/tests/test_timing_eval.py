from copy import deepcopy

from simulation.timing_eval.runner import run_scenario
from simulation.timing_eval.scenarios import build_calm_hotel_scenario


def _first_offered_choice(request):
    return request['options'][0]['id']


def test_calm_hotel_scenario_is_bounded_and_has_one_initial_bitten_person():
    state = build_calm_hotel_scenario(seed=61308, horizon_seconds=2 * 60 * 60)

    assert state['version'] == 13
    assert len(state['people']) == 100
    assert sum(person['infection']['status'] == 'bitten'
               for person in state['people'].values()) == 1
    assert state['configuration']['duration_seconds'] == 2 * 60 * 60


def test_event_driven_run_repeats_the_same_scripted_events_and_outcomes():
    # Keep the deterministic contract check to the first resolved boundary;
    # the full recurring-decision comparison belongs to integration evaluation.
    horizon_seconds = 20
    initial_state = build_calm_hotel_scenario(seed=61308, horizon_seconds=horizon_seconds)

    first = run_scenario(deepcopy(initial_state), clock_model='event_driven', step_seconds=None,
                         decision_policy=_first_offered_choice, horizon_seconds=horizon_seconds)
    second = run_scenario(deepcopy(initial_state), clock_model='event_driven', step_seconds=None,
                          decision_policy=_first_offered_choice, horizon_seconds=horizon_seconds)

    assert first['simulated_seconds'] == second['simulated_seconds'] == horizon_seconds
    assert first['boundary_count'] == second['boundary_count']
    assert first['decision_count'] == second['decision_count']
    assert first['events'] == second['events']
    assert first['outcomes'] == second['outcomes']
    assert first['checkpoint_payload_bytes'] == second['checkpoint_payload_bytes']
    assert first['event_payload_bytes'] == second['event_payload_bytes']

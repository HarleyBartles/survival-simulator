from copy import deepcopy

import pytest

from simulation.timing_eval.runner import compare_clock_results, run_scenario
from simulation.timing_eval.scenarios import (build_calm_hotel_scenario,
                                              build_encounter_scenario)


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


def _continue_encounter(request):
    option_ids = {option['id'] for option in request['options']}
    if 'continue' in option_ids:
        return 'continue'
    if 'hide' in option_ids:
        return 'hide'
    return request['options'][0]['id']


def _event_order(result):
    return [(event['kind'], tuple(event.get('actors', ())), event.get('location'))
            for event in result['events']]


def test_one_second_fixed_step_preserves_encounter_event_order_and_outcome():
    initial = build_encounter_scenario(seed=61308, horizon_seconds=40)
    baseline = run_scenario(deepcopy(initial), clock_model='event_driven', step_seconds=None,
                            decision_policy=_continue_encounter, horizon_seconds=40)
    fixed = run_scenario(deepcopy(initial), clock_model='fixed_step', step_seconds=1,
                         decision_policy=_continue_encounter, horizon_seconds=40)

    assert _event_order(fixed) == _event_order(baseline)
    assert fixed['outcomes'] == baseline['outcomes']
    assert fixed['decision_count'] == baseline['decision_count']
    assert fixed['max_event_lateness_seconds'] == 0
    event_kinds = [event['kind'] for event in fixed['events']]
    assert 'turned' in event_kinds
    assert 'interruption_response' in event_kinds
    assert 'travel_arrived' in event_kinds
    assert fixed['decision_count'] > 0


@pytest.mark.parametrize('step_seconds', [5, 10])
def test_coarser_fixed_steps_report_lateness_and_event_order_changes(step_seconds):
    initial = build_encounter_scenario(seed=61308, horizon_seconds=40)
    baseline = run_scenario(deepcopy(initial), clock_model='event_driven', step_seconds=None,
                            decision_policy=_continue_encounter, horizon_seconds=40)
    fixed = run_scenario(deepcopy(initial), clock_model='fixed_step', step_seconds=step_seconds,
                         decision_policy=_continue_encounter, horizon_seconds=40)

    assert fixed['scheduled_event_lateness_seconds']
    assert all(0 <= item['lateness_seconds'] <= step_seconds
               for item in fixed['scheduled_event_lateness_seconds'])
    assert fixed['max_event_lateness_seconds'] <= step_seconds
    comparison = compare_clock_results(baseline, fixed)
    assert comparison['changed'] == (_event_order(fixed) != _event_order(baseline))
    assert comparison['changed'] is (step_seconds == 10)
    if step_seconds == 10:
        assert fixed['decision_count'] < baseline['decision_count']
        assert [event['kind'] for event in fixed['events'][:2]] == ['travel_arrived', 'turned']


def test_clock_ticks_without_due_observers_do_not_create_decision_requests():
    initial = build_encounter_scenario(seed=61308, horizon_seconds=40)
    initial['people'] = {}
    initial['schedule'] = []

    result = run_scenario(initial, clock_model='fixed_step', step_seconds=1,
                          decision_policy=_continue_encounter, horizon_seconds=5)

    assert result['boundary_count'] == 5
    assert result['decision_count'] == 0


def test_hybrid_clock_switches_to_ticks_after_encounter_starts():
    initial = build_encounter_scenario(seed=61308, horizon_seconds=40)

    hybrid = run_scenario(deepcopy(initial), clock_model='hybrid', step_seconds=10,
                          decision_policy=_continue_encounter, horizon_seconds=40)

    assert hybrid['stepped_boundary_count'] > 0
    assert hybrid['stepped_boundary_count'] < hybrid['boundary_count']
    assert hybrid['decision_count'] > 0

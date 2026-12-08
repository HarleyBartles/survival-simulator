from copy import deepcopy
import json

import pytest

from simulation.timing_eval.runner import _boundary_profiles, compare_clock_results, run_scenario
from simulation.timing_eval.scenarios import (build_calm_hotel_scenario,
                                              build_encounter_scenario)
from simulation.management.commands.evaluate_timing_models import (
    DEFAULT_MODEL_NAMES, MODEL_SETTINGS, selected_model_names)
from simulation.timing_eval.profiling import profile_scenario
from simulation.domain.v4.schedule import next_boundary
from simulation.timing_eval.work_queue import WorkQueue


def _first_offered_choice(request):
    return request['options'][0]['id']


def test_gap_and_decision_medians_average_the_middle_pair():
    profile = _boundary_profiles([
        {'elapsed_simulated_seconds': 1, 'decision_count': 0, 'time_before': 0,
         'event_count': 0, 'decision_collection_ms': 0, 'scripted_choice_ms': 0,
         'engine_evolve_ms': 0, 'boundary_total_ms': 0,
         'motion_observations': 0, 'passive_motion_observations': 0,
         'motion_observation_wakeups': 0},
        {'elapsed_simulated_seconds': 2, 'decision_count': 3, 'time_before': 1,
         'event_count': 0, 'decision_collection_ms': 0, 'scripted_choice_ms': 0,
         'engine_evolve_ms': 0, 'boundary_total_ms': 0,
         'motion_observations': 0, 'passive_motion_observations': 0,
         'motion_observation_wakeups': 0},
    ])

    assert profile['gap_distribution']['median_gap_seconds'] == 1.5
    assert profile['decision_distribution']['median_decisions_per_boundary'] == 1.5


def test_one_second_fixed_clock_is_available_but_not_in_default_timing_matrix():
    assert selected_model_names(None) == DEFAULT_MODEL_NAMES
    assert 'fixed_1s' not in selected_model_names(None)
    assert selected_model_names(['fixed_1s']) == ('fixed_1s',)
    assert MODEL_SETTINGS['fixed_1s'] == ('fixed_step', 1)


def test_profiled_evaluation_preserves_decisions_events_outcomes_and_rng():
    horizon = 20
    initial = build_calm_hotel_scenario(seed=61308, horizon_seconds=horizon)
    initial_before = deepcopy(initial)
    baseline = run_scenario(deepcopy(initial), clock_model='event_driven', step_seconds=None,
                            decision_policy=_first_offered_choice, horizon_seconds=horizon)

    measured, profile = profile_scenario(
        initial, clock_model='event_driven', step_seconds=None,
        decision_policy=_first_offered_choice, horizon_seconds=horizon)

    assert measured['decisions'] == baseline['decisions']
    assert measured['events'] == baseline['events']
    assert measured['outcomes'] == baseline['outcomes']
    assert measured['final_random_state'] == baseline['final_random_state']
    assert initial == initial_before
    assert profile['deepcopy']['calls'] > 0
    assert profile['next_boundary']['calls'] > 0
    assert profile['top_functions']


def test_work_queue_coalesces_reasons_and_orders_same_time_phases():
    queue = WorkQueue(now=12)
    queue.schedule('event:z', 12, 'physical', 'activity_end', 'person_2')
    queue.schedule('event:a', 12, 'physical', 'turn', 'person_1')
    queue.enqueue_decision('person_3', 'arrival_noticed', 'event-arrival')
    queue.enqueue_decision('person_3', 'message_received', 'event-message')
    queue.enqueue_decision('person_3', 'arrival_noticed', 'event-arrival')

    boundary = queue.pop_boundary()

    assert boundary['time'] == 12
    assert [(item['kind'], item['person_id']) for item in boundary['items']] == [
        ('turn', 'person_1'), ('activity_end', 'person_2'),
        ('decision_wakeup', 'person_3')]
    decision = boundary['items'][-1]
    assert decision['payload']['reasons'] == ['arrival_noticed', 'message_received']
    assert decision['payload']['source_event_ids'] == ['event-arrival', 'event-message']


def test_work_queue_rebuild_ignores_passive_notices_and_discards_stale_activity_events():
    initial = build_calm_hotel_scenario(seed=61308, horizon_seconds=20)
    for other in initial['people'].values():
        other['next_decision_at'] = 20
        other['decision_reasons'] = []
    person = initial['people']['person_1']
    person['pending_observations'] = [{
        'event_id': 'passive-arrival', 'kind': 'motion_observed',
        'decision_relevant': False, 'time': 0}]
    person['activity'] = {'id': 'activity-current', 'kind': 'rest',
                          'status': 'active', 'ends_at': 10}
    initial['schedule'] = [
        {'id': 'event-stale', 'time': 8, 'kind': 'activity_end', 'subject': 'person_1',
         'payload': {'activity_id': 'activity-old'}},
        {'id': 'event-current', 'time': 10, 'kind': 'activity_end', 'subject': 'person_1',
         'payload': {'activity_id': 'activity-current'}},
    ]

    queue = WorkQueue.from_snapshot(initial)
    items = queue.pending_items()
    serialized = json.loads(json.dumps(initial))
    rebuilt = WorkQueue.from_snapshot(serialized).pending_items()

    assert items == rebuilt
    assert all(item['kind'] != 'decision_wakeup' for item in items)
    assert [item['key'] for item in items if item['kind'] == 'activity_end'] == [
        'event:event-current']


def test_work_queue_boundary_matches_scan_for_activity_end_even_when_activity_is_cancelled():
    initial = build_calm_hotel_scenario(seed=61308, horizon_seconds=20)
    initial['schedule'] = []
    for person in initial['people'].values():
        person['activity'] = {}
        person['next_decision_at'] = 20
        person['decision_reasons'] = []
    initial['people']['person_1']['activity'] = {
        'id': 'cancelled-activity', 'kind': 'clean', 'status': 'cancelled', 'ends_at': 7}

    queue = WorkQueue.from_snapshot(initial)

    assert queue.next_time() == next_boundary(initial) == 7


def test_work_queue_cancellation_reschedule_and_snapshot_rebuild_are_deterministic():
    initial = build_calm_hotel_scenario(seed=61308, horizon_seconds=20)
    initial['schedule'] = []
    first = WorkQueue(now=initial['time'])
    first.schedule('activity:person_1:one', 8, 'physical', 'activity_end', 'person_1')
    first.schedule('activity:person_1:one', 11, 'physical', 'activity_end', 'person_1')
    first.schedule('activity:person_2:cancelled', 9, 'physical', 'activity_end', 'person_2')
    first.cancel('activity:person_2:cancelled')

    rebuilt = WorkQueue(now=initial['time'])
    rebuilt.schedule('activity:person_1:one', 8, 'physical', 'activity_end', 'person_1')
    rebuilt.schedule('activity:person_1:one', 11, 'physical', 'activity_end', 'person_1')
    rebuilt.schedule('activity:person_2:cancelled', 9, 'physical', 'activity_end', 'person_2')
    rebuilt.cancel('activity:person_2:cancelled')

    assert first.pending_items() == rebuilt.pending_items()
    boundary = first.pop_boundary()
    assert boundary['time'] == 11
    assert [item['key'] for item in boundary['items']] == ['activity:person_1:one']


def test_rebuilt_work_queue_matches_scan_for_a_complete_small_run():
    horizon = 20
    initial = build_calm_hotel_scenario(seed=61308, horizon_seconds=horizon)
    initial_before = deepcopy(initial)
    baseline = run_scenario(deepcopy(initial), clock_model='event_driven', step_seconds=None,
                            decision_policy=_first_offered_choice, horizon_seconds=horizon)

    queued = run_scenario(deepcopy(initial), clock_model='event_driven', step_seconds=None,
                          decision_policy=_first_offered_choice, horizon_seconds=horizon,
                          queue_diagnostics=True)

    assert queued['decisions'] == baseline['decisions']
    assert queued['events'] == baseline['events']
    assert queued['outcomes'] == baseline['outcomes']
    assert queued['final_random_state'] == baseline['final_random_state']
    assert initial == initial_before
    assert queued['work_queue_summary']['decision_people_mismatch_boundaries'] == 0
    assert queued['work_queue_summary']['next_boundary_mismatch_boundaries'] == 0
    assert queued['work_queue_summary']['queue_comparison_total_ms'] >= (
        queued['work_queue_summary']['queue_rebuild_total_ms'])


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
    assert first['boundary_gap_distribution'] == second['boundary_gap_distribution']
    assert first['decision_batch_distribution'] == second['decision_batch_distribution']
    stable_window_fields = ('start_seconds', 'end_seconds', 'boundary_count',
                            'zero_second_gaps', 'one_second_gaps', 'longer_gaps',
                            'decisions', 'max_decisions_per_boundary', 'events',
                            'motion_observations', 'passive_motion_observations',
                            'motion_observation_wakeups')
    assert [{key: window[key] for key in stable_window_fields}
            for window in first['boundary_time_windows']] == [
                {key: window[key] for key in stable_window_fields}
                for window in second['boundary_time_windows']]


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
    assert sum(item['decision_count'] for item in fixed['boundary_metrics']) == fixed['decision_count']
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
    assert result['decision_batch_distribution']['total_decisions'] == 0
    assert result['boundary_gap_distribution']['one_second_gaps'] == 5


def test_hybrid_clock_switches_to_ticks_after_encounter_starts():
    initial = build_encounter_scenario(seed=61308, horizon_seconds=40)

    hybrid = run_scenario(deepcopy(initial), clock_model='hybrid', step_seconds=10,
                          decision_policy=_continue_encounter, horizon_seconds=40)

    assert hybrid['stepped_boundary_count'] > 0
    assert hybrid['stepped_boundary_count'] < hybrid['boundary_count']
    assert hybrid['decision_count'] > 0

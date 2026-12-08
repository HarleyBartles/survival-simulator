from copy import deepcopy
import json

import pytest
from django.core.management import call_command

from simulation.timing_eval.runner import _boundary_profiles, compare_clock_results, run_scenario
from simulation.timing_eval.scenarios import (build_calm_hotel_scenario,
                                              build_encounter_scenario)
from simulation.management.commands.evaluate_timing_models import (
    DEFAULT_MODEL_NAMES, MODEL_SETTINGS, selected_model_names)
from simulation.timing_eval.profiling import profile_scenario
from simulation.domain.v4.schedule import next_boundary
from simulation.domain.v13.scheduler import prepare_decisions_v13
from simulation.domain.v13.simulation import evolve_moment_v13
from simulation.timing_eval.work_queue import WorkQueue, compare_queue_with_scan


def _first_offered_choice(request):
    return request['options'][0]['id']


def test_gap_and_decision_medians_average_the_middle_pair():
    profile = _boundary_profiles([
        {'elapsed_simulated_seconds': 1, 'decision_count': 0, 'time_before': 0,
         'event_count': 0, 'decision_collection_ms': 0, 'scripted_choice_ms': 0,
         'engine_evolve_ms': 0, 'boundary_total_ms': 0, 'next_boundary_ms': 0,
         'motion_observations': 0, 'passive_motion_observations': 0,
         'motion_observation_wakeups': 0},
        {'elapsed_simulated_seconds': 2, 'decision_count': 3, 'time_before': 1,
         'event_count': 0, 'decision_collection_ms': 0, 'scripted_choice_ms': 0,
         'engine_evolve_ms': 0, 'boundary_total_ms': 0, 'next_boundary_ms': 0,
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


def test_timing_command_reports_requested_owned_state_mode(tmp_path):
    output_dir = tmp_path / 'owned-evaluation'

    call_command('evaluate_timing_models', '--seed', '61308', '--horizon-seconds', '20',
                 '--repeats', '1', '--model', 'event_driven', '--state-ownership', 'owned',
                 '--profile', '--output-dir', str(output_dir), verbosity=0)

    summary = json.loads((output_dir / 'runs.jsonl').read_text(encoding='utf-8').splitlines()[0])
    assert summary['state_ownership_mode'] == 'owned'
    assert summary['full_world_copy_elisions'] > 0
    assert summary['next_boundary_total_ms'] > 0
    profile = json.loads((output_dir / 'profile.json').read_text(encoding='utf-8'))
    assert profile['state_ownership_mode'] == 'owned'

    snapshot_dir = tmp_path / 'snapshot-evaluation'
    call_command('evaluate_timing_models', '--seed', '61308', '--horizon-seconds', '20',
                 '--repeats', '1', '--model', 'event_driven',
                 '--output-dir', str(snapshot_dir), verbosity=0)
    snapshot_summary = json.loads(
        (snapshot_dir / 'runs.jsonl').read_text(encoding='utf-8').splitlines()[0])
    assert snapshot_summary['state_ownership_mode'] == 'snapshot'
    assert snapshot_summary['full_world_copy_elisions'] == 0


def test_owned_working_state_removes_root_clones_without_changing_run_behavior():
    horizon = 20
    initial = build_calm_hotel_scenario(seed=61308, horizon_seconds=horizon)
    initial_before = deepcopy(initial)
    baseline = run_scenario(deepcopy(initial), clock_model='event_driven', step_seconds=None,
                            decision_policy=_first_offered_choice, horizon_seconds=horizon)

    owned = run_scenario(initial, clock_model='event_driven', step_seconds=None,
                         decision_policy=_first_offered_choice, horizon_seconds=horizon,
                         state_ownership='owned')

    assert owned['decisions'] == baseline['decisions']
    assert owned['events'] == baseline['events']
    assert owned['outcomes'] == baseline['outcomes']
    assert owned['final_random_state'] == baseline['final_random_state']
    assert owned['state_ownership']['full_world_copy_elisions'] > 0
    assert initial == initial_before


def test_work_queue_coalesces_reasons_and_orders_same_time_phases():
    queue = WorkQueue(now=12)
    queue.schedule('event:z', 12, 'activity', 'activity_end', 'person_2')
    queue.schedule('event:a', 12, 'world', 'turn', 'person_1')
    queue.enqueue_decision('person_3', 'arrival_noticed', 'event-arrival')
    queue.enqueue_decision('person_3', 'message_received', 'event-message')
    queue.enqueue_decision('person_3', 'arrival_noticed', 'event-arrival-2')
    queue.enqueue_decision('person_3', 'arrival_noticed', 'event-arrival')

    boundary = queue.pop_boundary()

    assert boundary['time'] == 12
    assert [(item['kind'], item['person_id']) for item in boundary['items']] == [
        ('activity_end', 'person_2'), ('turn', 'person_1'),
        ('decision_wakeup', 'person_3')]
    decision = boundary['items'][-1]
    assert decision['payload']['reason_sources'] == [
        {'reason': 'arrival_noticed', 'source_event_id': 'event-arrival'},
        {'reason': 'message_received', 'source_event_id': 'event-message'},
        {'reason': 'arrival_noticed', 'source_event_id': 'event-arrival-2'},
    ]


def test_work_queue_same_time_travel_arrival_precedes_world_turn_like_engine():
    initial = deepcopy(build_encounter_scenario(seed=61308))
    turn_event = next(item for item in initial['schedule'] if item['kind'] == 'turn')
    turn_event['time'] = 27
    initial['people']['person_1']['infection']['turn_at'] = 27
    initial['people']['person_1']['location'] = 'reception'
    activity = initial['people']['person_2']['activity']
    activity['ends_at'] = 27

    queued = WorkQueue.from_snapshot(initial).pop_boundary()
    _, events = evolve_moment_v13(initial, [])

    assert queued['time'] == 27
    assert [item['kind'] for item in queued['items'] if item['kind'] in ('activity_end', 'turn')] == [
        'activity_end', 'turn']
    assert [event['kind'] for event in events] == ['travel_arrived', 'turned']

    baseline = run_scenario(initial, clock_model='event_driven', step_seconds=None,
                            decision_policy=_continue_encounter, horizon_seconds=60)
    with_queue = run_scenario(initial, clock_model='event_driven', step_seconds=None,
                              decision_policy=_continue_encounter, horizon_seconds=60,
                              queue_diagnostics=True, state_ownership='owned')

    assert with_queue['decisions'] == baseline['decisions']
    assert with_queue['events'] == baseline['events']
    assert with_queue['outcomes'] == baseline['outcomes']
    assert with_queue['final_random_state'] == baseline['final_random_state']
    assert with_queue['work_queue_summary']['decision_readiness_mismatch_boundaries'] == 0
    assert with_queue['work_queue_summary']['scheduled_boundary_mismatch_boundaries'] == 0


def test_work_queue_same_phase_enumeration_uses_stable_work_key():
    queue = WorkQueue(now=12)
    queue.schedule('activity:z', 12, 'activity', 'activity_end', 'person_1')
    queue.schedule('activity:a', 12, 'activity', 'activity_end', 'person_2')

    boundary = queue.pop_boundary()

    assert [item['key'] for item in boundary['items']] == ['activity:a', 'activity:z']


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
        {'id': 'event-turn', 'time': 10, 'kind': 'turn', 'subject': 'person_2',
         'payload': {}},
    ]

    queue = WorkQueue.from_snapshot(initial)
    items = queue.pending_items()
    serialized = json.loads(json.dumps(initial))
    rebuilt = WorkQueue.from_snapshot(serialized).pending_items()

    assert items == rebuilt
    assert all(item['kind'] != 'decision_wakeup' for item in items)
    assert [item['key'] for item in items if item['kind'] == 'activity_end'] == [
        'event:event-current']
    at_activity_boundary = [item['kind'] for item in items if item['time'] == 10]
    assert at_activity_boundary == ['activity_end', 'turn']


def test_queue_comparison_exposes_current_scheduler_waking_on_passive_notice():
    initial = build_calm_hotel_scenario(seed=61308, horizon_seconds=30)
    for person in initial['people'].values():
        person['next_decision_at'] = 20
        person['decision_reasons'] = []
        person['pending_observations'] = []
    person = initial['people']['person_1']
    person['activity'] = {'id': 'rest-1', 'kind': 'rest', 'status': 'active', 'ends_at': 10}
    person['pending_observations'] = [{
        'event_id': 'passive-arrival', 'kind': 'motion_observed',
        'decision_relevant': False, 'passive': True, 'time': 0,
    }]

    queue = WorkQueue.from_snapshot(initial)
    requests = prepare_decisions_v13(deepcopy(initial))
    comparison = compare_queue_with_scan(initial, requests, discovered_queue=queue)

    assert comparison['queue_due_people'] == []
    assert comparison['scan_due_people'] == ['person_1']
    assert comparison['decision_readiness_matches'] is False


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


def test_ineligible_decision_wakeup_does_not_hold_the_queue_clock_at_now():
    initial = build_calm_hotel_scenario(seed=61308, horizon_seconds=20)
    initial['schedule'] = []
    for person in initial['people'].values():
        person['activity'] = {}
        person['next_decision_at'] = 20
        person['decision_reasons'] = []
        person['pending_observations'] = []
    initial['people']['person_1'].update({
        'activity': {'id': 'wait-1', 'kind': 'wait', 'status': 'active', 'ends_at': 7},
        'next_decision_at': 0,
        'decision_reasons': ['wait_review'],
    })

    comparison = compare_queue_with_scan(initial, [])

    assert comparison['queue_next_scheduled_boundary'] == (
        comparison['scan_next_scheduled_boundary']) == 7


def test_opening_decision_discovery_uses_snapshot_before_scan_writes_reasons():
    initial = build_calm_hotel_scenario(seed=61308, horizon_seconds=20)
    for person in initial['people'].values():
        person['decision_reasons'] = []
    queue_from_unprepared_state = WorkQueue.from_snapshot(initial)
    prepared = deepcopy(initial)
    requests = prepare_decisions_v13(prepared)

    comparison = compare_queue_with_scan(
        prepared, requests, discovered_queue=queue_from_unprepared_state)

    assert comparison['queue_due_people'] == comparison['scan_due_people']
    assert comparison['decision_readiness_matches']
    assert comparison['queue_next_scheduled_boundary'] == next_boundary(prepared)
    assert len(comparison['scan_due_people']) == 100


def test_work_queue_cancellation_reschedule_discards_stale_generation():
    queue = WorkQueue(now=0)
    queue.schedule('activity:person_1:one', 8, 'activity', 'activity_end', 'person_1')
    queue.schedule('activity:person_1:one', 11, 'activity', 'activity_end', 'person_1')
    queue.schedule('activity:person_2:cancelled', 9, 'activity', 'activity_end', 'person_2')
    queue.cancel('activity:person_2:cancelled')

    assert queue.next_time() == 11
    boundary = queue.pop_boundary()
    assert boundary['time'] == 11
    assert [item['key'] for item in boundary['items']] == ['activity:person_1:one']


def test_rebuilt_work_queue_matches_scan_for_a_complete_small_run():
    horizon = 20
    initial = build_calm_hotel_scenario(seed=61308, horizon_seconds=horizon)
    initial_before = deepcopy(initial)
    baseline = run_scenario(deepcopy(initial), clock_model='event_driven', step_seconds=None,
                            decision_policy=_first_offered_choice, horizon_seconds=horizon)

    queued = run_scenario(initial, clock_model='event_driven', step_seconds=None,
                          decision_policy=_first_offered_choice, horizon_seconds=horizon,
                          queue_diagnostics=True, state_ownership='owned')

    assert queued['decisions'] == baseline['decisions']
    assert queued['events'] == baseline['events']
    assert queued['outcomes'] == baseline['outcomes']
    assert queued['final_random_state'] == baseline['final_random_state']
    assert initial == initial_before
    assert queued['work_queue_summary']['decision_readiness_mismatch_boundaries'] == 0
    assert queued['work_queue_summary']['scheduled_boundary_mismatch_boundaries'] == 0
    assert queued['work_queue_summary']['queue_diagnostic_total_ms'] >= (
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

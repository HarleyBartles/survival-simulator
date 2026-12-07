import copy

from simulation.batching_eval.context_candidate_eval import plan_context_candidate_boundaries
import simulation.batching_eval.context_candidate_eval as eval_module


def request(person_id, *, history_count=12):
    return {'request_id': f'1:{person_id}', 'run_id': 'run-a', 'moment_sequence': 1,
        'person_id': person_id, 'observed_event_ids': [],
        'request': {'id': f'1:{person_id}', 'person_id': person_id,
            'simulation_version': 5, 'context_semantics_version': 'hotel-person-state-v2',
            'decision_context_mode': 'jev_score_v1',
            'context': {'decision_contract': {'id': 'hotel-person-state-v2', 'simulation_version': 5},
                'person': {'id': person_id, 'name': 'Ari', 'role': 'guest', 'age': 31,
                    'traits': {'patience': 0.6}, 'needs': {'hunger': 0.5}},
                'location': {'id': 'lobby'}, 'clock': {'elapsed_seconds': 600},
                'decision_reasons': ['announcement'], 'concerns': [],
                'observations': [{'event_id': 'recent', 'kind': 'announcement', 'time': 600}],
                'history': [{'id': f'h-{index}', 'event_id': f'e-{index}', 'time': index,
                    'kind': 'meal', 'description': 'ate breakfast', 'outcome': 'completed',
                    'location': 'restaurant', 'participants': [person_id], 'provenance': 'simulation'}
                    for index in range(history_count)]},
            'options': [{'id': 'stay', 'label': 'Stay'}, {'id': 'leave', 'label': 'Leave'}]},
        'ranked_request': None}


def dataset():
    row = request('person_1')
    row['ranked_request'] = copy.deepcopy(row['request'])
    return {'schema_version': 2, 'context_schema': 'v5-normalized-person-state',
        'content_sha256': 'fixture', 'boundaries': [{'run_id': 'run-a', 'moment_sequence': 1,
            'time': 600, 'requests': [row]}]}


def test_dry_run_compares_candidate_arms_without_losing_options_or_contacting_provider():
    result = plan_context_candidate_boundaries(dataset(), repeats=2, recent_history=2)

    assert result['boundaries'] == 1
    assert result['candidate_arms']['raw_current']['requests'] == 1
    assert result['candidate_arms']['compact_history']['requests'] == 1
    assert result['candidate_arms']['raw_current']['candidate_count'] > \
        result['candidate_arms']['compact_history']['candidate_count']
    assert result['candidate_arms']['raw_current']['score_packets'] >= \
        result['candidate_arms']['compact_history']['score_packets']
    assert result['candidate_arms']['raw_current']['action_mismatches'] == 0
    assert result['candidate_arms']['compact_history']['action_mismatches'] == 0
    assert result['candidate_arms']['raw_current']['estimated_cost_usd'] > 0
    assert result['common_eligible_requests_across_arms'] == 1
    assert all(result['candidate_arms'][arm]['paired_estimated_cost_usd'] > 0
               for arm in ('raw_current', 'compact_lossless', 'compact_history'))
    assert result['totals']['matched_estimated_cost_usd'] == sum(
        result['candidate_arms'][arm]['paired_estimated_cost_usd']
        for arm in ('raw_current', 'compact_lossless', 'compact_history'))
    assert result['estimated_cost_guard_usd'] == result['totals']['matched_estimated_cost_usd']
    assert result['attempt_upper_bound'] == result['totals']['matched_attempt_upper_bound']
    assert result['estimated_cost_guard_usd'] == result['totals']['matched_estimated_cost_usd']
    assert result['attempt_upper_bound'] == result['totals']['matched_attempt_upper_bound']
    assert result['paid_calls_sent'] is False


def test_dry_run_is_deterministic_and_reports_packet_limit_exclusions():
    data = dataset()
    first = plan_context_candidate_boundaries(data, repeats=1, recent_history=2,
        request_byte_limit=700, max_score_packets=1)
    second = plan_context_candidate_boundaries(data, repeats=1, recent_history=2,
        request_byte_limit=700, max_score_packets=1)

    assert first == second
    assert len(first['candidate_arms']['raw_current']['excluded_requests']) == 1
    assert len(first['candidate_arms']['compact_history']['excluded_requests']) <= 1
    assert first['common_eligible_requests_across_arms'] == 0


def test_dry_run_excludes_an_arm_that_changes_engine_options(monkeypatch):
    original = eval_module._build_arm

    def remove_option(arm, context, options, recent_history):
        envelope, candidates = original(arm, context, options, recent_history)
        if arm == 'compact_history':
            envelope['options'] = envelope['options'][:-1]
        return envelope, candidates

    monkeypatch.setattr(eval_module, '_build_arm', remove_option)
    result = plan_context_candidate_boundaries(dataset(), repeats=1, recent_history=2)

    summary = result['candidate_arms']['compact_history']
    assert summary['action_mismatches'] == 1
    assert summary['requests'] == 0
    assert summary['excluded_requests'] == [{'boundary_key': 'run-a:1',
        'request_id': '1:person_1', 'reason': 'engine_options_changed'}]

import copy

import pytest
import json
import threading
from django.core.management import call_command, CommandError

from simulation.batching_eval.packets import build_group_score_packets, build_packets
from simulation.jev import JevClient, JevError
from simulation.batching_eval.runner import evaluation_units, run_trial


def record(person_id, observed=('event-1',)):
    request = {'id': f'1:{person_id}', 'person_id': person_id,
               'simulation_version': 5,
               'context_semantics_version': 'hotel-person-state-v2',
               'decision_context_mode': 'jev_score_v1',
               'context': {'decision_contract': {'id': 'hotel-person-state-v2', 'simulation_version': 5},
                           'person': {'id': person_id, 'name': person_id, 'role': 'guest'},
                           'location': {'id': 'lobby'}, 'clock': {'elapsed_seconds': 60},
                           'decision_reasons': ['announcement'], 'concerns': [],
                           'history': [{'id': f'h-{person_id}', 'kind': 'history',
                                        'source': 'personal log', 'time': 50}]},
               'options': [{'id': 'stay', 'label': 'Stay'}, {'id': 'leave', 'label': 'Leave'}]}
    return {'request_id': f'1:{person_id}', 'run_id': 'run-a', 'moment_sequence': 1,
            'person_id': person_id, 'observed_event_ids': list(observed),
            'request': request,
            'ranked_request': request.copy()}


def test_grouped_score_response_order_maps_back_to_person_and_candidate():
    group = {'event_id': 'event-1', 'requests': [record('p1'), record('p2')]}
    packets = build_group_score_packets(group)
    packet = packets[0]
    calls = []

    def transport(endpoint, body, headers, timeout):
        calls.append(body)
        answers = {question_id: {'type': 'score', 'score': 2, 'confidence': 0.5,
                    'probabilities': {'0': 0, '1': 0, '2': 1, '3': 0}}
                   for question_id in reversed(list(body['questions']))}
        return 200, {'model': 'jev-test', 'answers': answers,
                     'usage': {'input_tokens': 120, 'output_tokens': len(answers)}}

    result = JevClient(route='typesafe', api_key='test', transport=transport).rate_packet(packet)

    expected = set((target['request_id'], target['person_id'], target['candidate_id'])
                   for target in packet['candidate_to_question'].values())
    mapped = set((item['request_id'], item['person_id'], item['candidate_id']) for item in result['scores'])
    assert mapped == expected
    assert result['usage']['input_tokens'] == 120
    assert len(calls) == 1


@pytest.mark.parametrize(('mode', 'expected_calls'), [
    ('ranked_context', 4),
    ('grouped_score_individual_choice', 3),
    ('individual_score_grouped_choice', 3),
    ('ranked_grouped_control', 2),
])
def test_four_way_ablation_executes_only_the_selected_grouped_phase(mode, expected_calls):
    boundary = {'run_id': 'run-a', 'moment_sequence': 1, 'time': 60,
                'event_id': 'event-1', 'requests': [record('p1'), record('p2')]}
    bodies = []

    def transport(endpoint, body, headers, timeout):
        bodies.append(body)
        answers = {}
        for question_id, question in body['questions'].items():
            if question['type'] == 'score':
                answers[question_id] = {'type': 'score', 'score': 3, 'confidence': 1,
                    'probabilities': {'0': 0, '1': 0, '2': 0, '3': 1}}
            else:
                choice = next(iter(question['criteria']))
                answers[question_id] = {'type': 'choice', 'choice': choice, 'confidence': 1,
                    'probabilities': {key: float(key == choice) for key in question['criteria']}}
        return 200, {'model': 'jev-test', 'answers': answers,
                     'usage': {'input_tokens': 100, 'output_tokens': 2}}

    result = run_trial(boundary, mode, None,
                       JevClient(route='typesafe', api_key='test-key', transport=transport),
                       clock=lambda: 1.0)

    assert result['status'] == 'complete'
    assert len(result['answers']) == 2
    assert len(bodies) == expected_calls
    score_calls = [body for body in bodies if next(iter(body['questions'].values()))['type'] == 'score']
    choice_calls = [body for body in bodies if next(iter(body['questions'].values()))['type'] == 'choice']
    assert bool(score_calls) is True
    assert len(choice_calls) == {'ranked_context': 2,
        'grouped_score_individual_choice': 2,
        'individual_score_grouped_choice': 1,
        'ranked_grouped_control': 1}[mode]


def test_factorial_units_sample_one_matched_group_and_exclude_unmatched_singles():
    requests = [record(f'p{index}') for index in range(1, 6)]
    boundary = {'run_id': 'run-a', 'moment_sequence': 1, 'time': 60, 'requests': requests}

    units, exclusions = evaluation_units({'boundaries': [boundary]}, [2],
        include_unmatched=False, max_groups_per_boundary=1, seed=3)

    assert len(units) == 1
    assert len(units[0]['requests']) == 2
    assert exclusions['unmatched_requests'] == 1


@pytest.mark.parametrize('response_change', ['missing', 'extra'])
def test_grouped_choice_invalid_sibling_response_is_not_applied(response_change):
    group = {'event_id': 'event-1', 'requests': [record('p1'), record('p2')]}
    packet = build_packets(group, mode='grouped_control')[0]
    calls = []

    def transport(endpoint, body, headers, timeout):
        calls.append(body)
        answers = {}
        for question_id, question in body['questions'].items():
            choice = next(iter(question['criteria']))
            answers[question_id] = {'type': 'choice', 'choice': choice,
                'probabilities': {key: float(key == choice) for key in question['criteria']}}
        if response_change == 'missing':
            answers.pop(next(iter(answers)))
        else:
            answers['extra'] = next(iter(answers.values()))
        return 200, {'model': 'jev-test', 'answers': answers, 'usage': {}}

    with pytest.raises(JevError, match='grouped choices'):
        JevClient(route='typesafe', api_key='test', transport=transport).decide_many(packet)
    assert len(calls) == 1
    assert {row['person_id'] for row in group['requests']} == {'p1', 'p2'}


def test_grouped_choice_maps_each_answer_and_counts_shared_usage_once():
    group = {'run_id': 'run-a', 'moment_sequence': 1, 'time': 60,
             'event_id': 'event-1', 'requests': [record('p1'), record('p2')]}
    packet = build_packets(group, mode='grouped_control')[0]
    calls = []

    def transport(endpoint, body, headers, timeout):
        calls.append(body)
        answers = {}
        for question_id, question in body['questions'].items():
            choice = list(question['criteria'])[-1]
            answers[question_id] = {'type': 'choice', 'choice': choice,
                'probabilities': {key: float(key == choice) for key in question['criteria']}}
        return 200, {'model': 'jev-test', 'answers': answers,
                     'usage': {'input_tokens': 500, 'output_tokens': 10}}

    client = JevClient(route='typesafe', api_key='test', transport=transport)
    trial = run_trial(group, 'grouped_control', [packet], client, clock=lambda: 1.0)

    assert {answer['request_id']: answer['option_id'] for answer in trial['answers']} == {
        '1:p1': 'leave', '1:p2': 'leave'}
    assert len(calls) == trial['provider_calls'] == 1
    assert len(trial['usage']) == 1
    assert trial['usage'][0]['usage']['input_tokens'] == 500
    assert trial['question_mappings'][0]['question_to_request'] == packet['question_to_request']
    assert trial['request_concurrency'] == 1


def test_individual_comparison_uses_the_workers_concurrent_call_shape():
    group = {'run_id': 'run-a', 'moment_sequence': 1, 'time': 60,
             'event_id': 'event-1', 'requests': [record('p1'), record('p2')]}
    barrier = threading.Barrier(2, timeout=2)
    lock = threading.Lock()
    current = maximum = 0

    def transport(endpoint, body, headers, timeout):
        nonlocal current, maximum
        with lock:
            current += 1
            maximum = max(maximum, current)
        try:
            barrier.wait()
            question_id, question = next(iter(body['questions'].items()))
            choice = next(iter(question['criteria']))
            return 200, {'model': 'jev-test', 'answers': {question_id: {
                'type': 'choice', 'choice': choice,
                'probabilities': {key: float(key == choice) for key in question['criteria']}}}, 'usage': {}}
        finally:
            with lock:
                current -= 1

    trial = run_trial(group, 'individual', None,
                      JevClient(route='typesafe', api_key='test', transport=transport))

    assert trial['status'] == 'complete'
    assert trial['request_concurrency'] == maximum == 2


def test_individual_ranked_trial_records_payloads_timing_and_keeps_run_input_frozen():
    row = record('p1', observed=())
    frozen = copy.deepcopy(row)
    calls = []
    clock_values = iter([0.0, 0.01, 0.02, 0.03, 0.04, 0.05])

    def transport(endpoint, body, headers, timeout):
        calls.append(copy.deepcopy(body))
        if all(question['type'] == 'score' for question in body['questions'].values()):
            answers = {question_id: {'type': 'score', 'score': 1, 'confidence': 1,
                        'probabilities': {'0': 0, '1': 1, '2': 0, '3': 0}}
                       for question_id in body['questions']}
            return 200, {'model': 'jev-test', 'answers': answers, 'usage': {'input_tokens': 10}}
        question_id, question = next(iter(body['questions'].items()))
        choice = next(iter(question['criteria']))
        return 200, {'model': 'jev-test', 'answers': {question_id: {
            'type': 'choice', 'choice': choice,
            'probabilities': {key: float(key == choice) for key in question['criteria']}}}, 'usage': {}}

    client = JevClient(route='typesafe', api_key='test', transport=transport)
    trial = run_trial({'run_id': 'run-a', 'moment_sequence': 1, 'time': 60, 'requests': [row]},
                      mode='ranked_context', packets=None, client=client, clock=lambda: next(clock_values))

    assert trial['status'] == 'complete'
    assert trial['answers'][0]['request_id'] == row['request_id']
    assert trial['provider_calls'] == len(calls) == 2
    assert len(trial['payloads']) == 2
    assert all('Authorization' not in payload for payload in trial['payloads'])
    assert trial['attempt_timings_seconds'] == [pytest.approx(0.01), pytest.approx(0.01)]
    assert [item['outcome'] for item in trial['attempt_records']] == [
        'response_received', 'response_received']
    assert [item['elapsed_seconds'] for item in trial['attempt_records']] == [
        pytest.approx(0.01), pytest.approx(0.01)]
    assert row == frozen


def test_trial_attempt_records_align_timeouts_without_counting_them_as_responses():
    row = record('p1', observed=())
    attempt = 0

    def transport(endpoint, body, headers, timeout):
        nonlocal attempt
        attempt += 1
        if attempt == 1:
            raise TimeoutError()
        question_id, question = next(iter(body['questions'].items()))
        choice = next(iter(question['criteria']))
        return 200, {'model': 'jev-test', 'answers': {question_id: {
            'type': 'choice', 'choice': choice,
            'probabilities': {key: float(key == choice) for key in question['criteria']}}}, 'usage': {}}

    times = iter([0, 0.01, 0.02, 0.03, 0.04, 0.05])
    result = run_trial({'run_id': 'run-a', 'moment_sequence': 1, 'requests': [row]}, 'individual', None,
        JevClient(route='typesafe', api_key='test', transport=transport, sleep=lambda _: None),
        clock=lambda: next(times))

    assert result['status'] == 'complete'
    assert len(result['payloads']) == 2
    assert len(result['attempt_records']) == 2
    assert len(result['responses']) == 1
    assert result['attempt_records'][0]['outcome'] == 'transport_exception'
    assert result['attempt_records'][0]['error_type'] == 'TimeoutError'
    assert result['attempt_records'][1]['outcome'] == 'response_received'
    assert result['attempt_records'][1]['http_status'] == 200


def test_evaluation_command_dry_run_never_constructs_a_provider_client(tmp_path, monkeypatch):
    dataset_path = tmp_path / 'dataset.json'
    output_dir = tmp_path / 'evaluation'
    boundary = {'run_id': 'run-a', 'moment_sequence': 1, 'time': 60,
                'requests': [record('p1'), record('p2')]}
    dataset_path.write_text(json.dumps({'schema_version': 2, 'context_schema': 'v5-normalized-person-state', 'content_sha256': 'digest',
        'source_counts': {'boundaries': 1}, 'boundaries': [boundary]}), encoding='utf-8')

    def forbidden(*args, **kwargs):
        raise AssertionError('Dry run must not construct a live Jev client')

    monkeypatch.setattr('simulation.management.commands.evaluate_jev_batching.JevClient', forbidden)
    call_command('evaluate_jev_batching', dataset=str(dataset_path), output_dir=str(output_dir),
                 model='typesafe/jev-1.13', group_size=[2], repeats=1)

    plan = json.loads((output_dir / 'plan.json').read_text(encoding='utf-8'))
    assert plan['paid'] is False
    assert plan['planned_provider_calls'] > 0
    assert {row['mode'] for row in plan['condition_order']} == {
        'ranked_context', 'grouped_score_individual_choice',
        'individual_score_grouped_choice', 'ranked_grouped_control'}
    assert not (output_dir / 'trials.jsonl').exists()


def test_evaluation_command_rejects_v5_contract_mismatch_before_client_construction(tmp_path, monkeypatch):
    dataset_path = tmp_path / 'dataset.json'
    output_dir = tmp_path / 'evaluation'
    request_row = record('p1')
    request_row['request']['context']['decision_contract']['id'] = 'wrong-semantics'
    request_row['ranked_request']['context']['decision_contract']['id'] = 'wrong-semantics'
    dataset_path.write_text(json.dumps({'schema_version': 2,
        'context_schema': 'v5-normalized-person-state',
        'boundaries': [{'run_id': 'run-a', 'moment_sequence': 1, 'time': 60,
                        'requests': [request_row]}]}), encoding='utf-8')
    monkeypatch.setattr('simulation.management.commands.evaluate_jev_batching.JevClient',
                        lambda *args, **kwargs: pytest.fail('Invalid contract must be rejected first'))

    with pytest.raises(CommandError, match='Invalid v5 decision contract'):
        call_command('evaluate_jev_batching', dataset=str(dataset_path), output_dir=str(output_dir),
                     model='typesafe/jev-1.13', group_size=[2], repeats=1)

    assert not output_dir.exists()


def test_evaluation_command_seeded_boundary_sample_is_bounded_and_recorded(tmp_path, monkeypatch):
    dataset_path = tmp_path / 'dataset.json'
    output_dir = tmp_path / 'evaluation'
    boundaries = []
    for index in range(4):
        rows = [record(f'p{index}-a'), record(f'p{index}-b')]
        for row in rows:
            row['request_id'] = f'{index}:{row["person_id"]}'
            row['request']['id'] = row['request_id']
            row['ranked_request']['id'] = row['request_id']
            row['run_id'] = 'run-a'
            row['moment_sequence'] = index
        boundaries.append({'run_id': 'run-a', 'moment_sequence': index,
                           'time': index * 60, 'requests': rows})
    dataset_path.write_text(json.dumps({'schema_version': 2, 'context_schema': 'v5-normalized-person-state', 'content_sha256': 'digest',
        'source_counts': {'boundaries': 4}, 'boundaries': boundaries}), encoding='utf-8')
    monkeypatch.setattr('simulation.management.commands.evaluate_jev_batching.JevClient',
                        lambda *args, **kwargs: pytest.fail('Dry run must not construct a live Jev client'))

    call_command('evaluate_jev_batching', dataset=str(dataset_path), output_dir=str(output_dir),
                 model='typesafe/jev-1.13', group_size=[2], repeats=1, max_boundaries=2, seed=44)

    plan = json.loads((output_dir / 'plan.json').read_text(encoding='utf-8'))
    assert plan['available_boundaries'] == 4
    assert plan['sampled_boundaries'] == 2
    assert plan['sampling_seed'] == 44
    assert len({row['moment_sequence'] for row in plan['condition_order']}) == 2


def test_paid_evaluation_rejects_a_plan_over_the_call_cap_before_provider_use(tmp_path, monkeypatch):
    dataset_path = tmp_path / 'dataset.json'
    output_dir = tmp_path / 'evaluation'
    boundary = {'run_id': 'run-a', 'moment_sequence': 1, 'time': 60,
                'requests': [record('p1'), record('p2')]}
    dataset_path.write_text(json.dumps({'schema_version': 2, 'context_schema': 'v5-normalized-person-state', 'boundaries': [boundary]}), encoding='utf-8')
    monkeypatch.setattr('simulation.management.commands.evaluate_jev_batching.JevClient',
                        lambda *args, **kwargs: pytest.fail('Provider must not be constructed'))

    with pytest.raises(CommandError, match='above call cap'):
        call_command('evaluate_jev_batching', dataset=str(dataset_path), output_dir=str(output_dir),
                     model='typesafe/jev-1.13', group_size=[2], repeats=1, paid=True,
                     provider_call_cap=1, cost_ceiling_usd=0.05,
                     input_price_per_million=0.042, output_price_per_million=0)
    assert not output_dir.exists()


def test_paid_command_builds_packet_lists_for_grouped_trials(tmp_path, monkeypatch):
    dataset_path = tmp_path / 'dataset.json'
    output_dir = tmp_path / 'evaluation'
    rows = [record('p1'), record('p2')]
    boundary = {'run_id': 'run-a', 'moment_sequence': 1, 'time': 60, 'requests': rows}
    dataset_path.write_text(json.dumps({'schema_version': 2, 'context_schema': 'v5-normalized-person-state', 'content_sha256': 'digest',
        'source_counts': {'boundaries': 1}, 'boundaries': [boundary]}), encoding='utf-8')
    observed = []

    class FakeClient:
        request_byte_limit = 76_800

    monkeypatch.setattr('simulation.management.commands.evaluate_jev_batching.JevClient',
                        lambda *args, **kwargs: FakeClient())

    def fake_run_trial(unit, mode, packets, client, clock, call_guard):
        observed.append((mode, packets))
        return {'trial_id': 'trial', 'mode': mode, 'status': 'complete', 'usage': [],
                'responses': [], 'provider_calls': 0, 'answers': [], 'payloads': [],
                'question_mappings': [], 'attempt_timings_seconds': [], 'elapsed_seconds': 0}

    monkeypatch.setattr('simulation.management.commands.evaluate_jev_batching.run_trial', fake_run_trial)
    call_command('evaluate_jev_batching', dataset=str(dataset_path), output_dir=str(output_dir),
                 model='typesafe/jev-1.13', group_size=[2], repeats=1, paid=True,
                 provider_call_cap=100, cost_ceiling_usd=0.1,
                 input_price_per_million=0.042, output_price_per_million=0)

    assert len(observed) == 4
    assert {mode for mode, _ in observed} == {
        'ranked_context', 'grouped_score_individual_choice',
        'individual_score_grouped_choice', 'ranked_grouped_control'}

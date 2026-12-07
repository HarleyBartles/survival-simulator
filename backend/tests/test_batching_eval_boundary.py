import json
import threading
import time

from simulation.batching_eval.boundary_runner import plan_boundary_trial, run_boundary_trial
from simulation.jev import JevClient


def record(person_id, event_id=None):
    request_id = f'4:{person_id}'
    context = {
        'decision_contract': {'id': 'hotel-person-state-v2', 'simulation_version': 5},
        'person': {'id': person_id, 'name': person_id, 'role': 'guest', 'age': 30, 'gender': 'female'},
        'location': {'id': 'lobby'}, 'clock': {'elapsed_seconds': 60},
        'decision_reasons': ['announcement'], 'concerns': [],
        'history': [{'id': f'h-{person_id}', 'kind': 'personal history', 'time': 30}],
        'observations': ([{'id': event_id, 'event_id': event_id, 'kind': 'announcement',
                           'source': 'notice', 'time': 50}] if event_id else []),
    }
    request = {'id': request_id, 'person_id': person_id, 'simulation_version': 5,
               'context_semantics_version': 'hotel-person-state-v2',
               'decision_context_mode': 'jev_score_v1', 'context': context,
               'options': [{'id': 'stay', 'label': 'Stay'}, {'id': 'leave', 'label': 'Leave'}]}
    return {'request_id': request_id, 'run_id': 'run-a', 'moment_sequence': 4,
            'time': 60, 'person_id': person_id,
            'observed_event_ids': [event_id] if event_id else [],
            'request': request, 'ranked_request': request.copy()}


def boundary():
    return {'run_id': 'run-a', 'moment_sequence': 4, 'time': 60, 'requests': [
        record('p1', 'event-a'), record('p2', 'event-a'),
        record('p3', 'event-b'), record('p4', 'event-b'), record('p5'),
    ]}


def response_for(body, *, invalid_event=None):
    questions = body['questions']
    answers = {}
    for question_id, question in questions.items():
        if question['type'] == 'score':
            answers[question_id] = {'type': 'score', 'score': 2, 'confidence': 0.5,
                'probabilities': {'0': 0, '1': 0, '2': 1, '3': 0}}
        else:
            choice = next(iter(question['criteria']))
            answers[question_id] = {'type': 'choice', 'choice': choice, 'confidence': 1,
                'probabilities': {key: float(key == choice) for key in question['criteria']}}
    state = json.loads(body['state']) if isinstance(body['state'], str) else body['state']
    if invalid_event and state.get('event_id') == invalid_event and len(answers) > 1:
        answers.pop(next(reversed(answers)))
    return 200, {'model': 'jev-test', 'answers': answers,
                 'usage': {'input_tokens': 100, 'output_tokens': 10}}


def test_grouped_policy_runs_whole_boundary_concurrently_and_maps_every_person():
    lock = threading.Lock()
    active = maximum_active = 0
    completed_events = []

    def transport(endpoint, body, headers, timeout):
        nonlocal active, maximum_active
        with lock:
            active += 1
            maximum_active = max(maximum_active, active)
        state = json.loads(body['state']) if isinstance(body['state'], str) else body['state']
        event_id = state.get('event_id')
        time.sleep(0.04 if event_id == 'event-a' else 0.005 if event_id == 'event-b' else 0)
        with lock:
            if event_id:
                completed_events.append(event_id)
        with lock:
            active -= 1
        return response_for(body)

    client = JevClient(route='typesafe', api_key='test', transport=transport)
    plan = plan_boundary_trial(boundary(), 'grouped_score_grouped_choice', group_size=2)
    result = run_boundary_trial(boundary(), 'grouped_score_grouped_choice', client,
                                group_size=2, concurrency=2)

    assert plan['calls'] > 0
    assert plan['request_bytes']
    assert result['status'] == 'complete'
    assert result['group_members'] == [
        {'event_id': 'event-a', 'request_ids': ['4:p1', '4:p2']},
        {'event_id': 'event-b', 'request_ids': ['4:p3', '4:p4']}]
    assert result['unmatched_request_ids'] == ['4:p5']
    assert set(result['answers']) == {f'4:p{index}' for index in range(1, 6)}
    assert all(answer['option_id'] in {'stay', 'leave'} for answer in result['answers'].values())
    assert result['provider_calls'] == len(result['payloads']) == len(result['responses'])
    assert 1 < maximum_active <= 2
    assert completed_events.index('event-b') < completed_events.index('event-a')


def test_every_policy_plans_offline_and_returns_the_complete_boundary():
    for policy in ('individual', 'grouped_score_individual_choice',
                   'individual_score_grouped_choice', 'grouped_score_grouped_choice'):
        estimate = plan_boundary_trial(boundary(), policy, group_size=2)
        assert estimate['calls'] > 0
        assert estimate['request_bytes']
        assert estimate['estimated_input_tokens'] == sum((size + 2) // 3
                                                          for size in estimate['request_bytes'])
        assert estimate['groups'] == 2
        assert estimate['unmatched'] == 1
        client = JevClient(route='typesafe', api_key='test',
            transport=lambda endpoint, body, headers, timeout: response_for(body))
        result = run_boundary_trial(boundary(), policy, client, group_size=2, concurrency=3)
        assert result['status'] == 'complete'
        assert set(result['answers']) == {f'4:p{index}' for index in range(1, 6)}


def test_multiple_chunks_for_one_event_keep_each_request_in_one_group():
    rows = [record(f'p{index}', 'event-a') for index in range(7)]
    result = run_boundary_trial({'run_id': 'run-a', 'moment_sequence': 4,
        'requests': rows}, 'grouped_score_grouped_choice',
        JevClient(route='typesafe', api_key='test',
                  transport=lambda endpoint, body, headers, timeout: response_for(body)),
        group_size=5, concurrency=3)

    membership = [request_id for group in result['group_members']
                  for request_id in group['request_ids']]
    assert result['status'] == 'complete'
    assert result['group_members'] == [
        {'event_id': 'event-a', 'request_ids': [f'4:p{i}' for i in range(5)]},
        {'event_id': 'event-a', 'request_ids': ['4:p5', '4:p6']}]
    assert sorted(membership) == sorted(row['request_id'] for row in rows)


def test_invalid_grouped_choice_retries_only_that_groups_members():
    client = JevClient(route='typesafe', api_key='test',
                       transport=lambda endpoint, body, headers, timeout:
                       response_for(body, invalid_event='event-a'))

    result = run_boundary_trial(boundary(), 'individual_score_grouped_choice', client,
                                group_size=2, concurrency=3)

    assert result['status'] == 'complete'
    assert result['fallbacks'] == [{'event_id': 'event-a', 'request_ids': ['4:p1', '4:p2']}]
    assert set(result['answers']) == {f'4:p{index}' for index in range(1, 6)}
    assert result['provider_calls'] == len(result['payloads'])
    assert result['usage']['input_tokens'] == 100 * result['provider_calls']
    assert result['usage_complete'] is True
    assert len(result['usage_records']) == result['provider_calls']


def test_multiple_failed_packets_retry_each_group_member_once():
    rows = [record('p1', 'event-a'), record('p2', 'event-a')]
    boundary_with_split_group = {'run_id': 'run-a', 'moment_sequence': 4, 'time': 60,
                                 'requests': rows}
    grouped_failures = []

    def transport(endpoint, body, headers, timeout):
        state = json.loads(body['state']) if isinstance(body['state'], str) else body['state']
        if state.get('event_id') == 'event-a':
            grouped_failures.append(tuple(body['questions']))
            return 200, {'model': 'jev-test', 'answers': {}, 'usage': {}}
        return response_for(body)

    client = JevClient(route='typesafe', api_key='test', transport=transport)
    client.request_byte_limit = 2400
    result = run_boundary_trial(boundary_with_split_group,
        'individual_score_grouped_choice', client, group_size=5, concurrency=2)

    assert len(grouped_failures) == 2
    assert result['status'] == 'complete'
    assert result['fallbacks'] == [{'event_id': 'event-a', 'request_ids': ['4:p1', '4:p2']}]
    assert result['provider_calls'] == 6
    assert set(result['answers']) == {'4:p1', '4:p2'}


def test_failed_individual_fallback_marks_boundary_incomplete():
    def transport(endpoint, body, headers, timeout):
        state = json.loads(body['state']) if isinstance(body['state'], str) else body['state']
        if state.get('event_id') == 'event-a' and len(body['questions']) > 1:
            return response_for(body, invalid_event='event-a')
        if len(body['questions']) == 1 and body['questions'] and next(
                iter(body['questions'].values()))['type'] == 'choice':
            return 200, {'model': 'jev-test', 'answers': {}, 'usage': {}}
        return response_for(body)

    result = run_boundary_trial(boundary(), 'individual_score_grouped_choice',
        JevClient(route='typesafe', api_key='test', transport=transport), group_size=2, concurrency=3)

    assert result['status'] == 'incomplete'
    assert result['error']['code'] == 'boundary_decision_incomplete'
    assert result['answers'] == {}


def test_negative_and_boolean_token_usage_is_not_marked_complete():
    def transport(endpoint, body, headers, timeout):
        result = response_for(body)
        result[1]['usage'] = {'input_tokens': -1, 'output_tokens': True}
        return result

    result = run_boundary_trial(boundary(), 'individual',
        JevClient(route='typesafe', api_key='test', transport=transport),
        group_size=2, concurrency=2)

    assert result['status'] == 'complete'
    assert result['usage_complete'] is False
    assert result['usage'] == {'input_tokens': 0, 'output_tokens': 0}

import json

import pytest

from simulation.domain.actions import available_actions
from simulation.domain.perception import perceive
from simulation.domain.scenario import generate_scenario
from simulation.jev import JevClient, JevError


def request_for(state, person_id='person_2'):
    return {'id': 'decision_1', 'person_id': person_id, 'moment': state['time'],
            'context': perceive(state, person_id), 'options': available_actions(state, person_id)}


def response(request, choice='stay'):
    probabilities = {option['id']: float(option['id'] == choice) for option in request['options']}
    return {'model': 'jev-test', 'answers': {request['id']: {'type': 'choice', 'choice': choice,
            'probabilities': probabilities, 'confidence': 1.0}}, 'usage': {'input_tokens': 50, 'output_tokens': 2}}


def test_decision_posts_typed_choice_and_preserves_model_evidence():
    request = request_for(generate_scenario(17))
    calls = []

    def transport(endpoint, body, headers, timeout):
        calls.append((endpoint, body, headers, timeout))
        return 200, response(request)

    client = JevClient(route='typesafe', api_key='test-key', transport=transport)
    answer = client.decide(request)
    assert answer['option_id'] == 'stay'
    assert answer['request_id'] == request['id']
    assert answer['evidence']['model'] == 'jev-test'
    endpoint, body, headers, timeout = calls[0]
    assert endpoint == 'https://api.typesafe.ai/v1/systemone'
    assert headers['Authorization'] == 'Bearer test-key'
    assert body['questions'][request['id']]['criteria']['stay'] == 'Stay here'
    assert 'turn_at' not in json.dumps(body['state'])
    assert timeout > 0


def test_legacy_frozen_request_with_clock_stays_on_choice_path():
    request = request_for(generate_scenario(17))
    request['context']['clock'] = {'elapsed_seconds': 600}
    calls = []

    def transport(endpoint, body, headers, timeout):
        calls.append(body)
        return 200, response(request)

    answer = JevClient(route='typesafe', api_key='test-key', transport=transport).decide(request)

    assert answer['option_id'] == 'stay'
    assert len(calls) == 1
    assert calls[0]['questions'][request['id']]['type'] == 'choice'


def test_v7_decision_contract_is_rejected_before_provider_transport():
    called = False

    def transport(*args):
        nonlocal called
        called = True
        raise AssertionError('A stale v7 request must fail before provider transport')

    request = {'id': 'stale-v7', 'person_id': 'person_1', 'moment': 0,
               'simulation_version': 7, 'context_semantics_version': 'hotel-person-state-v4',
               'decision_context_mode': 'jev_choice_v2',
               'context': {'decision_contract': {'id': 'hotel-person-state-v4',
                                                  'simulation_version': 7}},
               'options': [{'id': 'stay', 'label': 'Stay here'}]}

    with pytest.raises(JevError) as error:
        JevClient(route='typesafe', api_key='test', transport=transport).decide(request)

    assert error.value.code == 'context_version_mismatch'
    assert called is False


def test_v10_scheduler_packet_matches_the_registered_jev_contract():
    from simulation.domain.v11.scenario import generate_scenario_v11
    from simulation.domain.v11.scheduler import prepare_decisions_v11

    request = prepare_decisions_v11(generate_scenario_v11(17))[0]
    client = JevClient(route='typesafe', api_key='test')

    client._validate_context_contract(request)

    assert request['simulation_version'] == 11
    assert request['context_semantics_version'] == 'hotel-person-state-v9'


def test_choice_plan_includes_existing_stages_for_over_limit_option_lists():
    assert JevClient.choice_request_count([{'id': f'leave:{index}', 'label': str(index)}
                                           for index in range(256)]) == 2


@pytest.mark.parametrize('bad_choice', ['not-offered', 'move:unknown'])
def test_unknown_choice_is_rejected_without_retry(bad_choice):
    request = request_for(generate_scenario(17))
    calls = []
    payload = response(request)
    payload['answers'][request['id']]['choice'] = bad_choice
    def transport(*args):
        calls.append(1)
        return 200, payload
    with pytest.raises(JevError) as error:
        JevClient(route='openrouter', api_key='test', transport=transport).decide(request)
    assert error.value.code == 'invalid_answer'
    assert len(calls) == 1


def test_malformed_probability_distribution_is_rejected():
    request = request_for(generate_scenario(17))
    payload = response(request)
    payload['answers'][request['id']]['probabilities'] = {'stay': 1}
    with pytest.raises(JevError) as error:
        JevClient(route='typesafe', api_key='test', transport=lambda *args: (200, payload)).decide(request)
    assert error.value.code == 'invalid_answer'


def test_timeout_retries_then_succeeds():
    request = request_for(generate_scenario(17))
    calls = []
    def transport(*args):
        calls.append(1)
        if len(calls) == 1:
            raise TimeoutError()
        return 200, response(request)
    result = JevClient(route='openrouter', api_key='test', transport=transport, sleep=lambda _: None).decide(request)
    assert result['evidence']['attempts'] == 2
    assert len(calls) == 2


def test_exhausted_transient_failures_stop_at_three_attempts():
    request = request_for(generate_scenario(17))
    calls = []
    def transport(*args):
        calls.append(1)
        return 503, {}
    with pytest.raises(JevError) as error:
        JevClient(route='openrouter', api_key='test', transport=transport, sleep=lambda _: None).decide(request)
    assert error.value.code == 'provider_unavailable'
    assert error.value.attempts == len(calls) == 3


def test_authentication_failure_is_not_retried_or_leaked():
    request = request_for(generate_scenario(17))
    calls = []
    def transport(*args):
        calls.append(1)
        return 401, {'error': 'secret value'}
    with pytest.raises(JevError) as error:
        JevClient(route='typesafe', api_key='secret value', transport=transport).decide(request)
    assert error.value.code == 'authentication'
    assert len(calls) == 1
    assert 'secret value' not in str(error.value)


def test_endpoint_must_match_selected_provider_origin():
    with pytest.raises(ValueError):
        JevClient(route='typesafe', api_key='secret', endpoint='https://example.com/collect')


def test_decision_context_limits_history_without_deleting_it_from_the_world():
    state = generate_scenario(17)
    person = state['people']['person_2']
    person['history'] = [{'event_id': f'event-{i}', 'time': i, 'description': 'event', 'actors': []} for i in range(200)]
    person['knowledge'] = [{'kind': 'belief', 'claim': f'belief {i}', 'source': 'inference', 'time': i} for i in range(200)]
    context = perceive(state, 'person_2')['person']
    assert len(context['history']) < 200
    assert len(context['knowledge']) < 200
    assert context['history'][-1]['event_id'] == 'event-199'
    assert context['knowledge'][-1]['claim'] == 'belief 199'
    assert len(state['people']['person_2']['history']) == 200
    assert len(state['people']['person_2']['knowledge']) == 200


def test_large_action_set_is_selected_in_stages_without_losing_options():
    request = request_for(generate_scenario(17))
    request['options'] = [{'id': f'group{i // 100}:action-{i}', 'label': f'Action {i}'} for i in range(306)]
    calls = []
    def transport(*args):
        _, body, _, _ = args
        calls.append(body)
        question_id, question = next(iter(body['questions'].items()))
        options = list(question['criteria'])
        assert len(options) <= 255
        choice = options[-1]
        probabilities = {option: float(option == choice) for option in options}
        return 200, {'model': 'jev-test', 'answers': {question_id: {'type': 'choice', 'choice': choice,
                    'probabilities': probabilities}}, 'usage': {'input_tokens': 5, 'output_tokens': 1}}
    result = JevClient(route='typesafe', api_key='test', transport=transport).decide(request)
    assert len(calls) == 2
    assert result['option_id'] == 'group3:action-305'
    assert len(result['evidence']['stages']) == 2
    assert result['evidence']['stages'][0]['question'] == calls[0]['questions']
    json.dumps(result)


def test_crowded_hotel_actions_can_be_sent_to_jev():
    state = generate_scenario(17)
    for person in state['people'].values():
        person['location'] = 'lobby'
    request = request_for(state, 'person_1')
    assert len(request['options']) > 255
    calls = []
    def transport(endpoint, body, headers, timeout):
        question_id, question = next(iter(body['questions'].items()))
        choices = list(question['criteria'])
        calls.append(choices)
        choice = choices[0]
        return 200, {'model': 'jev-test', 'answers': {question_id: {'type': 'choice', 'choice': choice,
                    'probabilities': {item: float(item == choice) for item in choices}}}, 'usage': {}}
    answer = JevClient(route='openrouter', api_key='test', transport=transport).decide(request)
    assert answer['option_id'] in {option['id'] for option in request['options']}
    assert len(calls) == 2
    assert all(len(choices) <= 255 for choices in calls)

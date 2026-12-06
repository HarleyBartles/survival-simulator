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


def test_provider_choice_limit_fails_before_making_a_request():
    request = request_for(generate_scenario(17))
    request['options'] = [{'id': f'action-{i}', 'label': f'Action {i}'} for i in range(256)]
    calls = []
    def transport(*args):
        calls.append(args)
        return 200, response(request, 'action-0')
    with pytest.raises(JevError) as error:
        JevClient(route='typesafe', api_key='test', transport=transport).decide(request)
    assert error.value.code == 'invalid_request'
    assert calls == []

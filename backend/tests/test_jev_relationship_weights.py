import copy
import json

import pytest

from simulation.domain.v7.relationships import validate_weight_update
from simulation.jev import JevClient, JevError


def _request():
    return {'id': 'weight-update:person_1:120', 'owner_person_id': 'person_1',
            'context': {'owner': {'person_id': 'person_1'}, 'observed_state_delta': []},
            'questions': {
                'change_person_2': {'type': 'noul', 'instructions': 'Did it change?',
                                    'criteria': {'true': 'Yes', 'false': 'No'}},
                'importance_person_2': {'type': 'score', 'instructions': 'How important?',
                                        'criteria': ['low'] * 10},
            },
            'edges': [{'owner_person_id': 'person_1', 'target_person_id': 'person_2',
                       'importance': 0.5}], 'source_event_ids': ['event-12']}


def test_typesafe_update_asks_noul_and_score_together_and_maps_absolute_value():
    request = _request()
    bodies = []

    def transport(endpoint, body, headers, timeout):
        bodies.append(copy.deepcopy(body))
        return 200, {'model': 'jev-test', 'usage': {'input_tokens': 100}, 'answers': {
            'change_person_2': {'type': 'noul', 'noul': 0.9},
            'importance_person_2': {'type': 'score', 'score': 7.2, 'confidence': 0.8,
                                    'probabilities': {}},
        }}

    evidence = JevClient(route='typesafe', api_key='test', transport=transport).update_relationship_importance(request)

    assert len(bodies) == 1
    assert {question['type'] for question in bodies[0]['questions'].values()} == {'noul', 'score'}
    assert json.loads(bodies[0]['state']) == request['context']
    assert evidence['accepted_updates'] == [{'target_person_id': 'person_2', 'old_importance': 0.5,
        'importance': 0.8, 'source_event_ids': ['event-12']}]
    assert evidence['model'] == 'jev-test'


@pytest.mark.parametrize('bad_response', [
    {'answers': {'change_person_2': {'type': 'noul', 'noul': 0.9}}},
    {'answers': {'change_person_2': {'type': 'noul', 'noul': 0.9},
                 'importance_person_2': {'type': 'score', 'score': 12}}},
])
def test_invalid_auxiliary_answers_do_not_create_a_weight_update(bad_response):
    request = _request()
    evidence = validate_weight_update(request, bad_response, model='jev-test', usage={}, attempts=1)
    assert evidence['accepted_updates'] == []
    assert evidence['edge_results'][0]['status'] == 'invalid_score'


def test_unrecognized_weight_answer_id_rejects_the_response():
    request = _request()
    request['questions'] = {'change_person_2': request['questions']['change_person_2']}
    with pytest.raises(ValueError, match='unexpected questions'):
        validate_weight_update(request, {'answers': {'other': {'type': 'noul', 'noul': 1}}},
                               model='jev-test', usage={}, attempts=1)


def test_oversized_weight_packet_fails_before_transport():
    called = False

    def transport(*args):
        nonlocal called
        called = True
        return 200, {}

    with pytest.raises(JevError, match='exceeds the supported limit'):
        JevClient(route='typesafe', api_key='test', request_byte_limit=1, transport=transport) \
            .update_relationship_importance(_request())
    assert called is False

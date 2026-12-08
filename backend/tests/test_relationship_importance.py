from copy import deepcopy
from types import SimpleNamespace

import pytest

from simulation.domain.versions import scenario_for_version, functions_for_version
from simulation.domain.v12.relationships import (apply_recorded_updates,
    build_relationship_update_requests, validate_weight_update)


def _decision(state, person_id):
    request = next(item for item in functions_for_version(12)['prepare_decisions'](state)
                   if item['person_id'] == person_id)
    return SimpleNamespace(request_id=f"0:{person_id}", request=request,
                           answer={'option_id': request['options'][0]['id'], 'evidence': {}})


def test_post_resolution_packet_is_owner_scoped_and_targets_only_observed_incident_edges():
    before = scenario_for_version(12, 29)
    owner = before['people']['person_1']
    owner['relationships'] = [
        {'person_id': 'person_2', 'kind': 'companion', 'trust': 7, 'importance': 0.5},
        {'person_id': 'person_3', 'kind': 'acquaintance', 'trust': 4, 'importance': 0.25},
    ]
    after = deepcopy(before)
    after['people']['person_1']['history'].append({'event_id': 'event-900', 'time': 0})
    decision = _decision(before, 'person_1')
    events = [{'id': 'event-900', 'kind': 'helped', 'actors': ['person_1'],
               'location': 'lobby', 'data': {'target': 'person_2', 'outcome': 'helped'}}]

    packets = build_relationship_update_requests(before, after, [decision], events)

    assert len(packets) == 1
    packet = packets[0]
    assert packet['owner_person_id'] == 'person_1'
    assert packet['decision_request_id'] == '0:person_1'
    assert [edge['target_person_id'] for edge in packet['edges']] == ['person_2']
    assert packet['source_event_ids'] == ['event-900']
    assert packet['context']['owner']['profile']['id'] == 'person_1'
    assert packet['context']['observed_state_delta'] == events
    assert 'infection' not in packet['context']['owner']['profile']
    assert set(packet['questions']) == {'change_person_2', 'importance_person_2'}


def test_noul_gate_and_absolute_score_update_only_the_directed_edge():
    state = scenario_for_version(12, 29)
    owner = state['people']['person_1']
    owner['relationships'] = [{'person_id': 'person_2', 'kind': 'companion',
                               'trust': 7, 'importance': 0.5}]
    reverse = state['people']['person_2']['relationships']
    next(item for item in reverse if item['person_id'] == 'person_1')['importance'] = 0.2
    decision = _decision(state, 'person_1')
    before = deepcopy(state)
    after = deepcopy(state)
    after['people']['person_1']['history'].append({'event_id': 'event-901', 'time': 0})
    request = build_relationship_update_requests(before, after, [decision], [
        {'id': 'event-901', 'kind': 'assistance', 'actors': ['person_1'],
         'location': 'lobby', 'data': {'target': 'person_2', 'outcome': 'accepted'}}])[0]
    response = {'answers': {'change_person_2': {'type': 'noul', 'noul': 0.9},
                            'importance_person_2': {'type': 'score', 'score': 8.1,
                                                    'confidence': 0.8, 'probabilities': {}}}}
    evidence = validate_weight_update(request, response, model='jev-test', usage={}, attempts=1)
    decision.answer['evidence']['relationship_importance_update'] = evidence
    events = []

    apply_recorded_updates(state, [decision], events)

    assert owner['relationships'][0]['importance'] == 0.9
    assert next(item for item in reverse if item['person_id'] == 'person_1')['importance'] == 0.2
    assert len(events) == 1
    assert events[0]['kind'] == 'relationship_importance_updated'
    assert events[0]['data']['source_event_ids'] == ['event-901']
    assert state['people']['person_1']['history'][-1]['provenance'] == 'jev_observed_outcome'


@pytest.mark.parametrize(('gate', 'score', 'expected_status'), [
    (0.3, 9, 'unchanged'), (0.5, 9, 'ambiguous'), (0.9, float('nan'), 'invalid_score'),
])
def test_non_actionable_or_invalid_update_preserves_previous_weight(gate, score, expected_status):
    state = scenario_for_version(12, 29)
    state['people']['person_1']['relationships'] = [
        {'person_id': 'person_2', 'kind': 'companion', 'trust': 7, 'importance': 0.5}]
    decision = _decision(state, 'person_1')
    after = deepcopy(state)
    after['people']['person_1']['history'].append({'event_id': 'event-902', 'time': 0})
    request = build_relationship_update_requests(state, after, [decision], [
        {'id': 'event-902', 'kind': 'assistance', 'actors': ['person_1'],
         'location': 'lobby', 'data': {'target': 'person_2'}}])[0]
    evidence = validate_weight_update(request, {'answers': {
        'change_person_2': {'type': 'noul', 'noul': gate},
        'importance_person_2': {'type': 'score', 'score': score},
    }}, model='jev-test', usage={}, attempts=1)
    decision.answer['evidence']['relationship_importance_update'] = evidence
    events = []

    apply_recorded_updates(state, [decision], events)

    assert state['people']['person_1']['relationships'][0]['importance'] == 0.5
    assert events == []
    assert evidence['edge_results'][0]['status'] == expected_status


def test_failed_auxiliary_update_does_not_mutate_weight_or_create_world_event():
    state = scenario_for_version(12, 29)
    state['people']['person_1']['relationships'] = [
        {'person_id': 'person_2', 'kind': 'companion', 'trust': 7, 'importance': 0.5}]
    decision = _decision(state, 'person_1')
    decision.answer['evidence']['relationship_importance_update'] = {
        'status': 'failed', 'code': 'provider_unavailable', 'accepted_updates': [],
        'source_event_ids': ['event-903']}
    events = []

    apply_recorded_updates(state, [decision], events)

    assert state['people']['person_1']['relationships'][0]['importance'] == 0.5
    assert events == []

import copy
import hashlib
import json

import pytest

from simulation.batching_eval.packets import (
    PacketTooLarge, build_group_score_packets, build_packets, build_score_packets,
)
from simulation.batching_eval.perspective_cases import controlled_perspective_cases
from simulation.context_candidates import build_rankable_context


def record(person_id, private_fact, source='radio', time=600):
    shared = {'id': 'road-closure', 'kind': 'observation', 'source': 'event:event-9',
              'time': 600, 'value': {'event_id': 'event-9', 'claim': 'The bridge is closed'}}
    return {'request_id': f'4:{person_id}', 'run_id': 'run-a', 'moment_sequence': 4,
            'person_id': person_id,
            'request': {'id': f'4:{person_id}', 'person_id': person_id,
                        'context': {'decision_envelope': {'person': {'id': person_id},
                                                          'decision_reasons': ['announcement']},
                                    'context_candidates': [shared,
                                        {'id': f'private-{person_id}', 'kind': 'report', 'source': source,
                                         'source_kind': 'recorded', 'time': time,
                                         'value': private_fact}]},
                        'options': [{'id': 'stay', 'label': 'Stay'},
                                    {'id': f'leave:{person_id}', 'label': 'Leave'}]},
            'observed_event_ids': ['event-9']}


def test_grouped_shared_packet_factors_only_exact_source_and_time_matched_facts():
    left = record('p1', 'Alternate road is flooded', source='driver-A')
    right = record('p2', 'Alternate road is flooded', source='driver-B')
    right['request']['context']['context_candidates'][0]['id'] = 'road-closure-for-p2'
    right['request']['context']['context_candidates'][0]['path'] = 'history[1]'
    before = copy.deepcopy([left, right])
    group = {'event_id': 'event-9', 'requests': [left, right]}

    [packet] = build_packets(group, mode='grouped_shared', byte_limit=100_000)

    shared = packet['state']['shared_candidates']
    assert len(shared) == 1
    assert shared[0]['value']['event_id'] == 'event-9'
    assert [item['id'] for item in packet['state']['people']['p1']['context']['context_candidates']] == [
        'private-p1']
    assert [item['id'] for item in packet['state']['people']['p2']['context']['context_candidates']] == [
        'private-p2']
    assert packet['question_to_request'] == {'question_0': '4:p1', 'question_1': '4:p2'}
    assert packet['questions']['question_0']['criteria'] == {'stay': 'Stay', 'leave:p1': 'Leave'}
    assert packet['individual_contexts']['4:p1'] == before[0]['request']['context']
    assert packet['individual_contexts']['4:p2'] == before[1]['request']['context']


def test_grouped_control_keeps_full_private_context_separate():
    left = record('p1', 'A private injury report')
    right = record('p2', 'A private injury report')
    group = {'event_id': 'event-9', 'requests': [left, right]}

    [packet] = build_packets(group, mode='grouped_control', byte_limit=100_000)

    assert packet['state']['shared_candidates'] == []
    assert packet['state']['people']['p1']['context'] == left['request']['context']
    assert packet['state']['people']['p2']['context'] == right['request']['context']


def test_ranked_shared_packet_moves_only_selected_common_facts_to_shared_section():
    shared = {'kind': 'observation', 'source': 'event:event-9', 'source_kind': 'recorded',
              'time': 600, 'value': {'event_id': 'event-9', 'claim': 'The bridge is closed'}}
    left = record('p1', 'private one')
    right = record('p2', 'private two')
    left['request']['context'] = {'decision_envelope': {'person': {'id': 'p1'}},
                                  'selected_context': [{**shared, 'id': 'candidate-left'}]}
    right['request']['context'] = {'decision_envelope': {'person': {'id': 'p2'}},
                                   'selected_context': [{**shared, 'id': 'candidate-right'}]}

    [packet] = build_packets({'event_id': 'event-9', 'requests': [left, right]},
                             mode='grouped_shared', byte_limit=100_000)

    assert len(packet['state']['shared_candidates']) == 1
    assert packet['state']['people']['p1']['context']['selected_context'] == []
    assert packet['state']['people']['p2']['context']['selected_context'] == []


def test_group_packets_split_to_serialized_utf8_budget_without_dropping_people():
    people = [record(f'p{i}', 'x' * 400) for i in range(4)]
    group = {'event_id': 'event-9', 'requests': people}

    packets = build_packets(group, mode='grouped_control', byte_limit=1500)

    assert len(packets) > 1
    assert all(packet['serialized_bytes'] <= 1500 for packet in packets)
    assert all(packet['serialized_bytes'] == len(json.dumps(packet['body'], ensure_ascii=False).encode('utf-8'))
               for packet in packets)
    assert [request_id for packet in packets for request_id in packet['question_to_request'].values()] == [
        item['request_id'] for item in people]


def test_single_mandatory_person_packet_over_budget_fails_visibly():
    item = record('p1', 'x' * 10_000)

    with pytest.raises(PacketTooLarge, match='4:p1'):
        build_packets({'event_id': 'event-9', 'requests': [item]},
                      mode='grouped_control', byte_limit=500)


def test_score_chunking_rates_every_candidate_once_with_stable_ids():
    candidates = [{'id': f'candidate-{index}', 'kind': 'history', 'time': index,
                   'value': '橋と道路の状態' * 30} for index in range(7)]

    packets = build_score_packets({'person_id': 'p1', 'decision_reasons': ['announcement']},
                                  candidates, byte_limit=1600)

    included = [candidate_id for packet in packets
                for candidate_id in packet['candidate_to_question'].values()]
    assert included == [candidate['id'] for candidate in candidates]
    assert all(packet['serialized_bytes'] <= 1600 for packet in packets)
    assert all(len(packet['questions'][question_id]['criteria']) == 4
               for packet in packets for question_id in packet['candidate_to_question'])


def test_score_candidate_that_cannot_fit_is_rejected_without_silent_pruning():
    candidate = {'id': 'large', 'kind': 'knowledge', 'value': 'x' * 10_000}

    with pytest.raises(PacketTooLarge, match='large'):
        build_score_packets({'person_id': 'p1'}, [candidate], byte_limit=400)


def test_grouped_choice_excludes_requests_above_provider_option_limit_but_individual_keeps_them():
    row = record('p1', {'claim': 'The road is open'})
    row['request']['options'] = [{'id': f'leave:{index}', 'label': f'Leave via route {index}'}
                                 for index in range(256)]
    group = {'event_id': 'event-9', 'requests': [row]}

    with pytest.raises(PacketTooLarge, match='255-option provider limit'):
        build_packets(group, 'grouped_control')
    assert len(build_packets(group, 'individual')[0]['questions']) == 1


def test_grouped_score_packets_keep_person_and_candidate_mapping_across_chunks():
    left = record('p1', 'Private report one')
    right = record('p2', 'Private report two')
    for index in range(3):
        left['request']['context'].setdefault('history', []).append(
            {'id': f'left-{index}', 'kind': 'history', 'time': index, 'text': 'x' * 500})
        right['request']['context'].setdefault('history', []).append(
            {'id': f'right-{index}', 'kind': 'history', 'time': index, 'text': 'y' * 500})

    packets = build_group_score_packets({'event_id': 'event-9', 'requests': [left, right]},
                                        mode='grouped_control', byte_limit=12_000)

    mapped = [target for packet in packets for target in packet['candidate_to_question'].values()]
    assert {item['person_id'] for item in mapped} == {'p1', 'p2'}
    assert len(mapped) == len({(item['person_id'], item['candidate_id']) for item in mapped})
    assert all(packet['serialized_bytes'] <= 12_000 for packet in packets)
    assert all(set(packet['state']['people']) == {'p1', 'p2'} for packet in packets)


def test_grouped_score_does_not_duplicate_scored_facts_in_a_shared_pool():
    left = record('p1', 'Both people witnessed the door being secured')
    right = record('p2', 'Both people witnessed the door being secured')

    packets = build_group_score_packets({'event_id': 'event-9', 'requests': [left, right]},
                                        mode='grouped_shared')

    assert all('shared_candidates' not in packet['state'] for packet in packets)
    owners = {person_id for packet in packets for person_id in packet['state']['people']}
    assert owners == {'p1', 'p2'}
    assert all(target['person_id'] in packet['state']['people']
               for packet in packets for target in packet['candidate_to_question'].values())


def test_grouped_score_packet_falls_back_to_smaller_person_groups_when_envelope_is_too_wide():
    left, right = record('p1', 'private'), record('p2', 'private')
    left['request']['context']['person'] = {'id': 'p1', 'name': 'A' * 1800, 'role': 'guest'}
    right['request']['context']['person'] = {'id': 'p2', 'name': 'B' * 1800, 'role': 'guest'}

    packets = build_group_score_packets({'event_id': 'event-9', 'requests': [left, right]},
                                        byte_limit=4500)

    assert packets
    assert all(packet['serialized_bytes'] <= 4500 for packet in packets)
    assert all(len(packet['state']['people']) == 1 for packet in packets)
    assert {target['person_id'] for packet in packets
            for target in packet['candidate_to_question'].values()} == {'p1', 'p2'}


@pytest.mark.parametrize('case', controlled_perspective_cases(), ids=lambda item: item['case_id'])
def test_controlled_perspective_case_keeps_road_reports_personal_in_individual_and_grouped_packets(case):
    group = case['group']
    individual = build_packets(group, mode='individual')
    grouped = build_packets(group, mode='grouped_shared')[0]
    expected_owner = case['expected_owner']
    shared_ids = {item['value'].get('event_id') for item in grouped['state']['shared_candidates']}
    individual_owners = {
        packet['state']['person']['id']:
        {item['value'].get('event_id') for item in packet['state']['context_candidates']}
        for packet in individual
    }
    grouped_owners = {
        person_id: {item['value'].get('event_id') for item in record['context']['context_candidates']}
        for person_id, record in grouped['state']['people'].items()
    }

    assert 'event-1' in shared_ids
    assert 'road-report-1' not in shared_ids
    assert 'road-report-2' not in shared_ids
    assert 'road-report-1' in individual_owners[expected_owner]
    assert 'road-report-1' in grouped_owners[expected_owner]
    assert all('road-report-1' not in values for person_id, values in grouped_owners.items()
               if person_id != expected_owner)
    assert all(row['criteria'] == {'stay': 'Stay', 'leave:north': 'Try the north route'}
               for row in grouped['questions'].values())


def test_unidentified_attempt_records_remain_atomic_candidates_with_provenance():
    attempt = {'approach': 'ask_reception', 'target': 'road_conditions',
               'outcome': 'reception unattended', 'time': 600}
    history_record = {'description': 'Saw the front doors blocked', 'time': 590}
    context = {'person': {'id': 'p1', 'name': 'A', 'role': 'guest'},
               'location': {'id': 'lobby'}, 'clock': {'elapsed_seconds': 600},
               'decision_reasons': ['approach_outcome'], 'concerns': [],
               'attempts': [attempt], 'history': [history_record]}

    _, candidates = build_rankable_context(context, [{'id': 'stay', 'label': 'Stay'}])

    attempts = [item for item in candidates if item['path'].startswith('attempts[')]
    history = [item for item in candidates if item['path'].startswith('history[')]
    assert [(item['value'], item['source'], item['time']) for item in attempts] == [
        (attempt, 'attempts', 600)]
    assert [(item['value'], item['source'], item['time']) for item in history] == [
        (history_record, 'history', 590)]
    assert attempts[0]['id'] != history[0]['id']


import copy

import pytest

from simulation.batching_eval.packets import PacketTooLarge, build_packets, build_score_packets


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
                                         'time': time, 'value': private_fact}]},
                        'options': [{'id': 'stay', 'label': 'Stay'},
                                    {'id': f'leave:{person_id}', 'label': 'Leave'}]},
            'observed_event_ids': ['event-9']}


def test_grouped_shared_packet_factors_only_exact_source_and_time_matched_facts():
    left = record('p1', 'Alternate road is flooded', source='driver-A')
    right = record('p2', 'Alternate road is flooded', source='driver-B')
    before = copy.deepcopy([left, right])
    group = {'event_id': 'event-9', 'requests': [left, right]}

    [packet] = build_packets(group, mode='grouped_shared', byte_limit=100_000)

    shared = packet['state']['shared_candidates']
    assert [fact['id'] for fact in shared] == ['road-closure']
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


def test_group_packets_split_to_serialized_utf8_budget_without_dropping_people():
    people = [record(f'p{i}', 'x' * 400) for i in range(4)]
    group = {'event_id': 'event-9', 'requests': people}

    packets = build_packets(group, mode='grouped_control', byte_limit=1500)

    assert len(packets) > 1
    assert all(packet['serialized_bytes'] <= 1500 for packet in packets)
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


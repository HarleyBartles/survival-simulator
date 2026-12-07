import copy

import pytest

from simulation.jev import JevClient, JevError
import simulation.jev as jev_module
from simulation.batching_eval.packets import build_score_packets
from simulation.context_candidates import (build_compact_rankable_context,
    build_rankable_context, build_lossless_compact_context)


def decision_request(count=25):
    return {'id': '4:person_1', 'person_id': 'person_1', 'moment': 600,
            'simulation_version': 5, 'context_semantics_version': 'hotel-person-state-v2',
            'decision_context_mode': 'jev_score_v1',
            'context': {'decision_contract': {'id': 'hotel-person-state-v2', 'simulation_version': 5},
                        'person': {'id': 'person_1', 'name': 'Ari', 'role': 'guest',
                                   'age': 31, 'traits': {'patience': 7},
                                   'needs': {'hunger': 40}},
                        'location': {'id': 'lobby', 'kind': 'public'},
                        'clock': {'elapsed_seconds': 600},
                        'decision_reasons': ['announcement'],
                        'concerns': [{'id': 'concern-1', 'kind': 'missing_companion'}],
                        'observations': [{'event_id': 'event-1', 'kind': 'announcement', 'time': 600}],
                        'history': [{'id': f'history-{index}', 'time': index,
                                     'kind': 'activity', 'description': f'Event {index}'}
                                    for index in range(count)]},
            'options': [{'id': 'stay', 'label': 'Stay'}, {'id': 'leave', 'label': 'Leave'}]}


def score_payload(body, scores=None, missing=False, extra=False):
    question_ids = list(body['questions'])
    answers = {}
    for question_id in question_ids:
        if missing and question_id == question_ids[-1]:
            continue
        candidate_id = body['questions'][question_id]['instructions'].split('stable ID ')[1].split(' ')[0]
        score = (scores or {}).get(candidate_id, 0.0)
        level = str(round(score))
        answers[question_id] = {'type': 'score', 'score': score, 'confidence': 0.2,
                                'probabilities': {str(index): float(str(index) == level)
                                                  for index in range(4)}}
    if extra:
        answers['not_requested'] = {'type': 'score', 'score': 1, 'confidence': 1,
                                    'probabilities': {'0': 0, '1': 1, '2': 0, '3': 0}}
    return {'model': 'jev-test', 'answers': answers,
            'usage': {'input_tokens': 100, 'output_tokens': len(answers)}}


def choice_payload(body, selected='stay'):
    question_id, question = next(iter(body['questions'].items()))
    criteria = question['criteria']
    return {'model': 'jev-test', 'answers': {question_id: {
        'type': 'choice', 'choice': selected,
        'probabilities': {key: float(key == selected) for key in criteria},
        'confidence': 1.0}}, 'usage': {'input_tokens': 20, 'output_tokens': 1}}


def test_context_projection_keeps_a_small_envelope_and_emits_all_person_context_as_candidates():
    context = decision_request(25)['context']
    context['person']['gender'] = 'female'
    context['person']['relationships'] = [{'id': 'relationship-1', 'person_id': 'person_8',
                                           'kind': 'sibling', 'trust': -2}]
    context['knowledge'] = [{'id': f'fact-{index}', 'kind': 'belief', 'time': index,
                             'source': 'conversation', 'claim': f'Belief {index}'}
                            for index in range(40)]

    envelope, candidates = build_rankable_context(context,
        [{'id': 'stay', 'label': 'Stay'}, {'id': 'leave', 'label': 'Leave'}])

    assert envelope['person'] == {'id': 'person_1', 'name': 'Ari', 'role': 'guest',
                                  'age': 31, 'gender': 'female'}
    assert envelope['location']['id'] == 'lobby'
    assert envelope['decision_reasons'] == ['announcement']
    assert envelope['concerns'] == context['concerns']
    assert envelope['options'][1]['id'] == 'leave'
    assert envelope['decision_contract'] == context['decision_contract']
    by_path = {item['path']: item for item in candidates}
    assert 'decision_contract' not in {item['path'] for item in candidates}
    assert 'person.traits.patience' in by_path
    assert 'person.needs.hunger' in by_path
    assert len([item for item in candidates if item['path'].startswith('history[')]) == 25
    assert len([item for item in candidates if item['kind'] == 'belief']) == 40
    assert all(item['id'] for item in candidates)
    assert [item['id'] for item in candidates] == [item['id'] for item in build_rankable_context(
        context, envelope['options'])[1]]


def test_lossless_compact_candidates_keep_every_fact_and_the_same_actions():
    request = decision_request(3)

    raw_envelope, raw = build_rankable_context(request['context'], request['options'])
    compact_envelope, compact = build_lossless_compact_context(request['context'], request['options'])

    assert compact_envelope == raw_envelope
    assert compact_envelope['options'] == request['options']
    assert [item['id'] for item in compact] == [item['id'] for item in raw]
    assert all('path' not in item for item in compact)
    assert [item['kind'] for item in compact] == [item['kind'] for item in raw]
    assert [item['source'] for item in compact] == [item['source'] for item in raw]
    assert [item['time'] for item in compact] == [item['time'] for item in raw]
    for original, projected in zip(raw, compact):
        expected = copy.deepcopy(original['value'])
        if isinstance(expected, dict):
            for key in ('kind', 'source', 'provenance', 'time'):
                if key in expected and expected[key] == original.get(key):
                    expected.pop(key)
        assert projected['value'] == expected


def test_lossless_compact_candidates_reduce_score_packet_bytes_without_changing_options():
    request = decision_request(25)
    raw_envelope, raw = build_rankable_context(request['context'], request['options'])
    compact_envelope, compact = build_lossless_compact_context(request['context'], request['options'])
    raw_packets = build_score_packets(raw_envelope, raw)
    compact_packets = build_score_packets(compact_envelope, compact)

    raw_bytes = sum(packet['serialized_bytes'] for packet in raw_packets)
    compact_bytes = sum(packet['serialized_bytes'] for packet in compact_packets)

    assert [option['id'] for option in compact_envelope['options']] == [
        option['id'] for option in raw_envelope['options']]
    assert [option['label'] for option in compact_envelope['options']] == [
        option['label'] for option in raw_envelope['options']]
    assert compact_bytes < raw_bytes


def test_compact_history_summarizes_only_old_exact_repeats_within_one_person():
    request = decision_request(10)
    for index, item in enumerate(request['context']['history']):
        item.update({'event_id': f'meal-{index}', 'kind': 'meal', 'description': 'ate breakfast',
                     'outcome': 'completed', 'location': 'restaurant',
                     'participants': ['person_1'], 'provenance': 'simulation', 'time': index})
    request['context']['observations'].append({'event_id': 'recent-noise', 'kind': 'announcement', 'time': 30})

    envelope, candidates = build_compact_rankable_context(
        request['context'], request['options'], recent_history=2)
    summaries = [item for item in candidates if item['kind'] == 'history_summary']
    recent = [item for item in candidates if item['kind'] == 'meal' and
              item['value'].get('id') in {'history-8', 'history-9'}]
    observation = next(item for item in candidates
                       if isinstance(item.get('value'), dict)
                       and item['value'].get('event_id') == 'recent-noise')
    summary = summaries[0]

    assert envelope['options'] == request['options']
    assert len(summaries) == 1
    assert summary['value']['record_count'] == 8
    assert summary['value']['first_time'] == 0
    assert summary['value']['last_time'] == 7
    assert summary['source'] == 'simulation'
    assert summary['value']['record_source_kind'] == 'recorded'
    assert summary['value']['source_records'] == [
        {'id': f'history-{index}', 'event_id': f'meal-{index}'} for index in range(8)]
    assert summary['value']['details'] == {'description': 'ate breakfast', 'location': 'restaurant',
        'outcome': 'completed', 'participants': ['person_1']}
    assert len(recent) == 2
    assert observation['value']['event_id'] == 'recent-noise'


def test_compact_history_never_combines_two_people_or_two_distinct_facts():
    left, right = decision_request(4), decision_request(4)
    right['person_id'] = 'person_2'
    right['context']['person']['id'] = 'person_2'
    for index in range(4):
        left['context']['history'][index].update({'kind': 'meal', 'description': 'ate',
            'event_id': f'left-{index}', 'time': index})
        right['context']['history'][index].update({'kind': 'meal', 'description': 'ate',
            'event_id': f'right-{index}', 'time': index})
    right['context']['history'][0]['description'] = 'missed meal'

    _, left_candidates = build_compact_rankable_context(left['context'], left['options'], recent_history=1)
    _, right_candidates = build_compact_rankable_context(right['context'], right['options'], recent_history=1)
    left_summary = next(item for item in left_candidates if item['kind'] == 'history_summary')
    right_summaries = [item for item in right_candidates if item['kind'] == 'history_summary']

    assert left_summary['value']['source_records'] == [
        {'id': f'history-{index}', 'event_id': f'left-{index}'} for index in range(3)]
    assert [item['value']['record_count'] for item in right_summaries] == [2]
    retained_unique = [item for item in right_candidates if item['kind'] == 'meal'
                       and item['value'].get('description') == 'missed meal']
    assert len(retained_unique) == 1
    assert retained_unique[0]['value']['description'] == 'missed meal'
    assert all(not any(record.get('event_id', '').startswith('left-')
                       for record in item['value']['source_records']) for item in right_summaries)


def test_compact_history_preserves_generated_background_provenance():
    request = decision_request(4)
    for index, item in enumerate(request['context']['history']):
        item.update({'kind': 'routine', 'description': 'usual breakfast', 'time': index,
                     'provenance': 'generated_background'})

    _, candidates = build_compact_rankable_context(
        request['context'], request['options'], recent_history=1)
    summary = next(item for item in candidates if item['kind'] == 'history_summary')

    assert summary['source'] == 'generated_background'
    assert summary['value']['record_source_kind'] == 'recorded'
    assert all(record['id'] for record in summary['value']['source_records'])


def test_compact_history_keeps_distinct_provenance_when_source_is_shared():
    request = decision_request(6)
    for index, item in enumerate(request['context']['history']):
        item.update({'kind': 'routine', 'description': 'usual breakfast', 'time': index,
                     'source': 'system',
                     'provenance': 'simulation' if index % 2 == 0 else 'generated_background'})

    _, candidates = build_compact_rankable_context(
        request['context'], request['options'], recent_history=0)
    summaries = [item for item in candidates if item['kind'] == 'history_summary']

    assert len(summaries) == 2
    summaries_by_provenance = {
        item['value']['details']['provenance']: item for item in summaries}
    assert set(summaries_by_provenance) == {'simulation', 'generated_background'}
    assert all(item['source'] == 'system' for item in summaries)
    assert [record['id'] for record in
            summaries_by_provenance['simulation']['value']['source_records']] == [
                'history-0', 'history-2', 'history-4']
    assert [record['id'] for record in
            summaries_by_provenance['generated_background']['value']['source_records']] == [
                'history-1', 'history-3', 'history-5']


def test_compact_variant_scores_compact_candidates_then_uses_the_complete_action_list():
    request = decision_request(25)
    for index, item in enumerate(request['context']['history']):
        item.update({'event_id': f'meal-{index}', 'kind': 'meal', 'description': 'ate breakfast',
                     'outcome': 'completed', 'time': index})
    calls = []

    def transport(endpoint, body, headers, timeout):
        calls.append(copy.deepcopy(body))
        if all(question['type'] == 'score' for question in body['questions'].values()):
            return 200, score_payload(body)
        return 200, choice_payload(body)

    client = JevClient(route='openrouter', api_key='test', transport=transport)
    result = client.decide_ranked_context_variant(request, 'compact_history', recent_history=2)

    raw_count = len(build_rankable_context(request['context'], request['options'])[1])
    assert result['option_id'] == 'stay'
    assert result['evidence']['context_rating']['candidate_count'] == raw_count - 22
    assert result['evidence']['selected_candidate_ids'] == [
        item['id'] for item in result['evidence']['choice_context']['selected_context']]
    assert result['evidence']['choice_context']['decision_envelope']['options'] == request['options']
    assert all(question['type'] == 'score' for body in calls[:-1]
               for question in body['questions'].values())
    assert all(calls[-1]['questions'][question_id]['criteria'] == {
        option['id']: option['label'] for option in request['options']}
        for question_id in calls[-1]['questions'])


def test_unknown_candidate_variant_fails_before_transport():
    client = JevClient(route='openrouter', api_key='test',
                       transport=lambda *args: pytest.fail('No request should be sent'))

    with pytest.raises(ValueError, match='Unsupported context candidate variant'):
        client.rate_ranked_context_variant(decision_request(1), 'handwritten_relevance_switch')


def test_live_decision_scores_every_candidate_then_passes_top_twenty_to_choice():
    request = decision_request(25)
    calls = []

    def transport(endpoint, body, headers, timeout):
        calls.append(copy.deepcopy(body))
        if all(question['type'] == 'score' for question in body['questions'].values()):
            scores = {}
            for question in body['questions'].values():
                candidate_id = question['instructions'].split('stable ID ')[1].split(' ')[0]
                stable_record_id = candidate_id.split(':')[2] if len(candidate_id.split(':')) > 2 else ''
                score = int(stable_record_id.split('history-', 1)[1]) % 4 if 'history-' in stable_record_id else 0
                scores[candidate_id] = float(score)
            return 200, score_payload(body, scores)
        return 200, choice_payload(body)

    result = JevClient(route='openrouter', api_key='test', transport=transport).decide(request)

    assert result['option_id'] == 'stay'
    score_calls = [body for body in calls if all(item['type'] == 'score'
                                                  for item in body['questions'].values())]
    assert sum(len(body['questions']) for body in score_calls) == result['evidence']['context_rating']['candidate_count']
    assert result['evidence']['context_rating']['candidate_count'] > 25
    choice_body = next(body for body in calls if all(item['type'] == 'choice'
                                                      for item in body['questions'].values()))
    choice_context = __import__('json').loads(choice_body['state'])
    assert len(choice_context['selected_context']) == 20
    assert len(result['evidence']['context_rating']['scores']) == result['evidence']['context_rating']['candidate_count']
    assert result['evidence']['selected_candidate_ids'] == [item['id'] for item in choice_context['selected_context']]
    assert result['evidence']['choice_context'] == choice_context
    assert all('probabilities' in item and item['confidence'] == 0.2
               for item in result['evidence']['context_rating']['scores'])


def test_live_context_rating_rejects_work_above_packet_limit_before_provider_call(monkeypatch):
    monkeypatch.setattr(jev_module, 'MAX_CONTEXT_RATING_PACKETS', 1, raising=False)
    calls = []

    def transport(endpoint, body, headers, timeout):
        calls.append(body)
        if all(question['type'] == 'score' for question in body['questions'].values()):
            return 200, score_payload(body)
        return 200, choice_payload(body)

    client = JevClient(route='typesafe', api_key='test', transport=transport)

    request = decision_request(700)
    request['decision_context_mode'] = 'jev_score_v1'
    with pytest.raises(JevError, match='maximum') as error:
        client.decide(request)

    assert error.value.code == 'context_limit'
    assert error.value.attempts == 0
    assert calls == []


def test_live_context_rating_rejects_stale_simulation_or_semantics_before_provider_call():
    calls = []
    client = JevClient(route='typesafe', api_key='test',
                       transport=lambda *args: calls.append(args))
    request = decision_request(1)
    request['simulation_version'] = 4
    request['context_semantics_version'] = 'hotel-person-state-v1'

    with pytest.raises(JevError, match='Unsupported snapshot version') as error:
        client.decide(request)

    assert error.value.code == 'context_version_mismatch'
    assert calls == []


def test_live_context_rating_rejects_semantics_mismatch_before_provider_call():
    calls = []
    client = JevClient(route='typesafe', api_key='test',
                       transport=lambda *args: calls.append(args))
    request = decision_request(1)
    request['context_semantics_version'] = 'hotel-person-state-v1'

    with pytest.raises(JevError, match='do not match') as error:
        client.decide(request)

    assert error.value.code == 'context_version_mismatch'
    assert calls == []


def test_versioned_decision_without_ranked_context_mode_fails_before_provider_call():
    calls = []
    client = JevClient(route='typesafe', api_key='test',
                       transport=lambda *args: calls.append(args))
    request = decision_request(1)
    del request['decision_context_mode']

    with pytest.raises(JevError, match='do not match') as error:
        client.decide(request)

    assert error.value.code == 'context_version_mismatch'
    assert calls == []


def test_equal_scores_break_ties_by_newest_time_then_stable_candidate_id():
    request = decision_request(0)
    request['context'] = {'decision_contract': {'id': 'hotel-person-state-v2', 'simulation_version': 5},
                          'person': {'id': 'person_1', 'name': 'Ari', 'role': 'guest'},
                          'location': {'id': 'lobby'}, 'clock': {'elapsed_seconds': 10},
                          'decision_reasons': ['announcement'], 'concerns': [],
                          'history': [{'id': 'z', 'time': 9, 'kind': 'history'},
                                      {'id': 'c', 'time': 10, 'kind': 'history'},
                                      {'id': 'b', 'time': 10, 'kind': 'history'}]}
    choice_context = []

    def transport(endpoint, body, headers, timeout):
        if all(question['type'] == 'score' for question in body['questions'].values()):
            answers = {question_id: {'type': 'score', 'score': 2, 'confidence': 0.2,
                        'probabilities': {'0': 0, '1': 0, '2': 1, '3': 0}}
                       for question_id in body['questions']}
            return 200, {'model': 'jev-test', 'answers': answers, 'usage': {}}
        choice_context.append(__import__('json').loads(body['state']))
        return 200, choice_payload(body)

    JevClient(route='typesafe', api_key='test', transport=transport).decide(request)

    assert [item['id'].split(':')[2] for item in choice_context[0]['selected_context']] == ['b', 'c', 'z']


def test_rating_and_choice_from_different_model_versions_fail_the_decision():
    request = decision_request(1)
    calls = []

    def transport(endpoint, body, headers, timeout):
        calls.append(body)
        if all(question['type'] == 'score' for question in body['questions'].values()):
            payload = score_payload(body)
            payload['model'] = 'jev-1.13'
            return 200, payload
        payload = choice_payload(body)
        payload['model'] = 'jev-1.14'
        return 200, payload

    with pytest.raises(JevError, match='changed model'):
        JevClient(route='openrouter', api_key='test', transport=transport).decide(request)
    assert len(calls) == 2


@pytest.mark.parametrize('failure', ['missing', 'extra', 'out_of_range'])
def test_invalid_score_response_fails_before_action_choice(failure):
    request = decision_request(2)
    calls = []

    def transport(endpoint, body, headers, timeout):
        calls.append(body)
        if all(question['type'] == 'score' for question in body['questions'].values()):
            if failure == 'missing':
                return 200, score_payload(body, missing=True)
            if failure == 'extra':
                return 200, score_payload(body, extra=True)
            payload = score_payload(body)
            payload['answers'][next(iter(body['questions']))]['score'] = 4.0
            return 200, payload
        return 200, choice_payload(body)

    with pytest.raises(JevError) as error:
        JevClient(route='typesafe', api_key='test', transport=transport).decide(request)

    assert error.value.code == 'invalid_answer'
    assert len(calls) == 1


@pytest.mark.parametrize(('score', 'accepted'), [(2.90, True), (2.91, False)])
def test_score_and_probability_rounding_tolerance_matches_provider_precision(score, accepted):
    request = decision_request(1)
    calls = []

    def transport(endpoint, body, headers, timeout):
        calls.append(body)
        if all(question['type'] == 'score' for question in body['questions'].values()):
            payload = score_payload(body)
            answer = next(iter(payload['answers'].values()))
            answer.update({'score': score, 'probabilities': {
                '0': 0.02, '1': 0.01, '2': 0.05, '3': 0.92}})
            return 200, payload
        return 200, choice_payload(body)

    client = JevClient(route='typesafe', api_key='test', transport=transport)
    if accepted:
        assert client.decide(request)['option_id'] == 'stay'
        assert len(calls) == 2
    else:
        with pytest.raises(JevError, match='invalid context ratings'):
            client.decide(request)
        assert len(calls) == 1

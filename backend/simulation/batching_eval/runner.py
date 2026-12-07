"""Run explicit Jev comparison trials without applying answers to simulations."""

import hashlib
import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from simulation.context_candidates import build_rankable_context
from simulation.jev import JevError

from .packets import build_group_score_packets, build_packets, build_score_packets
from .dataset import group_boundary


MODES = ('individual', 'ranked_context', 'grouped_control', 'ranked_grouped_control',
         'grouped_shared', 'ranked_grouped_shared')
INDIVIDUAL_CONCURRENCY = 8


class EvaluationBudgetExceeded(RuntimeError):
    pass


def _trial_id(boundary, mode):
    key = f"{boundary['run_id']}:{boundary['moment_sequence']}:{mode}"
    return hashlib.sha256(key.encode()).hexdigest()[:20]


def _rank_group(boundary, mode, client):
    packet_mode = 'grouped_shared' if mode.endswith('shared') else 'grouped_control'
    score_packets = build_group_score_packets(boundary, packet_mode, client.request_byte_limit, client.model)
    scores, evidence = [], []
    returned_model = None
    for packet in score_packets:
        result = client.rate_packet(packet)
        if returned_model is not None and returned_model != result['model']:
            raise JevError('invalid_answer', 'Jev changed model between grouped rating chunks')
        returned_model = result['model']
        scores.extend(result['scores'])
        evidence.append({'model': result['model'], 'usage': result['usage'],
                         'attempts': result['attempts'],
                         'question_to_candidate': packet['candidate_to_question'],
                         'response': result['response']})
    projected = {}
    for row in boundary['requests']:
        envelope, candidates = build_rankable_context(row['request']['context'], row['request']['options'])
        projected[row['request_id']] = (envelope, {item['id']: item for item in candidates})
    ranked, updated_rows = {}, []
    for row in boundary['requests']:
        request_id = row['request_id']
        envelope, candidate_by_id = projected[request_id]
        own_scores = [item for item in scores if item['request_id'] == request_id]
        ordered = sorted(own_scores, key=lambda item: (
            -item['score'],
            -(candidate_by_id[item['candidate_id']].get('time')
              if isinstance(candidate_by_id[item['candidate_id']].get('time'), (int, float)) else -1),
            item['candidate_id']))
        selected = [candidate_by_id[item['candidate_id']] for item in ordered[:20]]
        ranked[request_id] = {'scores': ordered,
                              'choice_context': {'decision_envelope': envelope,
                                                 'selected_context': selected}}
        updated_rows.append({**row, 'request': {**row['request'], 'context': ranked[request_id]['choice_context']}})
    return {**boundary, 'requests': updated_rows}, ranked, evidence


def run_trial(boundary, mode, packets, client, clock=time.perf_counter, call_guard=None):
    """Run one condition against immutable recorded requests; return complete local evidence."""
    if mode not in MODES:
        raise ValueError(f'Unsupported evaluation mode: {mode}')
    attempts = []
    payloads, responses = [], []
    usage_records, answers, question_mappings = [], {}, []
    original_transport = client.transport

    def traced_transport(endpoint, body, headers, timeout):
        if call_guard is not None:
            call_guard(body)
        started = clock()
        payloads.append(body)
        try:
            status, response = original_transport(endpoint, body, headers, timeout)
            responses.append({'status': status, 'payload': response})
            if isinstance(response, dict) and isinstance(response.get('usage'), dict):
                usage_records.append({'model': response.get('model'), 'usage': response['usage']})
            return status, response
        finally:
            attempts.append(max(0, clock() - started))

    client.transport = traced_transport
    trial_started = clock()
    status, error = 'complete', None
    rating_by_request, rating_evidence = {}, []
    try:
        requests = sorted(boundary['requests'], key=lambda item: item['request_id'])
        if mode in ('individual', 'ranked_context'):
            def decide_one(row):
                result = (client._decide_choice(row['request']) if mode == 'individual'
                          else client.decide(row['request']))
                if mode == 'ranked_context':
                    mappings = [{'phase': 'score', 'question_to_candidate': chunk['question_to_candidate']}
                                for chunk in result['evidence']['context_rating']['chunks']]
                else:
                    mappings = []
                mappings.append({'phase': 'choice', 'question_to_request':
                                 {row['request']['id']: row['request_id']}})
                answer = {'option_id': result['option_id'],
                          'probabilities': result['evidence']['response']['answers'][
                              result['request_id']]['probabilities'],
                          'evidence': result['evidence']}
                return row['request_id'], answer, mappings

            failures = []
            with ThreadPoolExecutor(max_workers=min(INDIVIDUAL_CONCURRENCY, len(requests))) as pool:
                futures = [pool.submit(decide_one, row) for row in requests]
                for future in as_completed(futures):
                    try:
                        request_id, answer, mappings = future.result()
                        answers[request_id] = answer
                        question_mappings.extend(mappings)
                    except Exception as exc:
                        failures.append(exc)
            if failures:
                raise failures[0]
        elif mode.startswith('ranked_grouped'):
            ranked_boundary, rating_by_request, rating_evidence = _rank_group(boundary, mode, client)
            question_mappings.extend({'phase': 'score',
                                      'question_to_candidate': chunk['question_to_candidate']}
                                     for chunk in rating_evidence)
            choice_mode = 'grouped_shared' if mode.endswith('shared') else 'grouped_control'
            choice_packets = build_packets(ranked_boundary, choice_mode, client.request_byte_limit, client.model)
            for packet in choice_packets:
                result = client.decide_many(packet)
                question_mappings.append({'phase': 'choice',
                                          'question_to_request': packet['question_to_request']})
                answers.update(result['answers'])
        elif len(requests) == 1:
            result = client._decide_choice(requests[0]['request'])
            request_id = requests[0]['request_id']
            question_mappings.append({'phase': 'choice', 'question_to_request':
                                      {requests[0]['request']['id']: request_id}})
            answers[request_id] = {'option_id': result['option_id'],
                                   'probabilities': result['evidence']['response']['answers'][request_id]['probabilities']}
        else:
            choice_mode = 'grouped_shared' if mode.endswith('shared') else 'grouped_control'
            choice_packets = packets if packets is not None else build_packets(
                boundary, choice_mode, client.request_byte_limit, client.model)
            for packet in choice_packets:
                result = client.decide_many(packet)
                question_mappings.append({'phase': 'choice',
                                          'question_to_request': packet['question_to_request']})
                answers.update(result['answers'])
    except EvaluationBudgetExceeded as exc:
        status, error = 'incomplete', str(exc)
    except JevError as exc:
        status, error = 'failed', {'code': exc.code, 'message': str(exc), 'attempts': exc.attempts}
    except Exception as exc:
        status, error = 'failed', {'code': 'evaluation_error', 'message': str(exc)}
    finally:
        client.transport = original_transport
    elapsed = max(0, clock() - trial_started)
    for row in boundary['requests']:
        rating = rating_by_request.get(row['request_id'])
        if rating and row['request_id'] in answers:
            answers[row['request_id']]['context_rating'] = rating
    result = {'trial_id': _trial_id(boundary, mode), 'run_id': boundary['run_id'],
              'moment_sequence': boundary['moment_sequence'], 'time': boundary.get('time'),
              'mode': mode, 'status': status, 'error': error, 'answers': [
                  {'request_id': request_id, **answer} for request_id, answer in sorted(answers.items())],
              'payloads': payloads, 'responses': responses, 'usage': usage_records,
              'rating_chunks': rating_evidence, 'question_mappings': question_mappings,
              'request_concurrency': (min(INDIVIDUAL_CONCURRENCY, len(boundary['requests']))
                                      if mode in ('individual', 'ranked_context') else 1),
              'attempt_timings_seconds': attempts,
              'provider_calls': len(attempts), 'elapsed_seconds': elapsed}
    return json.loads(json.dumps(result, ensure_ascii=False, allow_nan=False))


def plan_trial(boundary, mode, request_byte_limit=76_800, model='typesafe/jev-1.13'):
    """Describe request count and UTF-8 bytes without constructing a provider client."""
    requests = boundary['requests']
    if mode in ('individual', 'grouped_control', 'grouped_shared'):
        packets = build_packets(boundary, mode, request_byte_limit, model)
        return {'calls': len(packets), 'request_bytes': [len(json.dumps(item['body'], ensure_ascii=False).encode())
                                                         for item in packets]}
    if mode == 'ranked_context':
        total, sizes = 0, []
        for row in requests:
            envelope, candidates = build_rankable_context(row['request']['context'], row['request']['options'])
            scored = build_score_packets(envelope, candidates, request_byte_limit, model)
            updated = _rank_group_shape_only({'requests': [row]})[0]
            choice = build_packets(updated, 'individual', request_byte_limit, model)
            bodies = [item['body'] for item in scored + choice]
            total += len(bodies)
            sizes.extend(len(json.dumps(body, ensure_ascii=False).encode()) for body in bodies)
        return {'calls': total, 'request_bytes': sizes}
    grouped_mode = 'grouped_shared' if mode.endswith('shared') else 'grouped_control'
    score_packets = build_group_score_packets(boundary, grouped_mode, request_byte_limit, model)
    ranked_boundary, _, _ = _rank_group_shape_only(boundary)
    choice_packets = build_packets(ranked_boundary, grouped_mode, request_byte_limit, model)
    bodies = [item['body'] for item in score_packets + choice_packets]
    return {'calls': len(bodies), 'request_bytes': [len(json.dumps(body, ensure_ascii=False).encode())
                                                     for body in bodies]}


def _rank_group_shape_only(boundary):
    requests = []
    for row in boundary['requests']:
        envelope, candidates = build_rankable_context(row['request']['context'], row['request']['options'])
        selected = sorted(candidates, key=lambda item: len(json.dumps(item, ensure_ascii=False)),
                          reverse=True)[:20]
        context = {'decision_envelope': envelope, 'selected_context': selected}
        requests.append({**row, 'request': {**row['request'], 'context': context}})
    return {**boundary, 'requests': requests}, None, None


def evaluation_units(dataset, group_sizes):
    """Expand recorded boundaries into reproducible matched groups and unmatched singles."""
    units = []
    exclusions = {'boundaries_without_group': 0, 'unmatched_requests': 0}
    for boundary in dataset.get('boundaries', []):
        for group_size in sorted(set(group_sizes)):
            groups, unmatched = group_boundary(boundary['requests'], max_size=group_size)
            if not groups:
                exclusions['boundaries_without_group'] += 1
            for group_index, group in enumerate(groups):
                requests = group['requests']
                units.append({'unit_id': f"{boundary['run_id']}:{boundary['moment_sequence']}:{group_size}:"
                                       f"{group['event_id']}:{group_index}",
                              'group_size': group_size, 'event_id': group['event_id'],
                              'run_id': boundary['run_id'], 'moment_sequence': boundary['moment_sequence'],
                              'time': boundary['time'], 'requests': requests})
            by_id = {item['request_id']: item for item in boundary['requests']}
            for item in unmatched:
                exclusions['unmatched_requests'] += 1
                row = by_id[item['request_id']]
                units.append({'unit_id': f"{boundary['run_id']}:{boundary['moment_sequence']}:{group_size}:"
                                       f"single:{item['request_id']}",
                              'group_size': group_size, 'event_id': None,
                              'run_id': boundary['run_id'], 'moment_sequence': boundary['moment_sequence'],
                              'time': boundary['time'], 'requests': [row],
                              'unmatched_reason': item['reason']})
    return sorted(units, key=lambda item: item['unit_id']), exclusions


def unit_modes(unit):
    return MODES if len(unit['requests']) > 1 else ('individual', 'ranked_context')


def estimate_cost(request_bytes, input_price_per_million, output_price_per_million):
    """Byte-to-token preflight estimate with output assumed equal to input; billed use varies."""
    input_tokens = sum((size + 2) // 3 for size in request_bytes)
    output_tokens = input_tokens
    return ((input_tokens * input_price_per_million + output_tokens * output_price_per_million)
            / 1_000_000, input_tokens, output_tokens)

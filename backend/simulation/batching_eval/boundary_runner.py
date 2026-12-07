"""Execute complete-boundary Jev efficiency trials without mutating runs."""

import hashlib
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from simulation.jev import JevError, MAX_CONTEXT_RATING_PACKETS

from .dataset import group_boundary
from .packets import build_group_score_packets, build_packets, build_score_packets
from .runner import _rank_group, _rank_group_shape_only
from simulation.context_candidates import build_rankable_context
from simulation.jev import JevClient


POLICIES = ('individual', 'grouped_score_individual_choice',
            'individual_score_grouped_choice', 'grouped_score_grouped_choice')


def _valid_usage_count(value):
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def plan_boundary_trial(boundary, policy, group_size=5, request_byte_limit=76_800,
                        model='typesafe/jev-1.13'):
    """Estimate complete-boundary call count and serialized bytes without provider access."""
    if policy not in POLICIES:
        raise ValueError(f'Unsupported boundary policy: {policy}')
    return plan_boundary_policies(boundary, group_size, request_byte_limit, model)[policy]


def plan_boundary_policies(boundary, group_size=5, request_byte_limit=76_800,
                           model='typesafe/jev-1.13'):
    """Build all four policy estimates while reusing each person's packet work."""
    groups, unmatched = group_boundary(boundary['requests'], group_size)
    by_id = {row['request_id']: row for row in boundary['requests']}
    individual_score, individual_choice, shape_requests = {}, {}, {}
    for row in boundary['requests']:
        source = row.get('ranked_request', row['request'])
        envelope, candidates = build_rankable_context(source['context'], source['options'])
        score_packets = build_score_packets(envelope, candidates, request_byte_limit, model)
        if len(score_packets) > MAX_CONTEXT_RATING_PACKETS:
            raise ValueError(f"Individual context rating for {row['request_id']} requires "
                             f'{len(score_packets)} packets, above the limit of '
                             f'{MAX_CONTEXT_RATING_PACKETS}')
        individual_score[row['request_id']] = [packet['serialized_bytes'] for packet in score_packets]
        shaped_request = _rank_group_shape_only({'requests': [row]})[0]['requests'][0]['request']
        shape_requests[row['request_id']] = shaped_request
        shaped = {**row, 'request': shaped_request}
        packets = build_packets({'requests': [shaped]}, 'individual', request_byte_limit, model)
        individual_choice[row['request_id']] = [packets[0]['serialized_bytes']] * \
            JevClient.choice_request_count(shaped_request['options'])

    grouped_score = [build_group_score_packets(group, 'grouped_control', request_byte_limit, model)
                     for group in groups]
    grouped_choice = []
    for group in groups:
        choice_rows = [{**row, 'request': shape_requests[row['request_id']]}
                       for row in group['requests']]
        packets = build_packets({'event_id': group['event_id'], 'requests': choice_rows},
                                'grouped_control', request_byte_limit, model)
        grouped_choice.append([packet['serialized_bytes'] for packet in packets])
    group_ids = [{row['request_id'] for row in group['requests']} for group in groups]
    unmatched_ids = {row['request_id'] for row in unmatched}

    def flattened(mapping, ids):
        return [size for request_id in sorted(ids) for size in mapping[request_id]]

    def score_groups():
        return [size for packets in grouped_score for size in
                (packet['serialized_bytes'] for packet in packets)]

    def choice_groups():
        return [size for packet_sizes in grouped_choice for size in packet_sizes]

    scores_individual_all = flattened(individual_score, by_id)
    choices_individual_all = flattened(individual_choice, by_id)
    scores_grouped_and_single = score_groups() + flattened(individual_score, unmatched_ids)
    choices_grouped_and_single = choice_groups() + flattened(individual_choice, unmatched_ids)
    choices_for_group_members = flattened(individual_choice,
        set().union(*group_ids) if group_ids else set())
    fallback_bound = len(choices_for_group_members)
    common = {'groups': len(groups), 'unmatched': len(unmatched)}
    results = {
        'individual': {**common, 'calls': len(scores_individual_all + choices_individual_all),
                       'request_bytes': scores_individual_all + choices_individual_all,
                       'fallback_call_bound': 0},
        'grouped_score_individual_choice': {**common,
            'calls': len(scores_grouped_and_single + choices_individual_all),
            'request_bytes': scores_grouped_and_single + choices_individual_all,
            'fallback_call_bound': 0},
        'individual_score_grouped_choice': {**common,
            'calls': len(scores_individual_all + choices_grouped_and_single + choices_for_group_members),
            'request_bytes': scores_individual_all + choices_grouped_and_single + choices_for_group_members,
            'fallback_call_bound': fallback_bound},
        'grouped_score_grouped_choice': {**common,
            'calls': len(scores_grouped_and_single + choices_grouped_and_single + choices_for_group_members),
            'request_bytes': scores_grouped_and_single + choices_grouped_and_single + choices_for_group_members,
            'fallback_call_bound': fallback_bound},
    }
    for result in results.values():
        result['estimated_input_tokens'] = sum((size + 2) // 3 for size in result['request_bytes'])
    return results


def run_boundary_trial(boundary, policy, client, *, group_size=5, concurrency=8,
                       clock=time.perf_counter):
    """Run one policy for every request in a recorded boundary, all-or-nothing."""
    if policy not in POLICIES:
        raise ValueError(f'Unsupported boundary policy: {policy}')
    if concurrency < 1:
        raise ValueError('Concurrency must be positive')

    groups, unmatched = group_boundary(boundary['requests'], group_size)
    rows = {row['request_id']: row for row in boundary['requests']}
    ranked_rows, score_models, answers, fallbacks = {}, {}, {}, []
    payloads, responses, usage, usage_records = [], [], [], []
    attempts = []
    trace_lock = threading.Lock()
    original_transport = client.transport

    def traced_transport(endpoint, body, headers, timeout):
        started = clock()
        with trace_lock:
            payloads.append(body)
            attempts.append({'attempt_number': len(attempts) + 1,
                             'request_sha256': hashlib.sha256(json.dumps(
                                 body, sort_keys=True, separators=(',', ':'),
                                 ensure_ascii=False).encode('utf-8')).hexdigest(),
                             'outcome': 'started'})
            attempt = attempts[-1]
        try:
            status, response = original_transport(endpoint, body, headers, timeout)
            attempt['http_status'] = status
            attempt['outcome'] = 'response_received'
            with trace_lock:
                responses.append({'status': status, 'payload': response})
                if isinstance(response, dict) and isinstance(response.get('usage'), dict):
                    usage.append(response['usage'])
                    usage_records.append({'model': response.get('model'), 'usage': response['usage']})
            return status, response
        except Exception as exc:
            attempt['outcome'] = 'transport_exception'
            attempt['error_type'] = type(exc).__name__
            raise
        finally:
            # Duration is measured at the boundary level; individual transport
            # timings are deliberately omitted from this minimal evidence format.
            _ = max(0, clock() - started)

    client.transport = traced_transport
    started = clock()
    try:
        if policy == 'individual':
            for row in rows.values():
                ranked_rows[row['request_id']] = row['request']
        elif policy == 'individual_score_grouped_choice':
            with ThreadPoolExecutor(max_workers=min(concurrency, len(rows) or 1)) as pool:
                futures = {pool.submit(client.rate_ranked_context,
                    row.get('ranked_request', row['request'])): request_id
                    for request_id, row in rows.items()}
                for future in as_completed(futures):
                    request_id = futures[future]
                    ranked_rows[request_id], rating = future.result()
                    score_models[request_id] = rating['model']
        else:
            jobs = {}
            with ThreadPoolExecutor(max_workers=min(concurrency, max(1, len(groups) + len(unmatched)))) as pool:
                for group in groups:
                    future = pool.submit(_rank_group, group, 'ranked_grouped_control', client)
                    jobs[future] = ('group', group)
                for item in unmatched:
                    row = rows[item['request_id']]
                    future = pool.submit(client.rate_ranked_context,
                                         row.get('ranked_request', row['request']))
                    jobs[future] = ('single', row)
                for future in as_completed(jobs):
                    kind, source = jobs[future]
                    value = future.result()
                    if kind == 'group':
                        ranked_boundary, _, rating_evidence = value
                        models = {item['model'] for item in rating_evidence}
                        if len(models) > 1:
                            raise JevError('invalid_answer', 'Jev changed model between grouped Score packets')
                        group_model = next(iter(models), client.model)
                        ranked_rows.update({row['request_id']: row['request']
                                            for row in ranked_boundary['requests']})
                        score_models.update({row['request_id']: group_model
                                             for row in ranked_boundary['requests']})
                    else:
                        ranked_rows[source['request_id']], rating = value
                        score_models[source['request_id']] = rating['model']

        # Score each unmatched person when only Choice is grouped. Grouped
        # scoring already returned ranked contexts in the prior stage.
        choice_jobs = {}
        with ThreadPoolExecutor(max_workers=min(concurrency, max(1, len(groups) + len(unmatched)))) as pool:
            if policy in ('grouped_score_individual_choice', 'individual'):
                for request_id, row in rows.items():
                    req = ranked_rows[request_id] if policy != 'individual' else row['request']
                    future = pool.submit(client.decide, req) if policy == 'individual' else pool.submit(
                        client._decide_choice, req)
                    choice_jobs[future] = ('single', [request_id])
            else:
                for group in groups:
                    packet_boundary = {'event_id': group['event_id'], 'requests': [
                        {**row, 'request': ranked_rows[row['request_id']]} for row in group['requests']]}
                    packets = build_packets(packet_boundary, 'grouped_control',
                                            client.request_byte_limit, client.model)
                    for packet in packets:
                        future = pool.submit(client.decide_many, packet)
                        choice_jobs[future] = ('group', group, packet)
                for item in unmatched:
                    request_id = item['request_id']
                    future = pool.submit(client._decide_choice, ranked_rows[request_id])
                    choice_jobs[future] = ('single', [request_id])
            failed_groups = []
            for future in as_completed(choice_jobs):
                job = choice_jobs[future]
                try:
                    result = future.result()
                    if job[0] == 'single':
                        request_id = job[1][0]
                        if (policy != 'individual' and result['evidence'].get('model')
                                != score_models.get(request_id)):
                            raise JevError('invalid_answer', 'Jev changed model between Score and Choice')
                        answers[request_id] = {'option_id': result['option_id'],
                            'probabilities': result['evidence']['response']['answers'][
                                ranked_rows[request_id]['id']]['probabilities']}
                    else:
                        if any(result['evidence'].get('model') != score_models.get(row['request_id'])
                               for row in job[1]['requests']):
                            raise JevError('invalid_answer', 'Jev changed model between grouped Score and Choice')
                        answers.update(result['answers'])
                except Exception as exc:
                    if job[0] != 'group':
                        raise
                    failed_groups.append((job[1], exc))
            fallback_groups = {}
            for group, _error in failed_groups:
                ids = [row['request_id'] for row in group['requests']]
                fallback_groups[(group['event_id'], tuple(ids))] = {
                    'event_id': group['event_id'], 'request_ids': ids}
            fallbacks.extend(fallback_groups.values())
            fallback_ids = sorted({request_id for group in fallback_groups.values()
                                   for request_id in group['request_ids']})
            if fallback_ids:
                with ThreadPoolExecutor(max_workers=min(concurrency, len(fallback_ids))) as pool:
                    futures = {pool.submit(client._decide_choice, ranked_rows[request_id]): request_id
                               for request_id in fallback_ids}
                    failures = []
                    for future in as_completed(futures):
                        request_id = futures[future]
                        try:
                            result = future.result()
                            if result['evidence'].get('model') != score_models.get(request_id):
                                raise JevError('invalid_answer', 'Jev changed model between Score and fallback Choice')
                            answers[request_id] = {'option_id': result['option_id'],
                                'probabilities': result['evidence']['response']['answers'][
                                    ranked_rows[request_id]['id']]['probabilities']}
                        except Exception as exc:
                            failures.append(exc)
                    if failures:
                        raise failures[0]

        if set(answers) != set(rows):
            raise JevError('boundary_decision_incomplete', 'Boundary did not produce one decision per person')
        status, error = 'complete', None
    except Exception as exc:
        status, error, answers = 'incomplete', {'code': 'boundary_decision_incomplete',
                                                 'message': str(exc)}, {}
    finally:
        client.transport = original_transport

    return {'boundary_key': f"{boundary['run_id']}:{boundary['moment_sequence']}",
            'run_id': boundary['run_id'], 'moment_sequence': boundary['moment_sequence'],
            'time': boundary.get('time'), 'policy': policy, 'status': status, 'error': error,
            'answers': answers,
            'group_members': [{'event_id': group['event_id'],
                               'request_ids': [row['request_id'] for row in group['requests']]}
                              for group in groups],
            'unmatched_request_ids': [item['request_id'] for item in unmatched],
            'fallbacks': fallbacks, 'payloads': payloads, 'responses': responses, 'usage': {
                key: sum(value.get(key, 0) for value in usage
                         if _valid_usage_count(value.get(key)))
                for key in ('input_tokens', 'output_tokens')},
            'usage_records': usage_records,
            'usage_complete': (len(usage_records) == len(attempts) and all(
                _valid_usage_count(item.get('usage', {}).get(key))
                for item in usage_records for key in ('input_tokens', 'output_tokens'))),
            'attempts': attempts, 'provider_calls': len(payloads),
            'elapsed_seconds': max(0, clock() - started)}

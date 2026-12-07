"""No-network cost and packet planner for alternative Jev context candidates."""

import json
import math
import random

from simulation.context_candidates import (build_compact_rankable_context,
    build_lossless_compact_context, build_rankable_context)
from simulation.batching_eval.packets import PacketTooLarge, build_packets, build_score_packets
from .runner import estimate_cost


ARMS = ('raw_current', 'compact_lossless', 'compact_history')


def _select_boundaries(boundaries, limit, seed):
    if limit is not None and (not isinstance(limit, int) or isinstance(limit, bool) or limit < 1):
        raise ValueError('max_boundaries must be positive')
    ordered = sorted(boundaries, key=lambda item: (item['run_id'], item['moment_sequence']))
    if limit is None or limit >= len(ordered):
        return ordered
    if limit < 1:
        raise ValueError('max_boundaries must be positive')
    by_run = {}
    for boundary in ordered:
        by_run.setdefault(boundary['run_id'], []).append(boundary)
    rng = random.Random(seed)
    for rows in by_run.values():
        rng.shuffle(rows)
    selected = []
    while len(selected) < limit and any(by_run.values()):
        for run_id in sorted(by_run):
            if by_run[run_id] and len(selected) < limit:
                selected.append(by_run[run_id].pop())
    return sorted(selected, key=lambda item: (item['run_id'], item['moment_sequence']))


def _build_arm(variant, context, options, recent_history):
    if variant == 'raw_current':
        return build_rankable_context(context, options)
    if variant == 'compact_lossless':
        return build_lossless_compact_context(context, options)
    return build_compact_rankable_context(context, options, recent_history=recent_history)


def _choice_size(row, envelope, candidates, byte_limit, model):
    largest = sorted(candidates, key=lambda item: len(json.dumps(
        item, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')), reverse=True)[:20]
    choice_row = {**row, 'request': {**row['request'], 'context': {
        'decision_envelope': envelope, 'selected_context': largest}}}
    packets = build_packets({'requests': [choice_row]}, 'individual', byte_limit, model)
    return [packet['serialized_bytes'] for packet in packets]


def plan_context_candidate_boundaries(dataset, *, repeats=2, recent_history=5,
        max_boundaries=None, seed=1, request_byte_limit=76_800, max_score_packets=8,
        model='jev-latest', input_price_per_million=0.042,
        output_price_per_million=0.0, max_attempts_per_request=3):
    """Plan matched per-person candidate arms without constructing a provider client."""
    if any(not isinstance(value, int) or isinstance(value, bool) or value < 1
           for value in (repeats, max_score_packets, max_attempts_per_request)):
        raise ValueError('repeats, packet limit and attempt limit must be positive')
    if (not isinstance(request_byte_limit, int) or request_byte_limit < 1
            or any(not math.isfinite(value) or value < 0
                   for value in (input_price_per_million, output_price_per_million))):
        raise ValueError('request limit and prices are invalid')
    boundaries = _select_boundaries(dataset.get('boundaries', []), max_boundaries, seed)
    summaries = {arm: {'requests': 0, 'excluded_requests': [], 'action_mismatches': 0,
        'candidate_count': 0, 'history_summaries': 0, 'score_packets': 0, 'choice_packets': 0,
        'max_score_packets_required': 0, 'score_request_bytes': 0, 'choice_request_bytes': 0,
        'candidate_details': [],
        '_request_sizes': []}
        for arm in ARMS}
    for boundary in boundaries:
        key = f"{boundary['run_id']}:{boundary['moment_sequence']}"
        for row in sorted(boundary.get('requests', []), key=lambda item: item['request_id']):
            source = row.get('ranked_request') or row['request']
            actions = source.get('options')
            for arm in ARMS:
                summary = summaries[arm]
                envelope, candidates = _build_arm(arm, source['context'], actions, recent_history)
                summary['candidate_count'] += len(candidates)
                summary['history_summaries'] += sum(item.get('kind') == 'history_summary'
                                                     for item in candidates)
                if (envelope.get('options') != actions
                        or row['request'].get('options') != actions):
                    summary['action_mismatches'] += 1
                    summary['excluded_requests'].append({'boundary_key': key,
                        'request_id': row['request_id'], 'reason': 'engine_options_changed'})
                    summary['candidate_details'].append({'boundary_key': key,
                        'request_id': row['request_id'], 'eligible': False,
                        'candidate_count': len(candidates), 'score_packets': 0})
                    continue
                try:
                    score_packets = build_score_packets(envelope, candidates, request_byte_limit, model)
                except PacketTooLarge:
                    summary['excluded_requests'].append({'boundary_key': key,
                        'request_id': row['request_id'], 'reason': 'candidate_packet_too_large'})
                    summary['candidate_details'].append({'boundary_key': key,
                        'request_id': row['request_id'], 'candidate_count': len(candidates),
                        'score_packets': 0, 'eligible': False})
                    continue
                summary['max_score_packets_required'] = max(
                    summary['max_score_packets_required'], len(score_packets))
                if len(score_packets) > max_score_packets:
                    summary['excluded_requests'].append({'boundary_key': key,
                        'request_id': row['request_id'], 'reason': 'score_packet_limit',
                        'required_score_packets': len(score_packets)})
                    summary['candidate_details'].append({'boundary_key': key,
                        'request_id': row['request_id'], 'candidate_count': len(candidates),
                        'score_packets': len(score_packets), 'eligible': False})
                    continue
                try:
                    choice_sizes = _choice_size(row, envelope, candidates, request_byte_limit, model)
                except PacketTooLarge:
                    summary['excluded_requests'].append({'boundary_key': key,
                        'request_id': row['request_id'], 'reason': 'choice_packet_too_large'})
                    summary['candidate_details'].append({'boundary_key': key,
                        'request_id': row['request_id'], 'candidate_count': len(candidates),
                        'score_packets': len(score_packets), 'eligible': False})
                    continue
                score_sizes = [packet['serialized_bytes'] for packet in score_packets]
                summary['requests'] += 1
                summary['score_packets'] += len(score_packets) * repeats
                summary['choice_packets'] += len(choice_sizes) * repeats
                summary['score_request_bytes'] += sum(score_sizes) * repeats
                summary['choice_request_bytes'] += sum(choice_sizes) * repeats
                summary['_request_sizes'].extend((score_sizes + choice_sizes) * repeats)
                summary['candidate_details'].append({'boundary_key': key,
                    'request_id': row['request_id'], 'candidate_count': len(candidates),
                    'history_summaries': sum(item.get('kind') == 'history_summary'
                                             for item in candidates),
                    'score_packets': len(score_packets), 'choice_packets': len(choice_sizes),
                    'score_sizes': score_sizes, 'choice_sizes': choice_sizes, 'eligible': True})
    eligible = {arm: {(item['boundary_key'], item['request_id'])
                      for item in summary['candidate_details'] if item['eligible']}
                for arm, summary in summaries.items()}
    common_requests = set.intersection(*eligible.values()) if eligible else set()
    for arm, summary in summaries.items():
        score_bytes = summary['score_request_bytes']
        choice_bytes = summary['choice_request_bytes']
        request_sizes = summary.pop('_request_sizes')
        cost, estimated_input_tokens, _estimated_output_tokens = estimate_cost(
            request_sizes * max_attempts_per_request,
            input_price_per_million, output_price_per_million)
        summary.update({'estimated_input_tokens': estimated_input_tokens,
            'estimated_cost_usd': cost,
            'attempt_upper_bound': (summary['score_packets'] + summary['choice_packets'])
                * max_attempts_per_request,
            'request_bytes': score_bytes + choice_bytes,
            'choice_size_method': 'worst-case 20 largest candidates, not Jev-selected candidates'})
        paired_details = [item for item in summary['candidate_details']
                          if (item['boundary_key'], item['request_id']) in common_requests]
        paired_sizes = [size for item in paired_details
                        for size in item['score_sizes'] + item['choice_sizes']] * repeats
        paired_cost, paired_tokens, _ = estimate_cost(
            paired_sizes * max_attempts_per_request,
            input_price_per_million, output_price_per_million)
        summary.update({'paired_requests': len(common_requests),
            'paired_candidate_count': sum(item['candidate_count'] for item in paired_details),
            'paired_score_packets': sum(item['score_packets'] for item in paired_details) * repeats,
            'paired_choice_packets': sum(item['choice_packets'] for item in paired_details) * repeats,
            'paired_request_bytes': sum(paired_sizes),
            'paired_estimated_input_tokens': paired_tokens,
            'paired_estimated_cost_usd': paired_cost,
            'paired_attempt_upper_bound': (sum(item['score_packets'] + item['choice_packets']
                for item in paired_details) * repeats * max_attempts_per_request)})
    totals = {'all_arm_attempt_upper_bound': sum(item['attempt_upper_bound']
                                                  for item in summaries.values()),
        'all_arm_estimated_cost_usd': sum(item['estimated_cost_usd'] for item in summaries.values()),
        'matched_attempt_upper_bound': sum(item['paired_attempt_upper_bound']
                                            for item in summaries.values()),
        'matched_estimated_cost_usd': sum(item['paired_estimated_cost_usd']
                                          for item in summaries.values()),
        'matched_estimated_input_tokens': sum(item['paired_estimated_input_tokens']
                                               for item in summaries.values())}
    return {'schema_version': 1, 'paid_calls_sent': False,
        'dataset_sha256': dataset.get('content_sha256'), 'model': model,
        'boundaries': len(boundaries), 'run_ids': sorted({item['run_id'] for item in boundaries}),
        'repeats': repeats, 'recent_history_retained_individually': recent_history,
        'common_eligible_requests_across_arms': len(common_requests),
        'request_byte_limit': request_byte_limit, 'max_score_packets_per_person': max_score_packets,
        'estimated_cost_guard_usd': totals['matched_estimated_cost_usd'],
        'attempt_upper_bound': totals['matched_attempt_upper_bound'],
        'spend_guard_semantics': ('Planning estimate only; a later paid run would need runtime usage tracking '
                                  'and could exceed this amount through in-flight work.'),
        'totals': totals,
        'estimated_cost_basis': ('Serialized UTF-8 request bytes divided by three, three attempts per request, '
                                 'output token count assumed equal to input; Choice size uses the 20 largest candidates.'),
        'candidate_arms': summaries}
